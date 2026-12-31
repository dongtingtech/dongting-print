"use strict";
import {
  extension,
  facesFor,
  planGroups,
  selectPages,
  sheetsFor,
} from "./plan.js";

const $ = (id) => document.getElementById(id);
const icons = {
  scanner: "M3 14h18v6H3zM3 11l16-7 1 3M16 17h2",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  photo: "M3 4h18v16H3zM3 16l5-5 4 4 3-3 6 6M16 8h1",
  qr: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h2v3h5m-7 3v1m6-7h1m-2 6v1",
  printer: "M6 9V3h12v6M6 18H3v-7q0-2 2-2h14q2 0 2 2v7h-3M6 14h12v7H6zM17 11.5h1",
  plus: "M5 12h14M12 5v14",
  minus: "M5 12h14",
  close: "M6 6l12 12M18 6 6 18",
  left: "m15 5-7 7 7 7",
  right: "m9 5 7 7-7 7",
  down: "m6 9 6 6 6-6",
  up: "m6 15 6-6 6 6",
  reset: "M4 4v6h6M4 10a8.4 8.4 0 1 1 1 7",
  file: "M5 3h9l5 5v13H5zM14 3v6h5M9 13h6M9 17h4",
  single: "M5 2.5h10l4 4v15H5zM15 3v4h4M9 11h6M9 15h4",
  long: "M7 3h13v18H7zM4 6H2v12h2M10 7v10M14 9h3M14 13h3",
  short: "M5 7h14v15H5zM7 4V2h10v2M8 10h8M9 14h6M9 17h4",
  tune: "M3 7h3m4 0h11M3 17h11m4 0h3M6 5h4v4H6zM14 15h4v4h-4z",
  check: "m4 12 5 5L20 6",
  zoom: "M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM16 16l6 6M7 10h6m-3-3v6",
  shield: "M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM8 12l3 3 5-6",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
  chat: "M4 5h16v11H9l-5 4zM8 9h8M8 12h5",
};
const svg = (name) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' +
  icons[name] +
  '"/></svg>';
document.querySelectorAll("[data-i]").forEach((el) => (el.innerHTML = svg(el.dataset.i)));
function icon(name) {
  const el = document.createElement("i");
  el.setAttribute("aria-hidden", "true");
  el.innerHTML = svg(name);
  return el;
}

const { formats: formatJSON, maxMb, maxImages, maxDocs } = $("drop").dataset;
const formats = JSON.parse(formatJSON);
const maxMbCount = +maxMb;
const maxImagesCount = +maxImages;
const maxDocsCount = +maxDocs;
const sizeError = `单次上传不能超过 ${maxMbCount} MB`;
const documentPickers = document.querySelectorAll('[data-picker="document"]');
const documentTypes = documentPickers[0].accept;
const wechat = /MicroMessenger/i.test(navigator.userAgent);
const sideButtons = [...$("sides").children];
const submitbar = document.querySelector(".submitbar");
const show = (id, yes = true) => ($(id).hidden = !yes);

let duplexPapers = ["A4", "Letter", "Legal", "Foolscap"];
let items = [];
let job = null;
let device = {};
let index = 0;
let previewToken = 0;
let previewOK = false;
let printing = false;
let uploading = false;
let timer;
let toastTimer;
let jobTimer;
let previewURL;

