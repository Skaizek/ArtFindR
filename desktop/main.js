// ArtFindR desktop app: a window around the ArtFindR server, which runs on this computer with its own Python.
//
//   Electron (this file) ── starts ──► python server.py ──► http://127.0.0.1:<port>  (only this computer)
//        │                                   │
//        └── window shows that page          └── reads your drawings folders (never writes to them),
//                                                writes its cache to %LOCALAPPDATA%\ArtFindR\cache
"use strict";

const { app, BrowserWindow, Menu, clipboard, dialog, ipcMain, nativeImage, shell } = require("electron");
const { spawn, execFileSync } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const net = require("net");
const os = require("os");
const path = require("path");

const IS_WIN = process.platform === "win32";
const PREFERRED_PORT = 47800;   // a fixed port keeps the page's own preferences (sorting, open sections) between starts

if (!app.requestSingleInstanceLock()) {
  app.quit();
  process.exit(0);
}
app.setAppUserModelId("com.artfindr.desktop");

// ----------------------------------------------------------------------------- places
const DATA_DIR = path.join(process.env.LOCALAPPDATA || app.getPath("userData"), "ArtFindR");
const LOG_DIR = path.join(DATA_DIR, "logs");
const LOG_FILE = path.join(LOG_DIR, "artfindr.log");
const CONFIG_FILE = path.join(app.getPath("userData"), "desktop.json");

function readConfig() {
  try { return JSON.parse(fs.readFileSync(CONFIG_FILE, "utf8")); } catch { return {}; }
}
function writeConfig(patch) {
  const c = { ...readConfig(), ...patch };
  fs.mkdirSync(path.dirname(CONFIG_FILE), { recursive: true });
  fs.writeFileSync(CONFIG_FILE, JSON.stringify(c, null, 2));
  return c;
}
const cacheDir = () => readConfig().cacheDir || path.join(DATA_DIR, "cache");

function places() {
  // installed: everything is next to the app in resources\ ; from the project folder: ..\app and desktop\runtime
  const res = app.isPackaged ? process.resourcesPath : __dirname;
  const backend = app.isPackaged ? path.join(res, "backend") : path.resolve(__dirname, "..");
  const serverPy = app.isPackaged ? path.join(backend, "server.py") : path.join(__dirname, "server.py");
  const runtime = path.join(res, "runtime");
  const bundled = path.join(runtime, "python", IS_WIN ? "python.exe" : "bin/python3");
  const python = fs.existsSync(bundled) ? bundled : process.env.ARTFINDR_PYTHON || (IS_WIN ? "python" : "python3");
  const tools = path.join(runtime, "tools");
  return { backend, serverPy, python, tools };
}

// ----------------------------------------------------------------------------- the server
let server = null;        // the python process
let port = 0;
let quitting = false;
let restarting = false;
const TOKEN = crypto.randomBytes(24).toString("hex");    // lets only this app tell the server to stop
const logTail = [];
let logStream = null;

function openLog() {
  fs.mkdirSync(LOG_DIR, { recursive: true });
  try {        // keep one old log: artfindr.log.1
    if (fs.statSync(LOG_FILE).size > 20 * 1024 * 1024) fs.renameSync(LOG_FILE, LOG_FILE + ".1");
  } catch {}
  logStream = fs.createWriteStream(LOG_FILE, { flags: "a" });
}
function log(line) {
  const text = String(line).replace(/\r/g, "");
  for (const l of text.split("\n")) {
    if (!l) continue;
    logTail.push(l);
    if (logTail.length > 300) logTail.shift();
  }
  logStream?.write(text.endsWith("\n") ? text : text + "\n");
}

function portFree(p) {
  return new Promise((resolve) => {
    const s = net.createServer();
    s.once("error", () => resolve(false));
    s.listen(p, "127.0.0.1", () => s.close(() => resolve(true)));
  });
}
async function choosePort() {
  const saved = readConfig().port || PREFERRED_PORT;
  if (await portFree(saved)) return saved;
  for (let p = PREFERRED_PORT; p < PREFERRED_PORT + 50; p++) if (await portFree(p)) { writeConfig({ port: p }); return p; }
  return new Promise((resolve) => {             // anything free
    const s = net.createServer();
    s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); });
  });
}

