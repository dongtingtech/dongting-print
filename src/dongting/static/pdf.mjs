// Keep the scanner's compressed pixels. No canvas re-encoding or second upload.
export async function jpegInfo(blob) {
  const view = new DataView(await blob.slice(0, 1048576).arrayBuffer());
  if (view.byteLength < 4 || view.getUint16(0) !== 0xffd8) throw Error("没有收到有效的 JPEG");
  let i = 2;
  while (i + 9 < view.byteLength && view.getUint8(i) === 255) {
    while (i < view.byteLength && view.getUint8(i) === 255) i++;
    const marker = view.getUint8(i++);
    const size = view.getUint16(i);
    if ([192, 193, 194].includes(marker)) {
      const height = view.getUint16(i + 3),
        width = view.getUint16(i + 5),
        channels = view.getUint8(i + 7);
      if (height && width && [1, 3].includes(channels) && view.getUint8(i + 2) === 8)
        return { width, height, channels };
      break;
    }
    if (size < 2 || marker === 218) break;
    i += size;
  }
  throw Error("无法识别扫描图像的尺寸或色彩");
}

export function pdfBlob(pages) {
  // All structural strings are ASCII so their character counts equal byte offsets.
  const parts = [],
    offsets = [0];
  let position = 0;
  function add(part) {
    parts.push(part);
    position += typeof part === "string" ? part.length : part.size;
  }
  function object(id, header, stream = null) {
    offsets[id] = position;
    add(id + " 0 obj\n<< " + header + " >>\n");
    if (stream !== null) {
      add("stream\n");
      add(stream);
      add("\nendstream\n");
    }
    add("endobj\n");
  }
  add("%PDF-1.4\n");
  object(1, "/Type /Catalog /Pages 2 0 R");
  object(
    2,
    "/Type /Pages /Count " +
      pages.length +
      " /Kids [" +
      pages.map((_, i) => 3 + i * 3 + " 0 R").join(" ") +
      "]",
  );
  pages.forEach(({ width, height, blob, channels, dpi }, i) => {
    const id = 3 + i * 3,
      w = ((width * 72) / dpi).toFixed(3),
      h = ((height * 72) / dpi).toFixed(3);
    const content = "q " + w + " 0 0 " + h + " 0 0 cm /Scan Do Q";
    object(
      id,
      "/Type /Page /Parent 2 0 R /MediaBox [0 0 " +
        w +
        " " +
        h +
        "] /Resources << /XObject << /Scan " +
        (id + 1) +
        " 0 R >> >> /Contents " +
        (id + 2) +
        " 0 R",
    );
    object(
      id + 1,
      "/Type /XObject /Subtype /Image /Width " +
        width +
        " /Height " +
        height +
        " /BitsPerComponent 8 /ColorSpace /Device" +
        (channels === 1 ? "Gray" : "RGB") +
        " /Filter /DCTDecode /Length " +
        blob.size,
      blob,
    );
    object(id + 2, "/Length " + content.length, content);
  });
  const xref = position;
  add("xref\n0 " + offsets.length + "\n0000000000 65535 f \n");
  for (const offset of offsets.slice(1)) add(String(offset).padStart(10, "0") + " 00000 n \n");
  add("trailer\n<< /Root 1 0 R /Size " + offsets.length + " >>\nstartxref\n" + xref + "\n%%EOF\n");
  return new Blob(parts, { type: "application/pdf" });
}
