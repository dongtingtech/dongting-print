import { jpegInfo, pdfBlob } from "./pdf.mjs";

const el = (id) => document.getElementById(id);
let caps,
  pages = [],
  selected = 0,
  pdfURL,
  scanning = false,
  stop = false;
const maxPages = 50,
  maxBytes = 180 * 1024 * 1024;
const totalSize = () => pages.reduce((sum, p) => sum + p.blob.size, 0);

function switchTab(scan) {
  el("printPanel").hidden = el("printNotice").hidden = scan;
  el("scanPanel").hidden = el("scanNotice").hidden = !scan;
  el("scanTab").setAttribute("aria-pressed", String(scan));
  el("printTab").setAttribute("aria-pressed", String(!scan));
  if (scan && !caps) configure();
}
function message(text = "") {
  el("scanError").textContent = text;
  el("scanError").hidden = !text;
}
async function configure() {
  try {
    const response = await fetch("/api/scan");
    if (!response.ok) throw Error();
    caps = await response.json();
    el("pinRow").hidden = !caps.pin;
    message();
    setSource();
    update();
  } catch {
    message("无法获取扫描设置，请检查网络后重新打开扫描页");
  }
}
function setSource() {
  const src = el("source").value;
  const feeder = src === "Feeder";
  const dpi = +el("dpi").value,
    size = el("scanSize").value;
  const choices = caps.resolutions[src];
  el("dpi").replaceChildren(...choices.map((d) => new Option(d + " dpi", d)));
  el("dpi").value = choices.includes(dpi) ? dpi : 300;
  const sizes = caps.sizes.filter((s) => feeder || s !== "Legal");
  el("scanSize").replaceChildren(...sizes.map((s) => new Option(s, s)));
  el("scanSize").value = sizes.includes(size) ? size : "A4";
  el("placement").textContent = feeder
    ? "将原稿正面朝上放入进纸器，调整导纸板。"
    : "将原稿正面朝下，对齐玻璃面板的标记后盖好上盖。";
  help();
}
function help() {
  el("scanHelp").textContent =
    el("source").value === "Feeder"
      ? "正面朝上，自动逐页扫描单面原稿。每组最多 50 页，可随时在本页完成后停止。"
      : (+el("dpi").value >= 600
          ? "高分辨率占用较多内存，手机建议选用 300 dpi。"
          : "原稿正面朝下，每次扫描一页。") + "换页后可继续扫描，合并成一份 PDF。";
}
function update() {
  const page = pages[selected];
  el("scanOptions").disabled = scanning || !caps;
  el("scanStart").disabled =
    scanning || !caps || pages.length >= maxPages || totalSize() >= maxBytes;
  el("scanStart").querySelector("span").textContent = scanning
    ? "正在扫描…"
    : pages.length
      ? "继续扫描"
      : "开始扫描";
  el("scanStop").hidden = !scanning || el("source").value === "Platen";
  el("scanStop").disabled = stop;
  el("deletePage").disabled = el("clearScans").disabled = scanning || !pages.length;
  el("scanEmpty").hidden = !!page;
  el("scanPages").hidden = !page;
  el("scanTitle").textContent = scanning ? "正在扫描…" : "放置原稿";
  if (!page) {
    el("scanImage").removeAttribute("src");
    el("downloadImage").removeAttribute("href");
    el("downloadPdf").removeAttribute("href");
    return;
  }
  el("scanImage").src = page.url;
  el("scanMeta").textContent =
    page.width +
    " × " +
    page.height +
    " · " +
    page.dpi +
    " dpi · " +
    (page.channels === 1 ? "灰度" : "彩色");
  el("pageNumber").textContent = "第 " + (selected + 1) + " / " + pages.length + " 页";
  el("scanPrev").disabled = selected === 0;
  el("scanNext").disabled = selected === pages.length - 1;
  const image = el("downloadImage"),
    pdf = el("downloadPdf");
  image.href = page.url;
  const name = "东亭扫描-" + pages[0].stamp;
  image.download = name + "-" + (selected + 1) + ".jpg";
  pdf.download = name + ".pdf";
  pdf.href = pdfURL;
  pdf.querySelector("span").textContent = "下载 PDF · " + pages.length + " 页";
}
function rebuild() {
  if (pdfURL) URL.revokeObjectURL(pdfURL);
  pdfURL = pages.length ? URL.createObjectURL(pdfBlob(pages)) : null;
  update();
}
async function readPage(spec) {
  const res = await fetch("/api/scan", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Dongting": "1",
      "X-Scan-Pin": el("pin").value,
    },
    body: JSON.stringify(spec),
  });
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw Error(error.error || "扫描失败，请检查设备");
  }
  return res;
}
async function scan() {
  if (scanning || !caps) return;
  const config = {
    source: el("source").value,
    mode: el("scanMode").value,
    dpi: +el("dpi").value,
    size: el("scanSize").value,
  };
  let token = null;
  scanning = true;
  stop = false;
  message();
  update();
  try {
    do {
      el("scanStatus").textContent = "正在读取第 " + (pages.length + 1) + " 页，请勿刷新";
      const res = await readPage(token ? { token } : config);
      token = res.headers.get("X-Scan-Token");
      if (res.status === 204) break;
      const blob = await res.blob();
      const info = await jpegInfo(blob);
      const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
      pages.push({ ...info, blob, dpi: config.dpi, stamp, url: URL.createObjectURL(blob) });
      selected = pages.length - 1;
      rebuild();
      if (pages.length >= maxPages || totalSize() >= maxBytes) {
        message("已达到本组容量，请先下载文件，再清空并继续。");
        break;
      }
    } while (token && !stop);
  } catch (e) {
    message(e instanceof TypeError ? "连接中断，请检查设备后重试" : e.message);
  } finally {
    if (token) await readPage({ token, stop: true }).catch(() => {});
    el("scanStatus").textContent = "";
    scanning = false;
    update();
    if (pages.length && !el("scanPanel").hidden && window.innerWidth <= 760)
      el("scanPages").scrollIntoView({ block: "start" });
  }
}
el("scanTab").onclick = () => {
  if (location.hash === "#scan") switchTab(true);
  else location.hash = "scan";
};
el("printTab").onclick = () => {
  location.hash = "printing";
};
window.addEventListener("hashchange", () => switchTab(location.hash === "#scan"));
el("source").onchange = () => {
  message();
  setSource();
};
el("dpi").onchange = help;
el("scanStart").onclick = scan;
el("scanStop").onclick = () => {
  stop = true;
  update();
};
el("scanPrev").onclick = () => {
  selected--;
  update();
};
el("scanNext").onclick = () => {
  selected++;
  update();
};
el("scanZoom").onclick = el("scanImage").onclick = () => {
  el("viewer").querySelector("img").src = pages[selected].url;
  el("viewer").showModal();
};
el("viewer").onclose = () => el("viewer").querySelector("img").removeAttribute("src");
el("deletePage").onclick = () => {
  if (pages.length === 1) return el("erase").showModal();
  URL.revokeObjectURL(pages.splice(selected, 1)[0].url);
  selected = Math.min(selected, pages.length - 1);
  message();
  rebuild();
};
el("clearScans").onclick = () => el("erase").showModal();
el("eraseYes").onclick = () => {
  pages.forEach((p) => URL.revokeObjectURL(p.url));
  pages = [];
  selected = 0;
  el("erase").close();
  message();
  rebuild();
};
switchTab(location.hash === "#scan");
update();