async function startServer() {
  const pl = places();
  port = await choosePort();
  const cache = cacheDir();
  fs.mkdirSync(cache, { recursive: true });
  const env = {
    ...process.env,
    ARTFINDR_DESKTOP: "1",
    ARTFINDR_PORT: String(port),
    ARTFINDR_BACKEND: pl.backend,
    ARTFINDR_PARENT_PID: String(process.pid),   // the server stops by itself if this app is gone
    ARTFINDR_TOKEN: TOKEN,
    APP_VERSION: app.getVersion(),
    CACHE_DIR: cache,
    PYTHONUNBUFFERED: "1",
    PYTHONDONTWRITEBYTECODE: "1",
    PYTHONUTF8: "1",
    PYTHONIOENCODING: "utf-8",
    // the readers for PSD/SAI/GIMP/Clip Studio files that ship with the app
    SAI_TOOLS_DIR: path.join(pl.tools, "sai"),
    PSD_TOOL: path.join(pl.tools, "psd", "psd-layers"),
    XCF_TOOL: path.join(pl.tools, "xcf", "xcf-layers"),
    CLIP_TOOL: path.join(pl.tools, "clip", "clip_to_psd.py"),
    // Ollama on this computer, unless set otherwise (the Settings page can change it too)
    OLLAMA_URL: process.env.OLLAMA_URL || "http://127.0.0.1:11434",
  };
  delete env.PYTHONHOME;
  delete env.PYTHONPATH;
  log(`\n===== ArtFindR ${app.getVersion()} starting ${new Date().toISOString()} · port ${port} · cache ${cache}`);
  log(`python: ${pl.python} · server: ${pl.serverPy}`);
  let child;
  try {
    child = spawn(pl.python, ["-u", pl.serverPy], {
      // no stdin: on Windows a Python thread waiting on a stdin pipe blocks starting processes
      cwd: pl.backend, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"],
    });
  } catch (e) {
    log(`could not start Python: ${e.message}`);
    showProblem(`Could not start ArtFindR's Python (${e.message}).`);
    return false;
  }
  server = child;
  // reading big PSD/SAI files takes a lot of CPU: run below normal so drawing in Photoshop/SAI stays smooth
  try { os.setPriority(child.pid, os.constants.priority.PRIORITY_BELOW_NORMAL); } catch {}
  child.stdout.on("data", (d) => log(d.toString("utf8")));
  child.stderr.on("data", (d) => log(d.toString("utf8")));
  child.on("error", (e) => {
    log(`Python error: ${e.message}`);
    if (server === child) { server = null; showProblem(`Could not start ArtFindR's Python: ${e.message}`); }
  });
  child.on("exit", (code, signal) => {
    log(`server stopped (code ${code}${signal ? ", " + signal : ""})`);
    if (server === child) server = null;
    if (!quitting && !restarting) showProblem(`The ArtFindR server stopped unexpectedly (code ${code}).`);
  });
  return waitReady(child);
}

