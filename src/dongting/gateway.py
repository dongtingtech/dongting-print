import http.client
import ipaddress
import json
import math
import secrets
import socket
import threading
import time

from flask import Flask, Response, abort, request
from waitress import serve

from . import media, printer
from .config import HOST, LAN, PORT
from .formats import (
    MAX_PRINT_BYTES,
    MAX_REQUEST_BYTES,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MIB,
    SUPPORTED,
)
from .scan_api import scans
from .site import site

app = Flask(__name__, static_folder="static")
app.register_blueprint(scans)
app.register_blueprint(site)
app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
docs = {}
mutex = threading.Lock()
slots = threading.BoundedSemaphore(4)
cache_lock = threading.Lock()
cache = (0, {})


def fail(message, code=400):
    abort(
        Response(
            json.dumps({"error": message}), status=code, mimetype="application/json"
        )
    )


@app.before_request
def private():
    if (
        request.host != f"{HOST}:{PORT}"
        or ipaddress.ip_address(request.remote_addr) not in LAN
    ):
        abort(403)
    if request.method not in ("GET", "HEAD"):
        if (
            request.headers.get("X-Dongting") != "1"
            or request.headers.get("Origin", request.host_url[:-1])
            != request.host_url[:-1]
        ):
            abort(403)


@app.after_request
def secure(response):
    response.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
        }
    )
    return response


