"""The hub's side of the USB network link: find the node's address on this computer."""
import json
import os
import re
import shutil
import time
from abc import ABC, abstractmethod
from pathlib import Path

from . import config, proc
from .log import log
from .proc import DockError

NCM_DRIVER_FIX = ("Windows has not bound its NCM driver. Fix: Device Manager -> Update driver -> "
                  "Let me pick -> Network adapters -> Microsoft -> UsbNcm Host Device (needs admin)")
NETPLAN_FIX = "it has no IPv4 address; do the one-time netplan setup in the README"


class HostNet(ABC):
    def __init__(self, ask_node):
        self.ask_node = ask_node  # returns the node's own "ip -4 addr show" output

    def find_node_address(self, transport, abort):
        """Wait for the link and return the node's IP, or None. Gives up early on abort."""
        deadline = time.monotonic() + config.LINK_WAIT_SECONDS
        while time.monotonic() < deadline and not abort.is_set():
            try:
                address = self._look(transport)
                if address:
                    return address
            except DockError as e:
                log(f"Note: {e}")
            abort.wait(1)
        if abort.is_set():
            return None
        # Fallback: ask the tablet itself.
        address = parse_ip_addr(self.ask_node())
        if address:
            log(f"No gateway found on this computer; trying the tablet's own address {address}")
        return address

    @abstractmethod
    def _look(self, transport):
        """One quick check for the node's address; None if the link isn't up yet."""

    @abstractmethod
    def diagnose(self, transport) -> str:
        """One-line hint about why there is no link."""


class WindowsNet(HostNet):
    ADAPTER_NAMES = {"rndis": "Remote NDIS", "ncm": "UsbNcm"}

    def _look(self, transport):
        out = proc.powershell(
            "Get-NetIPConfiguration -ErrorAction SilentlyContinue | "
            "Select InterfaceDescription, @{n='gw';e={$_.IPv4DefaultGateway.NextHop}} | "
            "ConvertTo-Json")
        return parse_gateway(out, self.ADAPTER_NAMES[transport])

    def diagnose(self, transport):
        try:
            if transport == "ncm" and self._ncm_driver_missing():
                return NCM_DRIVER_FIX
        except DockError:
            pass
        return f"no '{self.ADAPTER_NAMES[transport]}' adapter with a gateway"

    def _ncm_driver_missing(self):
        """True if an NCM device (USB class 02, subclass 0D) is plugged in but not working."""
        out = proc.powershell(
            "Get-PnpDevice -PresentOnly | Where-Object { $_.Status -ne 'OK' -and "
            r"($_.CompatibleID -match 'USB\\Class_02&SubClass_0D') } | "
            "ForEach-Object { $_.InstanceId }", timeout=30)
        return out.startswith("USB\\")


class LinuxNet(HostNet):
    DRIVERS = {"rndis": "rndis_host", "ncm": "cdc_ncm"}

    def __init__(self, ask_node):
        super().__init__(ask_node)
        self.no_ip_since = None  # when we first saw the interface without an address
        self.nudged = False

    def find_node_address(self, transport, abort):
        self.no_ip_since, self.nudged = None, False
        return super().find_node_address(transport, abort)

    def _look(self, transport):
        interface = find_interface(read_drivers(), self.DRIVERS[transport])
        if not interface:
            return None
        gateway = parse_route(self._ip("route", "show", "dev", interface))
        if gateway:
            return gateway
        if has_ipv4(self._ip("addr", "show", "dev", interface)):
            # We have an address but no gateway, so only the tablet knows its own.
            return parse_ip_addr(self.ask_node())
        self._nudge(interface)
        return None

    def _nudge(self, interface):
        """If the interface stays without an address for a few seconds, try to help once."""
        now = time.monotonic()
        self.no_ip_since = self.no_ip_since or now
        if self.nudged or now - self.no_ip_since < 4:
            return
        self.nudged = True
        if shutil.which("nmcli"):
            log(f"{interface} has no IPv4 address; trying: nmcli device connect {interface}")
            code, out = proc.run(["nmcli", "device", "connect", interface], timeout=15)
            if code != 0:
                log(f"nmcli failed: {out}")
        else:
            log(f"{interface}: {NETPLAN_FIX}")

    def diagnose(self, transport):
        driver = self.DRIVERS[transport]
        interface = find_interface(read_drivers(), driver)
        return f"{interface}: {NETPLAN_FIX}" if interface else f"no network interface with driver {driver}"

    def _ip(self, *args):
        return proc.run(["ip", "-j", *args], timeout=5)[1]


def for_host(host_os, ask_node):
    return WindowsNet(ask_node) if host_os == "windows" else LinuxNet(ask_node)


def read_drivers():
    """{interface: driver name} from Linux's /sys/class/net."""
    drivers = {}
    for path in Path("/sys/class/net").glob("*/device/driver"):
        try:
            drivers[path.parts[-3]] = os.path.basename(os.readlink(path))
        except OSError:
            pass  # unplugged while we were looking
    return drivers


# --- pure functions (unit-tested) ---

def find_interface(drivers, driver):
    return next((name for name, d in sorted(drivers.items()) if d == driver), None)


def parse_route(text):
    """Default gateway from 'ip -j route show dev <if>'."""
    return next((r["gateway"] for r in _json_list(text)
                 if r.get("dst") == "default" and r.get("gateway")), None)


def has_ipv4(text):
    """True if 'ip -j addr show dev <if>' lists an IPv4 address (the hub's own, not the node's)."""
    return any(a.get("family") == "inet"
               for item in _json_list(text) for a in item.get("addr_info", []))


def parse_gateway(text, adapter_name):
    """Find the adapter's gateway in the JSON printed by PowerShell."""
    for item in _json_list(text):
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


def _json_list(text):
    """PowerShell prints one result as an object and several as a list; always return a list."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    return [d for d in (data if isinstance(data, list) else [data]) if isinstance(d, dict)]
