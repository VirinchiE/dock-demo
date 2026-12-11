"""Dock hardware. Dock is the interface; AdbUsbDock is the version for a node on a USB cable."""
import re
import subprocess
import time
from abc import ABC, abstractmethod

from . import config, hostnet, negotiate, proc
from .log import log
from .proc import DockError


class Dock(ABC):
    """What the hub needs from a dock.

    A future GpioDock (CM5 carrier board: presence pin, data switch, power switch) will
    implement this directly.
    """

    switch_by = "dock"  # who switches the USB mode, for the log

    @abstractmethod
    def is_docked(self) -> bool:
        """True if a node is present right now."""

    @abstractmethod
    def serial(self) -> str | None:
        """Serial number of the node last seen by is_docked()."""

    @abstractmethod
    def set_data_mode(self, transport):
        """Switch to this data link. Raises DockError if that fails."""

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

    def node_info(self):
        """(node profile, gadget HAL version); ({}, "unknown") if the node can't say."""
        return {}, "unknown"


class ModeSwitcher(ABC):
    """Asks for a USB mode: "ncm", "rndis" or "charging". The dock then checks that it happened."""

    def __init__(self, shell):
        self._shell = shell  # runs a command on the node

    @abstractmethod
    def request(self, mode):
        """Ask for the mode. Raises DockError only if the request was refused."""


class AdbSwitcher(ModeSwitcher):
    """The hub switches the mode over adb."""

    name = "hub over adb"

    def request(self, mode):
        function = "" if mode == "charging" else mode
        try:
            self._shell(f"svc usb setFunctions {function}".strip())
        except DockError:
            pass  # the link can drop mid-command


class NodeSwitcher(ModeSwitcher):
    """The node app switches its own mode (it must be a privileged system app)."""

    name = "node app"

    def request(self, mode):
        try:
            _, out = self._shell(broadcast("SET_USB_MODE", f"--es mode {mode}"))
        except DockError:
            return  # the link can drop mid-command
        reply = negotiate.parse_broadcast(out)
        if reply.get("ok") is False:
            raise DockError(f"node refused to switch to '{mode}': {reply.get('error')}")


def broadcast(action, extras=""):
    """Shell command that sends a command to the node app's ControlReceiver."""
    pkg = config.NODE_PACKAGE
    # A freshly installed or force-stopped app gets no broadcasts without this flag.
    return (f"am broadcast --include-stopped-packages -n {pkg}/.ControlReceiver "
            f"-a {pkg}.{action} {extras}").strip()