function toast(message) {
  $("toast").textContent = message;
  show("toast");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => show("toast", false), 5200);
}
async function api(action, spec, file) {
  const opt = spec
    ? {
        method: "POST",
        headers: {
          "X-Dongting": "1",
          ...(spec.ext ? { Ext: spec.ext } : {}),
          ...(!file ? { "Content-Type": "application/json" } : {}),
        },
        body: file || JSON.stringify(spec),
      }
    : {};
  let res;
  try {
    res = await fetch("/api/" + action, opt);
  } catch {
    throw Error("网络连接中断，请检查内网连接");
  }
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw Error(
      error.error || (res.status === 413 ? sizeError : "服务暂不可用，请稍后重试"),
    );
  }
  return action === "preview" ? res.blob() : res.json();
}
async function status() {
  try {
    device = await api("status");
  } catch {
    device = { label: "无法连接" };
  }
  $("state").textContent = device.label;
  $("state").classList.toggle("warn", !device.ready);
  $("tray").textContent = device.media ? " · " + device.media : "";
  ["toner", "drum"].forEach((id, i) => {
    const n = device.levels?.[i];
    $(id).textContent = n >= 0 ? n + "%" : "—";
  });
  $("level").value = Math.max(0, device.levels?.[0] || 0);
  $("queue").textContent = device.queue ?? "—";
  update();
}
function setSide(btn) {
  for (const b of sideButtons) b.setAttribute("aria-pressed", String(btn === b));
}
const currentSide = () =>
  sideButtons.find((b) => b.getAttribute("aria-pressed") === "true").dataset.v;
