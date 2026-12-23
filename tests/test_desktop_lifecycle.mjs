import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { EventEmitter } from "node:events";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../desktop/main.js", import.meta.url), "utf8");

function desktop(hasLock, env = {}) {
  const calls = { ready: 0, quit: 0, spawned: 0, restored: 0, focused: 0 };
  const app = new EventEmitter();
  app.requestSingleInstanceLock = () => hasLock;
  app.quit = () => { calls.quit += 1; };
  // Keep startup pending: the loser must not even schedule backend startup.
  app.whenReady = () => { calls.ready += 1; return new Promise(() => {}); };
  let windows = [];
  const BrowserWindow = { getAllWindows: () => windows };
  vm.runInNewContext(source, {
    require(name) {
      if (name === "electron") return { app, BrowserWindow, ipcMain: { on() {} } };
      if (name === "child_process") return { spawn() { calls.spawned += 1; } };
      if (name === "path") return path;
      if (name === "http") return {};
      throw new Error(`Unexpected dependency: ${name}`);
    },
    process: { env, platform: "darwin", cwd: () => "/fixture" },
    __dirname: "/fixture/desktop",
  });
  return { app, calls, setWindows(value) { windows = value; } };
}

test("second desktop exits before scheduling startup or spawning a backend", () => {
  const { app, calls } = desktop(false);
  assert.equal(calls.quit, 1);
  assert.equal(calls.ready, 0);
  assert.equal(calls.spawned, 0);
  app.emit("before-quit"); // No owned backend to kill.
});

test("primary desktop handles repeated launch without a second startup", () => {
  const { app, calls, setWindows } = desktop(true);
  assert.equal(calls.ready, 1);
  assert.equal(calls.quit, 0);
  app.emit("second-instance"); // Startup is still pending, no window yet.
  setWindows([{
    isMinimized: () => true,
    restore() { calls.restored += 1; },
    focus() { calls.focused += 1; },
  }]);
  app.emit("second-instance");
  assert.equal(calls.restored, 1);
  assert.equal(calls.focused, 1);
  assert.equal(calls.ready, 1);
  assert.equal(calls.spawned, 0);
});

test("managed desktop never owns or kills the backend", () => {
  const { app, calls } = desktop(true, { DAVE_BACKEND_MANAGED: "true" });
  assert.equal(calls.ready, 1);
  assert.equal(calls.spawned, 0);
  app.emit("before-quit");
  assert.equal(calls.spawned, 0);
});

// DLQ-41: the window and its preload -------------------------------------------------------

const preloadSource = readFileSync(new URL("../desktop/preload.js", import.meta.url), "utf8");
const turn = () => new Promise((resolve) => setImmediate(resolve));

// Runs the desktop through startup to the point where its window exists. The backend is
// managed elsewhere and answers its health check at once, so nothing is spawned.
async function startedDesktop() {
  const windows = [];
  const failures = [];
  const app = new EventEmitter();
  app.requestSingleInstanceLock = () => true;
  app.quit = () => {};
  app.whenReady = () => Promise.resolve();
  class BrowserWindow {
    constructor(options) {
      this.options = options;
      this.loaded = [];
      this.webContents = { setWindowOpenHandler() {}, on() {} };
      windows.push(this);
    }
    loadURL(url) { this.loaded.push(url); }
    static getAllWindows() { return windows; }
  }
  vm.runInNewContext(source, {
    require(name) {
      if (name === "electron") {
        return {
          app, BrowserWindow, ipcMain: { on() {} }, shell: { openExternal() {} },
          dialog: { showErrorBox(title, message) { failures.push(`${title}: ${message}`); } },
          session: { defaultSession: { webRequest: { onBeforeSendHeaders() {} } } },
        };
      }
      if (name === "child_process") return { spawn() { throw new Error("a managed desktop spawned a backend"); } };
      if (name === "path") return path;
      if (name === "http") {
        return { get(_url, _options, respond) { respond({ statusCode: 200, resume() {} }); return { on() {} }; } };
      }
      throw new Error(`Unexpected dependency: ${name}`);
    },
    process: { env: { DAVE_API_KEY: "fixture-only", DAVE_BACKEND_MANAGED: "true" }, platform: "darwin", cwd: () => "/fixture" },
    __dirname: "/fixture/desktop",
    setTimeout, URL,
  });
  for (let i = 0; i < 5 && windows.length === 0; i += 1) await turn();
  return { windows, failures };
}

test("the window is sandboxed, isolated and without Node, and loads the local backend", async () => {
  const { windows, failures } = await startedDesktop();
  assert.deepEqual(failures, []);
  assert.equal(windows.length, 1);
  // Copied through JSON: the options were made in another context, so their prototypes differ.
  assert.deepEqual(JSON.parse(JSON.stringify(windows[0].options.webPreferences)), {
    preload: path.join("/fixture/desktop", "preload.js"),
    contextIsolation: true,
    nodeIntegration: false,
    sandbox: true,
  });
  assert.deepEqual(windows[0].loaded, ["http://127.0.0.1:8000"]);
});

// Runs the preload the way a sandboxed window does: it can ask for electron and nothing else.
function preload(env) {
  const exposed = new Map();
  const sent = [];
  vm.runInNewContext(preloadSource, {
    require(name) {
      if (name !== "electron") throw new Error(`A sandboxed preload cannot load ${name}`);
      return {
        contextBridge: { exposeInMainWorld(name, value) { exposed.set(name, value); } },
        ipcRenderer: { send(...args) { sent.push(args); } },
      };
    },
    process: { env },
  });
  return { exposed, sent };
}

test("the preload gives the page the API base, the desktop mark and the focus call, and nothing else", () => {
  const { exposed, sent } = preload({ DAVE_API_BASE: "http://127.0.0.1:8123", DAVE_API_KEY: "never-for-the-page" });
  assert.deepEqual([...exposed.keys()].sort(), ["__API_BASE__", "__DAVE_DESKTOP__", "__DAVE_FOCUS_WINDOW__"]);
  assert.equal(exposed.get("__API_BASE__"), "http://127.0.0.1:8123");
  assert.equal(exposed.get("__DAVE_DESKTOP__"), true);
  assert.equal(typeof exposed.get("__DAVE_FOCUS_WINDOW__"), "function");
  // Whatever the page hands to the focus call stays on its side of the bridge.
  exposed.get("__DAVE_FOCUS_WINDOW__")("from the page", { more: true });
  assert.deepEqual(sent, [["dave:focus-window"]]);
  for (const value of exposed.values()) assert.equal(String(value).includes("never-for-the-page"), false);
});

test("the preload falls back to the default backend address", () => {
  assert.equal(preload({}).exposed.get("__API_BASE__"), "http://127.0.0.1:8000");
});
