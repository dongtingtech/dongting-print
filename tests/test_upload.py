import io
from html.parser import HTMLParser
from unittest.mock import patch

from PIL import Image

from dongting.formats import DOCUMENTS, SUPPORTED
from support import ServiceTest, gateway, renderer


class UploadControls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = []
        self.labels = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("type") == "file":
            self.inputs.append(attrs)
        if tag == "label":
            self.labels.append(attrs)


class UploadTest(ServiceTest):
    def test_initial_and_add_pickers(self):
        response = self.client.get(
            "/", base_url=self.base, environ_base={"REMOTE_ADDR": "192.0.2.30"}
        )
        html = response.get_data(as_text=True)
        controls = UploadControls()
        controls.feed(html)
        self.assertIn('data-max-docs="5"', html)
        self.assertEqual(len(controls.inputs), 6)
        docs = [el for el in controls.inputs if el["data-picker"] == "document"]
        self.assertEqual(len(docs), 2)
        self.assertCountEqual(
            [el["aria-label"] for el in docs], ["选择文档", "添加文档"]
        )
        for doc in docs:
            self.assertIn("multiple", doc)
            self.assertSetEqual(set(doc["accept"].split(",")), set(DOCUMENTS.values()))
            self.assertNotIn("image/", doc["accept"])
            self.assertIn("application/pdf", doc["accept"])
        chats = [el for el in controls.inputs if el["data-picker"] == "wechat"]
        self.assertEqual(len(chats), 2)
        for chat in chats:
            self.assertEqual(chat["aria-label"], "从微信聊天记录导入")
            self.assertIn("multiple", chat)
            self.assertNotIn("accept", chat)
        photos = [el for el in controls.inputs if el["data-picker"] == "photo"]
        self.assertEqual(len(photos), 2)
        for photo in photos:
            self.assertEqual(photo["accept"], "image/*")
            self.assertIn("multiple", photo)
            self.assertEqual(photo["aria-label"], "相册/拍照")
        for attrs in controls.inputs:
            self.assertNotIn("capture", attrs)
            self.assertNotIn("hidden", attrs)
        imports = [
            el
            for el in controls.labels
            if {"wechat-only", "wechat-import"} <= set(el.get("class", "").split())
        ]
        self.assertEqual(len(imports), 2)
        for label in imports:
            self.assertIn("hidden", label)
        self.assertNotIn('data-picker="append"', html)

    def test_filter_fallback_does_not_relax_server_validation(self):
        self.assertNotIn("zip", SUPPORTED)
        response = self.post(
            "upload", headers={**self.header, "Ext": "zip"}, data=b"not supported"
        )
        self.assertEqual(response.status_code, 400)

    def photo(self, value=64):
        data = io.BytesIO()
        Image.new("L", (180, 240), value).save(data, format="PNG")
        data.seek(0)
        return (data, "image.png")

    def batch(self, files):
        return self.post("upload", headers=self.header, data={"images": files})

    def test_ten_photos_in_order(self):
        shades = list(range(0, 250, 25))
        response = self.batch([self.photo(v) for v in shades])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["count"], 10)
        key = response.json["key"]
        with renderer.fitz.open(
            stream=gateway.docs[key]["data"], filetype="pdf"
        ) as doc:
            for page, expected in zip(doc, shades, strict=True):
                pix = page.get_pixmap(colorspace=renderer.fitz.csGRAY)
                self.assertAlmostEqual(pix.pixel(10, 10)[0], expected, delta=2)
        preview = self.send(
            "preview",
            key=key,
            pages=list(range(10)),
            index=2,
            nup=4,
            orient="auto",
            paper="A4",
        )
        self.assertEqual(preview.mimetype, "image/png")

    def test_invalid_batch_is_never_partially_accepted(self):
        for files in (
            [self.photo() for _ in range(11)],
            [self.photo(), (io.BytesIO(self.pdf), "document.pdf")],
            [self.photo(), (io.BytesIO(b"bad"), "bad.jpg")],
            [self.photo(), (io.BytesIO(), "empty.jpg")],
        ):
            self.assertEqual(self.batch(files).status_code, 422)
            self.assertFalse(gateway.docs)

    def test_combined_size_excludes_multipart_overhead(self):
        size = len(self.photo()[0].getvalue()) * 2
        with patch.object(renderer, "MAX_UPLOAD_BYTES", size):
            self.assertEqual(self.batch([self.photo(), self.photo()]).status_code, 200)
            self.assertEqual(
                self.batch([self.photo() for _ in range(3)]).status_code, 422
            )

    def test_document_limit_is_distinct_from_printer_limit(self):
        headers = {**self.header, "Ext": "pdf"}
        with patch.object(gateway, "MAX_UPLOAD_BYTES", len(self.pdf) - 1):
            self.assertEqual(
                self.post("upload", headers=headers, data=self.pdf).status_code, 413
            )
        with patch.object(renderer, "MAX_PRINT_BYTES", 128):
            response = self.post("upload", headers=headers, data=self.pdf)
            self.assertEqual(response.status_code, 200)
            options = dict(
                key=response.json["key"],
                pages=[0],
                index=0,
                nup=1,
                orient="auto",
                paper="A4",
            )
            self.assertEqual(self.send("preview", **options).status_code, 200)
            with (
                patch.object(gateway, "device", return_value={"ready": True}),
                patch.object(gateway.printer, "command") as command,
            ):
                response = self.send(
                    "print", **options, copies=1, quality="normal", sides="one-sided"
                )
                self.assertEqual(response.status_code, 422)
                command.assert_not_called()
