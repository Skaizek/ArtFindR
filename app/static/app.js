const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LAYERED = [".psd", ".psb", ".clip", ".lip", ".kra", ".ora", ".procreate", ".sai", ".sai2", ".xcf"];

// ---------------------------------------------------------------- icons (Material, inline = works offline)
const ICONS = {
  sort: "M3 18h6v-2H3v2zM3 6v2h18V6H3zm0 7h12v-2H3v2z",
  group: "M19 13H5c-1.1 0-2 .9-2 2v4c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2v-4c0-1.1-.9-2-2-2zm0-10H5c-1.1 0-2 .9-2 2v4c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2z",
  folderOff: "M20 6h-8l-2-2H7.17l2 2H20v10.83l1.71 1.71c.18-.31.29-.65.29-1.04V8c0-1.1-.9-2-2-2zM2.1 2.1.69 3.51 2.18 5C2.07 5.31 2 5.65 2 6v12c0 1.1.9 2 2 2h14.17l2.31 2.31 1.41-1.41L2.1 2.1zM4 18V6.83L15.17 18H4z",
  settings: "M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.488.488 0 0 0-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54a.484.484 0 0 0-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z",
  star: "M12 17.27 18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z",
  starOutline: "M22 9.24l-7.19-.62L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21 12 17.27 18.18 21l-1.63-7.03L22 9.24zM12 15.4l-3.76 2.27 1-4.28-3.32-2.88 4.38-.38L12 6.1l1.71 4.04 4.38.38-3.32 2.88 1 4.28L12 15.4z",
  addPhoto: "M19 7v2.99s-1.99.01-2 0V7h-3s.01-1.99 0-2h3V2h2v3h3v2h-3zm-3 4V8h-3V5H5c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2v-8h-3zM5 19l3-4 2 3 3-4 4 5H5z",
  search: "M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z",
  close: "M19 6.41 17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z",
  menu: "M3 18h18v-2H3v2zm0-5h18v-2H3v2zm0-7v2h18V6H3z",
  camera: "M12 15.2a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4zM9 2 7.17 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2h-3.17L15 2H9zm3 15c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5z",
  photos: "M22 16V4c0-1.1-.9-2-2-2H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2zm-11-4 2.03 2.71L16 11l4 5H8l3-4zM2 6v14c0 1.1.9 2 2 2h14v-2H4V6H2z",
  person: "M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z",
  storage: "M2 20h20v-4H2v4zm2-3h2v2H4v-2zM2 4v4h20V4H2zm4 3H4V5h2v2zm-4 7h20v-4H2v4zm2-3h2v2H4v-2z",
  copy: "M16 1H4c-1.1 0-2 .9-2 2v14h2V3h12V1zm3 4H8c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h11c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2zm0 16H8V7h11v14z",
  download: "M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z",
  sparkle: "M19 9l1.25-2.75L23 5l-2.75-1.25L19 1l-1.25 2.75L15 5l2.75 1.25L19 9zm-7.5.5L9 4 6.5 9.5 1 12l5.5 2.5L9 20l2.5-5.5L17 12l-5.5-2.5zM19 15l-1.25 2.75L15 19l2.75 1.25L19 23l1.25-2.75L23 19l-2.75-1.25L19 15z",
  folderAdd: "M20 6h-8l-2-2H4c-1.11 0-1.99.89-1.99 2L2 18c0 1.11.89 2 2 2h16c1.11 0 2-.89 2-2V8c0-1.11-.89-2-2-2zm-1 8h-3v3h-2v-3h-3v-2h3V9h2v3h3v2z",
  openIn: "M19 19H5V5h7V3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14c1.1 0 2-.9 2-2v-7h-2v7zM14 3v2h3.59l-9.83 9.83 1.41 1.41L19 6.41V10h2V3h-7z",
  folder: "M10 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z",
  file: "M6 2c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6H6zm7 7V3.5L18.5 9H13z",
  refresh: "M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z",
  pause: "M6 19h4V5H6v14zm8-14v14h4V5h-4z",
  play: "M8 5v14l11-7z",
  delete: "M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z",
  edit: "M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04a.996.996 0 0 0 0-1.41l-2.34-2.34a.996.996 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z",
  add: "M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z",
  check: "M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z",
  layers: "M11.99 18.54l-7.37-5.73L3 14.07l9 7 9-7-1.63-1.27-7.38 5.74zM12 16l7.36-5.73L21 9l-9-7-9 7 1.63 1.27L12 16z",
  warning: "M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z",
  tag: "M21.41 11.58l-9-9C12.05 2.22 11.55 2 11 2H4c-1.1 0-2 .9-2 2v7c0 .55.22 1.05.59 1.42l9 9c.36.36.86.58 1.41.58.55 0 1.05-.22 1.41-.59l7-7c.37-.36.59-.86.59-1.41 0-.55-.23-1.06-.59-1.42zM5.5 7C4.67 7 4 6.33 4 5.5S4.67 4 5.5 4 7 4.67 7 5.5 6.33 7 5.5 7z",
  brush: "M7 14c-1.66 0-3 1.34-3 3 0 1.31-1.16 2-2 2 .92 1.22 2.49 2 4 2 2.21 0 4-1.79 4-4 0-1.66-1.34-3-3-3zm13.71-9.37-1.34-1.34a.996.996 0 0 0-1.41 0L9 12.25 11.75 15l8.96-8.96a.996.996 0 0 0 0-1.41z",
  link: "M3.9 12c0-1.71 1.39-3.1 3.1-3.1h4V7H7c-2.76 0-5 2.24-5 5s2.24 5 5 5h4v-1.9H7c-1.71 0-3.1-1.39-3.1-3.1zM8 13h8v-2H8v2zm9-6h-4v1.9h4c1.71 0 3.1 1.39 3.1 3.1s-1.39 3.1-3.1 3.1h-4V17h4c2.76 0 5-2.24 5-5s-2.24-5-5-5z",
  info: "M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z",
  image: "M21 19V5c0-1.1-.9-2-2-2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2zM8.5 13.5l2.5 3.01L14.5 12l4.5 6H5l3.5-4.5z",
};
const ic = (n) => `<i data-i="${n}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[n] || ""}"/></svg></i>`;
function paintIcons(root = document) {
  root.querySelectorAll("i[data-i]:empty").forEach((el) => (el.outerHTML = ic(el.dataset.i)));
}
paintIcons();

// ---------------------------------------------------------------- utils
async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}
function snack(msg, action, fn) {
  const s = $("#snackbar");
  s.innerHTML = `<span>${esc(msg)}</span>${action ? `<button>${esc(action)}</button>` : ""}`;
  if (action) s.querySelector("button").onclick = () => { s.classList.remove("show"); fn(); };
  // Open windows (drawing details, settings…) are drawn above the page, so re-open the message as a popover:
  // that puts it above every window that is open now.
  if (s.showPopover) { try { if (s.matches(":popover-open")) s.hidePopover(); s.showPopover(); } catch {} }
  s.classList.remove("show"); void s.offsetWidth; s.classList.add("show");
  clearTimeout(snack._t); snack._t = setTimeout(() => s.classList.remove("show"), action ? 8000 : 2600);
}
// ---------------------------------------------------------------- AI features on/off
let aiOn = localStorage.getItem("ds-ai-off") !== "1";
function applyAI(on) {
  aiOn = !!on;
  document.body.classList.toggle("ai-off", !aiOn);
  try { aiOn ? localStorage.removeItem("ds-ai-off") : localStorage.setItem("ds-ai-off", "1"); } catch {}
  if ($("#setAI")) $("#setAI").checked = aiOn;
}
applyAI(aiOn);
// the picture viewer; for a layer also "Load full resolution" (read from the drawing on demand) + copy / download
const lb = { layer: null, name: "", blob: null, url: null, ctl: null };
function lightbox(src, layer = null, name = "") {
  lb.ctl?.abort();
  if (lb.url) URL.revokeObjectURL(lb.url);
  Object.assign(lb, { layer, name, blob: null, url: null, ctl: null });
  $("#lbImg").src = src; $("#lbImg").style.background = "";
  $("#lbBar").hidden = !layer;
  $("#lbFull").hidden = false; $("#lbFull").disabled = false; $("#lbProg").hidden = true;
  $("#lbMsg").hidden = true; $("#lbActs").hidden = true;
  $("#lbSaveLabel").textContent = window.artfindr?.desktop ? "Save…" : "Download";
  // copying a picture only works in the desktop app (browsers block it on http://; right-click → Copy image works)
  $("#lbCopy").hidden = !window.artfindr?.copyPicture;
  $("#lightbox").showModal();
}
$("#lightbox").addEventListener("close", () => { lb.ctl?.abort(); });
$("#lbFull").onclick = async () => {
  const layer = lb.layer;
  if (!layer) return;
  const b = $("#lbFull");
  b.disabled = true; $("#lbProg").hidden = false; $("#lbPct").textContent = ""; $("#lbMsg").hidden = true;
  lb.ctl = new AbortController();
  try {
    const res = await fetch(`/api/layer/${layer}/full`, { signal: lb.ctl.signal });
    if (!res.ok) {
      let msg = `Error ${res.status}`;
      try { msg = (await res.json()).detail || msg; } catch {}
      throw new Error(msg);
    }
    // the drawing has been read: now the picture travels to the browser, in %
    const total = +res.headers.get("Content-Length") || 0;
    const reader = res.body.getReader(), parts = [];
    let got = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parts.push(value); got += value.length;
      if (total) $("#lbPct").textContent = `${Math.min(100, Math.round((got / total) * 100))}%`;
    }
    if (layer !== lb.layer) return;
    lb.blob = new Blob(parts, { type: "image/png" });
    lb.url = URL.createObjectURL(lb.blob);
    const img = $("#lbImg");
    await new Promise((ok, bad) => { img.onload = ok; img.onerror = () => bad(new Error("The browser couldn't show this picture")); img.src = lb.url; });
    img.style.background = backdropFor(img);
    b.hidden = true;
    const w = img.naturalWidth, h = img.naturalHeight;                // the real size of what was loaded
    $("#lbSize").textContent = `${w.toLocaleString()} × ${h.toLocaleString()} px · ${fmtSize(lb.blob.size)}`;
    $("#lbActs").hidden = false;
  } catch (e) {
    if (e.name === "AbortError") return;
    b.disabled = false; $("#lbProg").hidden = true;
    $("#lbMsg").textContent = e.message; $("#lbMsg").hidden = false;
  }
};
// the same rule as the thumbnails (imaging._backdrop): a layer that is (almost) all very light paint on
// transparency, like white sketch lines or highlights, goes on dark grey, otherwise it would vanish on white
function backdropFor(img) {
  try {
    const k = Math.min(1, 256 / Math.max(img.naturalWidth, img.naturalHeight));
    const w = Math.max(1, Math.round(img.naturalWidth * k)), h = Math.max(1, Math.round(img.naturalHeight * k));
    const cv = document.createElement("canvas"); cv.width = w; cv.height = h;
    const cx = cv.getContext("2d", { willReadFrequently: true });
    cx.drawImage(img, 0, 0, w, h);
    const d = cx.getImageData(0, 0, w, h).data;
    let aSum = 0, lumSum = 0;
    for (let i = 0; i < d.length; i += 4) {
      const a = d[i + 3] / 255;
      aSum += a; lumSum += (d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114) * a;
    }
    const covered = aSum / (w * h);
    if (covered < 0.002 || covered > 0.97) return "#fff";
    return lumSum / Math.max(aSum, 1e-6) > 215 ? "rgb(64, 64, 64)" : "#fff";
  } catch { return "#fff"; }
}
function lbFileName() {
  const base = (lb.name || "layer").replace(/[\\/:*?"<>|›]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 140);
  return (base || "layer") + ".png";
}
$("#lbSave").onclick = async () => {
  if (!lb.blob) return;
  if (window.artfindr?.savePicture) {                     // desktop app: Windows' own "Save as" window
    const r = await window.artfindr.savePicture(lbFileName(), new Uint8Array(await lb.blob.arrayBuffer()));
    if (r?.startsWith("ok:")) snack("Saved: " + r.slice(3)); else if (r !== "canceled") snack(r || "Couldn't save");
    return;
  }
  const a = document.createElement("a");
  a.href = lb.url; a.download = lbFileName();
  $("#lbBar").appendChild(a); a.click(); a.remove();          // inside the bar: a click there doesn't close the viewer
};
$("#lbCopy").onclick = async () => {
  if (!lb.blob) return;
  if (window.artfindr?.copyPicture) {
    const r = await window.artfindr.copyPicture(new Uint8Array(await lb.blob.arrayBuffer()));
    return snack(r === "ok" ? "Layer copied to the clipboard" : r);
  }
  if (!(navigator.clipboard?.write && window.ClipboardItem && window.isSecureContext))
    return snack("Browsers only allow copying pictures on https:// or on this computer. Use Download instead.");
  try { await navigator.clipboard.write([new ClipboardItem({ "image/png": lb.blob })]); snack("Layer copied to the clipboard"); }
  catch (e) { snack("Couldn't copy: " + e.message); }
};
async function copy(text, msg = "Path copied to clipboard") {
  // The clipboard API only works on https:// or localhost; ArtFindR usually runs on plain http:// in the home
  // network, so copy the old way. The helper text box goes inside the open window (drawing details is a modal
  // window: everything outside it can't be selected, which made copying silently fail).
  let ok = false;
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); ok = true; } catch { /* fall through */ }
  }
  if (!ok) {
    const host = [...document.querySelectorAll("dialog[open]")].pop() || document.body;
    const ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0";
    const had = document.activeElement;
    host.appendChild(ta); ta.focus(); ta.select();
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove(); had?.focus?.({ preventScroll: true });
  }
  snack(ok ? msg : "Couldn't copy: select the path and press Ctrl+C");
}
let busy = 0;
function loading(on) { busy += on ? 1 : -1; $("#topProgress").hidden = busy <= 0; }
async function act(url, msg) { try { await api(url, { method: "POST" }); snack(msg); loadStatus(); } catch (e) { snack(e.message); } }
const fmtSize = (b) => b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";

