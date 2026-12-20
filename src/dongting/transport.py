"""HTTP over HP's two USB bulk interfaces (no kernel driver detachment)."""

import http.client
import io
import threading
import time

import usb.core
import usb.util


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

    def request(self, method, path, body=b"", content_type="text/xml; charset=utf-8"):
        header = (
            f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: keep-alive\r\n"
        )
        if body:
            header += f"Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
        payload = (header + "\r\n").encode("ascii") + body
        with self.lock:
            device = usb.core.find(idVendor=0x03F0, idProduct=0xEC2A)
            if not device:
                raise ConnectionError("USB device unavailable")
            try:
                pos = 0
                while pos < len(payload):
                    count = device.write(
                        self.endpoint, payload[pos : pos + 65536], 30000
                    )
                    if not count:
                        raise IOError("USB write failed")
                    pos += count
                with http.client.HTTPResponse(
                    _Reader(device, 0x80 | self.endpoint, self.timeout)
                ) as res:
                    res.begin()
                    # Consume complete HTTP transfers before releasing the interface.
                    data = res.read()
                    return res.status, res.headers, data
            finally:
                usb.util.dispose_resources(device)


print_channel = Channel(11, 15)
scan_channel = Channel(12, 50)