function ping() {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/status", timeout: 3000 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

async function waitReady(child) {
  // true when the server answers; false if it stopped. A big library can take a while after an update
  // (database indexes are built once), so wait as long as the server runs.
  const t0 = Date.now();
  while (server === child && !quitting) {
    if (await ping()) {
      log(`server ready after ${((Date.now() - t0) / 1000).toFixed(1)} s`);
      return true;
    }
    const secs = Math.round((Date.now() - t0) / 1000);
    if (secs >= 15) splashStatus(`Starting… (${secs} s) The first start after installing or updating takes longer while Windows checks the new files.`);
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

function post(pathname, body, headers = {}) {
  // a JSON request to the server (used by setup and to stop it)
  return new Promise((resolve, reject) => {
    const data = Buffer.from(JSON.stringify(body || {}));
    const req = http.request({ host: "127.0.0.1", port, path: pathname, method: "POST", timeout: 15000,
      headers: { "Content-Type": "application/json", "Content-Length": data.length, ...headers } }, (res) => {
      let out = "";
      res.on("data", (d) => (out += d));
      res.on("end", () => (res.statusCode < 300 ? resolve(out ? JSON.parse(out) : {}) : reject(new Error(`${pathname}: ${res.statusCode} ${out}`))));
    });
    req.on("error", reject);
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.end(data);
  });
}

async function boot() {
  splash("Starting…");
  if (await startServer()) showApp();
}

function stopServer() {
  const child = server;
  if (!child) return Promise.resolve();
  return new Promise((resolve) => {
    let done = false;
    const finish = () => { if (!done) { done = true; resolve(); } };
    child.once("exit", finish);
    post("/api/desktop/quit", {}, { "X-ArtFindR-Token": TOKEN }).catch(() => {});   // stop nicely
    setTimeout(() => {                             // still running: stop it and its indexing processes
      if (done) return;
      try {
        if (IS_WIN) execFileSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
        else child.kill("SIGKILL");
      } catch {}
      setTimeout(finish, 500);
    }, 6000);
  });
}

async function restartServer() {
  restarting = true;
  splash("Restarting…");
  await stopServer();
  restarting = false;
  await boot();
}

// ----------------------------------------------------------------------------- window
let win = null;
const base = () => `http://127.0.0.1:${port}`;

function createWindow() {
  const c = readConfig();
  const b = c.bounds || {};
  win = new BrowserWindow({
    width: b.width || 1400, height: b.height || 900, x: b.x, y: b.y, minWidth: 720, minHeight: 500,
    title: "ArtFindR", backgroundColor: "#ffffff", show: false, autoHideMenuBar: true,
    icon: path.join(__dirname, "build", "icon.png"),
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false },
  });
  if (c.maximized) win.maximize();
  win.once("ready-to-show", () => win.show());
  const saveBounds = () => { if (!win.isMaximized() && !win.isMinimized()) writeConfig({ bounds: win.getBounds() }); };
  win.on("resize", saveBounds);
  win.on("move", saveBounds);
  win.on("close", () => writeConfig({ maximized: win.isMaximized() }));
  win.on("closed", () => { win = null; });

  // links: pages of ArtFindR itself (e.g. an original file opened in the browser) stay in the app, the rest goes
  // to your normal browser
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (port && url.startsWith(base())) return { action: "allow", overrideBrowserWindowOptions: { autoHideMenuBar: true } };
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (port && url.startsWith(base())) return;
    if (url.startsWith("file:")) return;           // the start/problem page
    e.preventDefault();
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
  });
}

function splash(status) {
  if (!win) return;
  win.loadFile(path.join(__dirname, "splash.html"), { query: { status } });
}
function splashStatus(status) {
  if (win && win.webContents.getURL().startsWith("file:")) {
    win.webContents.executeJavaScript(`window.setStatus && window.setStatus(${JSON.stringify(status)})`).catch(() => {});
  }
}
function showApp() {
  if (win) win.loadURL(base() + "/");
}
function showProblem(message) {
  if (!win) return;
  win.loadFile(path.join(__dirname, "splash.html"), { query: { error: message } });
}

// ----------------------------------------------------------------------------- bridge for the page (preload.js)
const OPENABLE = new Set([".psd", ".psb", ".clip", ".lip", ".sai", ".sai2", ".xcf", ".png", ".jpg", ".jpeg", ".webp",
  ".bmp", ".gif", ".tif", ".tiff", ".kra", ".ora", ".procreate"]);