// ---------------------------------------------------------------- navigation
function showTab(name) {
  $$("main > section").forEach((s) => (s.hidden = s.id !== "tab-" + name));
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  closeDrawer();
  if (name === "characters") loadCharacters();
  if (name === "status") loadStatus();
  if (name === "settings") loadSettings();
}
$$(".nav-item").forEach((b) => (b.onclick = () => { showTab(b.dataset.tab); if (b.dataset.tab === "search" && !$("#q").value) showRecent(); }));
const closeDrawer = () => { $("#drawer").classList.remove("open"); $("#scrim").classList.remove("open"); };
$("#menuBtn").onclick = () => { $("#drawer").classList.add("open"); $("#scrim").classList.add("open"); };
$("#scrim").onclick = closeDrawer;

// filter chips (remembered)
const opts = JSON.parse(localStorage.getItem("ds-opts") || "{}");
$$("#filterChips .chip").forEach((c) => {
  c.classList.toggle("on", !!opts[c.dataset.opt]);
  c.onclick = () => {
    opts[c.dataset.opt] = !opts[c.dataset.opt]; c.classList.toggle("on", opts[c.dataset.opt]);
    try { localStorage.setItem("ds-opts", JSON.stringify(opts)); } catch {}
    if (c.dataset.opt !== "describe" && $("#q").value.trim()) { keepSearchView = true; $("#searchForm").requestSubmit(); }
  };
});

// ---------------------------------------------------------------- results
// While a drawing's picture is on its way its square gently "breathes" (lighter/darker), then the picture fades in
function skeletons(n = 12) {
  return Array.from({ length: n }, () => `<div class="tile skel" aria-hidden="true"><div class="im loading"></div>
    <div class="meta"><div class="bar"></div><div class="bar short"></div></div></div>`).join("");
}
function watchPicture(el) {
  const im = el.querySelector(".im"), img = im?.querySelector("img");
  if (!img) return;
  const done = () => im.classList.remove("loading");
  if (img.complete && img.naturalWidth) return done();
  img.addEventListener("load", done, { once: true });
  img.addEventListener("error", () => { im.classList.remove("loading"); im.classList.add("broken"); }, { once: true });
}
function tile(r) {
  const layered = LAYERED.includes(r.ext);
  const badges = [`<span class="badge ${layered ? "src" : ""}">${esc(r.ext.slice(1))}</span>`];
  if (r.match === "exact") badges.push(`<span class="badge exact" title="Exact match">Exact</span>`);
  else if (r.match === "likely") badges.push(`<span class="badge likely" title="Likely match">Likely</span>`);
  if (r.ai_confidence != null) badges.push(`<span class="badge likely" title="The AI thinks this may be the character: ${r.ai_confidence} % likely (less than Settings asks for “found”). ✓ or ✕ decides.">AI ${r.ai_confidence}%</span>`);
  if (!r.captioned) badges.push(`<span class="badge muted-badge" title="Not described by AI yet: found by file name or picture only">${ic("sparkle")}</span>`);
  const srcRel = (r.related || []).filter((x) => LAYERED.includes(x.ext));
  let rel = "";
  const inLayer = r.matched_layer ? `<div class="rel" title="The drawing you're looking for is on this layer">${ic("layers")}in layer “${esc(r.matched_layer)}”</div>` : "";
  if (!layered && srcRel.length) rel = `<div class="rel">${ic("layers")}${esc(srcRel[0].path.split("/").pop())}</div>`;
  else if (r.related?.length) rel = `<div class="rel">${ic("link")}${r.related.length} related file${r.related.length > 1 ? "s" : ""}</div>`;
  const el = document.createElement("div");
  el.className = "tile"; el.tabIndex = 0;
  el.innerHTML = `
    <div class="im loading"><img loading="lazy" src="${r.thumb}" alt=""><div class="badges">${badges.join("")}</div></div>
    <div class="meta">
      <div class="name" title="${esc(r.name)}">${esc(r.name)}${r.layer_name ? ` › ${esc(r.layer_name)}` : ""}</div>
      <div class="sub" title="${esc(r.folder)}">&lrm;${esc(r.folder)}</div>${inLayer || rel}
    </div>`;
  el.onclick = () => openDetail(r.item_id, r);
  el.onkeydown = (e) => { if (e.key === "Enter") openDetail(r.item_id, r); };
  watchPicture(el);
  return el;
}
function render(list, target, emptyMsg) {
  const g = $(target); g.innerHTML = "";
  if (!list.length) {
    g.innerHTML = `<div class="empty">${ic("image")}<div class="t">${emptyMsg?.[0] || "No drawings found"}</div>
      <div>${emptyMsg?.[1] || "Try other words, or search with a screenshot."}</div></div>`;
    return;
  }
  list.forEach((r) => g.appendChild(tile(r)));
}
// ---------------------------------------------------------------- paging (50 at a time, more while scrolling)
const PAGE = 50;
let feed = null;
function feedStart(fetchPage, { empty, onFirst, onEnd } = {}) {
  feed = { fetchPage, offset: 0, done: false, busy: false, empty, onFirst, onEnd };
  $("#results").innerHTML = skeletons();          // placeholders right away, while the server looks
  return feedMore(feed);
}
function feedStop() { feed = null; $("#moreSpin").hidden = true; }
function nearBottom() { return $("#more").getBoundingClientRect().top < window.innerHeight + 900; }
async function feedMore(f = feed) {
  if (!f || f !== feed || f.done || f.busy) return;
  f.busy = true;
  if (f.offset) $("#moreSpin").hidden = false;
  try {
    const d = await f.fetchPage(f.offset, PAGE);
    if (f !== feed) return;
    if (f.offset === 0) {
      $("#results").innerHTML = "";               // the placeholders go
      f.onFirst?.(d);
      if (!d.results.length) render([], "#results", f.empty);
    }
    const g = $("#results");
    if (f.offset === 0) lastGroup = null;
    d.results.forEach((r) => {
      if (r.group != null && r.group !== lastGroup) { g.appendChild(groupHead(r.group, d.groups)); lastGroup = r.group; }
      g.appendChild(tile(r));
    });
    f.offset += d.results.length;
    f.done = !d.has_more || !d.results.length;
    if (f.done) f.onEnd?.(d);
  } catch (err) {
    if (f === feed) { $("#queryInfo").innerHTML = `<span class="bad">${esc(err.message)}</span>`; f.done = true;
      if (!f.offset) $("#results").innerHTML = ""; }
  } finally {
    f.busy = false;
    $("#moreSpin").hidden = true;
    if (f === feed && !f.done && nearBottom()) setTimeout(() => feedMore(f), 0);
  }
}
new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) feedMore(); }, { rootMargin: "900px 0px" }).observe($("#more"));
window.addEventListener("scroll", () => { if (feed && nearBottom()) feedMore(); }, { passive: true, capture: true });

function resetView() { feedStop(); $("#lookWrap").hidden = true; $("#look").innerHTML = ""; $("#similar").innerHTML = ""; $("#similarTitle").hidden = true; $("#similarTitle").textContent = "Drawings with similar content"; $("#queryImage").innerHTML = "";
  $("#othersWrap").hidden = true; $("#others").innerHTML = ""; $("#namesWrap").hidden = true; $("#names").innerHTML = ""; }

// "Files that contain …": file names with the search text in them, above the results. Hidden or shown is remembered.
function showNames(text, list, total) {
  const wrap = $("#namesWrap");
  if (!list?.length) { wrap.hidden = true; $("#names").innerHTML = ""; return; }
  const g = $("#names"); g.innerHTML = "";
  list.forEach((r) => g.appendChild(tile(r)));
  const n = total > list.length ? `${list.length} of ${total.toLocaleString()}` : total.toLocaleString();
  $("#namesTitle").innerHTML = `Files that contain “${esc(text)}” <span class="muted">${n} file${total === 1 ? "" : "s"}</span>`;
  const apply = () => {
    const hidden = localStorage.getItem("ds-names-hidden") === "1";
    g.hidden = hidden;
    $("#namesShow").textContent = hidden ? "Show" : "Hide";
  };
  $("#namesShow").onclick = () => {
    localStorage.setItem("ds-names-hidden", g.hidden ? "0" : "1");
    apply();
  };
  apply();
  wrap.hidden = false;
}

// ---------------------------------------------------------------- sorting (Library and text search)
// Library: date modified, newest first by default. Search: best match by default. Saved separately.
const sortPrefs = {
  library: JSON.parse(localStorage.getItem("ds-sort-library") || "null") || { sort: "modified", order: "desc" },
  search: { sort: "relevance", order: "desc" },        // every new search starts here (see the search form)
};
// Re-running the same search (other sort, grouping or filter chip) keeps what you picked; a new search always
// starts with Best match and no grouping, so nobody thinks search is broken because of a forgotten setting.
let keepSearchView = false;
let sortView = null;     // "library" | "search" | null (no sorting, e.g. picture search)
const SORT_NAMES = { relevance: "Best match", name: "Name", modified: "Date modified", created: "Date created" };
function showSort(kind) {
  sortView = kind;
  $("#sortWrap").hidden = !kind;
  $("#sortMenu").hidden = true;
  if (!kind) return;
  const p = sortPrefs[kind];
  if (kind === "library" && p.sort === "relevance") p.sort = "modified";
  $("#sortLabel").textContent = SORT_NAMES[p.sort] + (p.sort === "relevance" ? "" : p.order === "asc" ? " ↑" : " ↓");
  $("#sortMenu").querySelectorAll("button[data-sort]").forEach((b) => { b.classList.toggle("on", b.dataset.sort === p.sort); b.hidden = kind === "library" && b.dataset.sort === "relevance"; });
  $("#sortMenu").querySelectorAll("button[data-order]").forEach((b) => { b.classList.toggle("on", b.dataset.order === p.order); b.hidden = p.sort === "relevance"; });
  $("#sortMenu").querySelectorAll(".sm-h")[1].hidden = p.sort === "relevance";
  showGroup();
}
$("#sortBtn").onclick = (e) => { e.stopPropagation(); $("#groupMenu").hidden = true; $("#sortMenu").hidden = !$("#sortMenu").hidden; };
document.addEventListener("click", (e) => { if (!$("#sortWrap").contains(e.target)) { $("#sortMenu").hidden = true; $("#groupMenu").hidden = true; } });

// group by (Library and text search, remembered separately): sections by year/month created or by character
const groupPrefs = {
  library: localStorage.getItem("ds-group-library") || "off",
  search: "off",
};
const GROUP_NAMES = { off: "Off", year: "Year", month: "Month", character: "Character" };
function showGroup() {
  const g = sortView ? groupPrefs[sortView] : "off";
  $("#groupLabel").textContent = "Group by: " + GROUP_NAMES[g];
  $("#groupBtn").classList.toggle("on", g !== "off");
  $("#groupMenu").querySelectorAll("button[data-group]").forEach((b) => b.classList.toggle("on", b.dataset.group === g));
}
$("#groupBtn").onclick = (e) => { e.stopPropagation(); $("#sortMenu").hidden = true; showGroup(); $("#groupMenu").hidden = !$("#groupMenu").hidden; };
$("#groupMenu").onclick = (e) => {
  const b = e.target.closest("button[data-group]"); if (!b || !sortView) return;
  const was = groupPrefs[sortView], now = b.dataset.group, isDate = (g) => g === "year" || g === "month";
  const p = sortPrefs[sortView], saveKey = "ds-sort-before-group-" + sortView;
  if (isDate(now) && !isDate(was)) {
    // grouping by date: sort by date modified (newest first); the sort you had is kept for when grouping is off
    if (!localStorage.getItem(saveKey)) localStorage.setItem(saveKey, JSON.stringify({ sort: p.sort, order: p.order }));
    p.sort = "modified"; p.order = "desc";
    localStorage.setItem("ds-sort-" + sortView, JSON.stringify(p));
  } else if (now === "off") {
    const before = JSON.parse(localStorage.getItem(saveKey) || "null");
    if (before) { p.sort = before.sort; p.order = before.order; localStorage.setItem("ds-sort-" + sortView, JSON.stringify(p)); }
    localStorage.removeItem(saveKey);
  }
  groupPrefs[sortView] = now;
  localStorage.setItem("ds-group-" + sortView, now);
  showSort(sortView);
  $("#groupMenu").hidden = true; showGroup();
  if (sortView === "library") showRecent(); else { keepSearchView = true; $("#searchForm").requestSubmit(); }
};
// a section heading wherever the group changes (pages that load while scrolling continue the same section)
let lastGroup = null;
function groupHead(label, groups) {
  const n = (groups || []).find((g) => g.label === label)?.count;
  const h = document.createElement("h2");
  h.className = "group-head";
  h.innerHTML = `${esc(label)}${n != null ? ` <span class="muted">${n.toLocaleString()} drawing${n === 1 ? "" : "s"}</span>` : ""}`;
  return h;
}
$("#sortMenu").onclick = (e) => {
  const b = e.target.closest("button"); if (!b || !sortView) return;
  const p = sortPrefs[sortView];
  if (b.dataset.sort) {
    if (p.sort !== b.dataset.sort) p.order = b.dataset.sort === "name" ? "asc" : "desc";   // sensible first order
    p.sort = b.dataset.sort;
  }
  if (b.dataset.order) p.order = b.dataset.order;
  localStorage.setItem("ds-sort-" + sortView, JSON.stringify(p));
  $("#sortMenu").hidden = true;
  if (sortView === "library") showRecent(); else { keepSearchView = true; $("#searchForm").requestSubmit(); }
};

