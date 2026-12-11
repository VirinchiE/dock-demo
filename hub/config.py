"""All hub settings."""
from pathlib import Path

# Path to adb, found at startup. Set the environment variable DOCK_ADB to override it.
ADB = "adb"

NODE_PACKAGE = "com.demo.node"
NODE_PORT = 8080

# "auto"        pick the best link that both sides support (default)
# Force one, for debugging; nothing else is tried then:
# "ncm"         USB network link, the preferred one
# "rndis"       USB network link, for devices without NCM
# "adb_forward" adb tunnel, NOT a USB network link
TRANSPORT = "auto"

POLL_SECONDS = 1           # how often to check docking
STATUS_SECONDS = 5         # how often to print the status line
DOCK_SETTLE_SECONDS = 5    # docked this long before a transfer starts
SWITCH_GRACE_SECONDS = 15  # how long a USB mode switch may hide the tablet
LINK_WAIT_SECONDS = 30     # how long to wait for the USB network link

PHOTO_LIMIT = 5
OUTPUT_DIR = Path(__file__).parent / "received"