function itemPages(item) {
  return selectPages({
    range: $("range").value,
    count: item.count,
    custom: item.custom,
    name: item.name,
  });
}
function plan() {
  const range = $("range").value;
  const entries = [];
  let total = 0;
  for (const item of items) {
    const pages = selectPages({
      range,
      count: item.count,
      custom: item.custom,
      name: item.name,
    });
    entries.push({ key: item.key, pages });
    total += pages.length;
  }
  const copies = +$("copies").value;
  if (!Number.isInteger(copies) || copies < 1 || copies > 99)
    throw Error("份数请填写 1 至 99 的整数");
  return { entries, total, copies };
}
function settings() {
  const { entries } = plan();
  return {
    items: entries,
    actual: $("scale").value === "actual" && $("nup").value === "1",
    paper: $("paper").value,
    nup: +$("nup").value,
    orient: $("orient").value,
    copies: +$("copies").value,
    sides: currentSide(),
    quality: $("quality").value,
    index,
  };
}
function itemMeta(item) {
  let chosen = null;
  try {
    chosen = itemPages(item).length;
  } catch {
    chosen = null;
  }
  const picked =
    chosen !== null && chosen !== item.count ? "（选 " + chosen + " 页）" : "";
  const size =
    item.size >= 1024 ** 2
      ? (item.size / 1024 ** 2).toFixed(2) + " MB"
      : Math.max(1, Math.round(item.size / 1024)) + " KB";
  return item.count + " 页" + picked + " · " + size;
}
function update() {
  const copies = +$("copies").value;
  $("minus").disabled = copies <= 1;
  $("plus").disabled = copies >= 99;
  const custom = $("range").value === "custom";
  const duplex = duplexPapers.includes($("paper").value);
  if (!duplex) setSide(sideButtons[0]);
  sideButtons.slice(1).forEach((b) => (b.disabled = !duplex));
  $("print").disabled = true;
  $("scale").disabled = $("nup").value !== "1";
  if ($("scale").disabled) $("scale").value = "fit";
  const has = items.length > 0;
  show("customNote", custom && has && !job && !uploading);
  $("summary").textContent = job
    ? "任务已提交"
    : uploading
      ? "正在处理文件"
      : !has
        ? "请先选择文件"
        : "请检查设置";
  submitbar.classList.toggle("active", has && !job && !uploading);
  let note = duplex ? "" : "此纸型仅提供单面打印。";
  if ($("scale").value === "actual")
    note += " 原尺寸可能裁切边缘，图片按 300 dpi 换算。";
  if (device.media && device.media !== $("paper").value)
    note += " 请先换入 " + $("paper").value + " 纸张。";
  if (has && !job && !uploading) {
    try {
      const { total, copies: count } = plan();
      const nup = +$("nup").value;
      const faces = facesFor(total, nup);
      if (index >= faces) index = 0;
      $("indicator").textContent = "第 " + (index + 1) + " / " + faces + " 面";
      $("prev").disabled = index === 0;
      $("next").disabled = index >= faces - 1;
      $("summary").textContent =
        (items.length > 1 ? "共 " + items.length + " 个文档 · " : "") +
        total +
        " 页 × " +
        count +
        " 份 · 预计 " +
        sheetsFor(faces, currentSide(), count) +
        " 张纸";
      $("print").disabled = printing || !previewOK || !device.ready;
      if (!device.ready)
        note += " 打印机" + (device.label || "连接中") + "，暂时无法打印。";
    } catch (e) {
      note = e.message;
      $("summary").textContent = "请检查设置";
      $("prev").disabled = true;
      $("next").disabled = true;
    }
  }
  show("hint", !!note);
  $("hint").textContent = note;
}
function refresh(reset = true) {
  if (reset) index = 0;
  const token = ++previewToken;
  clearTimeout(timer);
  previewOK = false;
  update();
  if (!items.length || job || uploading) return;
  show("image", false);
  show("waiting");
  show("zoom", false);
  $("previewNote").textContent = "";
  timer = setTimeout(async () => {
    try {
      const blob = await api("preview", settings());
      if (token !== previewToken) return;
      if (previewURL) URL.revokeObjectURL(previewURL);
      previewURL = URL.createObjectURL(blob);
      $("image").src = previewURL;
      await $("image").decode();
      if (token !== previewToken) return;
      show("image");
      show("zoom");
      previewOK = true;
    } catch (e) {
      if (token === previewToken) $("previewNote").textContent = e.message;
    } finally {
      if (token === previewToken) {
        show("waiting", false);
        update();
      }
    }
  }, 140);
}
function clearPreview() {
  if (previewURL) {
    URL.revokeObjectURL(previewURL);
    previewURL = null;
  }
  $("image").removeAttribute("src");
  $("viewer").querySelector("img").removeAttribute("src");
  show("image", false);
  show("zoom", false);
  show("waiting", false);
  $("previewNote").textContent = "";
}
function sync() {
  const has = items.length > 0;
  for (const el of document.querySelectorAll(".wechat-only")) el.hidden = !wechat;
  show("uploading", uploading);
  show("drop", !has && !uploading && !job);
  show("loaded", has && !uploading && !job);
  show("preview", has && !uploading && !job);
  show("receipt", !!job);
  show("wechatHelp", wechat && !uploading && !job);
  $("fileCount").textContent = items.length + " / " + maxDocsCount;
  show("addMore", items.length < maxDocsCount);
  show("limitNote", items.length >= maxDocsCount);
  submitbar.classList.toggle("active", has && !job && !uploading);
  $("loaded").classList.remove("over");
}
function renderItems() {
  const rows = items.map((item, i) => {
    const li = document.createElement("li");
    li.className = "item";
    const order = document.createElement("span");
    order.className = "order";
    order.textContent = String(i + 1);
    const main = document.createElement("div");
    main.className = "item-main";
    const name = document.createElement("b");
    name.className = "item-name";
    name.textContent = item.name;
    const meta = document.createElement("small");
    meta.className = "item-meta";
    meta.textContent = itemMeta(item);
    main.append(name, meta);
    if ($("range").value === "custom") {
      const input = document.createElement("input");
      input.className = "item-pages";
      input.type = "text";
      input.inputMode = "numeric";
      input.placeholder = "本文件页码，如 1-3, 5（留空为全部）";
      input.value = item.custom;
      input.setAttribute("aria-label", "「" + item.name + "」的页码范围");
      input.oninput = () => {
        item.custom = input.value;
        meta.textContent = itemMeta(item);
        refresh();
      };
      main.append(input);
    }
    li.append(order, icon("file"), main);
    const actions = document.createElement("div");
    actions.className = "item-actions";
    const move = (label, glyph, delta, disabled) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "item-move";
      button.title = label;
      button.setAttribute("aria-label", label + "「" + item.name + "」");
      button.disabled = disabled;
      button.append(icon(glyph));
      button.onclick = () => moveItem(i, delta);
      return button;
    };
    actions.append(
      move("上移", "up", -1, i === 0 || printing),
      move("下移", "down", 1, i === items.length - 1 || printing),
    );
    if (item.kind === "photos") {
      const label = document.createElement("label");
      label.className = "picker item-append";
      label.append("添加图片");
      const input = document.createElement("input");
      input.type = "file";
      input.accept = "image/*";
      input.multiple = true;
      input.setAttribute("aria-label", "向「" + item.name + "」添加图片");
      input.onchange = () => {
        const files = Array.from(input.files);
        input.value = "";
        if (files.length) appendPhotos(i, files);
      };
      label.append(input);
      actions.append(label);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "item-remove";
    remove.title = "移除";
    remove.setAttribute("aria-label", "移除「" + item.name + "」");
    remove.disabled = printing;
    remove.append(icon("close"));
    remove.onclick = () => removeItem(i);
    actions.append(remove);
    li.append(actions);
    return li;
  });
  $("items").replaceChildren(...rows);
}
function moveItem(i, delta) {
  if (printing || uploading) return;
  const target = i + delta;
  if (target < 0 || target >= items.length) return;
  [items[i], items[target]] = [items[target], items[i]];
  renderItems();
  refresh();
}
function removeItem(i) {
  if (printing || uploading) return;
  const [item] = items.splice(i, 1);
  if (item && !job) api("discard", { key: item.key }).catch(() => {});
  if (!items.length) {
    clearPreview();
    clearTimeout(timer);
    previewToken++;
    previewOK = false;
  }
  renderItems();
  sync();
  refresh();
}
function reset() {
  for (const item of items) item.custom = "";
  for (const id of ["range", "orient", "paper", "nup", "scale"])
    $(id).selectedIndex = 0;
  $("copies").value = "1";
  $("quality").value = "normal";
  setSide(sideButtons[0]);
  $("more").open = false;
  renderItems();
  refresh();
}
function clear() {
  if (printing) return;
  clearTimeout(jobTimer);
  clearTimeout(timer);
  previewToken++;
  previewOK = false;
  if (!job) {
    for (const item of items) api("discard", { key: item.key }).catch(() => {});
  }
  items = [];
  job = null;
  clearPreview();
  renderItems();
  sync();
  reset();
  update();
}
async function uploadGroup(group) {
  if (group.kind === "photos") {
    const body = new FormData();
    group.files.forEach((item, i) =>
      body.append("images", item.file, `${i + 1}.${item.ext}`),
    );
    return api("upload", {}, body);
  }
  const { file, ext } = group.files[0];
  return api("upload", { ext }, file);
}
async function uploadGroups(groups) {
  const added = [];
  try {
    for (let i = 0; i < groups.length; i++) {
      const group = groups[i];
      $("loadmsg").textContent =
        groups.length > 1
          ? "正在处理 " + (i + 1) + " / " + groups.length + "：" + group.name
          : group.name;
      const next = await uploadGroup(group);
      added.push({
        key: next.key,
        count: next.count,
        name: group.name,
        size: group.size,
        kind: group.kind,
        photos:
          group.kind === "photos" ? group.files.map((item) => item.file) : undefined,
        custom: "",
      });
    }
  } catch (e) {
    for (const item of added) api("discard", { key: item.key }).catch(() => {});
    throw e;
  }
  return added;
}
async function addFiles(files) {
  if (!files.length || printing || uploading) return;
  let groups;
  try {
    groups = planGroups(files, formats, {
      maxImages: maxImagesCount,
      maxMb: maxMbCount,
    });
    if (items.length + groups.length > maxDocsCount) {
      throw Error(
        "一次最多打印 " +
          maxDocsCount +
          " 个文档" +
          (items.length ? "，当前已有 " + items.length + " 个" : ""),
      );
    }
  } catch (e) {
    return toast(e.message);
  }
  uploading = true;
  clearTimeout(timer);
  previewToken++;
  previewOK = false;
  $("loadmsg").textContent = groups[0].name;
  sync();
  update();
  try {
    items.push(...(await uploadGroups(groups)));
  } catch (e) {
    toast(e.message);
  } finally {
    uploading = false;
    renderItems();
    sync();
    if (items.length) refresh();
    else update();
  }
}
async function appendPhotos(i, files) {
  if (!files.length || printing || uploading) return;
  const item = items[i];
  if (!item || item.kind !== "photos" || !item.photos) return;
  const all = [...item.photos, ...files];
  let exts;
  try {
    if (all.length > maxImagesCount)
      throw Error("每组最多选择 " + maxImagesCount + " 张图片");
    exts = all.map((file) => {
      if (!file.size) throw Error("请选择非空文件");
      const ext = extension(file, formats);
      if (!ext || !formats[ext].startsWith("image/"))
        throw Error("只能向图片组添加图片");
      return ext;
    });
    if (all.reduce((sum, file) => sum + file.size, 0) > maxMbCount * 1024 ** 2)
      throw Error("图片合计不能超过 " + maxMbCount + " MB");
  } catch (e) {
    return toast(e.message);
  }
  const size = all.reduce((sum, file) => sum + file.size, 0);
  uploading = true;
  clearTimeout(timer);
  previewToken++;
  previewOK = false;
  $("loadmsg").textContent = item.name;
  sync();
  update();
  try {
    const body = new FormData();
    all.forEach((file, n) => body.append("images", file, `${n + 1}.${exts[n]}`));
    const next = await api("upload", {}, body);
    api("discard", { key: item.key }).catch(() => {});
    item.key = next.key;
    item.count = next.count;
    item.size = size;
    item.photos = all;
    item.name = all.length + " 张图片";
    item.custom = "";
  } catch (e) {
    toast(e.message);
  } finally {
    uploading = false;
    renderItems();
    sync();
    if (items.length) refresh();
    else update();
  }
}
function bindDrop(zone) {
  zone.ondragover = () => zone.classList.add("over");
  zone.ondragleave = () => zone.classList.remove("over");
  zone.ondrop = (e) => {
    zone.classList.remove("over");
    addFiles(Array.from(e.dataTransfer.files));
  };
}
for (const event of ["dragover", "drop"])
  window.addEventListener(event, (e) => e.preventDefault());