// ---------------------------------------------------------------- text search
const q = $("#q");
q.oninput = () => ($("#clearBtn").hidden = !q.value);
$("#clearBtn").onclick = () => { q.value = ""; $("#clearBtn").hidden = true; history.replaceState(null, "", "/"); showRecent(); q.focus(); };
$("#searchForm").onsubmit = async (e) => {
  e.preventDefault();
  const text = q.value.trim();
  if (!text) return showRecent();
  if (!keepSearchView) {
    sortPrefs.search = { sort: "relevance", order: "desc" };
    groupPrefs.search = "off";
    localStorage.removeItem("ds-sort-before-group-search");
  }
  keepSearchView = false;
  showTab("search"); resetView();
  $("#queryInfo").innerHTML = `<span class="spinner"></span> Searching…`;
  showSort("search");
  history.replaceState(null, "", "?q=" + encodeURIComponent(text));
  loading(true);
  let who = null;
  await feedStart(
    (offset, limit) => api("/api/search?" + new URLSearchParams({ q: text, rerank: !!opts.rerank, layered: !!opts.layered, offset, limit, sort: sortPrefs.search.sort, order: sortPrefs.search.order, group: groupPrefs.search })),
    {
      onFirst: (d) => {
        showNames(text, d.name_matches, d.name_matches_total);
        who = d.characters_detected[0];
        const chars = d.characters_detected.map((c) => `<span class="chip assist char">${ic("person")}${esc(c)}</span>`).join("");
        $("#queryInfo").innerHTML = `<span><b>${d.total.toLocaleString()}</b> result${d.total === 1 ? "" : "s"}</span>${chars}
          ${d.semantic ? "" : d.words_only_reason === "busy" ? `<span class="chip assist" title="Ollama didn't answer within a few seconds (it's probably describing or checking drawings), so this search matched words only. Search again in a moment for meaning too.">Words only: Ollama busy</span>`
            : d.words_only_reason === "loading" ? `<span class="chip assist" title="ArtFindR just started and is still loading its search data. Meaning search works in a moment.">Words only: still starting</span>`
            : `<span class="chip assist" title="No embedding model: only words are matched, not meaning">Keywords only</span>`}`;
        if (who) feed.empty = [`No drawings confirmed as ${who} yet`, `Open My characters and press “Find in my drawings”, or confirm the ones below.`];
      },
      onEnd: (d) => {
        if (!who || !d.others?.length) return;
        // 1) AI picks: the AI leaned "yes" but wasn't sure enough, most likely first
        const picks = d.others.filter((r) => r.ai_confidence != null).sort((a, b) => b.ai_confidence - a.ai_confidence);
        // 2) everything else that may show the character: not checked by the AI yet, most likely first (folded)
        const rest = d.others.filter((r) => r.ai_confidence == null);
        if (picks.length) {
          $("#similarTitle").hidden = false;
          $("#similarTitle").innerHTML = `Maybe ${esc(who)}? <span class="muted">AI picks, most likely first. ✓ or ✕ decides.</span>`;
          renderMaybe(picks, who, "#similar");
        }
        if (rest.length) {
          $("#othersWrap").hidden = false;
          $("#othersTitle").innerHTML = `Other drawings that may include ${esc(who)} <span class="muted">Not checked by the AI yet, most likely first</span>`;
          $("#others").hidden = true;
          $("#othersShow").textContent = `Show (${rest.length})`;
          $("#othersShow").onclick = () => { const h = !$("#others").hidden; $("#others").hidden = h; $("#othersShow").textContent = h ? `Show (${rest.length})` : "Hide"; };
          renderMaybe(rest, who, "#others");
        }
      },
    });
  loading(false);
};
async function verdict(itemId, name, same) {
  await api(`/api/item/${itemId}/character`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, same }) });
}
function renderMaybe(list, who, where = "#similar") {
  const g = $(where); g.innerHTML = "";
  list.forEach((r) => {
    const el = tile(r);
    const bar = document.createElement("div");
    bar.className = "verdict";
    bar.innerHTML = `<button class="vbtn yes" title="Yes, this is ${esc(who)}">${ic("check")}</button>
                     <button class="vbtn no" title="No, this is not ${esc(who)}">${ic("close")}</button>`;
    bar.onclick = (e) => e.stopPropagation();
    // the drawing moves at once; the answer is saved meanwhile (if that fails it comes back, with a message)
    const decide = (same) => {
      bar.querySelectorAll("button").forEach((b) => (b.disabled = true));
      const parent = el.parentNode, next = el.nextSibling;
      let moved = null;
      el.classList.add("gone");
      if (same) snack(`Tagged as ${who}`);
      const hide = setTimeout(() => {
        el.remove();
        if (same) { $("#results").querySelector(".empty")?.remove(); moved = tile(r); $("#results").prepend(moved); }
      }, 250);
      verdict(r.item_id, who, same).catch((e) => {
        clearTimeout(hide); moved?.remove();
        el.classList.remove("gone"); bar.querySelectorAll("button").forEach((b) => (b.disabled = false));
        if (!el.isConnected) parent.insertBefore(el, next?.parentNode === parent ? next : null);
        snack(`Couldn't save that answer: ${e.message}`);
      });
    };
    bar.querySelector(".yes").onclick = () => decide(true);
    bar.querySelector(".no").onclick = () => decide(false);
    el.querySelector(".im").appendChild(bar);
    g.appendChild(el);
  });
}

// ---------------------------------------------------------------- image search
async function imageSearch(file) {
  if (!file || !file.type.startsWith("image/")) return;
  showTab("search"); resetView(); $("#results").innerHTML = skeletons(); showSort(null);
  $("#queryImage").innerHTML = `<img src="${URL.createObjectURL(file)}" alt="Your image">`;
  $("#queryInfo").innerHTML = `<span class="spinner"></span> Looking for this drawing in your files…`;
  const fd = new FormData();
  fd.append("file", file, file.name || "pasted.png");
  fd.append("describe", !!opts.describe);
  loading(true);
  try {
    const d = await api("/api/search/image", { method: "POST", body: fd });
    const exact = d.results.filter((r) => r.match === "exact").length;
    const likely = d.results.filter((r) => r.match === "likely").length;
    const parts = [exact && `${exact} exact`, likely && `${likely} likely`].filter(Boolean).join(", ");
    let info = parts ? `<span><b>Best matches</b> · ${parts}</span>`
      : d.count ? `<span>No confirmed match · <b>${d.count}</b> lookalike${d.count > 1 ? "s" : ""}</span>` : `<span>No match</span>`;
    if (d.query_caption?.description) info += `<span class="chip assist" title="${esc(d.query_caption.description)}">${ic("sparkle")}AI: ${esc(d.query_caption.description.slice(0, 60))}…</span>`;
    $("#queryInfo").innerHTML = info;
    // confirmed matches (Exact / Likely) are the results; the rest are only lookalikes, in their own section
    const best = d.results.filter((r) => r.match === "exact" || r.match === "likely");
    const look = d.results.filter((r) => r.match !== "exact" && r.match !== "likely");
    if (best.length) render(best, "#results");
    else $("#results").innerHTML = look.length
      ? `<div class="empty slim">${ic("image")}<div class="t">No confirmed match</div><div>Not indexed yet, in an excluded folder, or only a small zoomed-in part? The closest drawings are below.</div></div>`
      : `<div class="empty">${ic("image")}<div class="t">Not found</div><div>This drawing doesn't seem to be in your folders yet — or it is still being indexed.</div></div>`;
    if (look.length) { render(look, "#look"); $("#lookWrap").hidden = false; }
    if (d.similar_content?.length) { $("#similarTitle").hidden = false; render(d.similar_content, "#similar"); }
  } catch (err) { $("#queryInfo").innerHTML = `<span class="bad">${esc(err.message)}</span>`; $("#results").innerHTML = ""; }
  finally { loading(false); }
}
$("#imgInput").onchange = (e) => { imageSearch(e.target.files[0]); e.target.value = ""; };
document.addEventListener("paste", (e) => {
  const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
  if (!item) return;
  e.preventDefault();
  if ($("#charDlg").open) addRefs([item.getAsFile()]); else if ($("#tab-characters").hidden) imageSearch(item.getAsFile());
});
let dragDepth = 0;
window.addEventListener("dragenter", (e) => { if (e.dataTransfer?.types.includes("Files")) { dragDepth++; $("#dropzone").hidden = false; } });
window.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("#dropzone").hidden = true; } });
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault(); dragDepth = 0; $("#dropzone").hidden = true;
  const files = [...(e.dataTransfer?.files || [])].filter((f) => f.type.startsWith("image/"));
  if (!files.length) return;
  if ($("#charDlg").open) addRefs(files); else if ($("#tab-characters").hidden) imageSearch(files[0]);
});

async function showRecent() {
  showTab("search"); resetView();
  $("#queryInfo").innerHTML = `<span><b>Library</b></span>`;
  showSort("library");
  loading(true);
  const sp = sortPrefs.library;
  await feedStart((offset, limit) => api(`/api/recent?offset=${offset}&limit=${limit}&sort=${sp.sort}&order=${sp.order}&group=${groupPrefs.library}`), {
    empty: ["No drawings yet", "They'll appear here as soon as the first folder scan finds them."],
    onFirst: (d) => { if (d.total) $("#queryInfo").innerHTML = `<span><b>Library</b> · ${d.total.toLocaleString()} drawings</span>`; },
  });
  loading(false);
}

// ---------------------------------------------------------------- viewer
const detail = $("#detail");
// how the picture is shown: "fill" = as big as the space allows (small drawings are scaled up too),
// "original" = pixel for pixel, scrolling if it's bigger. Default from Settings → Library; the buttons under the
// picture switch it for this visit.
let viewDefault = "fill", viewMode = null;
const markSeg = (seg, mode) => seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
api("/api/settings").then((s) => { viewDefault = s.view_default || "fill"; }).catch(() => {});
function fitViewer() {
  const img = $("#dImg"), box = $("#dCanvas");
  const nw = img.naturalWidth, nh = img.naturalHeight;
  if (!nw || !nh) return;
  const mode = viewMode || viewDefault;
  box.classList.toggle("original", mode === "original");
  markSeg($("#dViewSeg"), mode);
  let k = 1;
  if (mode === "fill") {
    const cs = getComputedStyle(box);
    const w = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const h = box.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    k = Math.max(0.01, Math.min(w / nw, h / nh));
  }
  img.style.width = Math.round(nw * k) + "px";
  img.style.height = Math.round(nh * k) + "px";
}
$("#dImg").addEventListener("load", fitViewer);
window.addEventListener("resize", () => { if (detail.open) fitViewer(); });
$("#dViewSeg").onclick = (e) => {
  const b = e.target.closest("button[data-mode]"); if (!b) return;
  viewMode = b.dataset.mode; fitViewer();
};
// Desktop app (Electron): window.artfindr is the bridge to Windows (folder picker, Explorer, opening files)
const desk = window.artfindr || null;
function pathItem(path, ext, sub, icon = "file") {
  return `<div class="list-item">${ic(icon)}<div class="txt"><div class="p">${esc(path)}</div>
    ${sub ? `<div class="s">${sub}</div>` : ""}</div>
    ${desk ? `<button class="icon-btn" data-open="${esc(path)}" title="Open in its program">${ic("openIn")}</button>
    <button class="icon-btn" data-reveal="${esc(path)}" title="Show in Explorer">${ic("folder")}</button>` : ""}
    <button class="icon-btn" data-copy="${esc(path)}" title="Copy path">${ic("copy")}</button></div>`;
}
function wireDesktopButtons(root) {
  if (!desk) return;
  root.querySelectorAll("[data-reveal]").forEach((b) => (b.onclick = () => desk.showInFolder(b.dataset.reveal)));
  root.querySelectorAll("[data-open]").forEach((b) => (b.onclick = async () => {
    const err = await desk.openFile(b.dataset.open);
    if (err) snack(err);
  }));
}
const chipsOf = (s, cls = "input", icon = "") => (s || "").split(",").map((t) => t.trim()).filter(Boolean)
  .map((t) => `<span class="chip ${cls}">${icon ? ic(icon) : ""}${esc(t)}</span>`).join("");

