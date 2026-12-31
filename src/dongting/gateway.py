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
    MAX_DOCS,
    MAX_LAYOUT_BYTES,
    MAX_PRINT_BYTES,
    MAX_REQUEST_BYTES,
    MAX_STAGED_BYTES,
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
        if isinstance(body, tuple):
            chunks, length = body
            headers["Content-Length"] = str(length)
            body = chunks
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


def layout_request(spec, sources):
    """Stream one multipart layout request without copying the source PDFs."""
    boundary = secrets.token_hex(16)
    parts = [
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="settings"\r\n\r\n'
        ).encode()
        + spec.encode()
        + b"\r\n"
    ]
    for index, data in enumerate(sources):
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="doc"; filename="{index}.pdf"\r\n'
                "Content-Type: application/pdf\r\n\r\n"
            ).encode()
        )
        parts.append(data)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    length = sum(map(len, parts))
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    return iter(parts), length, headers


def render_layout(spec, sources):
    body, length, headers = layout_request(spec, sources)
    if length > MAX_LAYOUT_BYTES:
        fail("文件过大，请拆分打印", 413)
    return render("/layout", (body, length), **headers)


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
                sum(len(d["data"]) for d in docs.values()) + len(data)
                > MAX_STAGED_BYTES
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


def entries(o):
    """Normalize the batch form ``items`` and the older single ``key`` form."""
    raw = o.get("items")
    if raw is None:
        raw = [{"key": o.get("key"), "pages": o.get("pages")}]
    if not isinstance(raw, list) or not raw:
        fail("请选择要打印的文档")
    if len(raw) > MAX_DOCS:
        fail(f"一次最多打印 {MAX_DOCS} 个文档")
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            abort(400)
        if item["key"] in seen:
            fail("请选择不同的文档")
        seen.add(item["key"])
    return raw


def options(o, plan, preview):
    """Validate page selections and build the renderer job.

    ``plan`` is a list of ``(request item, page count, pdf bytes)``. For a
    preview only the documents taking part in the requested face are returned.
    """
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
    ordered = []
    selected = []
    for index, (item, count, _data) in enumerate(plan):
        pages = item.get("pages")
        if (
            not isinstance(pages, list)
            or not 1 <= len(pages) <= count
            or any(type(p) is not int or not 0 <= p < count for p in pages)
            or len(set(pages)) != len(pages)
        ):
            fail("请输入有效页码")
        selected.append(dict(pages=pages))
        ordered.extend((index, p) for p in pages)
    spec = dict(
        paper=paper,
        nup=n,
        orient=orient,
        actual=n == 1 and o.get("actual") is True,
    )
    if preview:
        index = o.get("index")
        if type(index) is not int or not 0 <= index < math.ceil(len(ordered) / n):
            fail("预览页码无效")
        groups = {}
        order = []
        for doc, page in ordered[index * n : (index + 1) * n]:
            if doc not in groups:
                groups[doc] = []
                order.append(doc)
            groups[doc].append(page)
        spec["docs"] = [dict(pages=groups[doc]) for doc in order]
        spec["index"] = 0
        return json.dumps(spec, separators=(",", ":")), [plan[doc][2] for doc in order]
    spec["docs"] = selected
    return json.dumps(spec, separators=(",", ":")), [data for _, _, data in plan]


@app.post("/api/<action>")
def task(action):
    if request.content_length and request.content_length > 16384:
        abort(413)
    o = request.get_json()
    if not isinstance(o, dict):
        abort(400)
    global cache
    if action == "discard":
        if not isinstance(o.get("key"), str):
            abort(400)
        with mutex:
            d = docs.get(o["key"])
            if not d:
                fail("文件已清理，请重新选择", 410)
            if not d["busy"] and not d["job"]:
                del docs[o["key"]]
        return dict(ok=True)
    if action in ("job", "cancel"):
        if not isinstance(o.get("key"), str):
            abort(400)
        with mutex:
            d = docs.get(o["key"])
            if not d:
                fail("文件已清理，请重新选择", 410)
            job = d["job"]
        if not job:
            fail("未取得任务编号，请检查打印机")
        try:
            result = printer.job_query(job, action == "cancel")
            return dict(
                state=result.get("job-state", [0])[0],
                done=result.get("job-impressions-completed", [0])[0],
            )
        except Exception:
            fail("无法读取任务，请检查打印机", 503)
    if action not in ("preview", "print"):
        abort(404)
    raw = entries(o)
    with mutex:
        found = []
        for item in raw:
            d = docs.get(item["key"])
            if not d:
                fail("文件已清理，请重新选择", 410)
            found.append((d, item))
        if action == "preview":
            if any(not d["data"] for d, _ in found):
                fail("该文件已提交")
        else:
            job_ids = {d["job"] for d, _ in found if d["job"]}
            if job_ids:
                if len(job_ids) == 1 and all(d["job"] for d, _ in found):
                    return dict(job=next(iter(job_ids)))
                fail("任务已发送，请先查看打印机", 409)
            if any(d["busy"] or not d["data"] for d, _ in found):
                fail("任务已发送，请先查看打印机", 409)
            for d, _ in found:
                d["busy"] = True
        plan = [(item, d["count"], d["data"]) for d, item in found]
    if action == "preview":
        spec, sources = options(o, plan, True)
        image, _ = render_layout(spec, sources)
        return Response(image, mimetype="image/png")
    try:
        spec, sources = options(o, plan, False)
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
        pdf, _ = render_layout(spec, sources)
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
        for d, _ in found:
            d["data"] = b""
        try:
            result = printer.command(2, attrs, pdf, retry=False)
            job = result["job-id"][0]
            for d, _ in found:
                d["job"] = job
                d["expires"] = time.monotonic() + 1800
            cache = (0, {})
            return dict(job=job)
        except Exception as ex:
            app.logger.warning("USB print: %s: %s", type(ex).__name__, ex)
            fail("未收到打印回执，请先查看设备，避免重复打印", 502)
    finally:
        for d, _ in found:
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
