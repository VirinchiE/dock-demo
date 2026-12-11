package com.demo.node

import android.annotation.SuppressLint
import android.content.Context
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject

/** What this device is and which USB links it supports. The hub uses this to pick a link. */
object DeviceProfile {
    private const val HAL_V1_2 = 12 // first gadget HAL version with NCM

    fun toJson(context: Context): JSONObject {
        val usb = UsbModeController(context)
        val hal = usb.gadgetHal()
        val canSwitch = usb.available
        val profile = detect()
        return JSONObject()
            .put("profile", profile)
            .put("manufacturer", Build.MANUFACTURER)
            .put("model", Build.MODEL)
            .put("soc", "${Build.SOC_MANUFACTURER} ${Build.SOC_MODEL}")
            .put("android_version", Build.VERSION.RELEASE)
            .put("sdk", Build.VERSION.SDK_INT)
            .put("gadget_hal", hal?.let { "V${it / 10}_${it % 10}" } ?: JSONObject.NULL)
            .put("supported_transports", JSONArray(transports(profile, hal)))
            .put("can_switch_usb", canSwitch)
            .put("switch_by", if (canSwitch) "node" else "hub_adb")
    }

    private fun detect(): String {
        val socMaker = Build.SOC_MANUFACTURER.lowercase()
        val isLenovo = Build.MANUFACTURER.equals("lenovo", ignoreCase = true)
        if (Build.MODEL == "TB310XU" || (isLenovo && "mediatek" in socMaker)) return "lenovo_tb310xu"

        val isNxp = "nxp" in socMaker || "freescale" in socMaker ||
            "imx" in plain(Build.HARDWARE) || "imx" in plain(Build.BOARD)
        val isImx95 = "imx95" in plain(Build.SOC_MODEL) || "imx95" in plain(boardPlatform())
        return if (isNxp && isImx95) "nxp_imx95" else "generic"
    }

    /** Best first. */
    private fun transports(profile: String, hal: Int?): List<String> {
        val ncm = when (profile) {
            "lenovo_tb310xu" -> false // verified: its gadget HAL is V1_1
            "nxp_imx95" -> hal == null || hal >= HAL_V1_2
            else -> hal != null && hal >= HAL_V1_2
        }
        return if (ncm) listOf("ncm", "rndis") else listOf("rndis")
    }

    /** "i.MX 95" and "IMX95" both become "imx95". */
    private fun plain(text: String) = text.lowercase().filter { it.isLetterOrDigit() }

    @SuppressLint("PrivateApi")
    private fun boardPlatform(): String = runCatching {
        Class.forName("android.os.SystemProperties")
            .getMethod("get", String::class.java)
            .invoke(null, "ro.board.platform") as String
    }.getOrDefault("")
}
