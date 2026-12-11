package com.demo.node

import android.content.Context
import android.content.pm.PackageManager
import android.hardware.usb.UsbManager
import android.os.Handler
import android.os.Looper
import android.util.Log

/**
 * Switches this device's own USB mode through UsbManager's hidden system APIs.
 * Only works for a privileged system app; everywhere else [available] is false.
 */
class UsbModeController(private val context: Context) {
    private val usb = context.getSystemService(UsbManager::class.java)

    /** True if we hold MANAGE_USB and the hidden calls can be reached. */
    val available: Boolean
        get() = context.checkSelfPermission("android.permission.MANAGE_USB") ==
            PackageManager.PERMISSION_GRANTED &&
            runCatching {
                currentFunctions()
                setFunctions
                functionFor("ncm")
                functionFor("rndis")
            }.isSuccess

    /** Gadget HAL version such as 12 for V1_2, or null if we may not read it. */
    fun gadgetHal(): Int? = runCatching {
        UsbManager::class.java.getMethod("getGadgetHalVersion").invoke(usb) as Int
    }.getOrNull()

    /** Switches shortly after returning, so the reply gets out first. Returns an error or null. */
    fun switchTo(mode: String): String? {
        if (!available) return "this app may not switch USB modes (not a privileged system app)"
        return try {
            val functions = functionFor(mode)
            val method = setFunctions
            // The USB reset drops adb, so wait until the reply has been sent.
            Handler(Looper.getMainLooper()).postDelayed({
                runCatching { if (currentFunctions() != functions) method.invoke(usb, functions) }
                    .onFailure { Log.e("UsbModeController", "Switch to $mode failed", it) }
            }, 500)
            null
        } catch (e: Exception) {
            "cannot switch to '$mode': $e"
        }
    }

    private val setFunctions
        get() = UsbManager::class.java.getMethod("setCurrentFunctions", Long::class.javaPrimitiveType)

    private fun currentFunctions() =
        UsbManager::class.java.getMethod("getCurrentFunctions").invoke(usb) as Long

    private fun functionFor(mode: String): Long {
        val name = when (mode) {
            "ncm" -> "FUNCTION_NCM"
            "rndis" -> "FUNCTION_RNDIS"
            "charging" -> "FUNCTION_NONE"
            else -> throw IllegalArgumentException("unknown mode")
        }
        return UsbManager::class.java.getField(name).getLong(null)
    }
}
