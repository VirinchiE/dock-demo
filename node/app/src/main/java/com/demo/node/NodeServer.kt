package com.demo.node

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.provider.MediaStore
import android.provider.Settings
import android.util.Log
import fi.iki.elonen.NanoHTTPD
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileNotFoundException
import java.time.OffsetDateTime

/** Reply-only HTTP server: it never contacts the hub on its own. */
class NodeServer(private val context: Context, port: Int) : NanoHTTPD(port) {
    private val images: Uri = MediaStore.Images.Media.EXTERNAL_CONTENT_URI

    override fun serve(session: IHTTPSession): Response {
        return try {
            route(session)
        } catch (e: SecurityException) {
            error(Response.Status.FORBIDDEN, "Not allowed to read photos: ${e.message}")
        } catch (e: FileNotFoundException) {
            error(Response.Status.NOT_FOUND, "Photo not found")
        } catch (e: Exception) {
            Log.e("NodeServer", "Request failed: ${session.uri}", e)
            error(Response.Status.INTERNAL_ERROR, e.toString())
        }
    }

    private fun route(session: IHTTPSession): Response {
        if (session.method != Method.GET) {
            return error(Response.Status.METHOD_NOT_ALLOWED, "Only GET is supported")
        }
        val uri = session.uri
        if (uri == "/health") return json(health().toString())
        if (uri != "/photos" && !uri.startsWith("/photos/")) {
            return error(Response.Status.NOT_FOUND, "Unknown path: $uri")
        }

        if (!canReadPhotos()) {
            return error(
                Response.Status.FORBIDDEN,
                "Photo permission missing. Run: adb shell pm grant com.demo.node $photoPermission"
            )
        }
        if (uri == "/photos") {
            val limit = session.parameters["limit"]?.firstOrNull()?.toIntOrNull()?.coerceIn(1, 100) ?: 5
            return json(listPhotos(limit).toString())
        }
        val id = uri.removePrefix("/photos/").toLongOrNull()
            ?: return error(Response.Status.NOT_FOUND, "Bad photo id")
        return sendPhoto(id)
    }

    private fun health(): JSONObject {
        val battery = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = battery?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = battery?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val status = battery?.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
        return JSONObject()
            .put("device_id", Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID))
            .put("model", Build.MODEL)
            .put("android_version", Build.VERSION.RELEASE)
            .put("battery_percent", level * 100 / scale)
            .put(
                "charging",
                status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
            )
            .put("time", OffsetDateTime.now().toString())
            .put("profile", DeviceProfile.toJson(context))
    }

    private class Photo(val id: Long, val name: String, val mime: String, val dateMs: Long)

    private fun listPhotos(limit: Int): JSONArray {
        val columns = arrayOf(
            MediaStore.Images.Media._ID,
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.MIME_TYPE,
            MediaStore.Images.Media.DATE_TAKEN,
            MediaStore.Images.Media.DATE_ADDED,
        )
        val photos = mutableListOf<Photo>()
        context.contentResolver.query(images, columns, null, null, null)?.use { c ->
            while (c.moveToNext()) {
                val id = c.getLong(0)
                // DATE_TAKEN (ms) is empty for some images, e.g. downloads; use DATE_ADDED (s) then.
                val date = if (c.isNull(3)) c.getLong(4) * 1000 else c.getLong(3)
                photos += Photo(id, c.getString(1) ?: "$id", c.getString(2) ?: "image/jpeg", date)
            }
        }

        val result = JSONArray()
        photos.sortedByDescending { it.dateMs }
            .asSequence()
            .mapNotNull { p -> sizeOf(p.id)?.let { size -> p to size } } // skip unreadable files
            .take(limit)
            .forEach { (p, size) ->
                result.put(
                    JSONObject()
                        .put("id", p.id)
                        .put("name", p.name)
                        .put("size", size)
                        .put("mime", p.mime)
                        .put("date_taken", p.dateMs)
                )
            }
        return result
    }

    private fun photoUri(id: Long): Uri = ContentUris.withAppendedId(images, id)

    /** Size of the real file, so the list always matches what sendPhoto() delivers. */
    private fun sizeOf(id: Long): Long? = try {
        context.contentResolver.openAssetFileDescriptor(photoUri(id), "r")?.use { it.length }
    } catch (e: FileNotFoundException) {
        null
    }

    private fun sendPhoto(id: Long): Response {
        val mime = context.contentResolver.getType(photoUri(id)) ?: "application/octet-stream"
        val file = context.contentResolver.openAssetFileDescriptor(photoUri(id), "r")
            ?: throw FileNotFoundException()
        // NanoHTTPD closes the stream once the response has been sent.
        return newFixedLengthResponse(Response.Status.OK, mime, file.createInputStream(), file.length)
    }

    private val photoPermission =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) Manifest.permission.READ_MEDIA_IMAGES
        else Manifest.permission.READ_EXTERNAL_STORAGE

    private fun canReadPhotos() =
        context.checkSelfPermission(photoPermission) == PackageManager.PERMISSION_GRANTED

    private fun json(body: String) = newFixedLengthResponse(Response.Status.OK, "application/json", body)

    private fun error(status: Response.Status, message: String) =
        newFixedLengthResponse(status, "application/json", JSONObject().put("error", message).toString())
}
