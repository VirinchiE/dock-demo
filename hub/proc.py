"""Run external commands (adb, PowerShell, ip) safely on Windows and Linux."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

# Keep Ctrl+C in our console from killing adb in the middle of a command.
if sys.platform == "win32":
    DETACHED = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
else:
    DETACHED = {"start_new_session": True}


class DockError(Exception):
    """A dock operation failed; the message says why."""


def run(args, timeout):
    """Run a command and return (exit code, output). Never hangs longer than timeout."""
    try:
        p = subprocess.run(
            args,
            stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            timeout=timeout, **DETACHED,
        )
    except subprocess.TimeoutExpired:
        raise DockError(f"timed out after {timeout:.0f}s: {' '.join(args)}") from None
    except OSError as e:
        raise DockError(f"cannot run {args[0]}: {e}") from None
    return p.returncode, (p.stdout + p.stderr).strip()


def powershell(script, timeout=15):
    """Run a PowerShell script (Windows only) and return its output."""
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout)[1]


def find_adb():
    """Path to adb, or None: DOCK_ADB if set, else PATH, else the usual place for this OS."""
    override = os.environ.get("DOCK_ADB")
    if override:
        return shutil.which(override)
    if sys.platform == "win32":
        usual = Path.home() / "platform-tools" / "adb.exe"
    else:
        usual = Path("/usr/bin/adb")
    return shutil.which("adb") or shutil.which(str(usual))


def adb_install_hint():
    if sys.platform == "win32":
        return ("Download the Android platform-tools ZIP for Windows and extract it so that "
                r"%USERPROFILE%\platform-tools\adb.exe exists.")
    # Google's Linux platform-tools are x86_64 only, so apt is the one way that fits the CM5 too.
    return "Run: sudo apt install adb"
