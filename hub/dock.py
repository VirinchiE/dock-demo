"""Dock hardware. Dock is the interface; AdbUsbDock is the laptop + tablet demo version."""
import json
import re
import subprocess
import time
from abc import ABC, abstractmethod

from . import config
from .log import log


class DockError(Exception):
    """A dock operation failed; the message says why."""


class Dock(ABC):
    """What the hub needs from a dock. The real CM5 dock will implement this too."""

    @abstractmethod
    def is_docked(self) -> bool:
        """True if a node is present right now."""

    @abstractmethod
    def serial(self) -> str | None:
        """Serial number of the node last seen by is_docked()."""

    @abstractmethod
    def set_data_mode(self):
        """Bring up the data link. Raises DockError if that fails."""

    @abstractmethod
    def set_charging_mode(self):
        """Take the data link down and keep charging. Raises DockError if that fails."""

    @abstractmethod
    def node_address(self, abort) -> str:
        """Wait for the link and return the node's IP. Gives up early if the abort Event is set."""

    @abstractmethod
    def charging_status(self) -> dict:
        """{"mode", "usb_powered", "battery"} as display strings."""

    def switching(self) -> bool:
        """True while a mode switch may make the node vanish briefly."""
        return False

    def start_node_app(self):
        """Make sure the node's HTTP service is running."""


