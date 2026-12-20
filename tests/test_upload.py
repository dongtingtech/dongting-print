from html.parser import HTMLParser

from dongting.formats import DOCUMENTS, SUPPORTED
from support import ServiceTest


class UploadControls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("type") == "file":
            self.inputs.append(attrs)


class UploadTest(ServiceTest):
    def test_initial_and_replacement_pickers(self):
        response = self.client.get(
            "/", base_url=self.base, environ_base={"REMOTE_ADDR": "192.0.2.30"}
        )
        controls = UploadControls()
        controls.feed(response.get_data(as_text=True))
        self.assertEqual(len(controls.inputs), 4)
        for doc, photo in (controls.inputs[:2], controls.inputs[2:]):
            self.assertEqual(doc["aria-label"], "选择文档")
            self.assertSetEqual(set(doc["accept"].split(",")), set(DOCUMENTS.values()))
            self.assertNotIn("image/", doc["accept"])
            self.assertIn("application/pdf", doc["accept"])
            self.assertEqual(photo["aria-label"], "相册/拍照")
            self.assertEqual(photo["accept"], "image/*")
            for attrs in (doc, photo):
                self.assertNotIn("capture", attrs)
                self.assertNotIn("hidden", attrs)

    def test_filter_fallback_does_not_relax_server_validation(self):
        self.assertNotIn("zip", SUPPORTED)
        response = self.post(
            "upload", headers={**self.header, "Ext": "zip"}, data=b"not supported"
        )
        self.assertEqual(response.status_code, 400)
