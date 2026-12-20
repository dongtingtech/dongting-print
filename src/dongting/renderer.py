"""Offline document conversion. Gunicorn runs one request at a time per worker."""

import io
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # Debian Bookworm uses the earlier package name.
    import fitz
from flask import Flask, Response, request
from PIL import Image, ImageOps

from .media import PAPERS

app = Flask(__name__, static_folder=None)
Image.MAX_IMAGE_PIXELS = 50000000
limit = 75_000_000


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
    src = work / ("source." + ext)
    src.write_bytes(data)
    if ext in (
        "doc",
        "docx",
        "ppt",
        "pptx",
        "xls",
        "xlsx",
        "odt",
        "ods",
        "odp",
        "rtf",
        "txt",
    ):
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
        if target.stat().st_size > limit:
            raise Invalid("转换后的文件超过 75 MB，请拆分后上传")
        return target.read_bytes()
    if ext in ("heic", "heif"):
        run(["heif-convert", str(src), "image.jpg"], work)
        src = next(work.glob("image*.jpg"))
    with Image.open(src) as im:
        if im.width * im.height > 50000000:
            raise Invalid("图片过大，请缩小至 5000 万像素以内")
        im = ImageOps.exif_transpose(im)
        if "A" in im.getbands() or "transparency" in im.info:
            layer = im.convert("RGBA")
            im = Image.new("RGB", layer.size, "white")
            im.paste(layer, mask=layer.getchannel("A"))
        im = im.convert("L")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=96)
        with fitz.open() as pdf:
            factor = min(72 / 300, 5000 / max(im.size))
            page = pdf.new_page(
                width=max(1, im.width * factor), height=max(1, im.height * factor)
            )
            page.insert_image(page.rect, stream=buf.getvalue())
            return pdf.tobytes()


@app.post("/convert")
def upload():
    try:
        with tempfile.TemporaryDirectory() as folder:
            ext = request.headers["Ext"]
            data = convert(request.get_data(), ext, Path(folder))
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise Invalid("请先解除 PDF 的打开密码")
            if not 1 <= len(doc) <= 500:
                raise Invalid("每次支持 1 到 500 页")
            if not doc.permissions & fitz.PDF_PERM_PRINT:
                raise Invalid("文件限制了打印权限")
            return Response(
                data, headers={"Pages": str(len(doc))}, mimetype="application/pdf"
            )
    except Invalid as ex:
        return str(ex), 422
    except Exception:
        return "无法读取文件，请检查格式、加密状态或先导出为 PDF", 422


def layout(src, settings, index=None):
    w, h = [v * 72 / 25.4 for v in PAPERS[settings["paper"]][1:]]
    selected = settings["pages"]
    n = settings["nup"]
    cols, rows = {1: (1, 1), 2: (2, 1), 4: (2, 2)}[n]
    orient = settings["orient"]
    horizontal = orient == "landscape" or (
        orient == "auto"
        and (
            n == 2
            or (n == 1 and src[selected[0]].rect.width > src[selected[0]].rect.height)
        )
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
    for sheet in range(math.ceil(len(selected) / n)) if index is None else [index]:
        page = out.new_page(width=w, height=h)
        for i, pno in enumerate(selected[sheet * n : sheet * n + n]):
            original = src[pno]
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
                page.show_pdf_page(area, src, pno, keep_proportion=True)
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
    settings = json.loads(request.headers["Settings"])
    index = settings.get("index")
    try:
        with (
            fitz.open(stream=request.get_data(), filetype="pdf") as src,
            layout(src, settings, index) as out,
        ):
            if index is not None:
                pg = out[0]
                scale = 1400 / max(pg.rect.width, pg.rect.height)
                pix = pg.get_pixmap(
                    matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY
                )
                return Response(pix.tobytes("png"), mimetype="image/png")
            data = out.tobytes(garbage=3, deflate=True)
            if len(data) > limit:
                return "排版文件超过打印机的 75 MB 限制，请分批打印", 422
            return Response(data, mimetype="application/pdf")
    except Exception:
        return "排版失败，请尝试另存为 PDF 后重新上传", 422