ipcMain.handle("pick-folders", async (e) => {
  const r = await dialog.showOpenDialog(BrowserWindow.fromWebContents(e.sender), {
    title: "Add drawings folders",
    buttonLabel: "Add to ArtFindR",
    properties: ["openDirectory", "multiSelections", "dontAddToRecent"],
  });
  return r.canceled ? [] : r.filePaths;
});
// a full-size layer from the viewer: "Save…" asks where (a PNG), "Copy" puts it on the Windows clipboard
const MAX_PICTURE_BYTES = 1024 * 1024 * 1024;
function pictureBytes(bytes) {
  if (!(bytes instanceof Uint8Array) || !bytes.length || bytes.length > MAX_PICTURE_BYTES) return null;
  // only PNG pictures: the page can't use this to write other kinds of files
  const png = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  return png.every((b, i) => bytes[i] === b) ? Buffer.from(bytes) : null;
}
ipcMain.handle("save-picture", async (e, name, bytes) => {
  const buf = pictureBytes(bytes);
  if (!buf) return "Not a picture";
  const safe = String(name || "layer.png").replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 150) || "layer";
  const r = await dialog.showSaveDialog(BrowserWindow.fromWebContents(e.sender), {
    title: "Save layer", defaultPath: path.join(app.getPath("downloads"), safe.toLowerCase().endsWith(".png") ? safe : safe + ".png"),
    filters: [{ name: "PNG picture", extensions: ["png"] }],
  });
  if (r.canceled || !r.filePath) return "canceled";
  const out = r.filePath.toLowerCase().endsWith(".png") ? r.filePath : r.filePath + ".png";
  // never replaces an existing file (it could be one of your drawings): "wx" fails if the file is already there
  try { await fs.promises.writeFile(out, buf, { flag: "wx" }); }
  catch (err) {
    if (err.code === "EEXIST") return "There is already a file with that name. ArtFindR never replaces files: pick another name.";
    throw err;
  }
  return "ok:" + out;
});
ipcMain.handle("copy-picture", (_e, bytes) => {
  const buf = pictureBytes(bytes);
  if (!buf) return "Not a picture";
  const img = nativeImage.createFromBuffer(buf);
  if (img.isEmpty()) return "Couldn't read the picture";
  clipboard.writeImage(img);
  return "ok";
});
ipcMain.handle("show-in-folder", (_e, p) => {
  if (typeof p !== "string" || !p) return;
  if (fs.existsSync(p)) shell.showItemInFolder(p);
  else shell.openPath(path.dirname(p));
});
ipcMain.handle("open-file", async (_e, p) => {
  if (typeof p !== "string" || !p) return "No file";
  let st;
  try { st = fs.statSync(p); } catch { return "The file isn't there any more (moved or deleted?)"; }
  // only folders and drawings: the page can't make this open programs or scripts
  if (!st.isDirectory() && !OPENABLE.has(path.extname(p).toLowerCase())) return "Only drawings can be opened from here";
  const err = await shell.openPath(p);
  return err || "";
});
ipcMain.handle("restart-server", () => restartServer());

