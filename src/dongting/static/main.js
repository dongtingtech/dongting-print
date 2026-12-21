"use strict";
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
};
document
  .querySelectorAll("[data-i]")
  .forEach(
    (el) =>
      (el.innerHTML =
        '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' +
        icons[el.dataset.i] +
        '"/></svg>'),
  );
let duplexPapers = ["A4", "Letter", "Legal", "Foolscap"];
let doc = null,
  device = {},
  index = 0,
  previewToken = 0,
  previewOK = false,
  printing = false,
  uploading = false,
  timer,
  toastTimer,
  jobTimer,
  previewURL;
const sideButtons = [...$("sides").children],
  submitbar = document.querySelector(".submitbar");
const show = (id, yes = true) => ($(id).hidden = !yes);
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
    throw Error(error.error || (res.status === 413 ? sizeError : "服务暂不可用，请稍后重试"));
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
function selection() {
  const all = Array.from({ length: doc.count }, (_, i) => i);
  const range = $("range").value;
  if (range === "all") return all;
  if (range === "odd" || range === "even") {
    const result = all.filter((i) => i % 2 === (range === "odd" ? 0 : 1));
    if (!result.length) throw Error("当前文件没有偶数页");
    return result;
  }
  const result = new Set();
  for (const pair of $("pages").value.replace(/，/g, ",").split(",")) {
    const m = pair.trim().match(/^(\d+)(?:\s*[-–]\s*(\d+))?$/);
    if (!m) throw Error("请输入页码，例如 1-3, 5");
    const a = +m[1],
      b = +(m[2] || a);
    if (!a || a > b || b > doc.count) throw Error("请按从小到大填写区间，页码为 1 至 " + doc.count);
    for (let p = a; p <= b; p++) result.add(p - 1);
  }
  return [...result];
}
function settings() {
  return {
    key: doc.key,
    actual: $("scale").value === "actual" && $("nup").value === "1",
    pages: selection(),
    index,
    paper: $("paper").value,
    nup: +$("nup").value,
    orient: $("orient").value,
    copies: +$("copies").value,
    sides: sideButtons.find((b) => b.getAttribute("aria-pressed") === "true").dataset.v,
    quality: $("quality").value,
  };
}
function setSide(btn) {
  for (const b of sideButtons) b.setAttribute("aria-pressed", String(btn === b));
}
function update() {
  const copies = +$("copies").value;
  $("minus").disabled = copies <= 1;
  $("plus").disabled = copies >= 99;
  show("pages", $("range").value === "custom");
  const duplex = duplexPapers.includes($("paper").value);
  if (!duplex) setSide(sideButtons[0]);
  sideButtons.slice(1).forEach((b) => (b.disabled = !duplex));
  $("print").disabled = true;
  $("summary").textContent = doc?.job ? "任务已提交" : uploading ? "正在处理文件" : "请先选择文件";
  submitbar.classList.toggle("active", !!doc && !doc.job && !uploading);
  $("scale").disabled = $("nup").value !== "1";
  if ($("scale").disabled) $("scale").value = "fit";
  let note = duplex ? "" : "此纸型仅提供单面打印。";
  if ($("scale").value === "actual") note += " 原尺寸可能裁切边缘，图片按 300 dpi 换算。";
  if (device.media && device.media !== $("paper").value)
    note += " 请先换入 " + $("paper").value + " 纸张。";
  if (doc && !doc.job && !uploading) {
    try {
      const o = settings(),
        faces = Math.ceil(o.pages.length / o.nup);
      if (!Number.isInteger(copies) || copies < 1 || copies > 99)
        throw Error("份数请填写 1 至 99 的整数");
      const total = Math.ceil(faces / (o.sides === "one-sided" ? 1 : 2)) * copies;
      $("indicator").textContent = "第 " + (index + 1) + " / " + faces + " 面";
      $("prev").disabled = index === 0;
      $("next").disabled = index >= faces - 1;
      $("summary").textContent =
        o.pages.length + " 页 × " + copies + " 份 · 预计 " + total + " 张纸";
      $("print").disabled = printing || !previewOK || !device.ready;
      if (!device.ready) note += " 打印机" + (device.label || "连接中") + "，暂时无法打印。";
    } catch (e) {
      note = e.message;
      $("summary").textContent = "请检查设置";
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
  if (!doc || doc.job) return;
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
function reset() {
  for (const id of ["range", "orient", "paper", "nup", "scale"]) $(id).selectedIndex = 0;
  $("copies").value = "1";
  $("pages").value = "";
  $("quality").value = "normal";
  setSide(sideButtons[0]);
  $("more").open = false;
  refresh();
}
function clear() {
  if (printing) return;
  clearTimeout(jobTimer);
  if (doc && !doc.job) api("discard", { key: doc.key }).catch(() => {});
  doc = null;
  if (previewURL) {
    URL.revokeObjectURL(previewURL);
    previewURL = null;
  }
  $("image").removeAttribute("src");
  $("name").textContent = "";
  show("loaded", false);
  show("receipt", false);
  show("drop");
  reset();
}
const { formats: formatJSON, maxMb, maxImages } = $("drop").dataset;
const formats = JSON.parse(formatJSON);
const sizeError = `单次上传不能超过 ${maxMb} MB`;
const documentPickers = document.querySelectorAll('[data-picker="document"]');
const documentTypes = documentPickers[0].accept;
const wechat = /MicroMessenger/i.test(navigator.userAgent);
show("wechatHelp", wechat);

// Some WebViews offer only media for mixed filters. Keep photos separate,
// and let WeChat users retry documents without any native filtering.
$("allFiles").onchange = () => {
  for (const picker of documentPickers) {
    if ($("allFiles").checked) picker.removeAttribute("accept");
    else picker.accept = documentTypes;
  }
};

function extension(file) {
  const dot = file.name.lastIndexOf(".");
  if (dot >= 0) {
    const ext = file.name.slice(dot + 1).toLowerCase();
    return Object.prototype.hasOwnProperty.call(formats, ext) ? ext : null;
  }
  // Android content providers can return a display name without a suffix.
  return Object.keys(formats).find((ext) => formats[ext] === file.type.toLowerCase());
}

async function load(files, mode) {
  if (!files.length || printing || uploading) return;
  const append = mode === "append";
  if (append) files = [...doc.photos, ...files];
  if (files.length > +maxImages) return toast(`每次最多选择 ${maxImages} 张图片`);
  if (files.some((file) => !file.size)) return toast("请选择非空文件");
  const size = files.reduce((sum, file) => sum + file.size, 0);
  if (size > maxMb * 1024 ** 2) return toast(sizeError);
  const types = files.map(extension);
  if (types.some((ext) => !ext)) return toast("暂不支持此格式，请先导出为 PDF 或 JPG");
  const photos = types.every((ext) => formats[ext].startsWith("image/"));
  const multiple = files.length > 1;
  if (!photos && (multiple || mode === "photo" || append))
    return toast("请选择一个文档或一组图片，不能混合上传");
  const name = multiple ? files.length + " 张图片" : files[0].name;
  let body = files[0];
  if (multiple) {
    body = new FormData();
    files.forEach((file, i) => body.append("images", file, `${i + 1}.${types[i]}`));
  }
  uploading = true;
  update();
  show("loaded", false);
  show("drop");
  show("empty", false);
  show("uploading");
  $("loadmsg").textContent = name;
  try {
    const next = await api("upload", multiple ? {} : { ext: types[0] }, body);
    if (doc) api("discard", { key: doc.key }).catch(() => {});
    doc = next;
    if (photos && files.length < +maxImages) doc.photos = files;
    show("addPhotos", !!doc.photos);
    $("name").textContent = name;
    $("meta").textContent = doc.count + " 页 · " + (size / 1024 ** 2).toFixed(2) + " MB";
    if (append) {
      $("range").value = "all";
      refresh();
    } else reset();
  } catch (e) {
    toast(e.message);
  } finally {
    uploading = false;
    show("loaded", !!doc);
    show("drop", !doc);
    show("empty");
    show("uploading", false);
    update();
  }
}
const replaceDialog = $("replaceDialog");
$("replace").onclick = () => {
  replaceDialog.querySelector(".x").before($("wechatHelp"));
  replaceDialog.showModal();
};
replaceDialog.onclose = () => $("drop").after($("wechatHelp"));
for (const picker of document.querySelectorAll("[data-picker]")) {
  picker.onchange = () => {
    const files = Array.from(picker.files);
    picker.value = "";
    if (!files.length) return;
    if (replaceDialog.open) replaceDialog.close();
    load(files, picker.dataset.picker);
  };
}
for (const event of ["dragover", "drop"]) window.addEventListener(event, (e) => e.preventDefault());
$("drop").ondragover = () => $("drop").classList.add("over");
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => {
  $("drop").classList.remove("over");
  load(Array.from(e.dataTransfer.files));
};
$("remove").onclick = clear;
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
for (const id of ["range", "pages", "orient", "paper", "nup", "scale"])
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
  const o = settings();
  $("checktext").textContent =
    $("name").textContent +
    "\n" +
    o.paper +
    " · " +
    sideButtons.find((b) => b.getAttribute("aria-pressed") === "true").textContent +
    " · 每面 " +
    o.nup +
    " 页\n" +
    $("summary").textContent;
  $("confirm").showModal();
};
async function poll(key, attempt = 0) {
  if (doc?.key !== key) return;
  try {
    let { state, done } = await api("job", { key });
    if (doc?.key !== key) return;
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
      doc.job +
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
    if (doc?.key !== key) return;
    $("resulttext").textContent = "任务 #" + doc.job + " 已提交，请在设备上查看结果";
    if (attempt >= 4) {
      show("cancel", false);
      return;
    }
  }
  jobTimer = setTimeout(() => poll(key, attempt + 1), 2000);
}
$("go").onclick = async () => {
  $("confirm").close();
  if (printing || !doc || doc.job) return;
  const o = settings();
  printing = true;
  update();
  $("print").querySelector("span").textContent = "提交中…";
  document.querySelector(".settings").inert = true;
  $("loaded").inert = true;
  try {
    const { job } = await api("print", o);
    doc.job = job;
    delete doc.photos;
    if (previewURL) {
      URL.revokeObjectURL(previewURL);
      previewURL = null;
    }
    $("image").removeAttribute("src");
    $("viewer").querySelector("img").removeAttribute("src");
    show("loaded", false);
    show("receipt");
    show("cancel");
    $("result").textContent = "任务已提交";
    $("resulttext").textContent = "任务 #" + job;
    window.scrollTo(0, 0);
    poll(doc.key);
    status();
  } catch (e) {
    toast(e.message);
    status();
  } finally {
    printing = false;
    document.querySelector(".settings").inert = false;
    $("loaded").inert = false;
    $("print").querySelector("span").textContent = "开始打印";
    update();
  }
};
$("cancel").onclick = async () => {
  try {
    await api("cancel", { key: doc.key });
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
status();
setInterval(() => {
  if (!document.hidden) status();
}, 15000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) status();
});