async function openDetail(id, hit) {
  if (hit && hit.item_id !== id) hit = null;
  const img = $("#dImg");
  const fresh = img.dataset.id != id;                  // a different drawing than the one shown last
  img.dataset.id = id;
  if (hit && !detail.open) {
    // show the window right away (with the small picture the browser already has from the grid); the bigger
    // picture and the details replace it as soon as they arrive
    if (fresh) {
      if (hit.thumb) img.src = hit.thumb;
      $("#dInfo").innerHTML = `<div class="vi-head"><h2>${esc(hit.name || "")}</h2></div><div class="vi-sec muted">Loading…</div>`;
    }
    detail.showModal(); fitViewer();
  }
  let d;
  try { d = await api("/api/item/" + id); } catch (e) { if (detail.open && img.dataset.id == id) detail.close(); return snack(e.message); }
  if (img.dataset.id != id) return;                    // another drawing was opened meanwhile
  // swap pictures only once the new one has loaded, so the window never goes blank
  const swap = (src) => { const n = new Image(); n.onload = () => { if (img.dataset.id == id && !img.dataset.big) img.src = src; }; n.src = src; };
  if (fresh) { delete img.dataset.big; swap(d.preview); }
  // browser-viewable originals (JPG/PNG/WebP/GIF) are swapped in at full resolution once loaded; layered files get
  // their bigger preview (Settings → Library), if one was made
  const big = [".jpg", ".jpeg", ".png", ".webp", ".gif"].includes(d.ext) ? `/api/original/${id}?inline=true` : d.view;
  if (big) {
    const full = new Image();
    full.onload = () => { if (img.dataset.id == id) { img.dataset.big = "1"; img.src = full.src; } };
    full.src = big;
  }
  const layered = LAYERED.includes(d.ext);
  const rel = d.related || [];
  const found = hit?.matched_layer ? hit : (openDetail._last?.id === id ? openDetail._last.hit : null);
  openDetail._last = { id, hit: found };
  const allChars = [d.characters, d.user_characters].filter(Boolean).join(", ");
  $("#dInfo").innerHTML = `
    <div class="vi-head"><h2>${esc(d.name)}${d.layer_name ? ` <span class="muted">› ${esc(d.layer_name)}</span>` : ""}</h2></div>
    ${found ? (() => {
      const hits = found.layer_hits?.length ? found.layer_hits : [{ item_id: found.matched_layer_item, name: found.matched_layer }];
      return `<div class="vi-sec found-layer"><div class="lbl">Found in layer${hits.length > 1 ? "s" : ""}</div>
        ${hits.map((h, k) => `<div class="fl-row"><img src="/api/thumb/${h.item_id}?v=${d.v}" alt="" data-full="/api/preview/${h.item_id}?v=${d.v}" data-layer="${h.item_id}" data-lname="${esc(d.name.replace(/\.[^.]+$/, "") + " - " + h.name)}" title="Click to see the layer">
          <div><div class="fl-name">${ic("layers")}${esc(h.name)}</div><div class="muted">${k === 0 ? "Best match" : "Also contains it"}${h.inliers ? ` · ${h.inliers} matching points` : ""}</div></div></div>`).join("")}
        <div class="muted fl-hint">Open the file and look for ${hits.length > 1 ? "these layers" : "this layer"}. Click a picture to see the whole layer.</div></div>`;
    })() : ""}
    <div class="vi-sec">
      ${pathItem(d.host_path, d.ext, `${layered ? "Source file" : "File"} · ${esc(d.ext.slice(1).toUpperCase())} · ${d.width}×${d.height} · ${fmtSize(d.size)}`, layered ? "layers" : "file")}
      ${pathItem(d.folder, "", "Folder", "folder")}
      <div class="row wrap" style="margin-top:8px">
        <a class="btn tonal" href="/api/original/${d.item_id}">${ic("download")}Download original</a>
        <button class="btn outlined ai-only" id="dRecap">${ic("sparkle")}${d.captioned ? "Describe again" : "Describe now"}</button>
        <button class="btn outlined" id="dUseRef">${ic("addPhoto")}Use as reference…</button>
      </div>
    </div>
    ${rel.length ? `<div class="vi-sec"><div class="lbl">Same drawing elsewhere</div>
      ${rel.map((r) => pathItem(r.host_path, r.ext, `${esc(r.ext.slice(1).toUpperCase())} · ${esc(r.why)}`, LAYERED.includes(r.ext) ? "layers" : "image")).join("")}</div>` : ""}
    <div class="vi-sec"><div class="lbl">AI description</div>
      <div class="vi-desc">${d.caption ? esc(d.caption) : `<span class="muted">${d.caption_error ? "Error: " + esc(d.caption_error) : "Waiting in the AI queue."}</span>`}</div>
      ${d.tags ? `<div class="chips" style="margin-top:12px">${chipsOf(d.tags)}</div>` : ""}
    </div>
    ${allChars ? `<div class="vi-sec"><div class="lbl">Characters</div><div class="chips">${[...new Set(allChars.split(",").map((t) => t.trim()).filter(Boolean))]
      .map((t) => `<span class="chip char">${ic("person")}${esc(t)}<button class="chip-x" data-notchar="${esc(t)}" title="Not ${esc(t)}">${ic("close")}</button></span>`).join("")}</div></div>` : ""}
    <form class="vi-sec" id="tagForm"><div class="lbl">Your tags</div>
      <div class="field" style="margin-bottom:16px"><input name="user_tags" id="fTags" placeholder=" " value="${esc(d.user_tags || "")}"><label for="fTags">Tags, comma separated</label></div>
      <div class="field"><input name="user_characters" id="fChars" placeholder=" " value="${esc(d.user_characters || "")}"><label for="fChars">Characters in this drawing</label></div>
      <div class="row wrap end" style="margin-top:12px">
        ${[...new Set(allChars.split(",").map((t) => t.trim()).filter(Boolean))].map((t) => (d.reference_of || []).some((n) => n.toLowerCase() === t.toLowerCase())
          ? `<button type="button" class="btn tonal is-ref" data-unref="${esc(t)}" title="Click to stop using this drawing as a reference for ${esc(t)}"><span class="on">${ic("check")}Reference of ${esc(t)}</span><span class="off">${ic("close")}Remove reference</span></button>`
          : `<button type="button" class="btn tonal" data-refchar="${esc(t)}" title="Copy this drawing into ${esc(t)}'s references">${ic("addPhoto")}Use as reference for ${esc(t)}</button>`).join("")}
        <button class="btn filled" type="submit">${ic("check")}Save</button></div>
    </form>
    ${d.layer_count ? `<details class="vi-sec layer-list"><summary class="muted">${ic("layers")} ${d.layer_count} layer${d.layer_count > 1 ? "s" : ""} indexed for picture search · show</summary>
      <div class="lgrid">${d.layers.map((l) => `<figure><img loading="lazy" src="/api/thumb/${l.item_id}?v=${d.v}" alt="" data-full="/api/preview/${l.item_id}?v=${d.v}" data-layer="${l.item_id}" data-lname="${esc(d.name.replace(/\.[^.]+$/, "") + " - " + l.name)}" title="Click to see the layer"><figcaption title="${esc(l.name)}">${esc(l.name)}</figcaption></figure>`).join("")}</div></details>` : ""}
    <div class="vi-sec muted">Modified ${new Date(d.mtime * 1000).toLocaleString()}${d.caption_model ? ` · described by ${esc(d.caption_model)}` : ""}</div>`;
  $("#dInfo").querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => copy(b.dataset.copy)));
  wireDesktopButtons($("#dInfo"));
  $("#dInfo").querySelectorAll(".found-layer img, .layer-list img").forEach((im) => (im.onclick = () => lightbox(im.dataset.full, im.dataset.layer || null, im.dataset.lname || "")));
  const useRef = async (name) => {
    try {
      const r = await api(`/api/item/${id}/reference`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
      snack(`Added as a reference for ${r.character.name}`, "Open", () => { detail.close(); showTab("characters"); });
      openDetail(id);
    } catch (e) { snack(e.message); }
  };
  $("#dInfo").querySelectorAll("[data-refchar]").forEach((b) => (b.onclick = () => useRef(b.dataset.refchar)));
  $("#dInfo").querySelectorAll("[data-unref]").forEach((b) => (b.onclick = async () => {
    try {
      await api(`/api/item/${id}/reference/remove`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: b.dataset.unref }) });
      snack(`No longer a reference for ${b.dataset.unref}`); openDetail(id);
    } catch (e) { snack(e.message); }
  }));
  $("#dUseRef").onclick = (e) => refMenu(e.currentTarget, allChars, useRef);
  $("#dInfo").querySelectorAll("[data-notchar]").forEach((b) => (b.onclick = async () => {
    try { await verdict(id, b.dataset.notchar, false); snack(`Got it: not ${b.dataset.notchar}`); openDetail(id); } catch (e) { snack(e.message); }
  }));
  $("#tagForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      const r = await api(`/api/item/${id}/tags`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_tags: f.get("user_tags"), user_characters: f.get("user_characters") }) });
      if (r.created_characters?.length) snack(`Added ${r.created_characters.join(", ")} to My characters`, "Open", () => { detail.close(); showTab("characters"); });
      else snack("Saved");
      detail.close();
    } catch (err) { snack(err.message); }
  };
  $("#dRecap").onclick = async (e) => {
    const b = e.currentTarget; b.disabled = true; b.innerHTML = `<span class="spinner"></span>Describing…`;
    try { await api(`/api/item/${id}/recaption`, { method: "POST" }); openDetail(id); }
    catch (err) { snack(err.message); b.disabled = false; b.innerHTML = `${ic("sparkle")}Try again`; }
  };
  if (!detail.open) detail.showModal();
  fitViewer();   // the size of the space is only known once the viewer is open
  $("#dInfo").scrollTop = 0;
}
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement.tagName !== "INPUT" && document.activeElement.tagName !== "TEXTAREA") { e.preventDefault(); q.focus(); }
});

// small menu: pick a character (those on this drawing first) or type a new one
async function refMenu(anchor, onDrawing, pick) {
  document.querySelector(".menu")?.remove();
  let list = [];
  try { list = await api("/api/characters"); } catch {}
  const here = (onDrawing || "").split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
  list.sort((a, b) => here.includes(b.name.toLowerCase()) - here.includes(a.name.toLowerCase()) || a.name.localeCompare(b.name));
  const m = document.createElement("div");
  m.className = "menu";
  m.innerHTML = `<div class="menu-title">Use as reference for</div>`
    + list.map((c) => `<button data-n="${esc(c.name)}">${c.refs[0] ? `<img src="${c.refs[0].url}" alt="">` : ic("person")}<span>${esc(c.name)}</span>${here.includes(c.name.toLowerCase()) ? `<span class="muted">on this drawing</span>` : ""}</button>`).join("")
    + `<div class="menu-new"><input placeholder="New character name…"><button class="btn filled sm">Add</button></div>`;
  anchor.closest(".viewer-info").appendChild(m);
  const r = anchor.getBoundingClientRect(), host = anchor.closest(".viewer-info").getBoundingClientRect();
  m.style.top = (r.bottom - host.top + anchor.closest(".viewer-info").scrollTop + 4) + "px"; m.style.left = (r.left - host.left) + "px";
  m.querySelectorAll("[data-n]").forEach((b) => (b.onclick = () => { m.remove(); pick(b.dataset.n); }));
  const inp = m.querySelector("input"), go = () => { if (inp.value.trim()) { m.remove(); pick(inp.value.trim()); } };
  m.querySelector(".menu-new button").onclick = go; inp.onkeydown = (e) => { if (e.key === "Enter") go(); if (e.key === "Escape") m.remove(); };
  setTimeout(() => document.addEventListener("click", function close(e) { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("click", close); } }), 0);
  inp.focus();
}

// ---------------------------------------------------------------- characters
const charForm = $("#charForm");
let editing = null;        // {id, name, ...} of the character in the form (null = new)
let formRefs = [];         // [{id, url}]

function renderRefs(uploading = 0) {
  const strip = $("#refStrip");
  strip.innerHTML = formRefs.map((r) => `<div class="ref ${r.main ? "main" : ""}"><img src="${r.url}" alt="" data-full="${r.url}">
      ${r.kind === "auto" ? `<span class="ref-badge" title="Picked automatically from confirmed drawings">Auto</span>` : ""}
      <button type="button" class="icon-btn star" data-main="${r.id}" title="${r.main ? "Main reference: drawings are compared against this one" : "Make this the main reference"}">${ic(r.main ? "star" : "starOutline")}</button>
      <button type="button" class="icon-btn" data-del="${r.id}" title="Remove">${ic("close")}</button></div>`).join("")
    + Array.from({ length: uploading }, () => `<div class="ref uploading"><div style="display:grid;place-items:center;height:100%"><span class="spinner"></span></div></div>`).join("")
    + `<label class="ref-add">${ic("add")}<span>Add images</span><input type="file" accept="image/*" multiple hidden id="refInput"></label>`;
  strip.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    await api("/api/characters/refs/" + b.dataset.del, { method: "DELETE" });
    formRefs = formRefs.filter((r) => r.id != b.dataset.del); if (formRefs.length && !formRefs.some((r) => r.main)) formRefs[0].main = true;
    renderRefs(); loadCharacters();
  }));
  strip.querySelectorAll("[data-main]").forEach((b) => (b.onclick = async () => {
    await api(`/api/characters/refs/${b.dataset.main}/main`, { method: "POST" });
    formRefs.forEach((r) => (r.main = r.id == b.dataset.main));
    formRefs.sort((a, b2) => b2.main - a.main); renderRefs(); loadCharacters(); snack("Main reference changed");
  }));
  strip.querySelectorAll("img[data-full]").forEach((im) => (im.onclick = () => lightbox(im.dataset.full)));
  const inp = $("#refInput"); if (inp) inp.onchange = (e) => { addRefs([...e.target.files]); e.target.value = ""; };
  $("#buildBtn").disabled = !formRefs.length;
  const fill = $("#fillBtn"), n = editing?.auto_candidates || 0;
  fill.hidden = !editing; fill.disabled = !n;
  fill.innerHTML = `${ic("addPhoto")}Fill from found drawings${n ? ` (${n} found)` : ""}`;
  fill.title = n ? `Copies up to ${autoLimit} confirmed drawings into the references (Settings → Automatic references)` : "No confirmed drawings yet: use Find more, or ✓ drawings in search";
}
let autoLimit = 5;
$("#fillBtn").onclick = async () => {
  if (!editing) return;
  try {
    const r = await api(`/api/characters/${editing.id}/refs/auto`, { method: "POST" });
    formRefs = r.refs; renderRefs(); loadCharacters();
    snack(r.added ? `Added ${r.added} drawing${r.added > 1 ? "s" : ""} as references` : (r.limit ? "No new drawings to add" : "The automatic limit is used up by your own references (see Settings)"));
  } catch (e) { snack(e.message); }
};

