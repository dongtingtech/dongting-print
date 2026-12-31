import assert from "node:assert/strict";
import test from "node:test";

import {
  extension,
  facesFor,
  parsePages,
  planGroups,
  selectPages,
  sheetsFor,
} from "../src/dongting/static/plan.js";

const formats = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  jpg: "image/jpeg",
  png: "image/png",
  heic: "image/heic",
};
const limits = { maxImages: 10, maxMb: 200 };
const file = (name, type = "", size = 1024) => ({ name, type, size });

test("extension uses the suffix first and falls back to the MIME type", () => {
  assert.equal(extension(file("合同.PDF"), formats), "pdf");
  assert.equal(extension(file("scan", "image/jpeg"), formats), "jpg");
  assert.equal(extension(file("photo", "image/HEIC"), formats), "heic");
  assert.equal(extension(file("archive.zip", "application/zip"), formats), null);
  assert.equal(extension(file("scan", ""), formats), null);
});

test("planGroups keeps documents separate and groups adjacent images", () => {
  const groups = planGroups(
    [
      file("a.pdf"),
      file("b.docx"),
      file("1.jpg", "image/jpeg"),
      file("2.png", "image/png"),
      file("c.pdf"),
      file("3.heic", "image/heic"),
    ],
    formats,
    limits,
  );
  assert.deepEqual(
    groups.map((group) => [group.kind, group.files.map((item) => item.ext)]),
    [
      ["document", ["pdf"]],
      ["document", ["docx"]],
      ["photos", ["jpg", "png"]],
      ["document", ["pdf"]],
      ["photos", ["heic"]],
    ],
  );
  assert.equal(groups[2].name, "2 张图片");
  assert.equal(groups[2].size, 2048);
  assert.equal(groups[0].name, "a.pdf");
});

test("planGroups rejects unsupported, empty and oversized selections", () => {
  assert.throws(() => planGroups([file("a.zip")], formats, limits), /格式不支持/);
  assert.throws(() => planGroups([file("a.pdf", "", 0)], formats, limits), /非空/);
  assert.throws(
    () => planGroups([file("a.pdf", "", 201 * 1024 ** 2)], formats, limits),
    /不能超过 200 MB/,
  );
  assert.throws(
    () =>
      planGroups(
        Array.from({ length: 11 }, (_, i) => file(`${i}.jpg`, "image/jpeg")),
        formats,
        limits,
      ),
    /最多选择 10 张图片/,
  );
  assert.throws(
    () =>
      planGroups(
        [
          file("1.jpg", "image/jpeg", 120 * 1024 ** 2),
          file("2.jpg", "image/jpeg", 120 * 1024 ** 2),
        ],
        formats,
        limits,
      ),
    /图片合计不能超过 200 MB/,
  );
});

test("parsePages accepts Chinese commas, ranges and keeps first occurrence order", () => {
  assert.deepEqual(parsePages("", 8), []);
  assert.deepEqual(parsePages("  ", 8), []);
  assert.deepEqual(parsePages("1-3, 5，8", 8), [0, 1, 2, 4, 7]);
  assert.deepEqual(parsePages("3, 1, 3", 4), [2, 0]);
  assert.deepEqual(parsePages("2-2", 4), [1]);
  assert.throws(() => parsePages("1-", 4), /请输入页码/);
  assert.throws(() => parsePages("0", 4), /1 至 4/);
  assert.throws(() => parsePages("4-2", 4), /从小到大/);
  assert.throws(() => parsePages("1-5", 4), /1 至 4/);
});

test("selectPages honours the global range for each document", () => {
  assert.deepEqual(selectPages({ range: "all", count: 3 }), [0, 1, 2]);
  assert.deepEqual(selectPages({ range: "odd", count: 5 }), [0, 2, 4]);
  assert.deepEqual(selectPages({ range: "even", count: 5 }), [1, 3]);
  assert.deepEqual(
    selectPages({ range: "custom", count: 5, custom: "2-3" }),
    [1, 2],
  );
  assert.deepEqual(selectPages({ range: "custom", count: 5, custom: "" }), [
    0, 1, 2, 3, 4,
  ]);
  assert.throws(
    () => selectPages({ range: "even", count: 1, name: "a.pdf" }),
    /「a\.pdf」没有偶数页/,
  );
  assert.throws(
    () => selectPages({ range: "custom", count: 2, custom: "3", name: "c.pdf" }),
    /「c\.pdf」请按从小到大/,
  );
  assert.deepEqual(selectPages({ range: "odd", count: 2 }), [0]);
});

test("face and sheet estimates follow n-up and duplex settings", () => {
  assert.equal(facesFor(5, 1), 5);
  assert.equal(facesFor(5, 2), 3);
  assert.equal(facesFor(5, 4), 2);
  assert.equal(sheetsFor(5, "one-sided", 1), 5);
  assert.equal(sheetsFor(5, "two-sided-long-edge", 1), 3);
  assert.equal(sheetsFor(5, "two-sided-long-edge", 2), 6);
});
