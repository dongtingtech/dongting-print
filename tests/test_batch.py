import json
import unittest
from unittest.mock import patch

from support import (
    ServiceTest,
    gateway,
    make_pdf,
    page_shades,
    png_gray,
)

READY = {"printer-state": [3], "printer-is-accepting-jobs": [1]}


class BatchTest(ServiceTest):
    def upload(self, *shades):
        data = make_pdf(*shades)
        response = self.post("upload", headers={**self.header, "Ext": "pdf"}, data=data)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.json["count"], len(shades))
        return {"key": response.json["key"], "count": len(shades)}

    def options(self, items, **extra):
        return dict(
            items=[
                dict(
                    key=item["key"],
                    pages=(
                        item["pages"] if "pages" in item else list(range(item["count"]))
                    ),
                )
                for item in items
            ],
            paper="A4",
            nup=1,
            orient="auto",
            copies=1,
            quality="normal",
            sides="one-sided",
            actual=False,
            **extra,
        )

    def assert_intact(self, *docs):
        for doc in docs:
            stored = gateway.docs[doc["key"]]
            self.assertTrue(stored["data"])
            self.assertFalse(stored["busy"])
            self.assertIsNone(stored["job"])

    @patch("dongting.printer.command")
    def test_five_documents_print_as_one_job(self, command):
        docs = [self.upload(shade) for shade in (0.05, 0.35, 0.65, 0.95, 0.45)]
        command.side_effect = [
            READY,
            {},
            {"job-id": [321]},
            *[{"job-state": [9], "job-impressions-completed": [5]}] * 5,
        ]
        response = self.send("print", **self.options(docs))
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.json, {"job": 321})
        self.assertEqual([call.args[0] for call in command.call_args_list], [11, 4, 2])
        print_call = command.call_args_list[2]
        self.assertIs(print_call.kwargs.get("retry"), False)
        self.assertIn(b"one-sided", print_call.args[1])
        output = page_shades(print_call.args[2])
        self.assertEqual(len(output), 5)
        for actual, shade in zip(output, (0.05, 0.35, 0.65, 0.95, 0.45)):
            self.assertAlmostEqual(actual, shade * 255, delta=3)
        for doc in docs:
            stored = gateway.docs[doc["key"]]
            self.assertEqual(stored["job"], 321)
            self.assertFalse(stored["data"])
            self.assertFalse(stored["busy"])
        retry = self.send("print", **self.options(docs))
        self.assertEqual(retry.json, {"job": 321})
        self.assertEqual(len(command.call_args_list), 3)
        for doc in docs:
            state = self.send("job", key=doc["key"]).json
            self.assertEqual(state, {"state": 9, "done": 5})
        self.assertEqual(len(command.call_args_list), 8)

    @patch("dongting.printer.command")
    def test_six_documents_are_rejected_before_the_printer(self, command):
        docs = [self.upload(0.1) for _ in range(6)]
        response = self.send("print", **self.options(docs))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "一次最多打印 5 个文档")
        command.assert_not_called()
        self.assert_intact(*docs)

    @patch("dongting.printer.command")
    def test_page_selection_order_and_validation(self, command):
        a = self.upload(0.1, 0.4, 0.8)
        b = self.upload(0.6, 0.9)
        docs = [a, b]
        invalid = [
            ([], 400),
            ([dict(key=a["key"], pages=[0]), dict(key=a["key"], pages=[1])], 400),
            (
                [
                    dict(key=a["key"], pages=[0]),
                    dict(key=a["key"], pages=[1]),
                    dict(key=a["key"], pages=[2]),
                    dict(key=b["key"], pages=[0]),
                    dict(key=b["key"], pages=[1]),
                    dict(key=b["key"], pages=[0]),
                ],
                400,
            ),
            ([dict(key=a["key"], pages=[])], 400),
            ([dict(key=a["key"], pages=[0, 0])], 400),
            ([dict(key=a["key"], pages=[0, 3])], 400),
            ([dict(key=a["key"], pages=["0"])], 400),
            ([dict(key=b["key"], pages=[2])], 400),
            ([dict(key="missing", pages=[0])], 410),
            ([dict(pages=[0])], 400),
            ("not-a-list", 400),
            ([dict(key=a["key"], pages="0")], 400),
        ]
        for items_value, status in invalid:
            args = self.options(docs)
            args["items"] = items_value
            response = self.send("print", **args)
            self.assertEqual(response.status_code, status, (items_value, response.json))
            command.assert_not_called()
            self.assert_intact(*docs)
        args = self.options(docs)
        del args["items"]
        self.assertEqual(self.send("print", **args).status_code, 400)
        command.assert_not_called()
        self.assert_intact(*docs)
        command.side_effect = [READY, {}, {"job-id": [44]}]
        response = self.send(
            "print",
            **self.options(
                [dict(key=b["key"], pages=[1]), dict(key=a["key"], pages=[2, 0])]
            ),
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.json, {"job": 44})
        output = page_shades(command.call_args_list[2].args[2])
        self.assertEqual(len(output), 3)
        for actual, shade in zip(output, (0.9, 0.8, 0.1)):
            self.assertAlmostEqual(actual, shade * 255, delta=3)

    @patch("dongting.printer.command")
    def test_preview_combines_faces_across_documents(self, command):
        a = self.upload(0.1, 0.5, 0.75)
        b = self.upload(0.3, 0.85)
        items = [dict(key=a["key"], pages=[2, 0]), dict(key=b["key"], pages=[1])]
        base = dict(items=items, paper="A4", orient="auto")
        first = self.send("preview", **base, nup=2, index=0)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.mimetype, "image/png")
        left, right = png_gray(first.data, 0.25), png_gray(first.data, 0.75)
        self.assertAlmostEqual(left, 0.75 * 255, delta=8)
        self.assertAlmostEqual(right, 0.1 * 255, delta=8)
        second = self.send("preview", **base, nup=2, index=1)
        self.assertEqual(second.status_code, 200)
        self.assertAlmostEqual(png_gray(second.data, 0.25), 0.85 * 255, delta=8)
        self.assertEqual(self.send("preview", **base, nup=2, index=2).status_code, 400)
        self.assertEqual(
            self.send("preview", **base, nup=2, index=1.5).status_code, 400
        )
        self.assertEqual(
            self.send(
                "preview", **{**base, "items": items}, nup=3, index=0
            ).status_code,
            400,
        )
        command.assert_not_called()
        self.assert_intact(a, b)

    def test_preview_only_sends_documents_for_the_requested_face(self):
        first = dict(pages=[0, 1])
        second = dict(pages=[0])
        plan = [(first, 2, b"source-a"), (second, 1, b"source-b")]
        spec, sources = gateway.options(
            dict(paper="A4", nup=2, orient="auto", index=0), plan, True
        )
        self.assertEqual(sources, [b"source-a"])
        self.assertEqual(json.loads(spec)["docs"], [{"pages": [0, 1]}])
        self.assertEqual(json.loads(spec)["index"], 0)
        spec, sources = gateway.options(
            dict(paper="A4", nup=2, orient="auto", index=1), plan, True
        )
        self.assertEqual(sources, [b"source-b"])
        self.assertEqual(json.loads(spec)["docs"], [{"pages": [0]}])
        spec, sources = gateway.options(
            dict(paper="A4", nup=2, orient="auto", actual=True), plan, False
        )
        self.assertEqual(sources, [b"source-a", b"source-b"])
        self.assertEqual(json.loads(spec)["docs"], [{"pages": [0, 1]}, {"pages": [0]}])
        self.assertNotIn("index", json.loads(spec))
        self.assertFalse(json.loads(spec)["actual"])

    @patch("dongting.printer.command")
    def test_lost_ack_after_batch_print_blocks_replay(self, command):
        a = self.upload(0.2)
        b = self.upload(0.6)
        command.side_effect = [READY, {}, TimeoutError()]
        response = self.send("print", **self.options([a, b]))
        self.assertEqual(response.status_code, 502)
        for doc in (a, b):
            stored = gateway.docs[doc["key"]]
            self.assertFalse(stored["data"])
            self.assertIsNone(stored["job"])
            self.assertFalse(stored["busy"])
        self.assertEqual(self.send("print", **self.options([a, b])).status_code, 409)
        self.assertEqual(len(command.call_args_list), 3)

    @patch("dongting.printer.command")
    def test_validation_failure_keeps_documents_for_retry(self, command):
        a = self.upload(0.2)
        b = self.upload(0.6)
        command.side_effect = [
            READY,
            {"unsupported": [1]},
            READY,
            {},
            {"job-id": [77]},
        ]
        response = self.send("print", **self.options([a, b]))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "打印机不支持这组参数")
        self.assert_intact(a, b)
        self.assertEqual(len(command.call_args_list), 2)
        retry = self.send("print", **self.options([a, b]))
        self.assertEqual(retry.status_code, 200, retry.get_data(as_text=True))
        self.assertEqual(retry.json, {"job": 77})
        self.assertEqual(
            [call.args[0] for call in command.call_args_list], [11, 4, 11, 4, 2]
        )

    @patch("dongting.printer.command")
    def test_mixed_job_state_is_rejected_without_partial_print(self, command):
        a = self.upload(0.2)
        b = self.upload(0.6)
        command.side_effect = [READY, {}, {"job-id": [88]}]
        self.assertEqual(self.send("print", **self.options([a, b])).json, {"job": 88})
        c = self.upload(0.9)
        command.side_effect = None
        command.reset_mock()
        response = self.send("print", **self.options([a, c]))
        self.assertEqual(response.status_code, 409)
        self.assertFalse(gateway.docs[c["key"]]["busy"])
        self.assertTrue(gateway.docs[c["key"]]["data"])
        command.assert_not_called()
        self.assertEqual(self.send("print", **self.options([a, b])).json, {"job": 88})
        command.side_effect = [READY, {}, {"job-id": [89]}]
        self.assertEqual(self.send("print", **self.options([c])).json, {"job": 89})

    @patch("dongting.printer.command")
    def test_cancel_and_query_use_the_shared_job(self, command):
        a = self.upload(0.2)
        b = self.upload(0.6)
        command.side_effect = [
            READY,
            {},
            {"job-id": [55]},
            {"job-state": [5], "job-impressions-completed": [1]},
            {"job-state": [7]},
        ]
        self.assertEqual(self.send("print", **self.options([a, b])).json, {"job": 55})
        self.assertEqual(self.send("job", key=b["key"]).json, {"state": 5, "done": 1})
        self.assertEqual(
            self.send("cancel", key=b["key"]).json, {"state": 7, "done": 0}
        )
        self.assertEqual(
            [call.args[0] for call in command.call_args_list], [11, 4, 2, 9, 8]
        )
        c = self.upload(0.7)
        self.assertEqual(self.send("job", key=c["key"]).status_code, 400)

    def test_discard_one_document_keeps_the_others(self):
        a = self.upload(0.2)
        b = self.upload(0.6)
        self.assertEqual(self.send("discard", key=a["key"]).status_code, 200)
        self.assertNotIn(a["key"], gateway.docs)
        self.assertIn(b["key"], gateway.docs)
        preview = self.send(
            "preview",
            key=b["key"],
            pages=[0],
            index=0,
            nup=1,
            orient="auto",
            paper="A4",
        )
        self.assertEqual(preview.status_code, 200)


if __name__ == "__main__":
    unittest.main()
