"use strict";

export function extension(file, formats) {
  const name = file.name || "";
  const dot = name.lastIndexOf(".");
  if (dot >= 0) {
    const ext = name.slice(dot + 1).toLowerCase();
    if (Object.prototype.hasOwnProperty.call(formats, ext)) return ext;
  }
  // Android content providers can return a display name without a suffix.
  const type = (file.type || "").toLowerCase();
  return Object.keys(formats).find((ext) => formats[ext] === type) || null;
}

export function planGroups(files, formats, { maxImages, maxMb }) {
  const groups = [];
  for (const file of files) {
    if (!file.size) throw Error("请选择非空文件");
    const ext = extension(file, formats);
    if (!ext) {
      const name = file.name ? "「" + file.name + "」" : "该文件";
      throw Error(name + "格式不支持，请先导出为 PDF 或 JPG");
    }
    const image = formats[ext].startsWith("image/");
    const last = groups[groups.length - 1];
    if (image && last?.kind === "photos") last.files.push({ file, ext });
    else if (image) groups.push({ kind: "photos", files: [{ file, ext }] });
    else groups.push({ kind: "document", files: [{ file, ext }] });
  }
  const limit = maxMb * 1024 ** 2;
  for (const group of groups) {
    const size = group.files.reduce((sum, item) => sum + item.file.size, 0);
    if (group.kind === "photos") {
      if (group.files.length > maxImages) {
        throw Error("每次最多选择 " + maxImages + " 张图片");
      }
      if (size > limit) throw Error("图片合计不能超过 " + maxMb + " MB");
      group.name = group.files.length + " 张图片";
    } else {
      if (size > limit) throw Error("单次上传不能超过 " + maxMb + " MB");
      group.name = group.files[0].file.name || "未命名文档";
    }
    group.size = size;
  }
  return groups;
}

export function parsePages(text, count) {
  const result = [];
  const seen = new Set();
  const value = (text || "").trim();
  if (!value) return result;
  for (const pair of value.replace(/，/g, ",").split(",")) {
    const match = pair.trim().match(/^(\d+)(?:\s*[-–]\s*(\d+))?$/);
    if (!match) throw Error("请输入页码，例如 1-3, 5");
    const a = +match[1];
    const b = +(match[2] || a);
    if (!a || a > b || b > count) {
      throw Error("请按从小到大填写区间，页码为 1 至 " + count);
    }
    for (let page = a; page <= b; page++) {
      if (!seen.has(page - 1)) {
        seen.add(page - 1);
        result.push(page - 1);
      }
    }
  }
  return result;
}

export function selectPages({ range, count, custom = "", name = "" }) {
  const all = Array.from({ length: count }, (_, index) => index);
  if (range === "all") return all;
  if (range === "odd" || range === "even") {
    const result = all.filter((index) => index % 2 === (range === "odd" ? 0 : 1));
    if (!result.length) {
      const prefix = name ? "「" + name + "」" : "当前文件";
      throw Error(prefix + "没有" + (range === "odd" ? "奇" : "偶") + "数页");
    }
    return result;
  }
  if (range === "custom") {
    let pages;
    try {
      pages = parsePages(custom, count);
    } catch (error) {
      throw Error((name ? "「" + name + "」" : "") + error.message);
    }
    return pages.length ? pages : all;
  }
  throw Error("页码范围无效");
}

export function facesFor(pages, nup) {
  return Math.ceil(pages / nup);
}

export function sheetsFor(faces, sides, copies) {
  return Math.ceil(faces / (sides === "one-sided" ? 1 : 2)) * copies;
}
