"""Offline document conversion. Gunicorn runs one request at a time per worker."""

import io
import json
import math
import os
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # Debian Bookworm uses the earlier package name.
    import fitz
from flask import Flask, Response, request
from PIL import Image, ImageOps
from werkzeug.exceptions import RequestEntityTooLarge

from .formats import (
    DOCUMENTS,
    IMAGES,
    MAX_DOCS,
    MAX_IMAGES,
    MAX_LAYOUT_BYTES,
    MAX_PAGES,
    MAX_PRINT_BYTES,
    MAX_REQUEST_BYTES,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MIB,
)
from .media import PAPERS

app = Flask(__name__, static_folder=None)
Image.MAX_IMAGE_PIXELS = 50000000
app.config.update(MAX_CONTENT_LENGTH=MAX_LAYOUT_BYTES, MAX_FORM_PARTS=MAX_IMAGES + 2)


class Invalid(Exception):
    pass


def run(args, work):
    subprocess.run(
        args,
        check=True,
        timeout=95,
        cwd=work,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "HOME": str(work), "TMPDIR": str(work)},
    )


def convert(data, ext, work):
    if ext == "pdf":
        return data
    if ext in DOCUMENTS:
        src = work / ("source." + ext)
        src.write_bytes(data)
        if ext == "txt":
            try:
                content = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                content = data.decode("gb18030")
            src.write_text("\ufeff" + content)
        run(
            [
                "libreoffice",
                "-env:UserInstallation=" + work.as_uri() + "/profile",
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                str(work),
                str(src),
            ],
            work,
        )
        target = work / "source.pdf"
        if target.stat().st_size > MAX_UPLOAD_BYTES:
            raise Invalid(f"转换后的文件超过 {MAX_UPLOAD_MIB} MB，请拆分后上传")
        return target.read_bytes()
    return photos([(ext, io.BytesIO(data))], work)


def batch_images():
    files = request.files.getlist("images")
    if not 1 <= len(files) <= MAX_IMAGES:
        raise Invalid(f"每次请选择 1 至 {MAX_IMAGES} 张图片")
    if request.form or set(request.files) != {"images"}:
        raise Invalid("请仅上传图片")
    images = []
    total = 0
    for file in files:
        ext = Path(file.filename or "").suffix[1:].lower()
        if ext not in IMAGES:
            raise Invalid("多选时只能上传支持的图片格式")
        size = file.stream.seek(0, io.SEEK_END)
        file.stream.seek(0)
        if not size:
            raise Invalid("图片不能为空")
        total += size
        if total > MAX_UPLOAD_BYTES:
            raise Invalid(f"图片合计不能超过 {MAX_UPLOAD_MIB} MB")
        images.append((ext, file.stream))
    return images


def photos(images, work):
    with fitz.open() as pdf:
        for number, (ext, stream) in enumerate(images, 1):
            try:
                if ext in ("heic", "heif"):
                    folder = work / str(number)
                    folder.mkdir()
                    src = folder / ("source." + ext)
                    src.write_bytes(stream.read())
                    run(["heif-convert", str(src), "image.jpg"], folder)
                    stream = next(folder.glob("image*.jpg"))
                add_photo(pdf, stream, (MAX_PRINT_BYTES - 1_000_000) // len(images))
            except Invalid:
                raise
            except Exception as ex:
                raise Invalid(
                    f"第 {number} 张图片无法读取，请检查格式或转换为 JPG"
                ) from ex
        return pdf.tobytes()


def add_photo(pdf, src, budget):
    with Image.open(src) as im:
        if im.width * im.height > 50000000:
            raise Invalid("图片过大，请缩小至 5000 万像素以内")
        im = ImageOps.exif_transpose(im)
        if "A" in im.getbands() or "transparency" in im.info:
            layer = im.convert("RGBA")
            im = Image.new("RGB", layer.size, "white")
            im.paste(layer, mask=layer.getchannel("A"))
        im = im.convert("L")
        factor = min(72 / 300, 5000 / max(im.size))
        page = pdf.new_page(
            width=max(1, im.width * factor), height=max(1, im.height * factor)
        )
        # Keep the physical page size even when a detailed photo needs downsampling.
        while True:
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=96)
            if buf.tell() <= budget:
                break
            scale = 0.95 * math.sqrt(budget / buf.tell())
            im = im.resize(
                (max(1, int(im.width * scale)), max(1, int(im.height * scale))),
                Image.Resampling.LANCZOS,
            )
        page.insert_image(page.rect, stream=buf.getvalue())


@app.post("/convert")
def upload():
    if request.content_length and request.content_length > MAX_REQUEST_BYTES:
        return f"单次上传不能超过 {MAX_UPLOAD_MIB} MB", 413
    try:
        with tempfile.TemporaryDirectory() as folder:
            if request.mimetype == "multipart/form-data":
                data = photos(batch_images(), Path(folder))
            else:
                data = convert(request.get_data(), request.headers["Ext"], Path(folder))
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise Invalid("请先解除 PDF 的打开密码")
            if not 1 <= len(doc) <= MAX_PAGES:
                raise Invalid(f"每次支持 1 到 {MAX_PAGES} 页")
            if not doc.permissions & fitz.PDF_PERM_PRINT:
                raise Invalid("文件限制了打印权限")
            return Response(
                data, headers={"Pages": str(len(doc))}, mimetype="application/pdf"
            )
    except RequestEntityTooLarge:
        return f"每次最多 {MAX_IMAGES} 张图片，合计不超过 {MAX_UPLOAD_MIB} MB", 422
    except Invalid as ex:
        return str(ex), 422
    except Exception:
        return "无法读取文件，请检查格式、加密状态或先导出为 PDF", 422


