import test from "node:test";
import assert from "node:assert/strict";
import { jpegInfo, pdfBlob } from "../src/dongting/static/pdf.mjs";
test("JPEG SOF and page tree with byte-accurate cross-reference table", async () => {
  const blob = new Blob([
    Uint8Array.from([
      255, 216, 255, 192, 0, 11, 8, 0, 50, 0, 100, 1, 1, 17, 0, 255, 217,
    ]),
  ]);
  const info = await jpegInfo(blob);
  assert.deepEqual(info, { width: 100, height: 50, channels: 1 });
  const page = { ...info, blob, dpi: 100 };
  const data = Buffer.from(await pdfBlob([page, page]).arrayBuffer()).toString(
    "latin1",
  );
  assert.ok(data.includes("/Count 2"));
  assert.ok(data.includes("/MediaBox [0 0 72.000 36.000]"));
  const start = Number(data.match(/startxref\n(\d+)/)[1]);
  const lines = data.slice(start).split("\n");
  assert.equal(lines[0], "xref");
  for (let i = 1; i <= 8; i++)
    assert.ok(
      data.slice(Number(lines[i + 2].slice(0, 10))).startsWith(i + " 0 obj"),
    );
  await assert.rejects(jpegInfo(new Blob(["invalid"])));
});
