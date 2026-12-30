import io
from unittest.mock import patch

from PIL import Image

from dongting import scan_api, scanner
from support import ServiceTest


class ScanTest(ServiceTest):
    def setUp(self):
        super().setUp()
        self.options = dict(source="Platen", size="A4", mode="RGB24", dpi=300)
        data = io.BytesIO()
        Image.new("RGB", (60, 60), "white").save(data, format="JPEG")
        self.image = data.getvalue()
        self.scan = (200, {}, self.image)
        self.created = (201, {"Location": "/eSCL/ScanJobs/abc-123"}, b"")
        mock = patch.object(scanner.scan_channel, "request")
        self.call = mock.start()
        self.addCleanup(mock.stop)
        self.addCleanup(scan_api.device._finish, False)

    def test_invalid_settings_and_pin(self):
        for key, value in [
            ("dpi", 350),
            ("source", "X"),
            ("size", "Legal"),
            ("mode", "CMYK"),
        ]:
            self.assertEqual(
                self.send("scan", **{**self.options, key: value}).status_code, 400
            )
        with patch.object(scan_api, "SCAN_PIN", "test"):
            self.assertEqual(self.send("scan", **self.options).status_code, 403)
        self.call.assert_not_called()

    @patch("dongting.scanner.time.sleep")
    @patch("dongting.scanner.status", side_effect=[("Processing", ""), ("Idle", "")])
    def test_flatbed_and_warmup(self, status, sleep):
        self.call.side_effect = [self.created, (503, {}, b""), self.scan]
        result = self.send("scan", **self.options)
        self.assertEqual(result.data, self.image)
        self.assertEqual(result.mimetype, "image/jpeg")
        self.assertNotIn("X-Scan-Token", result.headers)
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(
            self.call.call_args_list[0].args[2].count(b"<pwg:InputSource>"), 1
        )
        self.assertEqual(self.call.call_args_list[0].kwargs, {"retry": False})
        self.assertEqual(self.call.call_args_list[1].kwargs, {"retry": True})
        self.assertEqual(self.call.call_args_list[2].kwargs, {"retry": True})

    @patch("dongting.scanner.status", return_value=("Idle", "ScannerAdfEmpty"))
    def test_empty_feeder(self, status):
        self.options["source"] = "Feeder"
        self.assertEqual(self.send("scan", **self.options).status_code, 409)
        self.call.assert_not_called()

    @patch("dongting.scanner.status", return_value=("Idle", "ScannerAdfLoaded"))
    def test_feeder_exclusive_and_single_use(self, status):
        self.options["source"] = "Feeder"
        self.call.side_effect = [self.created, self.scan, self.scan, (404, {}, b"")]
        first = self.send("scan", **self.options)
        token = first.headers["X-Scan-Token"]
        self.assertEqual(self.send("scan", **self.options).status_code, 409)
        self.assertEqual(self.send("scan", token="not-the-owner").status_code, 410)
        nxt = self.send("scan", token=token)
        self.assertEqual(nxt.data, self.image)
        self.assertEqual(self.send("scan", token=token).status_code, 410)
        self.assertEqual(
            self.send("scan", token=nxt.headers["X-Scan-Token"]).status_code, 204
        )
        self.assertIsNone(scan_api.device.token)

    @patch("dongting.scanner.status", return_value=("Idle", "ScannerAdfLoaded"))
    def test_feeder_stop(self, status):
        self.options["source"] = "Feeder"
        self.call.side_effect = [self.created, self.scan, (200, {}, b"")]
        start = self.send("scan", **self.options)
        self.assertEqual(
            self.send(
                "scan", token=start.headers["X-Scan-Token"], stop=True
            ).status_code,
            204,
        )
        self.assertEqual(self.call.call_args.args, ("DELETE", "/eSCL/ScanJobs/abc-123"))
        self.assertEqual(self.call.call_args.kwargs, {"retry": True})