async function saveChar(quiet) {
  const f = Object.fromEntries(new FormData(charForm));
  if (!f.name.trim()) { charForm.name.focus(); throw new Error("Give the character a name first"); }
  const r = await api("/api/characters", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: editing?.id || null, name: f.name, aliases: f.aliases, description: f.description }) });
  editing = { ...(editing || {}), id: r.id, name: f.name };
  $("#charFormTitle").textContent = `Edit ${f.name}`;
  if (!quiet) loadCharacters();
  return r.id;
}

async function addRefs(files) {
  files = files.filter((f) => f && f.type.startsWith("image/"));
  if (!files.length) return;
  let id;
  try { id = editing?.id || await saveChar(true); } catch (e) { return snack(e.message); }
  const fd = new FormData(); files.forEach((f) => fd.append("files", f, f.name || "pasted.png"));
  renderRefs(files.length);
  try {
    const r = await api(`/api/characters/${id}/refs`, { method: "POST", body: fd });
    formRefs = r.refs;
    if (r.errors.length) snack(r.errors.join(" · "));
  } catch (e) { snack(e.message); }
  renderRefs(); loadCharacters();
}
// drag & drop straight onto the strip
const strip = $("#refStrip");
strip.addEventListener("dragover", (e) => { e.preventDefault(); strip.classList.add("drag"); });
strip.addEventListener("dragleave", () => strip.classList.remove("drag"));

$("#buildBtn").onclick = async () => {
  const st = $("#buildStatus"), btn = $("#buildBtn");
  let id;
  try { id = editing?.id || await saveChar(true); } catch (e) { return snack(e.message); }
  btn.disabled = true; st.hidden = false; st.className = "ai-note";
  st.innerHTML = `<span class="spinner"></span><span>The AI is studying ${formRefs.length} image${formRefs.length > 1 ? "s" : ""}… this can take a minute.</span>`;
  loading(true);
  try {
    const r = await api(`/api/characters/${id}/profile`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ notes: charForm.notes.value }) });
    charForm.description.value = r.description;
    st.innerHTML = `${ic("sparkle")}<span>Here's what the AI sees. Fix anything wrong, then press <b>Save</b>.</span>`;
    charForm.description.focus();
  } catch (e) {
    st.className = "ai-note err"; st.innerHTML = `${ic("warning")}<span>${esc(e.message)}</span>`;
  } finally { btn.disabled = !formRefs.length; loading(false); }
};

function editChar(c) {
  editing = c ? { ...c } : null;
  formRefs = c?.refs ? [...c.refs] : [];
  charForm.reset();
  charForm.name.value = c?.name || ""; charForm.aliases.value = c?.aliases || ""; charForm.description.value = c?.description || "";
  const feat = $("#cFeatures");
  feat.hidden = !c?.ai_features;
  feat.innerHTML = c?.ai_features ? `<b>What the AI sees in the references</b> (written once from the first 3 references, used in every check; remade when they change): ${esc(c.ai_features)}` : "";
  $("#charFormTitle").textContent = c ? `Edit ${c.name}` : "Add a character";
  $("#buildStatus").hidden = true;
  renderRefs();
}
function openCharDialog(c) {
  editChar(c || null);
  const d = $("#charDlg");
  if (!d.open) d.showModal();
  setTimeout(() => (c ? null : charForm.name.focus()), 50);
}
function closeCharDialog() { $("#charDlg").close(); }
$("#charDlg").addEventListener("close", () => editChar(null));
$("#charCancel").onclick = closeCharDialog;
$("#addCharFab").onclick = () => openCharDialog(null);

function scanBox(c) {
  const s = c.scan, k = c.checks;
  if (!c.refs.length) return "";
  let html = "";
  if (s?.state === "running" && s.phase === "references") html = `<span class="spinner"></span> Found ${s.found}. Updating references${c.description ? "" : " and writing a description"}…`;
  else if (s?.state === "running") html = `<div class="lbl"><span>Checking drawings… found ${s.found}</span><span>${s.done + (s.skipped || 0)} / ${s.total || "…"}</span></div>${meter(s.done + (s.skipped || 0), s.total)}`;
  else if (s?.state === "error") html = `<b>Scan stopped:</b> Ollama kept failing. Press <b>Find more</b> to continue.<details><summary>Details</summary>${esc(s.error || "")}</details>`;
  else if (s && s.total === 0) html = `Nothing left to check: every drawing has already been checked for ${esc(c.name)}. Use <b>Check again</b> to have the AI look at everything again.`;
  else if (s) html = `This run: <b>${s.found}</b> found in ${s.done} checked${s.state === "stopped" ? " (stopped)" : ""}.${s.skipped ? ` ${s.skipped} skipped (Ollama error).` : ""}${s.refs_added ? ` Added <b>${s.refs_added}</b> to references.` : ""}${s.profile_written ? " Description written." : ""}`;
  if (k && k.total) {
    const yes = k.ai_yes + k.user_yes, no = k.ai_no + k.user_no;
    html += `<div class="tally"><span title="Confirmed as ${esc(c.name)} (by AI ${k.ai_yes}, by you ${k.user_yes})">✓ ${yes} yes</span>
      <span title="Not ${esc(c.name)} (by AI ${k.ai_no}, by you ${k.user_no})">✕ ${no} no</span>
      ${k.ai_unsure ? `<span title="The AI thought these are ${esc(c.name)} but wasn't sure enough. They're shown first under “Maybe ${esc(c.name)}?” when you search the name.">? ${k.ai_unsure} unsure</span>` : ""}
      <span title="Never compared with the reference yet">${k.unchecked} not checked yet</span></div>`;
  }
  return html ? `<div class="scan ${s?.state === "error" ? "err" : ""}">${html}</div>` : "";
}
let charPoll = null;
let charLoadSeq = 0;
async function loadCharacters() {
  // several things ask for a refresh (opening the tab, saving, the scan poll); only the newest answer is drawn,
  // and the cards are swapped in at once, so they never vanish for a moment or show up twice
  const seq = ++charLoadSeq;
  let list, prefs = null;
  try { [list, prefs] = await Promise.all([api("/api/characters"), api("/api/settings").catch(() => null)]); }
  catch (e) { if (seq === charLoadSeq) snack(e.message); return; }
  if (seq !== charLoadSeq) return;
  if (prefs) autoLimit = prefs.auto_ref_limit;
  clearTimeout(charPoll);
  if (list.some((c) => c.scan?.state === "running") && !$("#tab-characters").hidden) charPoll = setTimeout(loadCharacters, 2500);
  const target = $("#charList");
  const box = document.createElement("div");
  if (editing) { const cur = list.find((c) => c.id === editing.id); if (cur) { formRefs = cur.refs; editing.auto_candidates = cur.auto_candidates; renderRefs(); } }
  if (!list.length) { target.innerHTML = `<div class="empty">${ic("person")}<div class="t">No characters yet</div><div>Add your OCs above. Reference images are the easiest way.</div></div>`; return; }
  list.forEach((c) => {
    const el = document.createElement("div");
    el.className = "char-card";
    const av = c.refs.length ? `<img src="${c.refs[0].url}" alt="">` : esc(c.name[0]?.toUpperCase() || "?");
    el.innerHTML = `
      <div class="char-head"><div class="avatar">${av}</div>
        <div><div class="n">${esc(c.name)}${c.description ? "" : ` <span class="warn-ic" title="No description yet: edit the character and press “Describe from images”">${ic("warning")}</span>`}</div><div class="c">${c.count} drawing${c.count === 1 ? "" : "s"}${c.aliases ? " · also " + esc(c.aliases) : ""}${c.refs.length ? ` · ${c.refs.length} reference${c.refs.length > 1 ? "s" : ""}` : ""}</div></div></div>
      ${c.refs.length > 1 ? `<div class="mini-refs">${c.refs.slice(0, 5).map((r) => `<img src="${r.url}" alt="" data-full="${r.url}">`).join("")}</div>` : ""}
      <div class="d">${esc(c.description) || `<i>No description yet. ${c.refs.length ? "Edit and press “Describe from images”." : c.auto_candidates ? "Edit, press “Fill from found drawings”, then “Describe from images”." : "Edit and add a reference image, or use “Use as reference” on a drawing."}</i>`}</div>
      ${scanBox(c)}
      <div class="row">
        ${c.refs.length ? (c.scan?.state === "running" ? `<button class="btn text" data-act="stop">${ic("pause")}Stop</button>`
          : `<button class="btn tonal sm ai-only" data-act="scan" title="The AI compares the most likely drawings side by side with the first reference image and tags matches">${ic("sparkle")}Find more</button>`) : ""}
        <button class="btn text sm" data-act="find" title="Search for ${esc(c.name)}">${ic("search")}Show</button>
        <span class="spacer"></span>
        <button class="icon-btn" data-act="edit" title="Edit">${ic("edit")}</button>
        <button class="icon-btn" data-act="del" title="Delete">${ic("delete")}</button>
      </div>
      ${(c.checks?.ai_no || c.checks?.ai_yes) && c.scan?.state !== "running" ? `<div class="row2">
        ${c.checks?.ai_no ? `<button class="btn text sm ai-only" data-act="reset" title="Forget the AI's “no” answers, so those drawings can be checked again by Find more or Build everything. The AI's yes answers and all of yours are kept. Doesn't start anything.">${ic("refresh")}Check again</button>` : ""}
        ${c.checks?.ai_yes ? `<button class="btn text sm" data-act="forget" title="Take back everything the AI decided was ${esc(c.name)}: its yes answers, the tags it added and automatic references from those drawings. Your own ✓/✕, tags and references stay.">${ic("delete")}Forget AI finds</button>` : ""}
      </div>` : ""}`;
    el.querySelectorAll("img[data-full]").forEach((im) => (im.onclick = () => lightbox(im.dataset.full)));
    el.querySelector("[data-act=edit]").onclick = () => openCharDialog(c);
    el.querySelector("[data-act=scan]")?.addEventListener("click", async () => {
      try { await api(`/api/characters/${c.id}/scan`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); loadCharacters(); }
      catch (e) { snack(e.message); }
    });
    el.querySelector("[data-act=reset]")?.addEventListener("click", async () => {
      if (!confirm(`Forget the AI's ${c.checks.ai_no} “no” answers for ${c.name}?\n\nThose drawings can then be checked again by Find more or Build everything. The AI's “yes” answers and your own ✓/✕ are kept. Nothing starts now.`)) return;
      try {
        const r = await api(`/api/characters/${c.id}/scan/reset`, { method: "POST" });
        snack(`${c.name}: ${r.forgotten} AI “no” answers forgotten`);
        loadCharacters();
      } catch (e) { snack(e.message); }
    });
    el.querySelector("[data-act=forget]")?.addEventListener("click", async () => {
      if (!confirm(`Take back the AI's ${c.checks.ai_yes} “yes, this is ${c.name}” answers, the ${c.name} tags it added and automatic references made from those drawings?\n\nKept: your own ✓/✕ answers, your tags, references you added yourself, and drawings with “${c.name}” in the file or folder name.`)) return;
      try {
        const r = await api(`/api/characters/${c.id}/forget-ai-finds`, { method: "POST" });
        snack(`${c.name}: ${r.answers} AI answers, ${r.tags} tags and ${r.refs} automatic references removed`);
        loadCharacters();
      } catch (e) { snack(e.message); }
    });
    el.querySelector("[data-act=stop]")?.addEventListener("click", async () => { await api(`/api/characters/${c.id}/scan/stop`, { method: "POST" }); });
    el.querySelector("[data-act=find]").onclick = () => { q.value = c.name; $("#clearBtn").hidden = false; $("#searchForm").requestSubmit(); };
    el.querySelector("[data-act=del]").onclick = async () => {
      if (confirm(`Delete ${c.name} and its reference images? Drawings stay tagged until they are described again.`)) {
        await api("/api/characters/" + c.id, { method: "DELETE" }); if (editing?.id === c.id) editChar(null); loadCharacters();
      }
    };
    box.appendChild(el);
  });
  target.replaceChildren(...box.childNodes);
}
charForm.onsubmit = async (e) => {
  e.preventDefault();
  try {
    await saveChar(false);
    const { name, id } = editing; const hasRefs = formRefs.length > 0; closeCharDialog(); loadCharacters();
    if (hasRefs && aiOn) snack(`${name} saved. Look for ${name} in your drawings?`, "Find more",
      () => api(`/api/characters/${id}/scan`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).then(loadCharacters).catch((e) => snack(e.message)));
    else snack(`${name} saved`);
  } catch (err) { snack(err.message); }
};
renderRefs();

