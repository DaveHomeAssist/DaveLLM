const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("__API_BASE__", process.env.DAVE_API_BASE || "http://127.0.0.1:8000");
contextBridge.exposeInMainWorld("__DAVE_DESKTOP__", true);
// The keys that stop Computer Use from any app, or "" when they are not registered.
contextBridge.exposeInMainWorld("__DAVE_STOP_HOTKEY__", () => ipcRenderer.invoke("dave:stop-hotkey"));
// DLQ-13: a notification click brings this window forward. No arguments cross the bridge.
contextBridge.exposeInMainWorld("__DAVE_FOCUS_WINDOW__", () => ipcRenderer.send("dave:focus-window"));
