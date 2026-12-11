package com.demo.node

import android.app.Activity
import android.os.Bundle
import android.widget.TextView

class MainActivity : Activity() {
    private lateinit var status: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        status = TextView(this).apply {
            textSize = 18f
            setPadding(64, 160, 64, 64)
        }
        setContentView(status)
    }

    override fun onResume() {
        super.onResume()
        val state = if (NodeService.running) {
            "Demo Node\n\nServing on port ${NodeService.PORT}"
        } else {
            "Demo Node\n\nService not running. The hub starts it when this tablet is docked."
        }
        status.text = "$state\n\n${DeviceProfile.toJson(this).toString(2)}"
    }
}