bindDrop($("drop"));
bindDrop($("loaded"));
bindDrop($("preview"));
for (const picker of document.querySelectorAll("[data-picker]")) {
  picker.onchange = () => {
    const files = Array.from(picker.files);
    picker.value = "";
    if (!files.length) return;
    addFiles(files);
  };
}
$("allFiles").onchange = () => {
  for (const picker of documentPickers) {
    if ($("allFiles").checked) picker.removeAttribute("accept");
    else picker.accept = documentTypes;
  }
};
$("removeAll").onclick = clear;
$("reset").onclick = reset;
$("plus").onclick = () => {
  $("copies").stepUp();
  update();
};
$("minus").onclick = () => {
  $("copies").stepDown();
  update();
};
$("copies").oninput = update;
$("range").oninput = () => {
  renderItems();
  refresh();
};
for (const id of ["orient", "paper", "nup", "scale"])
  $(id).oninput = () => refresh();
sideButtons.forEach(
  (b) =>
    (b.onclick = () => {
      setSide(b);
      update();
    }),
);
$("next").onclick = () => {
  index++;
  refresh(false);
};
$("prev").onclick = () => {
  index--;
  refresh(false);
};
$("share").onclick = () => $("qr").showModal();
$("image").onclick = $("zoom").onclick = () => {
  $("viewer").querySelector("img").src = previewURL;
  $("viewer").showModal();
};
document
  .querySelectorAll("dialog .x")
  .forEach((b) => (b.onclick = () => b.closest("dialog").close()));
