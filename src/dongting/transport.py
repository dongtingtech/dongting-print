"""HTTP over HP's two USB bulk interfaces (no kernel driver detachment)."""

import errno
import http.client
import io
import logging
import threading
import time

import usb.core
import usb.util
from usb.backend import libusb1

logger = logging.getLogger(__name__)

VENDOR = 0x03F0
PRODUCT = 0xEC2A
# Seconds to wait before each reconnect attempt for replay-safe requests. The
# kernel usually re-enumerates an interrupted printer within about two seconds.
RECONNECT_DELAYS = (0.2, 0.6, 1.2)
# USB errors that mean the cached handle no longer points at a live device.
_GONE_ERRNOS = frozenset((errno.ENODEV, errno.ENOENT, errno.EIO, errno.EPIPE))

_backend_lock = threading.Lock()
_backend = None
_generation = 0
_stale = False


def _new_backend():
    """Return a PyUSB backend with a fresh libusb context.

    libusb caches its device list per context and only refreshes it from udev
    hotplug events. Inside this container libudev disables that monitor (there
    is no /run/udev/control and /dev is not devtmpfs), so a re-enumerated
    printer never enters the cache. A new context scans sysfs again and sees
    the current device node.
    """
    libusb1._lib_object = None
    backend = libusb1.get_backend()
    if backend is None:
        raise ConnectionError("USB backend unavailable")
    return backend


def _invalidate(generation):
    """Make the next lookup rebuild the context that failed."""
    global _stale
    with _backend_lock:
        if generation == _generation:
            _stale = True


def _find_device():
    """Return (device, generation, reconnected) from a context with a fresh cache."""
    global _backend, _generation, _stale
    with _backend_lock:
        reconnect = _stale
        if _backend is None or _stale:
            _backend = _new_backend()
            _generation += 1
            _stale = False
        backend, generation = _backend, _generation
    try:
        device = usb.core.find(backend=backend, idVendor=VENDOR, idProduct=PRODUCT)
    except Exception:
        _invalidate(generation)
        raise
    return device, generation, reconnect


def _gone(exc):
    """True when the error means libusb's cached device handle is unusable."""
    if isinstance(exc, ConnectionError):
        return True
    if not isinstance(exc, usb.core.USBError):
        return False
    code = getattr(exc, "errno", None)
    # Access and busy errors are not fixed by re-enumerating the device.
    return code is None or code in _GONE_ERRNOS


def _stale_after(exc):
    """True when the next request should re-scan USB instead of reusing the cache."""
    if _gone(exc):
        return True
    if isinstance(exc, usb.core.USBError):
        return getattr(exc, "errno", None) not in (errno.EACCES, errno.EBUSY)
    return False


class _Reader(io.RawIOBase):
    def __init__(self, device, endpoint, timeout):
        self.device = device
        self.endpoint = endpoint
        self.timeout = timeout

    def makefile(self, *args):
        return io.BufferedReader(self, 65536)

    def readable(self):
        return True

    def readinto(self, buf):
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            data = self.device.read(self.endpoint, len(buf), self.timeout * 1000)
            if data:
                buf[: len(data)] = data
                return len(data)
            # HP emits zero-length packets while warming up.
            time.sleep(0.008)
        raise TimeoutError("USB read timeout")


class Channel:
    def __init__(self, endpoint, timeout):
        self.endpoint = endpoint
        self.timeout = timeout
        self.lock = threading.Lock()

    def _exchange(self, device, payload):
        pos = 0
        while pos < len(payload):
            count = device.write(self.endpoint, payload[pos : pos + 65536], 30000)
            if not count:
                raise ConnectionError("USB write failed")
            pos += count
        with http.client.HTTPResponse(
            _Reader(device, 0x80 | self.endpoint, self.timeout)
        ) as res:
            res.begin()
            # Consume complete HTTP transfers before releasing the interface.
            data = res.read()
            return res.status, res.headers, data

    def request(
        self,
        method,
        path,
        body=b"",
        content_type="text/xml; charset=utf-8",
        retry=False,
    ):
        """Exchange one HTTP request.

        retry=True is only for replay-safe requests (queries, validation and
        cancellation). Print-Job and scan job creation must leave it False.
        """
        header = (
            f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: keep-alive\r\n"
        )
        if body:
            header += f"Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
        payload = (header + "\r\n").encode("ascii") + body
        attempts = 1 + (len(RECONNECT_DELAYS) if retry else 0)
        with self.lock:
            for attempt in range(attempts):
                if attempt:
                    time.sleep(RECONNECT_DELAYS[attempt - 1])
                device = None
                generation = None
                try:
                    device, generation, reconnect = _find_device()
                    if device is None:
                        raise ConnectionError("USB device unavailable")
                    result = self._exchange(device, payload)
                    if reconnect:
                        logger.warning("USB link re-established")
                    return result
                except (ConnectionError, usb.core.USBError) as exc:
                    gone = _gone(exc)
                    if _stale_after(exc) and generation is not None:
                        _invalidate(generation)
                    if not gone or attempt + 1 >= attempts:
                        raise
                finally:
                    if device is not None:
                        usb.util.dispose_resources(device)
        raise AssertionError("USB retry loop ended unexpectedly")


print_channel = Channel(11, 15)
scan_channel = Channel(12, 50)
