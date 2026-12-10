# Dock / undock demo

When the tablet (node) is plugged into the laptop (hub), the hub notices, opens a USB network
link, copies the 5 newest photos, closes the link and leaves the tablet charging.

- `hub/`: Python controller. It starts all communication. Settings are in `hub/config.py`.
- `node/`: Android app that only replies to HTTP requests on port 8080.

All commands are for a **normal PowerShell**. None need an administrator PowerShell. Start each
section in the `dock-demo` folder.

## 1. Check the prerequisites

```powershell
adb version
adb devices          # the tablet must show as "device"
python --version     # 3.14
$env:JAVA_HOME       # C:\Program Files\Android\Android Studio\jbr
$env:ANDROID_HOME    # ...\AppData\Local\Android\Sdk
```

If a variable is empty or `adb` isn't found, close and reopen your terminal (or VS Code) first.

## 2. Build and install the node app

The first build downloads Gradle and needs internet.

```powershell
cd node
.\gradlew.bat assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
cd ..
```

## 3. Run the hub

```powershell
pip install requests
python -m hub
```

Photos are saved in `hub\received\<serial>\<date-time>\`. Press Ctrl+C to stop; the hub puts
the tablet back in charging mode.

> **Wi-Fi drops during a transfer.** Windows disconnects Wi-Fi while the USB network link is up
> and reconnects afterwards. The hub doesn't need the internet.

## About RNDIS and NCM

The real hardware will use USB CDC-NCM. This tablet doesn't support NCM, so the demo uses RNDIS,
which gives the same kind of IP link over the cable. On hardware with NCM, only the setting
`TRANSPORT = "ncm"` changes. (The CM5 hub runs Linux, so it also needs its own `Dock` class in
`hub/dock.py`.)

The node app has no authentication, and port 8080 is open on every network the tablet joins.
Keep the tablet's Wi-Fi off, or stop the app after the demo:

```powershell
adb shell am force-stop com.demo.node
```

## Manual test

Stop the hub first. Use `curl.exe`: in Windows PowerShell, plain `curl` is an alias for
`Invoke-WebRequest`.

```powershell
adb shell pm grant com.demo.node android.permission.READ_MEDIA_IMAGES
adb shell am start-foreground-service -n com.demo.node/.NodeService
adb shell svc usb setFunctions rndis      # Wi-Fi drops here

# Wait about 10 seconds, then find the tablet's address (the gateway):
Get-NetIPConfiguration | Where-Object InterfaceDescription -like '*Remote NDIS*' |
    ForEach-Object { $_.IPv4DefaultGateway.NextHop }

curl.exe http://<tablet-ip>:8080/health
curl.exe "http://<tablet-ip>:8080/photos?limit=5"
curl.exe -o test.jpg http://<tablet-ip>:8080/photos/<id>

adb shell svc usb setFunctions            # back to charging mode
```

## Troubleshooting

**The tablet shows as `unauthorized` in adb.** Unlock it and accept the "Allow USB debugging"
prompt. If there's no prompt, run `adb kill-server`, then `adb devices`.

**There is no "Remote NDIS" adapter.** Check what the tablet and Windows report:

```powershell
adb shell svc usb getFunctions            # "rndis" in data mode, blank in charging mode
Get-NetAdapter | Select-Object Name, InterfaceDescription, Status
```

If `getFunctions` isn't `rndis`, run `adb shell svc usb setFunctions rndis` again, or replug the
cable. If it is `rndis` but there's no adapter, try another USB port.

**`/photos` returns 403.** The photo permission is missing:

```powershell
adb shell pm grant com.demo.node android.permission.READ_MEDIA_IMAGES
```

**"could not start the node app".** The app isn't installed. Repeat step 2.

**Nothing else works.** Set `TRANSPORT = "adb_forward"` in `hub/config.py`. It sends the same
requests through adb, so it proves the app flow but not the USB network link.
