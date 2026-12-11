# Dock / undock demo

When the tablet (node) is plugged into the computer (hub), the hub notices, opens a USB network
link, copies the 5 newest photos, closes the link and leaves the tablet charging.

- `hub/`: Python controller. It starts all communication. Settings are in `hub/config.py`.
- `node/`: Android app that only replies to the hub.
- `node/platform/`: files for building the app into the i.MX 95 system image.

The node app has no login, and port 8080 is open on every network the tablet joins. Keep the
tablet's Wi-Fi off, or stop the app after a demo: `adb shell am force-stop com.demo.node`

## Supported platforms

The expected link, and who switches the tablet's USB mode:

| Hub | Lenovo Tab M9 (TB310XU) | NXP i.MX 95 (system app) |
|---|---|---|
| Windows 11, Dell Latitude 7420 | RNDIS, hub over adb | NCM, node app |
| Windows 10, Dell Latitude 7420 | RNDIS, hub over adb | RNDIS, node app |
| Ubuntu 24.04, Dell Latitude 7420 | RNDIS, hub over adb | NCM, node app |
| Ubuntu 24.04, Raspberry Pi CM5 | RNDIS, hub over adb | NCM, node app |

Only Windows 11 with the Lenovo tablet has been tried on real hardware. Anything else logs
"unsupported" and uses generic settings.

The hub picks the link by itself and logs why. If a link fails it tries the next one; the last
resort is `adb_forward`, an adb tunnel that is not a USB network link. To force one link, set
`TRANSPORT` in `hub/config.py`.

## Setup: Windows 10 and 11

Use a normal PowerShell, in the `dock-demo` folder. No step here needs an administrator.

Check the prerequisites. If something is missing, reopen the terminal (or VS Code) first.

```powershell
adb version
adb devices          # the tablet must show as "device"
python --version     # 3.12 or newer
$env:JAVA_HOME       # C:\Program Files\Android\Android Studio\jbr
$env:ANDROID_HOME    # ...\AppData\Local\Android\Sdk
```

Build and install the node app. The first build needs internet.

```powershell
cd node
.\gradlew.bat assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
cd ..
```

Run the hub. Ctrl+C stops it and puts the tablet back in charging mode.

```powershell
pip install requests
python -m hub
```

Photos are saved in `hub\received\<serial>\<date-time>\`.

**Wi-Fi drops during a transfer** and comes back afterwards. The hub doesn't need the internet.

**Windows 11 with an NCM device:** Windows sometimes doesn't bind its NCM driver. If the hub logs
this, fix it once (**needs an administrator**): Device Manager > right-click the device >
Update driver > Browse my computer > Let me pick > Network adapters > Microsoft >
UsbNcm Host Device.

## Setup: Ubuntu 24.04 (Dell and CM5)

Use bash, in the `dock-demo` folder. Build the APK on the Windows laptop, and install it from
there or copy it over.

Install the tools. Ubuntu blocks plain `pip install`, and Google's own Linux adb doesn't run on
the CM5, so use apt for both:

```bash
sudo apt install adb python3-requests
```

Let your user access the tablet over USB. `17ef` is Lenovo and `1fc9` is NXP; check yours with
`lsusb`, because the board's Android image may use a different id.

```bash
sudo usermod -aG plugdev $USER
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="17ef", MODE="0660", GROUP="plugdev", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/51-dock-demo.rules
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="1fc9", MODE="0660", GROUP="plugdev", TAG+="uaccess"' | sudo tee -a /etc/udev/rules.d/51-dock-demo.rules
sudo udevadm control --reload-rules
```

Log out and in again, replug the tablet, accept the prompt on its screen, then check:

```bash
adb kill-server
adb devices
```

**Ubuntu Server (usual on the CM5) only:** it doesn't configure new USB network interfaces by
itself, so add this once. Ubuntu Desktop's NetworkManager already does it. The high route metric
means the tablet is never preferred over your normal network.

```bash
sudo nano /etc/netplan/90-dock-demo.yaml
```

```yaml
network:
  version: 2
  ethernets:
    dock-rndis:
      match:
        driver: rndis_host
      dhcp4: true
      optional: true
      dhcp4-overrides:
        route-metric: 900
    dock-ncm:
      match:
        driver: cdc_ncm
      dhcp4: true
      optional: true
      dhcp4-overrides:
        route-metric: 900
```

```bash
sudo chmod 600 /etc/netplan/90-dock-demo.yaml
sudo netplan apply
```

Install the app and run the hub:

```bash
adb install -r app-debug.apk
python3 -m hub
```

Photos are saved in `hub/received/<serial>/<date-time>/`.

## Setup: i.MX 95

See [node/platform/README.md](node/platform/README.md).

## Tests

```
python -m unittest discover -s hub/tests
```

On Ubuntu, use `python3`. No tablet is needed.

## Manual test (Windows)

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

## Manual test (Ubuntu)

Stop the hub first. Run the same `adb` commands, but find the tablet's address with:

```bash
ip route | grep -E 'usb|enx'              # the address after "via"
```

## Troubleshooting

**`adb not found`.** Install adb as above, or set the environment variable `DOCK_ADB` to its path.

**The tablet is `unauthorized` in adb.** Unlock it and accept the "Allow USB debugging" prompt.
If there's no prompt, run `adb kill-server`, then `adb devices`.

**The tablet shows `no permissions` (Ubuntu).** Do the udev and plugdev steps above, then log out
and in again.

**`rndis` or `ncm` is missing from the startup "links:" list (Ubuntu).** The kernel driver isn't
installed. Try `sudo apt install linux-modules-extra-$(uname -r)`.

**There is no "Remote NDIS" adapter (Windows).** Check what the tablet and Windows report:

```powershell
adb shell svc usb getFunctions            # "rndis" in data mode, blank in charging mode
Get-NetAdapter | Select-Object Name, InterfaceDescription, Status
```

If `getFunctions` isn't `rndis`, run `adb shell svc usb setFunctions rndis` again, or replug the
cable. If it is `rndis` but there's no adapter, try another USB port.

**The interface has no IPv4 address (Ubuntu).** On Ubuntu Server, do the netplan step above.

**`/photos` returns 403.** Run
`adb shell pm grant com.demo.node android.permission.READ_MEDIA_IMAGES`.

**"could not start the node app".** Install the APK.

**Nothing else works.** Set `TRANSPORT = "adb_forward"` in `hub/config.py`. It proves the app
flow, but not the USB network link.
