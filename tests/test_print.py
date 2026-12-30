import unittest
from unittest.mock import patch

from support import ServiceTest, gateway


class PrintTest(ServiceTest):
    def upload(self):
        res = self.post("upload", headers={**self.header, "Ext": "pdf"}, data=self.pdf)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json["count"], 1)
        return dict(
            key=res.json["key"],
            pages=[0],
            index=0,
            nup=1,
            paper="A4",
            orient="auto",
            quality="fine",
            copies=1,
            sides="two-sided-long-edge",
        )

    def test_scope(self):
        self.assertEqual(self.post("upload", data=self.pdf).status_code, 403)
        self.assertEqual(
            self.post(
                "upload",
                headers={**self.header, "Origin": "https://example.org"},
                data=self.pdf,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/status",
                base_url=self.base,
                environ_base={"REMOTE_ADDR": "198.51.100.1"},
            ).status_code,
            403,
        )

    @patch("dongting.printer.command")
    def test_preview_and_submit(self, command):
        command.side_effect = [
            {"printer-state": [3], "printer-is-accepting-jobs": [1]},
            {},
            {"job-id": [100]},
            {"job-state": [9]},
        ]
        opts = self.upload()
        self.assertTrue(
            self.send("preview", **opts, actual=True).data.startswith(b"\x89PNG")
        )
        self.assertEqual(self.send("print", **{**opts, "pages": [1]}).status_code, 400)
        self.assertEqual(self.send("print", **{**opts, "paper": "A5"}).status_code, 400)
        for _ in range(2):
            self.assertEqual(self.send("print", **opts).json, {"job": 100})
        self.assertFalse(gateway.docs[opts["key"]]["data"])
        self.assertEqual(self.send("job", **opts).json["state"], 9)
        self.assertEqual([c.args[0] for c in command.call_args_list], [11, 4, 2, 9])
        _, attr, pdf = command.call_args_list[2].args
        self.assertIn(b"two-sided-long-edge", attr)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertIs(command.call_args_list[2].kwargs.get("retry"), False)

    @patch("dongting.printer.command")
    def test_lost_ack(self, command):
        command.side_effect = [
            {"printer-state": [3], "printer-is-accepting-jobs": [1]},
            {},
            TimeoutError(),
        ]
        opts = self.upload()
        self.assertEqual(self.send("print", **opts).status_code, 502)
        self.assertEqual(self.send("print", **opts).status_code, 409)
        self.assertEqual(command.call_count, 3)
        self.assertIs(command.call_args_list[2].kwargs.get("retry"), False)

    def test_discard(self):
        opts = self.upload()
        self.assertEqual(self.send("discard", **opts).status_code, 200)
        self.assertEqual(self.send("preview", **opts).status_code, 410)


if __name__ == "__main__":
    unittest.main()
