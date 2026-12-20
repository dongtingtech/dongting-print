"""HTTP API for physical scan jobs."""

import secrets

from flask import Blueprint, Response, current_app, request

from . import scanner
from .config import SCAN_PIN

scans = Blueprint("scans", __name__)
device = scanner.Scanner()


@scans.get("/api/scan")
def info():
    return dict(
        pin=bool(SCAN_PIN), resolutions=scanner.RESOLUTIONS, sizes=list(scanner.SIZES)
    )


@scans.post("/api/scan")
def acquire():
    if not request.content_length or request.content_length > 2048:
        return {"error": "请求长度无效"}, 400
    if SCAN_PIN and not secrets.compare_digest(
        SCAN_PIN.encode(), request.headers.get("X-Scan-Pin", "").encode()
    ):
        return {"error": "扫描口令不正确"}, 403
    options = request.get_json(silent=True)
    if not isinstance(options, dict):
        return {"error": "扫描参数无效"}, 400
    try:
        page, token = device.process(options)
    except scanner.ScanError as exc:
        return {"error": str(exc)}, exc.status
    except Exception as exc:
        current_app.logger.warning("Scan transport failure: %s", type(exc).__name__)
        return {"error": "扫描仪未响应，请检查设备和 USB 连接"}, 503
    if not page:
        return "", 204
    response = Response(page, mimetype="image/jpeg")
    if token:
        response.headers["X-Scan-Token"] = token
    return response