class Offline(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(145)
        self.sock.connect("/ipc/render.sock")


def render(route, body, **headers):
    conn = Offline("localhost")
    try:
        conn.request("POST", route, body, headers)
        res = conn.getresponse()
        limit = MAX_UPLOAD_BYTES if route == "/convert" else MAX_PRINT_BYTES
        output = res.read(limit + 1)
        if res.status == 422:
            fail(output.decode(), 422)
        if res.status != 200:
            fail("排版服务暂不可用，请稍后再试", 503)
        if len(output) > limit:
            fail("文件过大，请拆分打印")
        return output, int(res.getheader("Pages") or 0)
    except (OSError, http.client.HTTPException):
        fail("排版服务未响应，请稍后再试", 503)
    finally:
        conn.close()


def cleanup():
    while True:
        time.sleep(15)
        with mutex:
            for key, d in list(docs.items()):
                if d["expires"] < time.monotonic() and not d["busy"]:
                    del docs[key]


def device(force=False):
    global cache
    with cache_lock:
        if not force and time.monotonic() - cache[0] < 3:
            return cache[1]
        try:
            attrs = printer.command(11)
            state = attrs["printer-state"][0]
            levels = attrs.get("marker-levels", [])
            reasons = attrs.get("printer-state-reasons", [])
            message = ""
            for signal, label in [
                ("media-jam", "卡纸"),
                ("media-empty", "缺纸"),
                ("media-needed", "请装纸"),
                ("door-open", "舱门打开"),
                ("cover-open", "上盖打开"),
                ("toner-empty", "碳粉已用尽"),
                ("marker-supply-empty", "耗材已用尽"),
                ("output-area-full", "出纸托盘已满"),
                ("paused", "已暂停"),
            ]:
                if any(v.startswith(signal) for v in reasons):
                    message = label
                    break
            accepting = bool(attrs["printer-is-accepting-jobs"][0])
            ready = state in (3, 4) and accepting and not message
            data = dict(
                ready=ready,
                label=message
                or ("正在打印" if state == 4 else "就绪" if ready else "暂停接收"),
                levels=levels,
                queue=attrs.get("queued-job-count", [0])[0],
                media=next(
                    (
                        k
                        for k, v in media.PAPERS.items()
                        if v[0] in attrs.get("media-ready", [])
                    ),
                    "",
                ),
            )
        except Exception as ex:
            app.logger.warning("USB status: %s: %s", type(ex).__name__, ex)
            data = dict(ready=False, label="设备离线", levels=[], queue=0, media="")
        cache = time.monotonic(), data
        return data


@app.get("/api/papers")
def papers():
    return dict(sizes=list(media.PAPERS), duplex=sorted(media.DUPLEX))


@app.get("/api/status")
def status():
    return device()


@app.post("/api/upload")
def upload():
    ext = request.headers.get("Ext", "").lower()
    batch = request.mimetype == "multipart/form-data"
    if not batch and ext not in SUPPORTED:
        fail("不支持此格式，请转换为 PDF 后上传")
    if not request.content_length:
        fail("请选择非空文件")
    limit = MAX_REQUEST_BYTES if batch else MAX_UPLOAD_BYTES
    if request.content_length > limit:
        fail(f"单次上传不能超过 {MAX_UPLOAD_MIB} MB", 413)
    if not slots.acquire(False):
        fail("多人正在上传，请稍后重试", 429)
    try:
        # Keep multipart parsing and image decoding inside the isolated renderer.
        headers = {"Content-Type": request.content_type} if batch else {"Ext": ext}
        data, pages = render("/convert", request.get_data(), **headers)
        key = secrets.token_urlsafe(24)
        with mutex:
            if (
                sum(len(d["data"]) for d in docs.values()) + len(data) > 1024**3
                or len(docs) >= 500
            ):
                fail("暂存空间已满，请稍后重试", 503)
            docs[key] = dict(
                data=data,
                count=pages,
                busy=False,
                job=None,
                expires=time.monotonic() + 1800,
            )
        return dict(key=key, count=pages)
    finally:
        slots.release()


def options(o, d, preview):
    pages = o.get("pages")
    if (
        not isinstance(pages, list)
        or not 1 <= len(pages) <= d["count"]
        or any(type(p) is not int or not 0 <= p < d["count"] for p in pages)
        or len(set(pages)) != len(pages)
    ):
        fail("请输入有效页码")
    paper = o.get("paper")
    n = o.get("nup")
    orient = o.get("orient")
    if (
        paper not in list(media.PAPERS)
        or type(n) is not int
        or n not in (1, 2, 4)
        or orient not in ("auto", "portrait", "landscape")
    ):
        fail("排版参数无效")
    spec = dict(
        pages=pages,
        paper=paper,
        nup=n,
        orient=orient,
        actual=n == 1 and o.get("actual") is True,
    )
    if preview:
        index = o.get("index")
        if type(index) is not int or not 0 <= index < math.ceil(len(pages) / n):
            fail("预览页码无效")
        spec["index"] = index
    return json.dumps(spec, separators=(",", ":"))


@app.post("/api/<action>")
def task(action):
    if request.content_length and request.content_length > 16384:
        abort(413)
    o = request.get_json()
    if not isinstance(o, dict) or not isinstance(o.get("key"), str):
        abort(400)
    key = o["key"]
    with mutex:
        d = docs.get(key)
        if not d:
            fail("文件已清理，请重新选择", 410)
        if action == "discard":
            if not d["busy"] and not d["job"]:
                del docs[key]
            return dict(ok=True)
        if action == "preview":
            if not d["data"]:
                fail("该文件已提交")
            data = d["data"]
        elif action == "print":
            if d["job"]:
                return dict(job=d["job"])
            if d["busy"] or not d["data"]:
                fail("任务已发送，请先查看打印机", 409)
            d["busy"] = True
        elif action not in ("job", "cancel"):
            abort(404)
    if action == "preview":
        image, _ = render("/layout", data, Settings=options(o, d, True))
        return Response(image, mimetype="image/png")
    if action in ("job", "cancel"):
        if not d["job"]:
            fail("未取得任务编号，请检查打印机")
        try:
            result = printer.job_query(d["job"], action == "cancel")
            return dict(
                state=result.get("job-state", [0])[0],
                done=result.get("job-impressions-completed", [0])[0],
            )
        except Exception:
            fail("无法读取任务，请检查打印机", 503)
    try:
        spec = options(o, d, False)
        copies = o.get("copies")
        sides = o.get("sides")
        paper = o["paper"]
        quality = o.get("quality")
        if (
            type(copies) is not int
            or not 1 <= copies <= 99
            or quality not in ("draft", "normal", "fine")
        ):
            fail("份数或质量无效")
        if sides not in ("one-sided", "two-sided-long-edge", "two-sided-short-edge"):
            fail("双面参数无效")
        if sides != "one-sided" and paper not in media.DUPLEX:
            fail("该纸张请使用单面")
        if not device(True)["ready"]:
            fail("打印机暂时不可用，请检查设备", 409)
        pdf, _ = render("/layout", d["data"], Settings=spec)
        attrs = printer.job_options(
            paper,
            sides,
            copies,
            1200 if quality == "fine" else 600,
            3 if quality == "draft" else 4,
        )
        try:
            valid = printer.command(4, attrs)
            if set(valid) - {
                "attributes-charset",
                "attributes-natural-language",
                "status-message",
            }:
                fail("打印机不支持这组参数")
        except (IOError, TimeoutError):
            fail("设备未接受设置，请更换打印选项")
        # Never replay a print if the USB acknowledgement is lost. Reconnecting
        # refreshes the USB context for later requests; the user must retry.
        global cache
        d["data"] = b""
        try:
            result = printer.command(2, attrs, pdf, retry=False)
            d["job"] = result["job-id"][0]
            cache = (0, {})
            d["expires"] = time.monotonic() + 1800
            return dict(job=d["job"])
        except Exception as ex:
            app.logger.warning("USB print: %s: %s", type(ex).__name__, ex)
            fail("未收到打印回执，请先查看设备，避免重复打印", 502)
    finally:
        d["busy"] = False


if __name__ == "__main__":
    threading.Thread(target=cleanup, daemon=True).start()
    serve(
        app,
        host=HOST,
        port=PORT,
        threads=10,
        max_request_body_size=MAX_REQUEST_BYTES + 1,
        channel_timeout=200,
    )
