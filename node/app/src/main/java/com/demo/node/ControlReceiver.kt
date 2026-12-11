package com.demo.node

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import org.json.JSONObject

/** Commands from the hub over adb ("am broadcast"). The reply is the broadcast's result data. */
class ControlReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        val reply = try {
            when (intent.action) {
                "com.demo.node.GET_PROFILE" -> DeviceProfile.toJson(app)
                "com.demo.node.SET_USB_MODE" ->
                    result(UsbModeController(app).switchTo(intent.getStringExtra("mode") ?: ""))
                else -> result("unknown action ${intent.action}")
            }
        } catch (e: Exception) {
            result(e.toString())
        }
        if (isOrderedBroadcast) {
            resultCode = 0
            resultData = reply.toString()
        }
    }

    private fun result(error: String?): JSONObject =
        if (error == null) JSONObject().put("ok", true)
        else JSONObject().put("ok", false).put("error", error)
}
