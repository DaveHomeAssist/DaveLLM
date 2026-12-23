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
      if (name === "electron") return { app, BrowserWindow, dialog: { showErrorBox() {} }, ipcMain: { on() {}, handle() {} }, session: { defaultSession: { webRequest: { onBeforeSendHeaders() {} } } }, shell: { openExternal() {} }, globalShortcut: { register() {}, unregisterAll() {} } };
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

// The Stop hotkey works from any app, so it has to be right about whether it exists.
async function stopHotkey({ enabled = true, taken = false, stopStatuses = [200] } = {}) {
  const calls = { requests: [], errors: [], unregistered: 0 };
  const registered = {};
  const handlers = {};
  const statuses = [...stopStatuses];
  const app = new EventEmitter();
  Object.assign(app, { requestSingleInstanceLock: () => true, quit() {}, whenReady: () => Promise.resolve() });
  class BrowserWindow {
    static getAllWindows() { return []; }
    constructor() { this.webContents = { setWindowOpenHandler() {}, on() {} }; }
    loadURL() {}
  }
  const answer = (callback, statusCode, body) => {
    const response = new EventEmitter();
    Object.assign(response, { statusCode, resume() {}, setEncoding() {} });
    callback(response);
    setImmediate(() => { response.emit("data", JSON.stringify(body)); response.emit("end"); });
  };
  const http = {
    get(_url, _options, callback) { answer(callback, 200, {}); return new EventEmitter(); },
    request(url, options, callback) {
      const request = new EventEmitter();
      request.end = () => {
        calls.requests.push({ url, method: options.method, key: options.headers["X-API-Key"] });
        if (url.endsWith("/computer/status")) answer(callback, 200, { enabled });
        else answer(callback, statuses.shift() ?? 200, { stopped: [] });
      };
      return request;
    },
  };
  vm.runInNewContext(source, {
    require(name) {
      if (name === "electron") return {
        app, BrowserWindow, dialog: { showErrorBox: (...text) => calls.errors.push(text.join(" ")) }, shell: {},
        ipcMain: { on() {}, handle(channel, handler) { handlers[channel] = handler; } },
        session: { defaultSession: { webRequest: { onBeforeSendHeaders() {} } } },
        globalShortcut: {
          register(keys, handler) { if (taken) return false; registered[keys] = handler; return true; },
          unregisterAll() { calls.unregistered += 1; },
        },
      };
      return { child_process: {}, path, http }[name];
    },
    process: { env: { DAVE_BACKEND_MANAGED: "true", DAVE_API_KEY: "fixture-key" }, platform: "win32", cwd: () => "/fixture" },
    __dirname: "/fixture/desktop", setTimeout: (run) => setImmediate(run), URL,
  });
  const settle = () => new Promise((resolve) => setTimeout(resolve, 40));
  await settle();
  return { app, calls, registered, settle, label: () => handlers["dave:stop-hotkey"]() };
}

test("the Stop hotkey stops Computer Use from any app, with the key only in a header", async () => {
  const { app, calls, registered, settle, label } = await stopHotkey();
  assert.deepEqual(Object.keys(registered), ["Control+Alt+Escape"]);
  assert.equal(label(), "Ctrl+Alt+Esc");
  registered["Control+Alt+Escape"]();
  await settle();
  const stop = calls.requests.at(-1);
  assert.deepEqual({ ...stop }, { url: "http://127.0.0.1:8000/computer/stop", method: "POST", key: "fixture-key" });
  assert.deepEqual(calls.errors, []);
  app.emit("will-quit");
  assert.equal(calls.unregistered, 1);
});

test("the Stop hotkey takes no keys while Computer Use is off, and says so when another app has them", async () => {
  const off = await stopHotkey({ enabled: false });
  assert.deepEqual(Object.keys(off.registered), []);
  assert.equal(off.label(), "");
  assert.equal((await stopHotkey({ taken: true })).label(), "");
});

test("a Stop hotkey that does not get through tries again, then tells you", async () => {
  const retried = await stopHotkey({ stopStatuses: [500, 200] });
  retried.registered["Control+Alt+Escape"]();
  await retried.settle();
  assert.equal(retried.calls.requests.filter((item) => item.url.endsWith("/stop")).length, 2);
  assert.deepEqual(retried.calls.errors, []);
  const failed = await stopHotkey({ stopStatuses: [500, 500, 500] });
  failed.registered["Control+Alt+Escape"]();
  await failed.settle();
  assert.match(failed.calls.errors.join(), /Stop did not get through/);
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
          app, BrowserWindow, ipcMain: { on() {}, handle() {} }, shell: { openExternal() {} },
          dialog: { showErrorBox(title, message) { failures.push(`${title}: ${message}`); } },
          session: { defaultSession: { webRequest: { onBeforeSendHeaders() {} } } },
          globalShortcut: { register() { return false; }, unregisterAll() {} },
        };
      }
      if (name === "child_process") return { spawn() { throw new Error("a managed desktop spawned a backend"); } };
      if (name === "path") return path;
      if (name === "http") {
        return {
          get(_url, _options, respond) { respond({ statusCode: 200, resume() {} }); return { on() {} }; },
          request(_url, _options, respond) {
            const request = { on() {}, end() {
              const response = new EventEmitter();
              Object.assign(response, { statusCode: 200, setEncoding() {} });
              respond(response);
              setImmediate(() => { response.emit("data", JSON.stringify({ enabled: false })); response.emit("end"); });
            } };
            return request;
          },
        };
      }
      throw new Error(`Unexpected dependency: ${name}`);
    },
    process: { env: { DAVE_API_KEY: "fixture-only", DAVE_BACKEND_MANAGED: "true" }, platform: "darwin", cwd: () => "/fixture" },
    __dirname: "/fixture/desktop",
    setTimeout, URL,
  });
  for (let i = 0; i < 20 && windows.length === 0; i += 1) await turn();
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
        ipcRenderer: { send(...args) { sent.push(args); }, invoke() { return Promise.resolve(""); } },
      };
    },
    process: { env },
  });
  return { exposed, sent };
}

test("the preload gives the page the API base, the desktop mark, the Stop hotkey and the focus call, and nothing else", () => {
  const { exposed, sent } = preload({ DAVE_API_BASE: "http://127.0.0.1:8123", DAVE_API_KEY: "never-for-the-page" });
  assert.deepEqual([...exposed.keys()].sort(), ["__API_BASE__", "__DAVE_DESKTOP__", "__DAVE_FOCUS_WINDOW__", "__DAVE_STOP_HOTKEY__"]);
  assert.equal(exposed.get("__API_BASE__"), "http://127.0.0.1:8123");
  assert.equal(exposed.get("__DAVE_DESKTOP__"), true);
  assert.equal(typeof exposed.get("__DAVE_STOP_HOTKEY__"), "function");
  assert.equal(typeof exposed.get("__DAVE_FOCUS_WINDOW__"), "function");
  // Whatever the page hands to the focus call stays on its side of the bridge.
  exposed.get("__DAVE_FOCUS_WINDOW__")("from the page", { more: true });
  assert.deepEqual(sent, [["dave:focus-window"]]);
  for (const value of exposed.values()) assert.equal(String(value).includes("never-for-the-page"), false);
});

test("the preload falls back to the default backend address", () => {
  assert.equal(preload({}).exposed.get("__API_BASE__"), "http://127.0.0.1:8000");
});