// ---------------------------------------------------------------- status
const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);
const meter = (a, b) => `<div class="meter"><i style="width:${pct(a, b)}%"></i></div>`;
let lastStatus = null;
// bottom-left progress rows: a row that's no longer reported (or reached its total) is shown once more, full,
// with a fold-away animation, then dropped
let dsShown = {};
function dsRows(rows) {
  const now = {};
  let html = "";
  for (const r of rows) {
    if (r.total && r.done >= r.total) continue;
    now[r.key] = r;
    html += `<div class="ds-row"><div class="lbl"><span>${r.label}</span><span>${r.done.toLocaleString()} / ${r.total.toLocaleString()}${r.extra || ""}</span></div>${meter(r.done, r.total)}</div>`;
  }
  for (const [k, r] of Object.entries(dsShown)) {
    if (now[k] || r.closing) continue;
    html += `<div class="ds-row closing"><div class="lbl"><span>${r.label}</span><span>${ic("check")}Done</span></div>${meter(1, 1)}</div>`;
    now[k] = { ...r, closing: true };
  }
  // rows that have finished closing are forgotten on the next round
  for (const k of Object.keys(now)) if (now[k].closing && dsShown[k]?.closing) delete now[k];
  dsShown = now;
  return html;
}
async function loadStatus() {
  let s;
  try { s = await api("/api/status"); } catch {
    $("#banner").innerHTML = `<div class="banner error">${ic("warning")}<div>The ArtFindR server is not responding.</div></div>`; return;
  }
  lastStatus = s;
  const i = s.index, o = s.ollama;
  const working = i.scanning || i.indexing_file || i.captioning_file || i.auto_checks;
  const short = (p) => esc((p || "").split("/").pop());

  if (typeof i.ai_enabled === "boolean" && i.ai_enabled !== aiOn) applyAI(i.ai_enabled);
  // banner for problems that need the user
  let banner = "";
  if (i.desktop && !i.library.length) banner = `<div class="banner info">${ic("folderAdd")}<div class="grow"><b>Welcome to ArtFindR.</b>
      Choose the folders with your drawings to start. They're only read, never changed.</div>
      <button class="btn filled" onclick="showTab('settings');$('#libAdd').click()">Add folders</button></div>`;
  else if (i.desktop && i.library.some((f) => !f.online)) banner = `<div class="banner">${ic("warning")}<div><b>Not reachable:</b>
      ${i.library.filter((f) => !f.online).map((f) => `<code>${esc(f.host)}</code>`).join(", ")}. Its drawings stay searchable and are checked again when it's back.</div></div>`;
  else if (o.disabled) banner = "";                      // AI features off: nothing to warn about
  else if (!o.reachable) banner = `<div class="banner">${ic("warning")}<div><b>Can't reach Ollama</b> at <code>${esc(o.url)}</code>. Picture and file-name search still work. AI descriptions continue when Ollama is back.</div></div>`;
  else if (!o.vision_model_ready) banner = `<div class="banner">${ic("warning")}<div><b>Model missing.</b> On the Ollama computer run <code>ollama pull ${esc(o.vision_model)}</code></div></div>`;
  else if (i.ai_error && !/cannot reach ollama/i.test(i.ai_error)) banner = `<div class="banner error">${ic("warning")}<div>${esc(i.ai_error)}</div></div>`;
  if (!banner && !o.disabled && !i.auto_describe && !i.describe_now && i.describe_pending > 0 && !localStorage.getItem("ds-hide-describe")) {
    banner = `<div class="banner info">${ic("info")}<div class="grow"><b>${i.describe_pending} drawing${i.describe_pending > 1 ? "s have" : " has"} no AI description yet.</b>
      Text search only uses their file and folder names until they're described.</div>
      <button class="btn filled" onclick="act('/api/ai/describe-all','Describing drawings…')">Describe now</button>
      <button class="btn text" onclick="localStorage.setItem('ds-hide-describe','1');loadStatus()">Later</button></div>`;
  }
  $("#banner").innerHTML = banner;
  $("#statusDot").className = "dot " + (banner ? "warn" : working ? "busy" : "");

  const busyNow = i.scanning || i.indexing_file || i.captioning_file || i.auto_checks || window.__build?.state === "running";
  $("#drawerStatus").classList.toggle("busy", !!busyNow);
  // progress bars only for work that is going on; a finished one shows full for a moment, then folds away
  const filesTotal = i.files - (i.files_error || 0);
  const rows = [];
  if (i.files_ok < filesTotal) rows.push({ key: "files", label: "Files indexed", done: i.files_ok, total: filesTotal, extra: skippedIcon(i) });
  if (i.captioned < i.items && (i.auto_describe || i.describe_now)) rows.push({ key: "ai", label: "Described by AI", done: i.captioned, total: i.items });
  if (i.auto_checks) rows.push({ key: "checks", label: "Checking for characters", done: i.auto_checks.done, total: i.auto_checks.total });
  if (i.views) rows.push({ key: "views", label: i.views.size ? `Building ${i.views.size} px previews` : "Removing previews", done: i.views.done, total: i.views.total });
  const rowsHtml = dsRows(rows);
  const lines = [
    !i.auto_describe && !i.describe_now && i.describe_pending ? `<div class="now">AI descriptions: manual · ${i.describe_pending} waiting</div>` : "",
    i.files_refresh && !i.views ? `<div class="now" title="Your files are read again in the background (for example after an update that reads them better); search works meanwhile and your tags are kept.">Re-reading files · ${i.files_refresh.toLocaleString()} left</div>` : "",
    i.scanning ? `<div class="now">Scanning folders…</div>` : i.indexing_file ? `<div class="now">Reading ${short(i.indexing_file)}${i.indexing_alone ? ` (big file, alone)` : i.indexing_count > 1 ? ` + ${i.indexing_count - 1} more` : ""}</div>`
      : i.captioning_file ? `<div class="now">AI: ${short(i.captioning_file)}</div>` : "",
  ].join("");
  const idle = !rowsHtml && !lines && window.__build?.state !== "running";
  $("#drawerStatus").innerHTML = `<span class="ds-spin" title="Working…"></span>${rowsHtml}${lines}
    ${idle ? `<div class="now ds-idle">${ic("check")}Everything is up to date · ${i.files_ok.toLocaleString()} files</div>` : ""}
    <div class="now" style="opacity:.6">ArtFindR ${esc(s.version || "")}</div>`;

  const t = $("#describeBtn");
  if (i.describe_now) { t.innerHTML = `${ic("pause")}Stop describing`; t.onclick = () => act("/api/ai/stop", "Stopped. Drawings that are already described keep their descriptions"); }
  else { t.innerHTML = `${ic("sparkle")}Describe all now${i.describe_pending ? ` (${i.describe_pending})` : ""}`; t.disabled = !i.describe_pending && !i.auto_describe;
    t.onclick = () => act("/api/ai/describe-all", `Describing ${i.describe_pending} drawings…`); }

  if (!$("#tab-status").hidden || window.__build?.state === "running") loadBuild();
  if (window.__build?.state === "running") {
    const b = window.__build;
    $("#drawerStatus").insertAdjacentHTML("beforeend", `<div class="lbl" style="margin-top:12px"><span>Build everything</span><span>${b.done} / ${b.total || "…"}</span></div>${meter(b.done, b.total)}
      <div class="now">${b.phase === "drawings" ? `Drawings · ${fmtDur(b.eta_seconds)} left` : b.phase === "pictures" ? `Comparing pictures · ${fmtDur(b.eta_seconds)} left` : b.phase === "characters" ? "Describing characters" : b.phase === "references" ? "Filling references" : "Starting"}</div>`);
  }
  if (!$("#tab-status").hidden) {
    const lk = i.likeness || {};
    $("#statusCards").innerHTML = `
      <div class="stat"><div class="k">Files</div><div class="v">${i.files_ok}<small> / ${i.files - (i.files_error || 0)}${skippedIcon(i)}</small></div>${meter(i.files_ok, i.files - (i.files_error || 0))}</div>
      <div class="stat"><div class="k">Described by AI</div><div class="v">${i.captioned}<small> / ${i.items}</small></div>${meter(i.captioned, i.items)}</div>
      <div class="stat${i.files_error ? " clickable" : ""}" ${i.files_error ? `onclick="showUnreadable()" title="Show the files and why"` : ""}><div class="k">Unreadable files${i.files_error ? " · show" : ""}</div><div class="v">${i.files_error}</div></div>
      <div class="stat"><div class="k">AI failures</div><div class="v">${i.caption_errors}</div></div>
      ${i.auto_checks ? `<div class="stat" title="New and changed drawings are checked against the 1–2 characters they look most like (Settings → My characters). ${i.auto_checks.left.toLocaleString()} left."><div class="k">Checking for characters</div><div class="v">${i.auto_checks.done.toLocaleString()}<small> / ${i.auto_checks.total.toLocaleString()}</small></div>${meter(i.auto_checks.done, i.auto_checks.total)}</div>` : ""}
      ${i.views ? `<div class="stat" title="Settings → Library → Preview size for layered files"><div class="k">${i.views.size ? `Previews · ${i.views.size} px` : "Removing previews"}</div><div class="v">${i.views.done.toLocaleString()}<small> / ${i.views.total.toLocaleString()}</small></div>${meter(i.views.done, i.views.total)}</div>` : ""}
      ${lk.model ? `<div class="stat" title="How much each drawing looks like your characters. Used to choose which drawings the AI checks for each character."><div class="k">Picture likeness</div><div class="v">${(lk.pictures_embedded || 0).toLocaleString()}<small> / ${(lk.pictures_total || 0).toLocaleString()}</small></div>${meter(lk.pictures_embedded || 0, lk.pictures_total || 0)}</div>` : ""}`;
    $("#statusDetail").innerHTML = `<dl class="kv">
      ${i.desktop ? `<dt>Drawings folders</dt><dd>${i.library.length ? i.library.map((f) => `<code>${esc(f.host)}</code>${f.online ? "" : ` <span class="bad">not reachable</span>`}`).join("<br>") : `none yet · <a href="#" onclick="showTab('settings');return false">Settings → Library → Add folders</a>`} · read-only</dd>`
        : `<dt>Drawings folder</dt><dd><code>${esc(i.drawings_root_host)}</code> · read-only</dd>`}
      ${o.disabled ? `<dt>AI features</dt><dd>Off · <a href="#" onclick="showTab('settings');return false">Settings → Ollama and AI</a>. Picture search, file names, tags and characters work; earlier AI results are kept.</dd>` : `<dt>Ollama</dt><dd>${o.reachable ? `<span class="ok">Connected</span>` : `<span class="bad">Not reachable</span>`} · <code>${esc(o.url)}</code></dd>
      <dt>Vision model</dt><dd><code>${esc(s.config.vision_model)}</code> ${o.vision_model_ready ? `<span class="ok">ready</span>` : `<span class="bad">missing</span>`}</dd>
      <dt>Embedding model</dt><dd><code>${esc(s.config.embed_model || "off")}</code> ${o.embed_model_ready ? `<span class="ok">ready</span>` : `<span class="bad">missing — keyword search only</span>`}</dd>
      <dt>Check model</dt><dd><code>${esc(o.check_model || s.config.vision_model)}</code> ${o.check_model_ready ? `<span class="ok">ready</span>` : `<span class="bad">missing — run on the Ollama computer: ollama pull ${esc(o.check_model || "")}</span>`} · character checks</dd>
      <dt>Picture model</dt><dd>${lk.model ? `<code>${esc(lk.model)}</code> ${o.image_embed_model_ready && !lk.error ? `<span class="ok">ready</span>` : `<span class="bad">${esc(lk.error || "missing — run: ollama pull " + lk.model)}</span>`} · finds characters` : "off (characters are ranked by colours and descriptions)"}</dd>`}
      <dt>Last scan</dt><dd>${i.last_scan ? new Date(i.last_scan * 1000).toLocaleTimeString() + ` · took ${i.last_scan_seconds}s` : "—"} · every ${s.config.rescan_minutes} min</dd>
      <dt>Layers</dt><dd>${s.config.index_psd_layers ? `${(i.layers || 0).toLocaleString()} layers of PSD/SAI/SAI 2/Clip Studio/GIMP files indexed for picture search` : "not indexed (Settings)"}</dd>
      <dt>Now</dt><dd>${window.__build?.state === "running" ? "Build everything is running (see above)" : i.scanning ? "Scanning folders" : i.indexing_file ? "Reading " + short(i.indexing_file) : i.captioning_file ? "AI describing " + short(i.captioning_file) : i.auto_checks ? `Checking new drawings for characters · ${i.auto_checks.left.toLocaleString()} left` : i.describe_pending && !i.auto_describe ? `Waiting: ${i.describe_pending} drawings without AI description (manual mode)` : "Idle"}</dd>
    </dl>`;
  }
}
// ---------------------------------------------------------------- build everything
let buildMode = localStorage.getItem("ds-build-mode") || "best", buildFill = true;
let buildPer = +(localStorage.getItem("ds-build-per") || 300);
const fmtDur = (s) => s == null ? "…" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
async function loadBuild() {
  // don't redraw the card while you're typing in it (it would eat your keystrokes)
  const typing = document.activeElement && $("#buildBody")?.contains(document.activeElement) && document.activeElement.tagName === "INPUT" && document.activeElement.type === "number";
  if (typing) return;
  let d;
  try { d = await api(`/api/build?mode=${buildMode}&n=${buildPer}`); } catch { return; }
  const s = d.status, e = d.estimate, run = s.state === "running";
  const body = $("#buildBody");
  // drawer line
  window.__build = s;
  if (run) {
    const phases = ["characters", "pictures", "drawings", "references"], idx = phases.indexOf(s.phase);
    const names = { characters: "Describe characters", pictures: "Compare pictures", drawings: s.mode === "best" ? "Check best matches" : "Describe + check drawings", references: "Fill references" };
    body.innerHTML = `<div class="build-prog">
      <div class="steps">${phases.map((p, k) => `<span class="step ${k < idx ? "ok" : k === idx ? "on" : ""}">${k + 1}. ${names[p]}</span>`).join("")}</div>
      <div class="lbl"><span>${s.current ? esc(s.current) : "Starting…"}</span><span>${s.done} / ${s.total || "…"}${s.phase === "drawings" || s.phase === "pictures" ? ` · ${fmtDur(s.eta_seconds)} left` : ""}</span></div>
      ${meter(s.done, s.total)}
      <div class="build-stats"><span>Described <b>${s.described || 0}</b></span><span>Character checks <b>${s.checks || 0}</b></span>
        ${Object.entries(s.found || {}).map(([n, k]) => `<span>${esc(n)} <b>${k}</b></span>`).join("")}
        ${s.errors ? `<span class="bad">Errors ${s.errors} (skipped, retried next run)</span>` : ""}</div>
      <div class="build-row" style="margin-top:14px"><button class="btn outlined" id="buildStop">${ic("pause")}Stop</button>
        <span class="muted">Mode: ${esc(s.mode)}. You can close this page, it keeps running.</span></div></div>`;
    $("#buildStop").onclick = async () => { await api("/api/build/stop", { method: "POST" }); snack("Stopping after the current drawing…"); };
    return;
  }
  const last = s.state && s.state !== "idle" ? `<div class="build-stats" style="margin:0 0 12px">${s.state === "done" ? "Last run finished" : s.state === "stopped" ? "Last run was stopped" : `<span class="bad">Last run stopped with an error: ${esc(s.error || "")}</span>`}
      · described <b>${s.described || 0}</b> · checks <b>${s.checks || 0}</b>${s.refs_added ? ` · references added <b>${s.refs_added}</b>` : ""}
      ${Object.entries(s.found || {}).map(([n, k]) => `· ${esc(n)} <b>${k}</b>`).join(" ")}</div>` : "";
  const nothing = !e.to_describe && !e.checks && !e.profiles;
  body.innerHTML = `
    <div class="modes">${Object.entries(d.modes).map(([k, v]) => `<label class="mode"><input type="radio" name="bmode" value="${k}" ${k === buildMode ? "checked" : ""}>
      <div><b>${k === "best" ? "Best matches (recommended)" : k === "quick" ? "Describe only" : k[0].toUpperCase() + k.slice(1)}</b><span>${esc(v)}</span></div></label>`).join("")}</div>
    ${buildMode === "best" ? `<label class="check" style="margin:4px 0 8px">Drawings per character: <input type="number" id="buildPer" class="num" min="10" max="5000" step="50" value="${buildPer}"></label>` : ""}
    <label class="check"><input type="checkbox" id="buildFill" ${buildFill ? "checked" : ""}>Afterwards, fill each character's references from the drawings that were found</label>
    <div class="build-est">${e.items} drawings · ${e.to_describe} to describe · ${e.characters} character${e.characters === 1 ? "" : "s"} with references${e.profiles ? ` (${e.profiles} without description: written first)` : ""}
      · ${e.checks.toLocaleString()} character check${e.checks === 1 ? "" : "s"} left${e.same_as_thorough && e.characters && (buildMode === "normal" || buildMode === "thorough") ? ` <span class="muted">(with ${e.characters} character${e.characters === 1 ? "" : "s"}, Normal and Thorough do the same work)</span>` : ""}<br>
      ≈ <b>${e.requests.toLocaleString()}</b> AI requests: roughly <b>${e.hours_low}–${e.hours_high} h</b> on a 4 GB GPU${e.characters ? "" : ". Add reference images to your characters first, otherwise only descriptions are made"}.</div>
    ${last}
    <div class="build-row"><button class="btn filled" id="buildGo" ${nothing && s.state !== "stopped" ? "disabled" : ""}>${ic("play")}${s.state === "stopped" || s.state === "error" ? "Continue" : "Start"}</button>
      ${nothing ? `<span class="muted">Everything is up to date for this mode.</span>` : ""}</div>`;
  body.querySelectorAll("input[name=bmode]").forEach((r) => (r.onchange = () => { buildMode = r.value; localStorage.setItem("ds-build-mode", buildMode); loadBuild(); }));
  $("#buildFill").onchange = (ev) => (buildFill = ev.target.checked);
  if ($("#buildPer")) {
    const apply = (ev) => { buildPer = Math.max(10, Math.min(5000, +ev.target.value || 300)); localStorage.setItem("ds-build-per", buildPer); ev.target.blur(); loadBuild(); };
    $("#buildPer").onchange = apply;
    $("#buildPer").onkeydown = (ev) => { if (ev.key === "Enter") apply(ev); };
  }
  $("#buildGo").onclick = async () => {
    try { await api("/api/build", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode: buildMode, fill_refs: buildFill, per_char: buildPer }) }); snack("Build everything started"); loadBuild(); }
    catch (err) { snack(err.message); }
  };
}

