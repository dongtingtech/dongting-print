"""In-process isolated Flask clients. No physical device or network dependency."""

import io
import os
import unittest
from unittest.mock import patch

from PIL import Image

os.environ.update(
    DT_HOST="192.0.2.10", DT_LAN="192.0.2.0/24", DT_PORT="8888", DT_SCAN_PIN=""
)
from dongting import gateway, renderer  # noqa: E402


def make_pdf(*shades):
    """Build a synthetic PDF with one uniformly shaded portrait page per value."""
    doc = renderer.fitz.open()
    try:
        for shade in shades:
            page = doc.new_page(width=200, height=280)
            page.draw_rect(page.rect, color=None, fill=(shade, shade, shade))
        return doc.tobytes()
    finally:
        doc.close()


def page_shades(pdf):
    """Read the centre gray level of each page of a rendered PDF."""
    with renderer.fitz.open(stream=pdf, filetype="pdf") as doc:
        result = []
        for page in doc:
            pix = page.get_pixmap(colorspace=renderer.fitz.csGRAY)
            result.append(pix.pixel(pix.width // 2, pix.height // 2)[0])
        return result


def png_gray(data, x_ratio, y_ratio=0.5):
    with Image.open(io.BytesIO(data)) as image:
        gray = image.convert("L")
        return gray.getpixel((int(gray.width * x_ratio), int(gray.height * y_ratio)))


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.client = gateway.app.test_client()
        self.base = f"http://{gateway.HOST}:{gateway.PORT}"
        self.header = {"X-Dongting": "1"}
        gateway.docs.clear()
        buf = io.BytesIO()
        Image.new("RGB", (320, 200), "white").save(buf, format="PDF")
        self.pdf = buf.getvalue()

        def in_process(path, data, **headers):
            if isinstance(data, tuple):
                chunks, length = data
                headers["Content-Length"] = str(length)
                data = b"".join(chunks)
            elif not isinstance(data, (bytes, bytearray)):
                data = b"".join(data)
            response = renderer.app.test_client().post(path, data=data, headers=headers)
            if response.status_code != 200:
                gateway.fail(response.get_data(as_text=True), response.status_code)
            return response.data, int(response.headers.get("Pages", 0))

        mock = patch.object(gateway, "render", in_process)
        mock.start()
        self.addCleanup(mock.stop)

    def post(self, route, **kwargs):
        return self.client.post(
            "/api/" + route,
            base_url=self.base,
            environ_base={"REMOTE_ADDR": "192.0.2.20"},
            **kwargs,
        )

    def send(self, action, **kwargs):
        return self.post(action, headers=self.header, json=kwargs)
