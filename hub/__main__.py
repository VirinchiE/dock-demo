"""Hub main loop: watch the dock, print status, run one transfer per docking session."""
import sys
import threading
import time

from . import config, platform_info, proc
from .log import log

try:
    from .dock import AdbUsbDock, DockError
    from .transfer import Transfer
except ModuleNotFoundError as e:
    fix = "pip install requests" if sys.platform == "win32" else "sudo apt install python3-requests"
    sys.exit(f"Missing Python package '{e.name}'. Run: {fix}")


def conditions_ok():
    # TODO: real checks before a transfer (battery level, time of day, ...)
    return True


class Hub:
    def __init__(self, dock, host):
        self.dock = dock
        self.host = host
        self.links = {}                # {serial: transport that worked}
        self.serial = None             # serial of the docked node, None when undocked
        self.docked_at = 0.0
        self.transfer_started = False  # only one transfer per docking session
        self.last_transfer = "none"
        self.worker = None             # transfer thread, so status lines keep coming
        self.abort = threading.Event()
        self.next_status = 0.0

    def run(self):
        while True:
            started = time.monotonic()
            try:
                self._check_dock()
                self._maybe_transfer()
            except DockError as e:
                log(f"Error: {e}")  # adb trouble is not an undock; try again next time
            if time.monotonic() >= self.next_status:
                self._print_status()
            time.sleep(max(0.1, config.POLL_SECONDS - (time.monotonic() - started)))

    def _check_dock(self):
        present = self.dock.is_docked()
        if present and self.serial == self.dock.serial():
            return
        # Gone: wait out a mode switch before calling it an undock.
        if not present and (self.serial is None or self.dock.switching()):
            return

        if self.serial is not None:
            self.abort.set()
            self.serial = None
            self._print_status()
        if present:
            self.serial = self.dock.serial()
            self.docked_at = time.monotonic()
            self.transfer_started = False
            self.last_transfer = "none"
            self._print_status()

    def _maybe_transfer(self):
        if self.serial is None or self.transfer_started:
            return
        if time.monotonic() - self.docked_at < config.DOCK_SETTLE_SECONDS:
            return
        if self.worker and self.worker.is_alive():
            return  # an aborted transfer is still cleaning up
        if not conditions_ok():
            return
        self.transfer_started = True
        self.abort = threading.Event()
        transfer = Transfer(self.dock, self.host, self.links, self.abort)
        self.worker = threading.Thread(target=self._run_transfer, args=(transfer,), daemon=True)
        self.worker.start()

    def _run_transfer(self, transfer):
        self.last_transfer = "running"
        result = transfer.run()
        if not transfer.abort.is_set():
            self.last_transfer = result

    def _print_status(self):
        self.next_status = time.monotonic() + config.STATUS_SECONDS
        if self.serial is None:
            log("Node UNDOCKED")
            return
        s = self.dock.charging_status()
        log(f"Node DOCKED   serial={self.serial} mode={s['mode']} "
            f"usb_powered={s['usb_powered']} battery={s['battery']} "
            f"docked_for={time.monotonic() - self.docked_at:.0f}s "
            f"last_transfer={self.last_transfer} link={self.links.get(self.serial, 'none')}")

    def shutdown(self):
        log("Stopping...")
        self.abort.set()
        if self.worker and self.worker.is_alive():
            # The transfer puts the tablet back itself; two mode switches can take a while.
            self.worker.join(timeout=60)
            if self.worker.is_alive():
                log("Transfer did not stop in time; check the tablet's USB mode")
                return
        try:
            if self.dock.is_docked():
                self.dock.set_charging_mode()
                log("Tablet is in charging mode")
        except DockError as e:
            log(f"Could not confirm charging mode: {e}")


def main():
    if config.TRANSPORT not in ("auto", "ncm", "rndis", "adb_forward"):
        sys.exit(f"Bad TRANSPORT in hub/config.py: {config.TRANSPORT!r}")
    config.ADB = proc.find_adb()
    if not config.ADB:
        sys.exit(f"adb not found. {proc.adb_install_hint()}")
    host = platform_info.detect()
    log(host.describe())
    if not host.supported:
        log("WARNING: unsupported platform, using generic settings")
    try:
        hub = Hub(AdbUsbDock(host), host)
    except DockError as e:
        sys.exit(f"Error: {e}")
    log(f"Hub started (transport={config.TRANSPORT}). Press Ctrl+C to stop.")
    try:
        hub.run()
    except KeyboardInterrupt:
        try:
            hub.shutdown()
        except KeyboardInterrupt:
            log("Stopped before cleanup finished; check the tablet's USB mode")


if __name__ == "__main__":
    main()
