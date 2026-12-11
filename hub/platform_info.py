"""What machine is the hub running on, and which USB network links can it use?"""
import json
import platform
import sys
from dataclasses import dataclass
from pathlib import Path

from . import proc

# Linux kernel module behind each link.
LINUX_MODULES = {"ncm": "cdc_ncm", "rndis": "rndis_host"}


@dataclass(frozen=True)
class HostProfile:
    os: str                 # "windows" | "linux"
    os_version: str         # "Windows 11 (build 26300)" | "ubuntu 24.04"
    arch: str               # "x86_64" | "arm64"
    hardware: str           # "dell_latitude_7420" | "raspberry_pi_cm5" | "raspberry_pi_other" | "generic"
    supported: bool         # one of the targets this demo was written for
    host_transports: tuple  # USB network links, best first

    def describe(self):
        # adb_forward always works, but it is not a USB network link.
        links = ", ".join([*self.host_transports, "adb_forward"])
        return f"Host: {self.os_version} on {self.hardware} {self.arch}, links: {links}"


def detect():
    """Detect this machine. Never fails; unknown parts become generic."""
    arch = normalize_arch(platform.machine())
    if sys.platform == "win32":
        build = sys.getwindowsversion().build
        system, version = "windows", windows_version(build)
        hardware = _windows_hardware()
        transports = windows_transports(build)
    else:
        system, version = sys.platform, parse_os_release(_read("/etc/os-release"))
        hardware = _linux_hardware()
        transports = tuple(t for t, module in LINUX_MODULES.items() if _has_module(module))
    return HostProfile(system, version, arch, hardware,
                       is_supported(system, version, arch, hardware), transports)


# --- pure functions (unit-tested) ---

def normalize_arch(machine):
    """Windows says AMD64 and Linux says aarch64; use one name for each."""
    return {"amd64": "x86_64", "aarch64": "arm64"}.get(machine.lower(), machine.lower())


def windows_version(build):
    # Windows 11 still calls itself "10" in places; only the build number is reliable.
    return f"Windows {11 if build >= 22000 else 10} (build {build})"


def windows_transports(build):
    # Windows 10's NCM driver is unreliable.
    return ("ncm", "rndis") if build >= 22000 else ("rndis",)


def parse_os_release(text):
    """'ubuntu 24.04' from the contents of /etc/os-release."""
    values = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip().strip("\"'")
    return f"{values.get('ID', 'linux')} {values.get('VERSION_ID', '')}".strip()


def hardware_from_model(model):
    """From the Raspberry Pi device-tree model; None if it isn't a Raspberry Pi."""
    if "raspberry pi" not in model.lower():
        return None
    return "raspberry_pi_cm5" if "compute module 5" in model.lower() else "raspberry_pi_other"


def hardware_from_vendor(vendor, product):
    if "dell" in vendor.lower() and "latitude 7420" in product.lower():
        return "dell_latitude_7420"
    return "generic"


def hardware_from_wmi(text):
    """From the Win32_ComputerSystem JSON printed by PowerShell."""
    try:
        data = json.loads(text)
        return hardware_from_vendor(data.get("Manufacturer") or "", data.get("Model") or "")
    except (ValueError, AttributeError):
        return "generic"


def is_supported(system, version, arch, hardware):
    if system == "windows":
        return hardware == "dell_latitude_7420" and arch == "x86_64"
    return version == "ubuntu 24.04" and (hardware, arch) in (
        ("dell_latitude_7420", "x86_64"), ("raspberry_pi_cm5", "arm64"))


# --- reading this machine ---

def _windows_hardware():
    try:
        return hardware_from_wmi(proc.powershell(
            "Get-CimInstance Win32_ComputerSystem | Select Manufacturer, Model | ConvertTo-Json"))
    except proc.DockError:
        return "generic"


def _linux_hardware():
    dmi = "/sys/class/dmi/id"
    return (hardware_from_model(_read("/proc/device-tree/model"))
            or hardware_from_vendor(_read(f"{dmi}/sys_vendor"), _read(f"{dmi}/product_name")))


def _has_module(name):
    """True if a Linux kernel module is loaded, built in, or available to load."""
    if Path("/sys/module", name).exists():
        return True
    modules = Path("/lib/modules", platform.release())
    return (f"/{name}.ko" in _read(modules / "modules.builtin")
            or any(modules.rglob(f"{name}.ko*")))


def _read(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip("\x00\n ")
    except OSError:
        return ""
