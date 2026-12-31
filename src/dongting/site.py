"""Local branding and QR code. No external QR service or hosted assets."""

import io
from functools import lru_cache

import qrcode
from flask import Blueprint, Response, render_template, send_file, send_from_directory

from .config import BRANDING, HOST, PORT
from .formats import DOCUMENTS, MAX_DOCS, MAX_IMAGES, MAX_UPLOAD_MIB, SUPPORTED

site = Blueprint("site", __name__, template_folder="templates")
URL = f"http://{HOST}:{PORT}/"


@site.get("/")
def root():
    return render_template(
        "index.html",
        url=URL,
        guide=(BRANDING / "guide.pdf").is_file(),
        document_types=",".join(DOCUMENTS.values()),
        formats=SUPPORTED,
        max_docs=MAX_DOCS,
        max_images=MAX_IMAGES,
        max_mb=MAX_UPLOAD_MIB,
    )


@site.get("/logo")
def logo():
    logo = BRANDING / "logo.webp"
    if logo.is_file():
        return send_file(logo)
    return send_file("static/mark.svg")


@site.get("/guide.pdf")
def guide():

    return send_from_directory(BRANDING, "guide.pdf", as_attachment=True)


@lru_cache(maxsize=1)
def code():
    buf = io.BytesIO()
    qrcode.make(URL).save(buf, format="PNG")
    return buf.getvalue()


@site.get("/qr.png")
def qr():
    return Response(code(), mimetype="image/png")