def run(args, timeout):
    """Run a command and return (exit code, output). Never hangs longer than timeout."""
    try:
        p = subprocess.run(
            args,
            stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
            # Keep Ctrl+C in our console from killing adb in the middle of a command.
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    except subprocess.TimeoutExpired:
        raise DockError(f"timed out after {timeout:.0f}s: {' '.join(args)}") from None
    except OSError as e:
        raise DockError(f"cannot run {args[0]}: {e}") from None
    return p.returncode, (p.stdout + p.stderr).strip()


class AdbUsbDock(Dock):
    """Docked = the tablet is visible to adb over USB."""

    ADAPTER_NAMES = {"rndis": "Remote NDIS", "ncm": "UsbNcm"}

    def __init__(self):
        self._serial = None
        self._data_mode = False     # True once we have asked for data mode
        self._grace_until = 0.0
        self._unauthorized = False
        self._status = {}           # last charging_status() result
        self._status_key = None     # (serial, time) it was read
        # Start the adb server up front; output is dropped because the server outlives this call.
        try:
            subprocess.run([config.ADB, "start-server"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise DockError(f"cannot start adb ({config.ADB}): {e}") from None

    # --- docking ---

    def is_docked(self):
        code, out = run([config.ADB, "devices", "-l"], timeout=10)
        if code != 0:
            raise DockError(f"adb devices failed: {_first_line(out)}")
        found, unauthorized = [], False
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[:2]
            if serial.startswith("emulator-") or ":" in serial:
                continue  # emulators and Wi-Fi adb are not docked nodes
            if state == "device":
                found.append(serial)
            elif state == "unauthorized":
                unauthorized = True
        if unauthorized and not self._unauthorized:
            log("Tablet is 'unauthorized': accept the USB debugging prompt on its screen")
        self._unauthorized = unauthorized
        if found and self._serial not in found:
            self._serial = found[0]
        if not found and not self.switching():
            self._data_mode = False  # really unplugged; the tablet resets its USB mode
        return bool(found)

    def serial(self):
        return self._serial

    def switching(self):
        return time.monotonic() < self._grace_until

    # --- node app ---

    def start_node_app(self):
        pkg = config.NODE_PACKAGE
        for perm in ("READ_MEDIA_IMAGES", "POST_NOTIFICATIONS"):
            code, out = self._shell(f"pm grant {pkg} android.permission.{perm}")
            if code != 0 or "Exception" in out:
                log(f"Note: pm grant {perm}: {_first_line(out)}")
        code, out = self._shell(f"am start-foreground-service -n {pkg}/.NodeService")
        if code != 0 or "Error" in out:
            raise DockError(f"could not start the node app (is the APK installed?): {_first_line(out)}")

    # --- USB mode ---

    def set_data_mode(self):
        self._data_mode = True
        if config.TRANSPORT == "adb_forward":
            log("TRANSPORT=adb_forward: using an adb tunnel. This is NOT a USB network link.")
            port = f"tcp:{config.NODE_PORT}"
            code, out = self._adb("forward", port, port)
            if code != 0:
                raise DockError(f"adb forward failed: {_first_line(out)}")
            return
        self._switch(config.TRANSPORT)

    def set_charging_mode(self):
        if config.TRANSPORT == "adb_forward":
            if self._data_mode:
                self._adb("forward", "--remove", f"tcp:{config.NODE_PORT}")
        # Skip the switch if the tablet is already in charging mode.
        elif self._data_mode or self._usb_function():
            self._switch("")
        self._data_mode = False

    def _switch(self, function):
        """Set the USB function ("" = charging only) and confirm that it took effect."""
        self._grace_until = time.monotonic() + config.SWITCH_GRACE_SECONDS
        self._status_key = None
        try:
            self._shell(f"svc usb setFunctions {function}".strip())
        except DockError:
            pass  # the link can drop mid-command; the check below decides
        time.sleep(2)  # let the tablet drop off before waiting for it to come back

        current = None
        while time.monotonic() < self._grace_until:
            try:
                left = max(1, self._grace_until - time.monotonic())
                self._adb("wait-for-device", timeout=left)
                current = self._usb_function()
                if current == function:
                    return
            except DockError:
                pass
            time.sleep(1)
        wanted = function or "charging"
        got = "no answer" if current is None else current or "charging"
        raise DockError(f"USB mode switch to '{wanted}' failed (tablet reports: {got})")

    def _usb_function(self):
        """Current USB function; "" means charging only."""
        code, out = self._shell("svc usb getFunctions")
        if code != 0:
            raise DockError(f"cannot read USB mode: {_first_line(out)}")
        return out

    # --- node address ---

    def node_address(self, abort):
        if config.TRANSPORT == "adb_forward":
            return "127.0.0.1"
        deadline = time.monotonic() + config.LINK_WAIT_SECONDS
        while time.monotonic() < deadline and not abort.is_set():
            try:
                address = self._gateway_address()
                if address:
                    return address
            except DockError as e:
                log(f"Note: {e}")
            abort.wait(1)
        if abort.is_set():
            raise DockError("stopped while waiting for the USB network link")
        # Fallback: ask the tablet itself.
        _, out = self._shell("ip -4 addr show")
        address = parse_ip_addr(out)
        if address:
            log(f"No gateway found on Windows; trying the tablet's own address {address}")
            return address
        raise DockError(f"no USB network link after {config.LINK_WAIT_SECONDS}s "
                        f"(no '{self.ADAPTER_NAMES[config.TRANSPORT]}' adapter with a gateway)")

    def _gateway_address(self):
        script = ("Get-NetIPConfiguration -ErrorAction SilentlyContinue | "
                  "Select InterfaceDescription, @{n='gw';e={$_.IPv4DefaultGateway.NextHop}} | "
                  "ConvertTo-Json")
        _, out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=15)
        return parse_gateway(out, self.ADAPTER_NAMES[config.TRANSPORT])

    # --- battery ---

    def charging_status(self):
        key = self._status_key
        if key and key[0] == self._serial and time.monotonic() - key[1] < config.STATUS_SECONDS:
            return self._status
        status = {"mode": "?", "usb_powered": "?", "battery": "?"}
        self._status_key = (self._serial, time.monotonic())
        self._status = status
        try:
            code, out = self._shell("dumpsys battery", timeout=5)
        except DockError:
            return status  # e.g. in the middle of a mode switch
        if code == 0:
            powered = re.search(r"USB powered: (\w+)", out)
            level = re.search(r"^\s*level: (\d+)", out, re.M)
            state = re.search(r"^\s*status: (\d+)", out, re.M)
            status["usb_powered"] = "yes" if powered and powered[1] == "true" else "no"
            status["battery"] = f"{level[1]}%" if level else "?"
            if self._data_mode:
                status["mode"] = f"data({config.TRANSPORT})"
            else:
                # Android battery status: 2 = charging, 5 = full
                charging = state and state[1] in ("2", "5")
                status["mode"] = "charging" if charging else "not-charging"
        return status

    # --- helpers ---

    def _adb(self, *args, timeout=10):
        return run([config.ADB, "-s", str(self._serial), *args], timeout)

    def _shell(self, command, timeout=10):
        return self._adb("shell", command, timeout=timeout)


def parse_gateway(text, adapter_name):
    """Find the adapter's gateway in the JSON printed by PowerShell."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    # One adapter gives an object, several give a list.
    for item in data if isinstance(data, list) else [data]:
        if adapter_name.lower() in (item.get("InterfaceDescription") or "").lower():
            gw = item.get("gw")
            if isinstance(gw, list):
                gw = gw[0] if gw else None
            if gw:
                return gw
    return None


def parse_ip_addr(text):
    """Find the USB interface's address in the output of 'ip -4 addr show'."""
    interface = None
    for line in text.splitlines():
        header = re.match(r"\d+: ([^:@]+)", line)
        if header:
            interface = header[1]
        inet = re.match(r"\s+inet ([\d.]+)", line)
        if inet and interface in ("rndis0", "ncm0", "usb0"):
            return inet[1]
    return None


def _first_line(text):
    return text.splitlines()[0] if text else "(no output)"
