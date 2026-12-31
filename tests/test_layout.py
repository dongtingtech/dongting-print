import io
import json
from unittest.mock import patch

from support import ServiceTest, make_pdf, page_shades, png_gray, renderer


class LayoutTest(ServiceTest):
    def layout(self, settings, *documents, fields=None):
        data = {"settings": json.dumps(settings)}
        if fields:
            data.update(fields)
        data["doc"] = [
            (io.BytesIO(document), f"{index}.pdf")
            for index, document in enumerate(documents)
        ]
        return renderer.app.test_client().post(
            "/layout", data=data, content_type="multipart/form-data"
        )

    def test_multipart_layout_orders_pages_across_documents(self):
        response = self.layout(
            {
                "paper": "A4",
                "nup": 1,
                "orient": "auto",
                "docs": [{"pages": [1, 0]}, {"pages": [0]}],
            },
            make_pdf(0.1, 0.4),
            make_pdf(0.7, 0.9),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        output = page_shades(response.data)
        self.assertEqual(len(output), 3)
        for actual, shade in zip(output, (0.4, 0.1, 0.7)):
            self.assertAlmostEqual(actual, shade * 255, delta=3)

    def test_preview_renders_requested_face(self):
        response = self.layout(
            {
                "paper": "A4",
                "nup": 2,
                "orient": "auto",
                "index": 0,
                "docs": [{"pages": [0]}, {"pages": [0]}],
            },
            make_pdf(0.1),
            make_pdf(0.9),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "image/png")
        self.assertAlmostEqual(png_gray(response.data, 0.25), 0.1 * 255, delta=8)
        self.assertAlmostEqual(png_gray(response.data, 0.75), 0.9 * 255, delta=8)

    def test_invalid_multipart_requests_are_rejected(self):
        settings = {
            "paper": "A4",
            "nup": 1,
            "orient": "auto",
            "docs": [{"pages": [0]}],
        }
        cases = [
            (
                {**settings, "docs": [{"pages": [1]}]},
                [make_pdf(0.5)],
                "页码无效",
            ),
            (
                {**settings, "docs": [{"pages": [0]}, {"pages": [0]}]},
                [make_pdf(0.5)],
                "排版参数无效",
            ),
            (
                {**settings, "docs": [{"pages": [0]}] * 6},
                [make_pdf(0.5)] * 6,
                "排版参数无效",
            ),
            ({**settings, "docs": [{"pages": "0"}]}, [make_pdf(0.5)], "排版参数无效"),
            (
                {**settings, "docs": [{"pages": [0]}], "index": 1},
                [make_pdf(0.5)],
                "预览页码无效",
            ),
        ]
        for spec, documents, message in cases:
            response = self.layout(spec, *documents)
            self.assertEqual(response.status_code, 422, (spec, response.data))
            self.assertIn(message, response.get_data(as_text=True))

        extra = self.layout(settings, make_pdf(0.5), fields={"other": "1"})
        self.assertEqual(extra.status_code, 422)
        self.assertIn("排版请求无效", extra.get_data(as_text=True))

        empty = self.layout(settings)
        self.assertEqual(empty.status_code, 422)
        self.assertIn("排版请求无效", empty.get_data(as_text=True))

        broken = renderer.app.test_client().post(
            "/layout",
            data={
                "settings": "{not json",
                "doc": [(io.BytesIO(make_pdf(0.5)), "0.pdf")],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(broken.status_code, 422)
        self.assertIn("排版参数无效", broken.get_data(as_text=True))

        bad_pdf = self.layout(settings, b"not a pdf")
        self.assertEqual(bad_pdf.status_code, 422)
        self.assertIn("排版失败", bad_pdf.get_data(as_text=True))

    def test_legacy_single_raw_layout_is_still_accepted(self):
        response = renderer.app.test_client().post(
            "/layout",
            data=make_pdf(0.2, 0.8),
            headers={
                "Settings": json.dumps(
                    {"paper": "A4", "nup": 1, "orient": "auto", "pages": [1, 0]}
                )
            },
        )
        self.assertEqual(response.status_code, 200)
        output = page_shades(response.data)
        self.assertEqual(len(output), 2)
        for actual, shade in zip(output, (0.8, 0.2)):
            self.assertAlmostEqual(actual, shade * 255, delta=3)

    def test_printer_output_limit_is_enforced(self):
        settings = {
            "paper": "A4",
            "nup": 1,
            "orient": "auto",
            "docs": [{"pages": [0]}],
        }
        with patch.object(renderer, "MAX_PRINT_BYTES", 128):
            response = self.layout(settings, make_pdf(0.5))
        self.assertEqual(response.status_code, 422)
        self.assertIn("75 MB", response.get_data(as_text=True))

    def test_convert_rejects_oversized_request(self):
        with patch.object(renderer, "MAX_REQUEST_BYTES", 32):
            response = renderer.app.test_client().post(
                "/convert",
                data=make_pdf(0.5),
                headers={"Ext": "pdf"},
            )
        self.assertEqual(response.status_code, 413)
        self.assertIn("200 MB", response.get_data(as_text=True))


if __name__ == "__main__":
    import unittest

    unittest.main()
