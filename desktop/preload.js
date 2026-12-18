// The only things the ArtFindR page can ask Windows for (window.artfindr). Everything else stays in the page.
"use strict";
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("artfindr", {
  desktop: true,
  pickFolders: () => ipcRenderer.invoke("pick-folders"),          // Settings → Library → Add folders
  showInFolder: (p) => ipcRenderer.invoke("show-in-folder", String(p)),
  openFile: (p) => ipcRenderer.invoke("open-file", String(p)),     // drawings and folders only
  savePicture: (name, bytes) => ipcRenderer.invoke("save-picture", String(name), bytes),   // a PNG, "Save as" window
  copyPicture: (bytes) => ipcRenderer.invoke("copy-picture", bytes),                       // a PNG to the clipboard
  restartServer: () => ipcRenderer.invoke("restart-server"),
  openLog: () => ipcRenderer.invoke("open-log"),
  logTail: () => ipcRenderer.invoke("log-tail"),
  info: () => ipcRenderer.invoke("info"),
  // first start (setup.html)
  setupState: () => ipcRenderer.invoke("setup-state"),
  pickCache: () => ipcRenderer.invoke("pick-cache"),
  testOllama: (url) => ipcRenderer.invoke("test-ollama", String(url || "")),
  finishSetup: (choice) => ipcRenderer.invoke("setup-finish", choice),
});
