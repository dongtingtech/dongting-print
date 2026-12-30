"""Single-owner eSCL jobs over the second HP interface. Never persist scanned pages."""

import re
import secrets
import threading
import time
from urllib.parse import urlsplit
from xml.etree import ElementTree

from .transport import scan_channel

# eSCL coordinates are in units of 1/300 inch, independent of output resolution.
SIZES = {
    "A4": (2480, 3508),
    "A5": (1748, 2480),
    "Letter": (2550, 3300),
    "Legal": (2550, 4200),
    "10 × 15 cm": (1181, 1772),
}
RESOLUTIONS = {"Platen": [75, 150, 200, 300, 600, 1200], "Feeder": [75, 150, 200, 300]}
MODES = ("RGB24", "Grayscale8")


class ScanError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def ticket(src, dpi, mode, size):
    if (
        src not in list(RESOLUTIONS)
        or type(dpi) is not int
        or dpi not in RESOLUTIONS[src]
        or mode not in MODES
        or size not in list(SIZES)
        or (size == "Legal" and src != "Feeder")
    ):
        raise ScanError("所选扫描参数不受支持", 400)
    width, height = SIZES[size]
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<scan:ScanSettings xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03" xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm">
<pwg:Version>2.63</pwg:Version>
<scan:Intent>Document</scan:Intent>
<pwg:ScanRegions><pwg:ScanRegion><pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits><pwg:Height>{height}</pwg:Height><pwg:Width>{width}</pwg:Width><pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset></pwg:ScanRegion></pwg:ScanRegions>
<pwg:InputSource>{src}</pwg:InputSource>
<pwg:DocumentFormat>image/jpeg</pwg:DocumentFormat>
<scan:DocumentFormatExt>image/jpeg</scan:DocumentFormatExt><scan:ColorMode>{mode}</scan:ColorMode>
<scan:XResolution>{dpi}</scan:XResolution><scan:YResolution>{dpi}</scan:YResolution>
</scan:ScanSettings>""".encode()


def status():
    code, _, body = scan_channel.request("GET", "/eSCL/ScannerStatus", retry=True)
    if code != 200:
        raise ScanError("无法获取扫描仪状态", 503)
    root = ElementTree.fromstring(body)
    return root.findtext("{*}State"), root.findtext("{*}AdfState")


class Scanner:
    def __init__(self):
        self.lock = threading.Lock()
        self.token = None
        self.path = None
        self.timer = None
        self.pages = 0

    def _finish(self, cancel):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        path = self.path
        self.path = self.token = None
        if path and cancel:
            try:
                scan_channel.request("DELETE", path, retry=True)
            except Exception:
                pass

    def _expire(self, token):
        with self.lock:
            if self.token == token:
                self._finish(True)

    def _start(self, options):
        src = options.get("source")
        body = ticket(src, options.get("dpi"), options.get("mode"), options.get("size"))
        state, adf = status()
        # M148dw keeps reporting Processing while the carriage travels home.
        deadline = time.monotonic() + 15
        while state == "Processing" and time.monotonic() < deadline:
            time.sleep(0.55)
            state, adf = status()
        if state != "Idle":
            raise ScanError("扫描仪忙，请稍后再试")
        if src == "Feeder" and adf != "ScannerAdfLoaded":
            raise ScanError("请检查自动进纸器，将原稿正面朝上放入")
        code, headers, _ = scan_channel.request(
            "POST", "/eSCL/ScanJobs", body, retry=False
        )
        if code != 201:
            raise ScanError("扫描仪未接受任务，请检查原稿和扫描参数", 502)
        path = urlsplit(headers.get("Location", "")).path.rstrip("/")
        if not re.fullmatch(r"/eSCL/ScanJobs/[A-Za-z0-9_-]{1,128}", path):
            raise ScanError("设备未返回有效的扫描任务", 502)
        self.path = path
        self.pages = 0

    def _read(self):
        deadline = time.monotonic() + 115
        while time.monotonic() < deadline:
            code, _, data = scan_channel.request(
                "GET", self.path + "/NextDocument", retry=True
            )
            if code == 200:
                if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
                    raise ScanError("扫描图像不完整，请重新扫描", 502)
                return data
            if code in (404, 410) and self.pages:
                return None
            if code != 503:
                raise ScanError("读取扫描页失败，请检查进纸器和设备", 502)
            time.sleep(0.45)
            if self.pages:
                state, adf = status()
                if adf in ("ScannerAdfJam", "ScannerAdfDoorOpen"):
                    raise ScanError("请检查进纸器卡纸或上盖")
                if state == "Idle" and adf == "ScannerAdfEmpty":
                    return None
        raise ScanError("扫描超时，请检查设备后重试", 504)

    def process(self, options):
        if not self.lock.acquire(blocking=False):
            raise ScanError("扫描仪忙，请稍后再试")
        try:
            token = options.get("token")
            if token is not None:
                if not self.token or token != self.token:
                    raise ScanError("任务已结束或过期", 410)
                if options.get("stop") is True:
                    self._finish(True)
                    return None, None
            elif self.token:
                raise ScanError("进纸器正在使用，请稍后再试")
            else:
                self._start(options)
            try:
                page = self._read()
                if page:
                    self.pages += 1
                if (
                    not page
                    or (not token and options["source"] == "Platen")
                    or self.pages >= 50
                ):
                    self._finish(self.pages >= 50)
                    return page, None
                # A one-use continuation key prevents a second tab from consuming pages.
                self.token = secrets.token_urlsafe(32)
                if self.timer:
                    self.timer.cancel()
                self.timer = threading.Timer(90, self._expire, args=(self.token,))
                self.timer.daemon = True
                self.timer.start()
                return page, self.token
            except Exception:
                self._finish(True)
                raise
        finally:
            self.lock.release()
