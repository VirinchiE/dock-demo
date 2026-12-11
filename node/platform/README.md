# Node app as a system app (i.MX 95)

For the BSP team. As a privileged system app, the node app can hold `MANAGE_USB` and switch the
board's USB mode itself. None of this has been tested on an i.MX 95 board yet.

## Install

Put the APK and the allowlist file on the **same partition**:

| File | On /product | On /system |
|---|---|---|
| The APK | `/product/priv-app/DemoNode/DemoNode.apk` | `/system/priv-app/DemoNode/DemoNode.apk` |
| `privapp-permissions-com.demo.node.xml` | `/product/etc/permissions/` | `/system/etc/permissions/` |

**Without the allowlist file, the board may not boot**, because Android enforces it for
privileged apps (`ro.control_privapp_permissions=enforce`).

Example `Android.bp`, for /product:

```
android_app_import {
    name: "DemoNode",
    apk: "DemoNode.apk",
    privileged: true,
    product_specific: true,
    certificate: "platform",
    required: ["privapp-permissions-com.demo.node.xml"],
}

prebuilt_etc {
    name: "privapp-permissions-com.demo.node.xml",
    src: "privapp-permissions-com.demo.node.xml",
    sub_dir: "permissions",
    product_specific: true,
}
```

Then add `DemoNode` to `PRODUCT_PACKAGES`.

## Signing

The app reaches the USB calls through hidden system APIs. Android may block those even for a
privileged app unless it is also signed with the platform key, so the example uses
`certificate: "platform"`.

If the calls are blocked, the app reports `can_switch_usb: false` and the hub switches the USB
mode over adb instead. Nothing needs to be configured for that.

An APK with a different signature can't replace the built-in one with `adb install -r`.

## Verify

```
adb shell am broadcast --include-stopped-packages -n com.demo.node/.ControlReceiver -a com.demo.node.GET_PROFILE
```

Expect these values in the reply:

- `"profile":"nxp_imx95"`
- `"can_switch_usb":true`
- `"gadget_hal":"V1_2"` (or later)

| If you see | Check |
|---|---|
| `profile` is `generic` | `adb shell getprop ro.soc.manufacturer` should contain `nxp` or `freescale`; `ro.soc.model` or `ro.board.platform` should contain `imx95` |
| `can_switch_usb` is `false` | `adb shell dumpsys package com.demo.node` should show `MANAGE_USB: granted=true`. If it does, the hidden APIs are blocked; see Signing |
| `gadget_hal` is below `V1_2` | The gadget HAL has no NCM, so the hub uses RNDIS |
