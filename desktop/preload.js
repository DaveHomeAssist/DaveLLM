const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("__API_BASE__", process.env.DAVE_API_BASE || "http://127.0.0.1:8000");
contextBridge.exposeInMainWorld("__DAVE_DESKTOP__", true);
// DLQ-13: a notification click brings this window forward. No arguments cross the bridge.
contextBridge.exposeInMainWorld("__DAVE_FOCUS_WINDOW__", () => ipcRenderer.send("dave:focus-window"));