def layout_inputs():
    """Return settings and the source PDFs for one layout request.

    The gateway sends multipart form data with a JSON ``settings`` field and one
    ``doc`` file per selected document. The older single-PDF raw form stays
    accepted so a running gateway can finish requests during an upgrade.
    """
    if request.mimetype == "multipart/form-data":
        if set(request.form) != {"settings"} or set(request.files) != {"doc"}:
            raise Invalid("排版请求无效")
        try:
            settings = json.loads(request.form["settings"])
        except (TypeError, ValueError) as ex:
            raise Invalid("排版参数无效") from ex
        return settings, [file.read() for file in request.files.getlist("doc")]
    try:
        settings = json.loads(request.headers["Settings"])
    except (KeyError, TypeError, ValueError) as ex:
        raise Invalid("排版参数无效") from ex
    if not isinstance(settings, dict):
        raise Invalid("排版参数无效")
    settings["docs"] = [dict(pages=settings.pop("pages", []))]
    return settings, [request.get_data()]


def layout(sources, settings, index=None):
    if not isinstance(settings, dict) or len(sources) != len(settings.get("docs", [])):
        raise Invalid("排版参数无效")
    if not 1 <= len(sources) <= MAX_DOCS:
        raise Invalid("排版参数无效")
    w, h = [v * 72 / 25.4 for v in PAPERS[settings["paper"]][1:]]
    n = settings["nup"]
    cols, rows = {1: (1, 1), 2: (2, 1), 4: (2, 2)}[n]
    orient = settings["orient"]
    selected = []
    for doc_index, spec in enumerate(settings["docs"]):
        if not isinstance(spec, dict) or not isinstance(spec.get("pages"), list):
            raise Invalid("排版参数无效")
        for pno in spec["pages"]:
            if type(pno) is not int or not 0 <= pno < len(sources[doc_index]):
                raise Invalid("页码无效")
            selected.append((doc_index, pno))
    if not selected:
        raise Invalid("请选择有效页码")
    faces = math.ceil(len(selected) / n)
    if index is not None and (type(index) is not int or not 0 <= index < faces):
        raise Invalid("预览页码无效")
    first = sources[selected[0][0]][selected[0][1]]
    horizontal = orient == "landscape" or (
        orient == "auto"
        and (n == 2 or (n == 1 and first.rect.width > first.rect.height))
    )
    if horizontal:
        w, h = h, w
    if n == 2 and not horizontal:
        cols, rows = 1, 2
    out = fitz.open()
    margin = 13
    gap = 9
    dx = (w - 2 * margin + gap) / cols
    dy = (h - 2 * margin + gap) / rows
    for sheet in range(faces) if index is None else [index]:
        page = out.new_page(width=w, height=h)
        for i, (doc_index, pno) in enumerate(selected[sheet * n : sheet * n + n]):
            source = sources[doc_index]
            original = source[pno]
            x = margin + dx * (i % cols)
            y = margin + dy * (i // cols)
            area = fitz.Rect(x, y, x + dx - gap, y + dy - gap)
            if (
                not original.get_contents()
                and not original.first_annot
                and not original.first_widget
            ):
                continue
            if settings.get("actual"):
                sw, sh = original.rect.width, original.rect.height
                area = fitz.Rect((w - sw) / 2, (h - sh) / 2, (w + sw) / 2, (h + sh) / 2)
            if original.first_widget or original.first_annot or original.rotation:
                # Flatten visible form values and rotated source pages for older MuPDF.
                scale = min(
                    300 / 72, 4500 / max(original.rect.width, original.rect.height)
                )
                pix = original.get_pixmap(
                    matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY
                )
                page.insert_image(area, pixmap=pix, keep_proportion=True)
            else:
                page.show_pdf_page(area, source, pno, keep_proportion=True)
        if settings.get("actual"):
            # Mask the non-printable border in both preview and output.
            for edge in [
                (0, 0, w, margin),
                (0, 0, margin, h),
                (w - margin, 0, w, h),
                (0, h - margin, w, h),
            ]:
                page.draw_rect(fitz.Rect(edge), color=None, fill=(1, 1, 1))
    return out


@app.post("/layout")
def make():
    try:
        settings, data_list = layout_inputs()
        if not isinstance(settings, dict):
            raise Invalid("排版参数无效")
        index = settings.get("index")
        with ExitStack() as stack:
            sources = []
            for data in data_list:
                source = stack.enter_context(fitz.open(stream=data, filetype="pdf"))
                if source.needs_pass or not len(source):
                    raise Invalid("文件已加密或为空，请重新上传")
                if not source.permissions & fitz.PDF_PERM_PRINT:
                    raise Invalid("文件限制了打印权限")
                sources.append(source)
            with layout(sources, settings, index) as out:
                if index is not None:
                    pg = out[0]
                    scale = 1400 / max(pg.rect.width, pg.rect.height)
                    pix = pg.get_pixmap(
                        matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY
                    )
                    return Response(pix.tobytes("png"), mimetype="image/png")
                data = out.tobytes(garbage=3, deflate=True)
                if len(data) > MAX_PRINT_BYTES:
                    return (
                        "排版文件超过打印机的 75 MB 限制，请缩小页码范围分批打印",
                        422,
                    )
                return Response(data, mimetype="application/pdf")
    except Invalid as ex:
        return str(ex), 422
    except RequestEntityTooLarge:
        return "文件过大，请拆分打印", 413
    except Exception:
        return "排版失败，请尝试另存为 PDF 后重新上传", 422
