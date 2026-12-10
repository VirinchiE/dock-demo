"""All hub settings."""
import shutil
from pathlib import Path

# adb from PATH, otherwise %USERPROFILE%\platform-tools
ADB = shutil.which("adb") or str(Path.home() / "platform-tools" / "adb.exe")

NODE_PACKAGE = "com.demo.node"
NODE_PORT = 8080

# "rndis"       USB network link, for this demo hardware (default)
# "ncm"         USB network link, for the real hardware later
# "adb_forward" last-resort fallback: adb tunnel, NOT a USB network link
TRANSPORT = "rndis"

POLL_SECONDS = 1           # how often to check docking
STATUS_SECONDS = 5         # how often to print the status line
DOCK_SETTLE_SECONDS = 5    # docked this long before a transfer starts
SWITCH_GRACE_SECONDS = 15  # how long a USB mode switch may hide the tablet
LINK_WAIT_SECONDS = 30     # how long to wait for the USB network link

PHOTO_LIMIT = 5
OUTPUT_DIR = Path(__file__).parent / "received"