class AdbUsbDock(Dock):
    """Docked = the tablet is visible to adb over USB."""

    def __init__(self, host):
        self._serial = None
        self._active = None         # the data link we last asked for, None in charging mode
        self._grace_until = 0.0
        self._warned = set()        # adb problems already logged
        self._status = {}           # last charging_status() result
        self._status_key = None     # (serial, time) it was read
        self._switcher = AdbSwitcher(self._shell)
        self._net = hostnet.for_host(host.os, lambda: self._shell("ip -4 addr show")[1])
        # Start the adb server up front; output is dropped because the server outlives this call.
        try:
            subprocess.run([config.ADB, "start-server"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
                           **proc.DETACHED)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise DockError(f"cannot start adb ({config.ADB}): {e}") from None

    @property
    def switch_by(self):
        return self._switcher.name

    # --- docking ---

    def is_docked(self):
        code, out = proc.run([config.ADB, "devices", "-l"], timeout=10)
        if code != 0:
            raise DockError(f"adb devices failed: {_first_line(out)}")
        found, problems = [], set()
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
                problems.add("Tablet is 'unauthorized': accept the USB debugging prompt on its screen")
            elif state == "no":  # Linux: "no permissions"
                problems.add("adb has no permission to use the tablet: add a udev rule / "
                             "join the plugdev group, see README")
        for problem in problems - self._warned:
            log(problem)
        self._warned = problems
        if found and self._serial not in found:
            self._serial = found[0]
        if not found and not self.switching():
            self._active = None  # really unplugged; the tablet resets its USB mode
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

    def node_info(self):
        profile, hal = {}, "unknown"
        try:
            profile = negotiate.parse_broadcast(self._shell(broadcast("GET_PROFILE"))[1])
            code, out = self._shell("svc usb getGadgetHalVersion")
            if code == 0 and negotiate.ncm_capable(out) is not None:
                hal = out
        except DockError as e:
            log(f"Note: {e}")
        use_node = profile.get("can_switch_usb") is True
        self._switcher = (NodeSwitcher if use_node else AdbSwitcher)(self._shell)
        return profile, hal

    # --- USB mode ---

    def set_data_mode(self, transport):
        self._active = transport
        if transport == "adb_forward":
            log("Using an adb tunnel (adb_forward). This is NOT a USB network link.")
            port = f"tcp:{config.NODE_PORT}"
            code, out = self._adb("forward", port, port)
            if code != 0:
                raise DockError(f"adb forward failed: {_first_line(out)}")
            return
        self._switch(transport)

    def set_charging_mode(self):
        if self._active == "adb_forward":
            self._adb("forward", "--remove", f"tcp:{config.NODE_PORT}")
        # Skip the switch if the tablet is already in charging mode.
        elif self._active or not negotiate.usb_mode_matches(self._usb_function(), "charging"):
            self._switch("charging")
        self._active = None

    def _switch(self, mode):
        try:
            self._switch_with(self._switcher, mode)
        except DockError as e:
            # If the node couldn't switch itself, fall back to switching it over adb.
            if isinstance(self._switcher, AdbSwitcher) or not self.is_docked():
                raise
            log(f"Note: {e}; switching over adb instead")
            self._switcher = AdbSwitcher(self._shell)
            self._switch_with(self._switcher, mode)

    def _switch_with(self, switcher, mode):
        """Ask for a USB mode and confirm that it took effect."""
        self._grace_until = time.monotonic() + config.SWITCH_GRACE_SECONDS
        self._status_key = None
        switcher.request(mode)
        time.sleep(2)  # let the tablet drop off before waiting for it to come back

        current = None
        while time.monotonic() < self._grace_until:
            try:
                left = max(1, self._grace_until - time.monotonic())
                self._adb("wait-for-device", timeout=left)
                current = self._usb_function()
                if negotiate.usb_mode_matches(current, mode):
                    return
            except DockError:
                pass
            time.sleep(1)
        got = "no answer" if current is None else current or "charging"
        raise DockError(f"USB mode switch to '{mode}' failed (tablet reports: {got})")

    def _usb_function(self):
        """Current USB function; "" means charging only."""
        code, out = self._shell("svc usb getFunctions")
        if code != 0:
            raise DockError(f"cannot read USB mode: {_first_line(out)}")
        return out

    # --- node address ---

    def node_address(self, abort):
        if self._active == "adb_forward":
            return "127.0.0.1"
        address = self._net.find_node_address(self._active, abort)
        if address:
            return address
        if abort.is_set():
            raise DockError("stopped while waiting for the USB network link")
        raise DockError(f"no USB network link after {config.LINK_WAIT_SECONDS}s "
                        f"({self._net.diagnose(self._active)})")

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
            if self._active:
                status["mode"] = f"data({self._active})"
            else:
                # Android battery status: 2 = charging, 5 = full
                charging = state and state[1] in ("2", "5")
                status["mode"] = "charging" if charging else "not-charging"
        return status

    # --- helpers ---

    def _adb(self, *args, timeout=10):
        return proc.run([config.ADB, "-s", str(self._serial), *args], timeout)

    def _shell(self, command, timeout=10):
        return self._adb("shell", command, timeout=timeout)


def _first_line(text):
    return text.splitlines()[0] if text else "(no output)"