$("#setAI").onchange = async (e) => {
  if (!e.target.checked) {                 // turning off: show what changes first
    e.target.checked = true;
    $("#aiOffDlg").showModal();
    return;
  }
  if (await saveSetting({ ai_enabled: true }, "AI features on: describing and character finding continue where they stopped")) applyAI(true);
  else e.target.checked = false;
};
$("#aiOffCancel").onclick = () => $("#aiOffDlg").close();
$("#aiOffGo").onclick = async () => {
  $("#aiOffDlg").close();
  if (await saveSetting({ ai_enabled: false }, "AI features off. Everything the AI made so far is kept")) applyAI(false);
};
async function loadSettings() {
  const s = await api("/api/settings");
  applyAI(s.ai_enabled !== false);
  $("#setAuto").checked = !!s.auto_describe; $("#setRefs").value = s.auto_ref_limit; $("#setParallel").value = s.ai_parallel;
  $("#setFill").checked = !!s.auto_fill_refs; $("#setProfile").checked = !!s.auto_profile; $("#setSkip").value = s.likeness_skip;
  $("#setFound").value = s.found_probability;
  $("#setOllamaUrl").value = s.ollama_url || "";
  $("#setVisionModel").value = s.vision_model || "";
  $("#setEmbedModel").value = s.embed_model || "";
  $("#setEmbedCpu").checked = !!s.embed_on_cpu;
  $("#setImageModel").value = s.image_embed_model || "";
  $("#setLlmSize").value = s.llm_image_size;
  $("#setRescan").value = s.rescan_minutes;
  $("#setWorkers").value = s.index_workers;
  $("#setAutoCheck").checked = !!s.auto_check_new;
  $("#setCheckModel").value = s.check_model || "";
  $("#setCheckSize").value = s.check_size;
  $("#setViewSize").value = s.view_size;
  api("/api/excluded").then(renderExclList).catch(() => {});
  api("/api/library").then(renderLibrary).catch(() => {});
  viewDefault = s.view_default || "fill"; markSeg($("#setViewDefault"), viewDefault);

  $("#setLayers").checked = !!s.index_layers;
}
async function saveSetting(values, msg) {
  try { await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(values) }); snack(msg); loadStatus(); return true; }
  catch (e) { snack(e.message); return false; }
}
$("#setAuto").onchange = (e) => saveSetting({ auto_describe: e.target.checked }, e.target.checked ? "New drawings will be described automatically" : "AI descriptions are now manual");
$("#setLayers").onchange = (e) => saveSetting({ index_layers: e.target.checked }, e.target.checked ? "Layers will be indexed: PSD and SAI files are being re-read" : "Layers removed from the index: PSD and SAI files are being re-read");
// ---------------------------------------------------------------- model fields: a dropdown of every installed model
// (the browser's own suggestion list only shows models matching what is already typed, so a filled-in field
// showed nothing until it was cleared). Click: all models; type: filtered; arrows + Enter; Esc closes.
const modelMenu = { input: null, items: [], active: -1 };
function modelChoices(filter) {
  const all = lastStatus?.ollama?.models || [];
  const f = filter.trim().toLowerCase();
  return f ? all.filter((m) => m.toLowerCase().includes(f)) : all;
}
function drawModelMenu(filter = "") {
  const inp = modelMenu.input, menu = $("#modelMenu");
  if (!inp) return;
  const models = modelChoices(filter);
  const cur = inp.value.trim();
  const empty = { v: "", label: inp.dataset.empty || "None" };
  modelMenu.items = [...(empty && !filter ? [empty] : []), ...models.map((m) => ({ v: m, label: m }))];
  if (!modelMenu.items.length) {
    menu.innerHTML = `<div class="mm-none">${(lastStatus?.ollama?.models || []).length ? "No installed model matches" : "No models found: is Ollama reachable?"}</div>`;
  } else {
    menu.innerHTML = modelMenu.items.map((it, k) => `<button type="button" role="option" data-k="${k}" class="${it.v === cur ? "cur" : ""} ${k === modelMenu.active ? "act" : ""}">
      ${it.v ? esc(it.label) : `<span class="mm-empty">${esc(it.label)}</span>`}${it.v === cur ? ic("check") : ""}</button>`).join("");
  }
  const r = inp.getBoundingClientRect();
  menu.style.left = `${Math.max(8, Math.min(r.left, innerWidth - Math.max(r.width, 260) - 8))}px`;
  menu.style.width = `${Math.max(r.width, 260)}px`;
  const below = innerHeight - r.bottom;
  if (below < 220 && r.top > below) { menu.style.top = ""; menu.style.bottom = `${innerHeight - r.top + 4}px`; }
  else { menu.style.bottom = ""; menu.style.top = `${r.bottom + 4}px`; }
  menu.hidden = false;
  menu.querySelector(".act")?.scrollIntoView({ block: "nearest" });
}
function openModelMenu(inp) {
  modelMenu.input = inp; modelMenu.active = -1; modelMenu.typed = false;
  drawModelMenu("");
}
function closeModelMenu() { $("#modelMenu").hidden = true; modelMenu.input = null; }
function pickModel(k) {
  const inp = modelMenu.input, it = modelMenu.items[k];
  if (!inp || !it) return;
  closeModelMenu();
  if (inp.value.trim() !== it.v) { inp.value = it.v; inp.dispatchEvent(new Event("change")); }
}
$("#modelMenu").addEventListener("mousedown", (e) => e.preventDefault());       // keep the field focused
$("#modelMenu").addEventListener("click", (e) => { const b = e.target.closest("button[data-k]"); if (b) pickModel(+b.dataset.k); });
$$("input[data-models]").forEach((inp) => {
  inp.addEventListener("focus", () => openModelMenu(inp));
  inp.addEventListener("click", () => { if (modelMenu.input !== inp) openModelMenu(inp); });
  inp.addEventListener("input", () => { modelMenu.input = inp; modelMenu.active = -1; modelMenu.typed = true; drawModelMenu(inp.value); });
  inp.addEventListener("blur", () => setTimeout(() => { if (modelMenu.input === inp) closeModelMenu(); }, 120));
  inp.addEventListener("keydown", (e) => {
    if ($("#modelMenu").hidden) { if (e.key === "ArrowDown") { openModelMenu(inp); e.preventDefault(); } return; }
    const n = modelMenu.items.length;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      modelMenu.active = n ? (modelMenu.active + (e.key === "ArrowDown" ? 1 : -1) + n) % n : -1;
      drawModelMenu(modelMenu.typed ? inp.value : "");
    } else if (e.key === "Enter" && modelMenu.active >= 0) { e.preventDefault(); pickModel(modelMenu.active); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeModelMenu(); }
  });
});
window.addEventListener("scroll", () => { if (modelMenu.input) drawModelMenu(modelMenu.typed ? modelMenu.input.value : ""); }, true);
window.addEventListener("resize", () => { if (modelMenu.input) closeModelMenu(); });

const txt = (id, key, msg) => ($(id).onchange = (e) => saveSetting({ [key]: e.target.value.trim() }, msg(e.target.value.trim())));
txt("#setOllamaUrl", "ollama_url", (v) => v ? `Ollama address: ${v}` : "Ollama address from the app settings (OLLAMA_URL)");
txt("#setVisionModel", "vision_model", (v) => v ? `Drawings are described with ${v}` : "Describing model from the app settings (VISION_MODEL)");
txt("#setEmbedModel", "embed_model", (v) => v ? `Meaning search uses ${v}; vectors are re-made in the background` : "Meaning search off: keyword search only");
txt("#setImageModel", "image_embed_model", (v) => v ? `Picture likeness uses ${v}` : "Picture likeness off");
$("#setEmbedCpu").onchange = (e) => saveSetting({ embed_on_cpu: e.target.checked }, e.target.checked ? "Text embeddings run on the CPU" : "Text embeddings run on the GPU");
$("#setLlmSize").onchange = (e) => saveSetting({ llm_image_size: +e.target.value }, `AI previews: ${e.target.value} px (for drawings read from now on)`);
$("#setRescan").onchange = (e) => saveSetting({ rescan_minutes: +e.target.value }, +e.target.value ? `Folders are scanned every ${e.target.value} min` : "Folders are only scanned when you press Rescan");
$("#setWorkers").onchange = (e) => saveSetting({ index_workers: +e.target.value }, +e.target.value ? `${e.target.value} files are read at the same time` : "Files read at the same time: automatic");
document.querySelectorAll("details.set-group").forEach((d) => {
  const key = "ds-set-" + d.dataset.group;
  try { if (localStorage.getItem(key) === "closed") d.open = false; } catch {}
  d.addEventListener("toggle", () => { try { localStorage.setItem(key, d.open ? "open" : "closed"); } catch {} });
});
$("#setAutoCheck").onchange = (e) => saveSetting({ auto_check_new: e.target.checked }, e.target.checked ? "New and changed drawings will be checked for your characters" : "New drawings are only checked by Find more / Build everything");
$("#setFill").onchange = (e) => saveSetting({ auto_fill_refs: e.target.checked }, e.target.checked ? "Found drawings will be added to references" : "References are only filled when you press the button");
$("#setProfile").onchange = (e) => saveSetting({ auto_profile: e.target.checked }, e.target.checked ? "Missing descriptions will be written automatically" : "Descriptions are only written when you press the button");
$("#setParallel").onchange = (e) => saveSetting({ ai_parallel: +e.target.value }, `${Math.max(1, Math.min(8, +e.target.value || 1))} AI request(s) at the same time`);
$("#setViewBuild").onclick = async () => {
  const v = Math.max(0, +$("#setViewSize").value || 0);
  try {
    const r = await api("/api/views/build", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ size: v }) });
    $("#setViewSize").value = r.size;
    snack(r.size ? `Building ${r.size} px previews for ${r.files.toLocaleString()} layered files. Progress is in the bottom-left panel` : `Removing the bigger previews from ${r.files.toLocaleString()} layered files`);
    loadStatus();
  } catch (e) { snack(e.message); }
};
$("#setViewDefault").onclick = (e) => {
  const b = e.target.closest("button[data-mode]"); if (!b) return;
  viewDefault = viewMode = b.dataset.mode; markSeg($("#setViewDefault"), viewDefault);
  saveSetting({ view_default: viewDefault }, viewDefault === "fill" ? "Drawings open filling the preview" : "Drawings open at their original size");
};
$("#setCheckSize").onchange = (e) => saveSetting({ check_size: +e.target.value }, `Character checks use ${Math.max(256, Math.min(1024, +e.target.value || 512))} px pictures`);
$("#setCheckModel").onchange = (e) => saveSetting({ check_model: e.target.value.trim() }, e.target.value.trim() ? `Character checks now use ${e.target.value.trim()}` : "Character checks use the vision model");
$("#setFound").onchange = (e) => saveSetting({ found_probability: +e.target.value }, `Found from ${Math.max(50, Math.min(99, +e.target.value || 90))} %; 50 % up to that = unsure (in Maybe)`);
$("#setSkip").onchange = (e) => saveSetting({ likeness_skip: +e.target.value }, +e.target.value ? `Drawings in the bottom ${Math.max(0, Math.min(90, +e.target.value))} % by likeness are skipped` : "Every drawing can be checked for every character");
$("#setRefs").onchange = (e) => saveSetting({ auto_ref_limit: +e.target.value }, `Up to ${e.target.value} automatic references per character`);

