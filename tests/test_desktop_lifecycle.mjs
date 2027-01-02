import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { EventEmitter } from "node:events";
import crypto from "node:crypto";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import vm from "node:vm";

const source = readFileSync(new URL("../desktop/main.js", import.meta.url), "utf8");

// The header a router that holds `key` answers a health question with (backend_proof in app.py).
function proofHeaders(options, key, address = "127.0.0.1:8000") {
  const text = `davellm-backend-proof-v1:${address}:${options.headers["X-Dave-Challenge"]}`;
  return { "x-dave-proof": crypto.createHmac("sha256", key).update(text).digest("hex") };
}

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
      if (name === "crypto") return crypto;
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
  app.setAppUserModelId = () => {};
  Object.assign(app, { requestSingleInstanceLock: () => true, quit() {}, whenReady: () => Promise.resolve() });
  class BrowserWindow {
    static getAllWindows() { return []; }
    constructor() { this.webContents = { setWindowOpenHandler() {}, on() {} }; }
    loadURL() {}
  }
  const answer = (callback, statusCode, body, headers = {}) => {
    const response = new EventEmitter();
    Object.assign(response, { statusCode, headers, resume() {}, setEncoding() {} });
    callback(response);
    setImmediate(() => { response.emit("data", JSON.stringify(body)); response.emit("end"); });
  };
  const http = {
    get(_url, options, callback) { answer(callback, 200, {}, proofHeaders(options, "fixture-key")); return new EventEmitter(); },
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
      return { child_process: {}, path, http, crypto }[name];
    },
    process: { env: { DAVE_BACKEND_MANAGED: "true", DAVE_API_KEY: "fixture-key" }, platform: "win32", cwd: () => "/fixture" },
    __dirname: "/fixture/desktop", setTimeout: (run) => setImmediate(run), URL, performance,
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
async function startedDesktop({ proof = (options) => proofHeaders(options, "fixture-only"), clock = performance, env = {} } = {}) {
  const asked = [];
  const inject = [];
  const windows = [];
  const failures = [];
  let quits = 0;
  const app = new EventEmitter();
  app.requestSingleInstanceLock = () => true;
  app.quit = () => { quits += 1; };
  app.whenReady = () => Promise.resolve();
  class BrowserWindow {
    constructor(options) {
      this.options = options;
      this.loaded = [];
      this.webContents = Object.assign(new EventEmitter(), { setWindowOpenHandler() {} });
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
          session: { defaultSession: { webRequest: { onBeforeSendHeaders(_filter, listener) { inject.push(listener); } } } },
          globalShortcut: { register() { return false; }, unregisterAll() {} },
        };
      }
      if (name === "child_process") return { spawn() { throw new Error("a managed desktop spawned a backend"); } };
      if (name === "path") return path;
      if (name === "http") {
        return {
          get(_url, options, respond) {
            asked.push(["GET /health", JSON.stringify(options.headers).includes("fixture-only")]);
            const headers = proof(options);
            respond({ statusCode: 200, headers, resume() {} });
            return { on() {} };
          },
          request(url, options, respond) {
            asked.push([`${options.method} ${new URL(url).pathname}`, options.headers["X-API-Key"] === "fixture-only"]);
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
      if (name === "crypto") return crypto;
      throw new Error(`Unexpected dependency: ${name}`);
    },
    process: { env: { DAVE_API_KEY: "fixture-only", DAVE_BACKEND_MANAGED: "true", ...env }, platform: "darwin", cwd: () => "/fixture" },
    __dirname: "/fixture/desktop",
    setTimeout, URL, performance: clock,
  });
  for (let i = 0; i < 20 && windows.length === 0; i += 1) await turn();
  // What the engine is told for one request of the page.
  const pageRequest = () => new Promise((resolve) => inject[0]({ requestHeaders: {} }, resolve));
  return { windows, failures, asked, pageRequest, quits: () => quits };
}

test("the key goes only to a backend that proved it holds the same key", async () => {
  const { asked, pageRequest, failures } = await startedDesktop();
  assert.deepEqual(failures, []);
  assert.deepEqual(asked, [["GET /health", false], ["GET /computer/status", true]]);
  assert.equal((await pageRequest()).requestHeaders["X-API-Key"], "fixture-only");
});

test("a program that took the router's port gets no key and no window", async () => {
  const impostors = {
    silent: () => ({}),
    guessing: (options) => proofHeaders(options, "another-key"),
    // It asked the real router on another port, which names its own address in its proof.
    passingOn: (options) => proofHeaders(options, "fixture-only", "127.0.0.1:9000"),
    repeating: () => proofHeaders({ headers: { "X-Dave-Challenge": "00".repeat(32) } }, "fixture-only"),
  };
  for (const [name, proof] of Object.entries(impostors)) {
    const { windows, failures, asked, pageRequest } = await startedDesktop({ proof, env: { DAVE_STARTUP_TIMEOUT_MS: "1" } });
    await new Promise((resolve) => setTimeout(resolve, 300));
    assert.equal(windows.length, 0, name);
    assert.match(failures.join(), /did not prove that it is this DaveLLM router.*restart the router/, name);
    assert.deepEqual({ ...(await pageRequest()) }, { cancel: true }, name);
    assert.equal(asked.some(([, carriedKey]) => carriedKey), false, name);
  }
});

