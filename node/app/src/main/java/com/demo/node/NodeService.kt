package com.demo.node

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.util.Log
import java.io.IOException

/** Foreground service that keeps the HTTP server running. The hub starts it over adb. */
class NodeService : Service() {
    private var server: NodeServer? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(1, buildNotification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)

        if (server == null) {
            try {
                server = NodeServer(applicationContext, PORT).apply { start() }
                running = true
            } catch (e: IOException) {
                Log.e("NodeService", "Could not listen on port $PORT", e)
                stopSelf()
            }
        }
        // The hub starts us again on every dock, so Android doesn't need to.
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        server?.stop()
        server = null
        running = false
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun buildNotification(): Notification {
        val channel = NotificationChannel("node", "Node service", NotificationManager.IMPORTANCE_LOW)
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        return Notification.Builder(this, "node")
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("Demo Node")
            .setContentText("Serving the hub on port $PORT")
            .setOngoing(true)
            .build()
    }

    companion object {
        const val PORT = 8080

        @Volatile
        var running = false
    }
}