// ---------------------------------------------------------------- search box example (new one every page load)
const EXAMPLES_WITH = [
  "{a} flying at night", "{a} holding a sword", "sketch of {a}", "{a} sleeping", "{a} smiling",
  "{a} reference sheet", "{a} in the rain", "lineart of {a}", "{a} with wings spread", "{a} eating",
  "{a} in a forest", "{a} fighting", "chibi {a}", "{a} portrait", "{a} sitting on a rock", "{a} in winter",
  "{a} and {b} together", "{a} hugging {b}", "comic page with {a}", "{a} in armor", "{a} roaring",
  "{a} at sunset", "{a} lying down", "{a} back view", "{a} with a crown",
];
const EXAMPLES_PLAIN = [
  "dragon flying over mountains", "castle at sunset", "sketch of a hand", "comic page", "character turnaround",
  "girl with long hair", "night sky with stars", "wings study", "two characters fighting", "pixel art icon",
];
async function randomPlaceholder() {
  let names = [];
  try { names = (await api("/api/characters")).map((c) => c.name).filter(Boolean); } catch {}
  const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
  let ex;
  if (names.length && Math.random() < 0.85) {
    const a = pick(names), others = names.filter((n) => n !== a);
    const pool = others.length ? EXAMPLES_WITH : EXAMPLES_WITH.filter((t) => !t.includes("{b}"));
    ex = pick(pool).replace("{a}", a).replace("{b}", others.length ? pick(others) : a);
  } else ex = pick(EXAMPLES_PLAIN);
  $("#q").placeholder = `Search your drawings — “${ex}”`;
}
randomPlaceholder();

setInterval(loadStatus, 4000);
loadStatus();

// initial view
const initQ = new URLSearchParams(location.search).get("q");
if (initQ) { q.value = initQ; $("#clearBtn").hidden = false; $("#searchForm").requestSubmit(); } else showRecent();

// ---------------------------------------------------------------- unreadable files
async function showUnreadable() {
  const dlg = $("#errDialog");
  $("#errList").innerHTML = `<span class="spinner"></span>`;
  dlg.showModal();
  const d = await api("/api/files/unreadable");
  const groups = {};
  d.files.forEach((f) => (groups[f.error] ||= []).push(f));
  $("#errIntro").textContent = `${d.files.length} file${d.files.length === 1 ? "" : "s"} could not be read and are skipped. ` +
    `They're tried again automatically when you change them, or with the button below.`;
  $("#errList").innerHTML = Object.entries(groups).sort((a, b) => b[1].length - a[1].length).map(([why, fs]) =>
    `<div class="err-group">${esc(why)} <span class="muted">· ${fs.length}</span></div>` +
    fs.map((f) => `<div class="err-row"><code title="${esc(f.detail)}">${esc(f.path)}</code>
      <button class="btn text" onclick="copy(${esc(JSON.stringify(f.path))}, 'Path copied')">Copy path</button></div>`).join("")
  ).join("") || `<p class="muted">None.</p>`;
}
$("#errRetry").onclick = async () => {
  const r = await api("/api/files/unreadable/retry", { method: "POST" });
  $("#errDialog").close();
  snack(`Trying ${r.retrying} file${r.retrying === 1 ? "" : "s"} again`);
  loadStatus();
};

function skippedIcon(i) {
  const n = i.files_error || 0;
  if (!n) return "";
  return `<span class="skip-ic" onclick="event.stopPropagation();showUnreadable()" title="${n.toLocaleString()} file${n === 1 ? " was" : "s were"} skipped because ${n === 1 ? "it is" : "they are"} unreadable. Click to see which and why.">&#9888;&#xFE0E;</span>`;
}

// ---------------------------------------------------------------- exclude folders
// The working copy of the ticked folders: exactly what you ticked. A folder inside a ticked one shows ticked (greyed);
// one you ticked yourself before stays in the list, so unticking its parent leaves it excluded.
let exclTicked = new Set();
const exclDlg = $("#exclDlg");
const underTicked = (p) => [...exclTicked].some((q) => p !== q && p.startsWith(q + "/"));
function exclPaint() {
  exclDlg.querySelectorAll(".ft-node").forEach((n) => {
    const p = n.dataset.path, cb = n.querySelector(":scope > .ft-row input");
    const inside = underTicked(p), own = exclTicked.has(p);
    cb.checked = own || inside;
    cb.disabled = inside;
    cb.title = inside ? "Inside an excluded folder" : own ? "Excluded: untick to include again" : "Tick to exclude this folder and everything in it";
    n.querySelector(":scope > .ft-row").classList.toggle("off", own || inside);
  });
  exclDlg.querySelectorAll("details.excl-sec").forEach((d) => {
    const root = d.dataset.path, k = [...exclTicked].filter((p) => p.startsWith(root + "/") && !underTicked(p)).length;
    d.querySelector("summary .n").textContent = k ? `${k} excluded` : "";
  });
}
function exclNode(f) {
  const n = document.createElement("div");
  n.className = "ft-node"; n.dataset.path = f.path;
  n.innerHTML = `<div class="ft-row"><button type="button" class="ft-exp" ${f.has_children ? "" : "disabled"} aria-label="Show subfolders">▸</button>
    <input type="checkbox"><span class="ft-name" title="${esc(f.host)}">${esc(f.name)}</span><span class="ft-n">${f.files ? f.files.toLocaleString() + (f.files === 1 ? " file" : " files") : ""}</span></div>
    <div class="ft-kids" hidden></div>`;
  n.querySelector("input").onchange = (e) => {
    if (e.target.checked) exclTicked.add(f.path); else exclTicked.delete(f.path);
    exclPaint();
  };
  const exp = n.querySelector(".ft-exp"), kids = n.querySelector(".ft-kids");
  const toggle = async () => {
    if (!f.has_children) return;
    const open = kids.hidden;
    kids.hidden = !open; exp.classList.toggle("open", open);
    if (open && !kids.dataset.loaded) { kids.dataset.loaded = "1"; await exclLoad(kids, f.path); }
  };
  exp.onclick = toggle;
  n.querySelector(".ft-name").onclick = toggle;
  return n;
}
async function exclLoad(box, path) {
  box.innerHTML = `<div class="ft-msg">Loading…</div>`;
  let d;
  try { d = await api("/api/folders?path=" + encodeURIComponent(path)); } catch (e) { box.innerHTML = `<div class="ft-msg">${esc(e.message)}</div>`; return; }
  box.innerHTML = d.folders.length ? "" : `<div class="ft-msg">No subfolders</div>`;
  d.folders.forEach((f) => box.appendChild(exclNode(f)));
  exclPaint();
}
async function openExclude() {
  let roots, ex;
  try { [roots, ex] = await Promise.all([api("/api/folders/roots"), api("/api/excluded")]); } catch (e) { return snack(e.message); }
  exclTicked = new Set(ex.paths);
  const box = $("#exclSections");
  box.innerHTML = "";
  roots.roots.forEach((r) => {
    const d = document.createElement("details");
    d.className = "excl-sec"; d.dataset.path = r.path;
    d.innerHTML = `<summary>${esc(r.host)}<span class="n"></span></summary><div class="excl-tree"></div>`;
    d.ontoggle = () => { const t = d.querySelector(".excl-tree"); if (d.open && !t.dataset.loaded) { t.dataset.loaded = "1"; exclLoad(t, r.path); } };
    box.appendChild(d);
  });
  exclPaint();
  exclDlg.showModal();
}
$("#exclBtn").onclick = openExclude;
// its name shows for 10 s after the page loads, then it folds to the icon; hovering unfolds it, leaving folds it
// again after 2 s
{
  const b = $("#exclBtn");
  let t = setTimeout(() => b.classList.remove("open"), 10000);
  b.addEventListener("mouseenter", () => { clearTimeout(t); b.classList.add("open"); });
  b.addEventListener("mouseleave", () => { clearTimeout(t); t = setTimeout(() => b.classList.remove("open"), 2000); });
}
$("#exclCancel").onclick = $("#exclX").onclick = () => exclDlg.close();
$("#exclSave").onclick = async () => {
  try {
    const r = await api("/api/excluded", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ paths: [...exclTicked] }) });
    exclDlg.close();
    snack(r.removing ? `Saved. ${r.removing.toLocaleString()} files in excluded folders are being set aside` : `Saved: ${r.top.length} excluded folder${r.top.length === 1 ? "" : "s"}`);
    renderExclList(r); loadStatus();
  } catch (e) { snack(e.message); }
};
// ---------------------------------------------------------------- drawings folders (Settings → Library)
function renderLibrary(d) {
  const list = $("#libList");
  if (!d.desktop) {           // Docker / TrueNAS: the folders are mounted, not chosen here
    $("#libActions").hidden = true;
    $("#libSub").textContent = "Set in docker-compose.yml or the TrueNAS app (mounted read-only under /drawings).";
    list.innerHTML = d.folders.map((f) => `<div class="lib-row"><span class="lib-path">${esc(f.host)}</span></div>`).join("");
    return;
  }
  list.innerHTML = d.folders.length ? d.folders.map((f) => `<div class="lib-row${f.online ? "" : " off"}">
      ${ic("folder")}<div class="lib-txt"><div class="lib-path">${esc(f.host)}</div>
      <div class="lib-meta">${f.online ? `${(f.files || 0).toLocaleString()} file${f.files === 1 ? "" : "s"}` : "Not reachable right now: its drawings stay until it's back"}</div></div>
      ${desk ? `<button class="icon-btn sm" data-reveal="${esc(f.host)}" title="Show in Explorer">${ic("openIn")}</button>` : ""}
      <button class="icon-btn sm" data-remove="${esc(f.path)}" data-host="${esc(f.host)}" data-files="${f.files || 0}" title="Remove from the library">${ic("delete")}</button>
    </div>`).join("")
    : `<div class="lib-empty">No folders yet. Press <b>Add folders</b> and choose the folders with your drawings
       (PSD, Clip Studio, SAI, Krita, PNG…). Several at once is fine, also whole drives or network shares.</div>`;
  wireDesktopButtons(list);
  list.querySelectorAll("[data-remove]").forEach((b) => (b.onclick = async () => {
    const n = +b.dataset.files;
    if (!confirm(`Remove ${b.dataset.host} from the library?\n\nNothing is deleted from the folder. Its ${n.toLocaleString()} drawing${n === 1 ? "" : "s"} leave ArtFindR's index, with their AI descriptions and your tags (add the folder again to read them again).`)) return;
    try {
      const r = await api("/api/library/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: b.dataset.remove }) });
      renderLibrary({ desktop: true, folders: r.folders });
      snack(`Removed. ${r.removing.toLocaleString()} drawings are leaving the index`); loadStatus();
    } catch (e) { snack(e.message); }
  }));
}
$("#libAdd").onclick = async () => {
  let paths;
  if (desk) paths = await desk.pickFolders();           // Windows' own folder picker, several folders at once
  else {
    const p = prompt("Folder with your drawings (full path, e.g. D:\\Art):");
    paths = p ? [p] : [];
  }
  if (!paths || !paths.length) return;
  try {
    const r = await api("/api/library/add", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ paths }) });
    renderLibrary({ desktop: true, folders: r.folders });
    const why = r.skipped.map((s) => `${s.path}: ${s.why}`).join(" · ");
    snack(r.added.length ? `Added ${r.added.length} folder${r.added.length === 1 ? "" : "s"}. Scanning now${why ? " · skipped " + why : ""}` : `Nothing added · ${why}`);
    loadStatus();
  } catch (e) { snack(e.message); }
};
function renderExclList(d) {
  $("#exclList").querySelector("summary").textContent = `Show excluded folders (${d.top.length})`;
  $("#exclListBody").innerHTML = d.top.length ? d.top.map((t) => `<div class="row">${esc(t.host)}${t.parked ? `<span class="muted"> · ${t.parked.toLocaleString()} file${t.parked === 1 ? "" : "s"} set aside</span>` : ""}</div>`).join("") : `<div class="row muted">No folders are excluded</div>`;
}