// ----------------------------------------------------------------------------- first start: setup.html
const DEFAULT_OLLAMA = "http://127.0.0.1:11434";
ipcMain.handle("setup-state", () => ({
  cacheDir: cacheDir(), defaultCache: path.join(DATA_DIR, "cache"), ollamaUrl: process.env.OLLAMA_URL || DEFAULT_OLLAMA,
  version: app.getVersion(),
}));
ipcMain.handle("pick-cache", async (e) => {
  const r = await dialog.showOpenDialog(BrowserWindow.fromWebContents(e.sender), {
    title: "Folder for ArtFindR's data", buttonLabel: "Use this folder", properties: ["openDirectory", "createDirectory"],
  });
  return r.canceled ? "" : r.filePaths[0];
});
ipcMain.handle("test-ollama", (_e, url) => new Promise((resolve) => {
  let u;
  try { u = new URL(/^https?:\/\//i.test(url) ? url : "http://" + url); } catch { return resolve({ ok: false, error: "Not a valid address" }); }
  if (!u.port) u.port = "11434";
  const req = http.get({ host: u.hostname, port: u.port, path: "/api/tags", timeout: 4000 }, (res) => {
    let out = "";
    res.on("data", (d) => (out += d));
    res.on("end", () => {
      try { resolve({ ok: true, url: u.origin, models: (JSON.parse(out).models || []).map((m) => m.name) }); }
      catch { resolve({ ok: false, error: "Something answered, but it isn't Ollama" }); }
    });
  });
  req.on("error", (err) => resolve({ ok: false, error: err.code === "ECONNREFUSED" ? "Ollama isn't running there" : err.message }));
  req.on("timeout", () => { req.destroy(); resolve({ ok: false, error: "No answer (wrong address, or a firewall)" }); });
}));
ipcMain.handle("setup-finish", async (_e, choice) => {
  // choice: { folders: [], cacheDir, ollamaUrl, autoDescribe, indexLayers, aiEnabled }
  const c = choice || {};
  const patch = { setupDone: true };
  if (c.cacheDir && path.resolve(c.cacheDir) !== path.resolve(path.join(DATA_DIR, "cache"))) patch.cacheDir = c.cacheDir;
  writeConfig(patch);
  log(`setup: ${(c.folders || []).length} folder(s), cache ${cacheDir()}, ${c.aiEnabled === false ? "AI features off" : `Ollama ${c.ollamaUrl || "default"}`}`);
  splash("Starting…");
  // AI off from the very first second (the choice is saved below, once the server answers)
  process.env.AI_FEATURES = c.aiEnabled === false ? "false" : "true";
  if (!(await startServer())) return;
  try {
    const prefs = { auto_describe: !!c.autoDescribe, index_layers: c.indexLayers !== false, ai_enabled: c.aiEnabled !== false };
    if (c.ollamaUrl && c.ollamaUrl.replace(/\/+$/, "") !== DEFAULT_OLLAMA) prefs.ollama_url = c.ollamaUrl;
    await post("/api/settings", prefs);
    if (c.folders && c.folders.length) await post("/api/library/add", { paths: c.folders });
  } catch (err) {
    log(`setup: could not apply the choices: ${err.message}`);
  }
  showApp();
});
ipcMain.handle("open-log", () => shell.openPath(LOG_FILE));
ipcMain.handle("log-tail", () => logTail.slice(-80).join("\n"));
ipcMain.handle("info", () => ({ version: app.getVersion(), cache: cacheDir(), log: LOG_FILE, port }));

// ----------------------------------------------------------------------------- menu
async function changeCacheFolder() {
  const r = await dialog.showOpenDialog(win, {
    title: "Folder for ArtFindR's cache", buttonLabel: "Use this folder",
    properties: ["openDirectory", "createDirectory"],
  });
  if (r.canceled || !r.filePaths[0]) return;
  const chosen = r.filePaths[0];
  if (path.resolve(chosen) === path.resolve(cacheDir())) return;
  const { response } = await dialog.showMessageBox(win, {
    type: "question", buttons: ["Use it and restart", "Cancel"], defaultId: 0, cancelId: 1,
    title: "Change cache folder",
    message: `Use ${chosen} for ArtFindR's cache?`,
    detail: "The cache holds the index, thumbnails, AI descriptions, tags and characters (it can get big: put it on " +
      "a fast drive with space). The current cache is not moved. To keep your work, close ArtFindR, copy everything " +
      `from\n${cacheDir()}\ninto the new folder first, then choose it here.\n\n` +
      "Moving from the Docker app? Choose a copy of its cache folder: drawings are recognised in their new place " +
      "and keep their descriptions, tags and characters.",
  });
  if (response !== 0) return;
  writeConfig({ cacheDir: chosen });
  await restartServer();
}

function buildMenu() {
  const send = (js) => win?.webContents.executeJavaScript(js).catch(() => {});
  const template = [
    {
      label: "File",
      submenu: [
        { label: "Add drawings folders…", accelerator: "CmdOrCtrl+O", click: () => send("showTab('settings');document.getElementById('libAdd').click()") },
        { type: "separator" },
        { label: "Open cache folder", click: () => shell.openPath(cacheDir()) },
        { label: "Change cache folder…", click: changeCacheFolder },
        { label: "Open log", click: () => shell.openPath(LOG_FILE) },
        { label: "Restart server", click: restartServer },
        { type: "separator" },
        { role: "quit", label: "Quit ArtFindR" },
      ],
    },
    { role: "editMenu" },
    {
      label: "View",
      submenu: [
        { role: "reload" }, { role: "forceReload" }, { role: "toggleDevTools" }, { type: "separator" },
        { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" }, { type: "separator" }, { role: "togglefullscreen" },
      ],
    },
    {
      label: "Help",
      submenu: [{
        label: "About ArtFindR",
        click: () => dialog.showMessageBox(win, {
          type: "info", title: "About ArtFindR", message: `ArtFindR ${app.getVersion()}`,
          detail: `Search your own drawings, on your computer.\n\nCache: ${cacheDir()}\nLog: ${LOG_FILE}\n` +
            `Server: ${base()} (this computer only)\nElectron ${process.versions.electron} · Node ${process.versions.node}`,
        }),
      }],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ----------------------------------------------------------------------------- app
app.on("second-instance", () => {
  if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
});

app.whenReady().then(async () => {
  openLog();
  buildMenu();
  createWindow();
  if (!readConfig().setupDone) {
    // first start: choose folders and options before anything is indexed (setup.html)
    win.loadFile(path.join(__dirname, "setup.html"));
    return;
  }
  await boot();
});

app.on("window-all-closed", () => app.quit());

let stopped = false;
app.on("before-quit", (e) => {
  quitting = true;
  if (stopped || !server) return;
  e.preventDefault();
  stopServer().finally(() => { stopped = true; logStream?.end(); app.quit(); });
});