$("print").onclick = () => {
  let o, counts;
  try {
    o = settings();
    counts = o.items.map((entry) => entry.pages.length);
  } catch (e) {
    return toast(e.message);
  }
  const listing = items.map(
    (item, i) =>
      i +
      1 +
      ". " +
      item.name +
      "（" +
      item.count +
      " 页" +
      (counts[i] !== item.count ? "，选 " + counts[i] + " 页" : "") +
      "）",
  );
  const side = sideButtons.find((b) => b.getAttribute("aria-pressed") === "true")
    .textContent;
  $("checktext").textContent =
    (items.length > 1
      ? "包含 " + items.length + " 个文档：\n" + listing.join("\n") + "\n\n"
      : items[0].name + "\n") +
    o.paper +
    " · " +
    side +
    " · 每面 " +
    o.nup +
    " 页\n" +
    $("summary").textContent;
  $("confirm").showModal();
};
async function poll(attempt = 0) {
  if (!job) return;
  const current = job;
  try {
    let { state, done } = await api("job", { key: current.keys[0] });
    if (job !== current) return;
    const msg = {
      3: "正在排队",
      4: "任务挂起",
      5: "正在打印",
      6: "打印暂停",
      7: "已取消",
      8: "任务已中止",
      9: "打印完成",
    };
    $("result").textContent = msg[state] || "任务已提交";
    $("resulttext").textContent =
      "任务 #" +
      current.id +
      " · " +
      (state === 9
        ? "请及时取件"
        : state === 7
          ? "已停止打印"
          : state === 8
            ? "请检查设备"
            : done
              ? "已打印 " + done + " 面"
              : "已交给打印机");
    show("cancel", state >= 3 && state < 7);
    if (state >= 7) {
      status();
      return;
    }
  } catch {
    if (job !== current) return;
    $("resulttext").textContent =
      "任务 #" + current.id + " 已提交，请在设备上查看结果";
    if (attempt >= 4) {
      show("cancel", false);
      return;
    }
  }
  jobTimer = setTimeout(() => poll(attempt + 1), 2000);
}
$("go").onclick = async () => {
  $("confirm").close();
  if (printing || !items.length || job) return;
  let o;
  try {
    o = settings();
  } catch (e) {
    return toast(e.message);
  }
  printing = true;
  update();
  renderItems();
  $("print").querySelector("span").textContent = "提交中…";
  document.querySelector(".settings").inert = true;
  $("loaded").inert = true;
  $("preview").inert = true;
  try {
    const { job: jobId } = await api("print", o);
    job = { id: jobId, keys: items.map((item) => item.key) };
    for (const item of items) delete item.photos;
    clearPreview();
    $("result").textContent = "任务已提交";
    $("resulttext").textContent = "任务 #" + jobId;
    show("cancel");
    sync();
    update();
    window.scrollTo(0, 0);
    poll();
    status();
  } catch (e) {
    toast(e.message);
    status();
  } finally {
    printing = false;
    document.querySelector(".settings").inert = false;
    $("loaded").inert = false;
    $("preview").inert = false;
    $("print").querySelector("span").textContent = "开始打印";
    update();
  }
};
$("cancel").onclick = async () => {
  if (!job) return;
  try {
    await api("cancel", { key: job.keys[0] });
    toast("取消请求已发送");
  } catch (e) {
    toast(e.message);
  }
};
$("again").onclick = clear;
api("papers")
  .then(({ sizes, duplex }) => {
    const selected = $("paper").value;
    $("paper").replaceChildren(
      ...sizes.map((name) => new Option(name === "B5" ? "B5 JIS" : name, name)),
    );
    $("paper").value = selected;
    duplexPapers = duplex;
    update();
  })
  .catch(() => {});
renderItems();
sync();
update();
status();
setInterval(() => {
  if (!document.hidden) status();
}, 15000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) status();
});