test("the proof is asked for again once it is a few seconds old", async () => {
  let now = 0;
  let honest = true;
  const { asked, pageRequest } = await startedDesktop({
    clock: { now: () => now }, proof: (options) => (honest ? proofHeaders(options, "fixture-only") : {}),
  });
  const questions = () => asked.filter(([route]) => route === "GET /health").length;
  await pageRequest();
  const before = questions();
  now += 4000;
  await pageRequest();
  assert.equal(questions(), before);
  now += 6000;
  await Promise.all([pageRequest(), pageRequest(), pageRequest()]);
  assert.equal(questions(), before + 1);
  honest = false;
  now += 6000;
  assert.deepEqual({ ...(await pageRequest()) }, { cancel: true });
});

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

test("a timed start counts from the end of the page load, however slow the machine is", async () => {
  const { windows, quits } = await startedDesktop({ env: { DAVE_ELECTRON_SMOKE_EXIT_MS: "20" } });
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  await wait(80);
  assert.equal(quits(), 0, "the shell ended while its page was still loading");
  windows[0].webContents.emit("did-stop-loading");
  await wait(80);
  assert.equal(quits(), 1);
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

// DLQ-67: tests/shell_node_connections.cjs is loaded into the real desktop shell by the navigation
// fixture, which holds the hosts the shell asks for at start to the list in docs/OPERATIONS.md. Here
// plain Node loads it the same way and reaches for a host once in each of these ways: a connection
// (plain, https, fetch), a pipe, a lookup through the system and through a resolver, and a UDP send.
// The names end in .invalid and the addresses are from a range kept for documents, so none of them is
// a real host.
const recorder = fileURLToPath(new URL("./shell_node_connections.cjs", import.meta.url));
const run = promisify(execFile);
const reachOut = `
const http = require("node:http"), https = require("node:https"), net = require("node:net");
const dns = require("node:dns"), dgram = require("node:dgram");
const outcomes = {};
const ended = (name, resolve) => (error) => { outcomes[name] = error ? error.code : "no error"; if (resolve) resolve(); };
(async () => {
  const server = http.createServer((request, response) => response.end("ok"));
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  outcomes.local = await new Promise((resolve) => http.get({ host: "127.0.0.1", port, path: "/", agent: false },
    (response) => { response.resume(); resolve(response.statusCode); }).on("error", (error) => resolve(error.code)));
  await new Promise((resolve) => https.get("https://one.shell-start.invalid/x", () => ended("https", resolve)()).on("error", ended("https", resolve)));
  await new Promise((resolve) => net.connect(8443, "two.shell-start.invalid").on("error", ended("portAndHost", resolve)));
  await new Promise((resolve) => net.connect({ host: "192.0.2.7", port: 9443 }).on("error", ended("options", resolve)));
  await new Promise((resolve) => net.connect("/nonexistent/shell-start.sock").on("error", ended("pipe", resolve)));
  await new Promise((resolve) => dns.lookup("three.shell-start.invalid", ended("lookup", resolve)));
  await dns.promises.lookup("four.shell-start.invalid").then(() => ended("lookupPromise")(), ended("lookupPromise"));
  await fetch("https://five.shell-start.invalid/").then(() => ended("fetch")(), (error) => ended("fetch")(error.cause || error));
  await new Promise((resolve) => dns.resolve4("six.shell-start.invalid", ended("resolve", resolve)));
  await dns.promises.resolve("seven.shell-start.invalid").then(() => ended("resolvePromise")(), ended("resolvePromise"));
  await new Promise((resolve) => new dns.Resolver().resolveTxt("eight.shell-start.invalid", ended("resolver", resolve)));
  await new dns.promises.Resolver().resolve6("nine.shell-start.invalid").then(() => ended("resolverPromise")(), ended("resolverPromise"));
  await new Promise((resolve) => dns.reverse("192.0.2.10", ended("reverse", resolve)));
  await new Promise((resolve) => dns.lookupService("192.0.2.11", 443, ended("service", resolve)));
  const socket = dgram.createSocket("udp4");
  await new Promise((resolve) => socket.send("x", 5353, "192.0.2.8", ended("udp", resolve)));
  await new Promise((resolve) => socket.send(Buffer.from("abc"), 0, 3, 5354, "192.0.2.9", ended("udpWithOffset", resolve)));
  socket.close();
  server.close();
  console.log(JSON.stringify({ port, outcomes }));
})();
`;
const wrappers = 'console.log(JSON.stringify([require("node:net").Socket.prototype.connect.name, require("node:dns").lookup.name, '
  + 'require("node:dns").promises.lookup.name, require("node:dns").resolve4.name, require("node:dns").Resolver.prototype.reverse.name, '
  + 'require("node:dns").promises.Resolver.prototype.resolve.name, '
  + 'require("node:dgram").Socket.prototype.send.name, require("node:dgram").Socket.prototype.connect.name]))';

test("the shell start recorder writes down each address Node code reaches for and refuses the ones on other machines", async (t) => {
  const folder = mkdtempSync(path.join(tmpdir(), "davellm_shell_recorder_"));
  t.after(() => rmSync(folder, { recursive: true, force: true }));
  const record = path.join(folder, "record.jsonl");
  writeFileSync(record, "");
  const { stdout } = await run(process.execPath, ["--require", recorder, "-e", reachOut],
    { env: { ...process.env, SHELL_START_NODE_LOG: record }, timeout: 30000 });
  const { port, outcomes } = JSON.parse(stdout);
  // This machine is reached as before, a local pipe is left to the system, and every other address is refused.
  assert.deepEqual(outcomes, {
    local: 200, https: "ENOTFOUND", portAndHost: "ENOTFOUND", options: "ENOTFOUND", pipe: "ENOENT",
    lookup: "ENOTFOUND", lookupPromise: "ENOTFOUND", fetch: "ENOTFOUND", resolve: "ENOTFOUND", resolvePromise: "ENOTFOUND",
    resolver: "ENOTFOUND", resolverPromise: "ENOTFOUND", reverse: "ENOTFOUND", service: "ENOTFOUND",
    udp: "ENOTFOUND", udpWithOffset: "ENOTFOUND",
  });
  const written = readFileSync(record, "utf8").split("\n").filter(Boolean).map((line) => JSON.parse(line))
    .map((entry) => `${entry.kind} ${entry.host} ${entry.port}`);
  // One line for each address and none for the pipe. The first is the script's own server, which looks
  // its address up to listen on it. A refused name is never looked up as well.
  assert.deepEqual(written, [
    "lookup 127.0.0.1 null", `connect 127.0.0.1 ${port}`, "connect one.shell-start.invalid 443", "connect two.shell-start.invalid 8443",
    "connect 192.0.2.7 9443", "lookup three.shell-start.invalid null", "lookup four.shell-start.invalid null",
    "connect five.shell-start.invalid 443", "lookup six.shell-start.invalid null", "lookup seven.shell-start.invalid null",
    "lookup eight.shell-start.invalid null", "lookup nine.shell-start.invalid null", "lookup 192.0.2.10 null", "lookup 192.0.2.11 null",
    "send 192.0.2.8 5353", "send 192.0.2.9 5354",
  ]);
});

test("the shell start recorder changes nothing where the fixture did not ask for a record", async () => {
  const names = async (env) => JSON.parse((await run(process.execPath, ["--require", recorder, "-e", wrappers], { env, timeout: 30000 })).stdout);
  const recording = ["recordedConnect", "recordedLookup", "recordedLookup", "recordedLookup", "recordedLookup", "recordedLookup",
    "recordedSend", "recordedUdpConnect"];
  assert.deepEqual(await names({ ...process.env, SHELL_START_NODE_LOG: path.join(tmpdir(), "davellm_shell_recorder_unused.jsonl") }), recording);
  const env = { ...process.env };
  delete env.SHELL_START_NODE_LOG;
  assert.deepEqual((await names(env)).filter((name) => recording.includes(name)), []);
});

test("the window offers edit commands in a text field, copy on selected text and a link's address, and nothing else", () => {
  const at = source.indexOf("function editMenuItems(");
  const copied = [];
  const context = vm.createContext({ clipboard: { writeText: (text) => copied.push(text) } });
  vm.runInContext(source.slice(at, source.indexOf("\n}\n", at) + 2), context);
  const roles = (params) => Array.from(context.editMenuItems(params), (item) => item.role || item.label || item.type);
  assert.deepEqual(roles({ isEditable: true, editFlags: { canPaste: true } }), ["undo", "redo", "separator", "cut", "copy", "paste", "separator", "selectAll"]);
  const field = context.editMenuItems({ isEditable: true, editFlags: { canPaste: true } });
  assert.deepEqual([field[3].enabled, field[5].enabled], [false, true]);
  assert.deepEqual(roles({ selectionText: "words" }), ["copy"]);
  assert.deepEqual(roles({ selectionText: " ", linkURL: "javascript:alert(1)" }), []);
  const link = context.editMenuItems({ linkURL: "https://example.com/a" });
  link[0].click();
  assert.deepEqual([link[0].label, copied], ["Copy link address", ["https://example.com/a"]]);
});
