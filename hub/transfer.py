"""One transfer: start the node app, bring the link up, fetch photos, go back to charging."""
import re
import time
from datetime import datetime

import requests

from . import config, negotiate
from .dock import Dock, DockError
from .log import log


class TransferError(Exception):
    """The transfer stopped; the message says why."""


class Transfer:
    def __init__(self, dock: Dock, host, links, abort):
        self.dock = dock
        self.host = host               # HostProfile
        self.links = links             # {serial: transport that worked}, kept for the whole run
        self.abort = abort             # threading.Event, set on undock or Ctrl+C
        self.serial = dock.serial()
        self.http = requests.Session()
        self.http.trust_env = False    # never send node traffic through a system proxy

    def run(self):
        """Do the transfer. Returns a short result for the status line; never raises."""
        log("Transfer starting")
        result = "FAILED"
        try:
            result = self._transfer()
        except (TransferError, DockError, requests.RequestException, OSError) as e:
            reason = "node was undocked or the hub is stopping" if self.abort.is_set() else e
            log(f"Transfer ABORTED: {reason}")
        except Exception as e:
            log(f"Transfer ABORTED, unexpected error: {e!r}")
        self.http.close()
        self._back_to_charging()
        return result

    def _transfer(self):
        self.dock.start_node_app()
        self._check_abort()
        base = self._open_link()
        photos = self._get_json(f"{base}/photos", params={"limit": config.PHOTO_LIMIT})
        if not photos:
            log("No photos on the node")
            return "OK(0 photos)"
        return self._download_all(base, photos)

    def _open_link(self):
        """Try the links both sides support, best first. Returns the node's base URL."""
        profile, hal = self.dock.node_info()
        if profile.get("profile") not in negotiate.SUPPORTED_NODES:
            log(f"WARNING: unsupported node ({profile.get('model', 'no profile')}), using generic settings")
        host_links = self.host.host_transports
        order = negotiate.candidates(host_links, profile, hal, config.TRANSPORT)
        known = self.links.get(self.serial)
        if known in order:  # start with what worked last time
            order = [known] + [t for t in order if t != known]

        failed = []
        for transport in order:
            self._check_abort()
            try:
                base = self._try_link(transport)
            except (DockError, TransferError, requests.RequestException) as e:
                self._check_abort()
                log(f"Transport {transport} did not work: {e}")
                failed.append(transport)
                if not self._wait_docked():
                    raise TransferError("node was undocked") from None
                try:
                    self.dock.set_charging_mode()
                except DockError as e:
                    log(f"Note: {e}")
                continue
            if transport != known:
                self.links[self.serial] = transport
                log(negotiate.explain(transport, host_links, self.host.os_version, profile, hal,
                                      config.TRANSPORT, failed, self.dock.switch_by))
            return base
        raise TransferError(f"no data link worked (tried {', '.join(order)})")

    def _try_link(self, transport):
        self.dock.set_data_mode(transport)
        self._check_abort()
        address = self.dock.node_address(self.abort)
        base = f"http://{address}:{config.NODE_PORT}"
        log(f"Data link up ({transport}), node at {base}")
        log(f"Node health: {self._health(base)}")
        return base

    def _health(self, base):
        for attempt in range(1, 11):
            self._check_abort()
            try:
                return self._get_json(f"{base}/health")
            except (requests.RequestException, TransferError) as e:
                log(f"Health check {attempt}/10 failed: {type(e).__name__}")
                self.abort.wait(1)
        self._check_abort()
        raise TransferError("node did not answer /health")

    def _get_json(self, url, **kwargs):
        r = self.http.get(url, timeout=(2, 10), **kwargs)
        if r.status_code != 200:
            raise TransferError(f"{url} returned HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    def _download_all(self, base, photos):
        folder = config.OUTPUT_DIR / _safe(self.serial) / f"{datetime.now():%Y%m%d-%H%M%S}"
        folder.mkdir(parents=True, exist_ok=True)
        start, good, total = time.monotonic(), 0, 0

        for n, photo in enumerate(photos, 1):
            self._check_abort()
            # The id keeps two photos with the same name apart.
            path = folder / f"{photo['id']}_{_safe(photo['name'])}"
            label = f"[{n}/{len(photos)}] {photo['name']}"
            try:
                size = self._download(f"{base}/photos/{photo['id']}", path)
            except BaseException:
                path.unlink(missing_ok=True)  # don't leave half a photo behind
                raise
            if size != photo["size"]:
                path.unlink(missing_ok=True)
                log(f"{label} SIZE MISMATCH: expected {photo['size']} bytes, got {size}")
                continue
            good, total = good + 1, total + size
            log(f"{label} {size / 1e6:.2f} MB ok")

        seconds = max(time.monotonic() - start, 0.001)
        log(f"Received {good}/{len(photos)} photos, {total / 1e6:.2f} MB in {seconds:.1f}s "
            f"({total / 1e6 / seconds:.1f} MB/s) -> {folder}")
        return f"OK({good} photos)" if good == len(photos) else f"PARTIAL({good}/{len(photos)} photos)"

    def _download(self, url, path):
        size = 0
        with self.http.get(url, stream=True, timeout=(2, 10)) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(64 * 1024):
                    self._check_abort()
                    f.write(chunk)
                    size += len(chunk)
        return size

    def _check_abort(self):
        if self.abort.is_set():
            raise TransferError("stopped")

    def _wait_docked(self):
        """Is the node still there? Waits out a mode switch, which hides it for a moment."""
        docked = self.dock.is_docked()
        while not docked and self.dock.switching():
            time.sleep(1)
            docked = self.dock.is_docked()
        return docked

    def _back_to_charging(self):
        try:
            if not self._wait_docked():
                log("Node is not connected, skipping the switch to charging mode")
                return
            self.dock.set_charging_mode()
            log("Data link OFF, node keeps charging")
        except DockError as e:
            log(f"Could not switch back to charging mode: {e}")


def _safe(name):
    """Make a name received from the node safe to use as a file name."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(". ") or "unnamed"
