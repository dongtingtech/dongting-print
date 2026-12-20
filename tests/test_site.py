from support import ServiceTest


class SiteTest(ServiceTest):
    def test_first_run(self):
        for path in ("/", "/logo", "/qr.png", "/static/pdf.mjs", "/api/scan"):
            with self.client.get(
                path, base_url=self.base, environ_base={"REMOTE_ADDR": "192.0.2.30"}
            ) as response:
                self.assertEqual(response.status_code, 200, path)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                if path == "/":
                    self.assertIn(b"scanPanel", response.data)
                    self.assertIn(self.base.encode(), response.data)
                    self.assertNotIn(b"guide.pdf", response.data)
