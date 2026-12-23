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
      if (name === "electron") return { app, BrowserWindow, ipcMain: { on() {}, handle() {} }, globalShortcut: { register() {}, unregisterAll() {} } };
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
