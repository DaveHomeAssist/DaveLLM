const { app, BrowserWindow, clipboard, dialog, globalShortcut, ipcMain, Menu, session, shell } = require("electron");
const { spawn } = require("child_process");
const crypto = require("crypto");
const http = require("http");
const path = require("path");

let backend = null;
let backendReady = false;
let shuttingDown = false;
let stopHotkey = "";
const PORT = process.env.DAVE_PORT || "8000";
const HOST = "127.0.0.1";
const API_BASE = `http://${HOST}:${PORT}`;
const STARTUP_TIMEOUT_MS = Number(process.env.DAVE_STARTUP_TIMEOUT_MS || 15000);
const BACKEND_MANAGED = process.env.DAVE_BACKEND_MANAGED === "true";
process.env.DAVE_API_BASE = API_BASE;
// DLQ-130: Windows shows a notification only from a program with an ID. The app runs from Electron's own
// program file, so that file is the ID, as Electron's notification guide says for an app that is not packaged.
if (process.platform === "win32") app.setAppUserModelId(process.execPath);

function startBackend() {
  const venvPython =
    process.platform === "win32"
      ? path.join(process.cwd(), "venv", "Scripts", "python.exe")
      : path.join(process.cwd(), "venv", "bin", "python");
  const pythonCmd = process.env.DAVE_PYTHON || venvPython;
  const args = ["-m", "uvicorn", "app:app", "--host", HOST, "--port", PORT];

  backend = spawn(pythonCmd, args, {
    cwd: process.cwd(),
    stdio: "inherit",
    env: {
      ...process.env,
      DAVE_API_BASE: API_BASE,
    },
  });
  return backend;
}

// Another program can hold the port before the router does, and the API key must not go to it. So the
// backend proves first that it has the same key: it answers a fresh random challenge with an HMAC over
// that challenge and its own address (backend_proof in app.py). The key itself is not sent for this.
const PROOF_CONTEXT = "davellm-backend-proof-v1";
const PROOF_FRESH_MS = 5000;
const NO_PROOF = `The program on port ${PORT} did not prove that it is this DaveLLM router, so the API key was not sent. `
  + "If DaveLLM was just updated, restart the router. Otherwise check that the app and the router use the same key.";
let provenAt = -Infinity;
let proving = null;

// Resolves to "proven", "unproven" (something healthy answered without the right proof) or "down".
function probeHealth(timeout = 1000) {
  return new Promise((resolve) => {
    const challenge = crypto.randomBytes(32).toString("hex");
    const proof = crypto.createHmac("sha256", process.env.DAVE_API_KEY)
      .update(`${PROOF_CONTEXT}:${HOST}:${PORT}:${challenge}`).digest("hex");
    const options = { timeout, headers: { "X-Dave-Challenge": challenge } };
    const request = http.get(`${API_BASE}/health`, options, (response) => {
      response.resume();
      const healthy = response.statusCode >= 200 && response.statusCode < 300;
      resolve(!healthy ? "down" : response.headers["x-dave-proof"] === proof ? "proven" : "unproven");
    });
    request.on("timeout", () => {
      request.destroy();
      resolve("down");
    });
    request.on("error", () => resolve("down"));
  });
}

// Asked before each use of the key. One answer serves every request of the next few seconds.
function backendIsProven() {
  if (performance.now() - provenAt < PROOF_FRESH_MS) return Promise.resolve(true);
  proving ||= probeHealth(10000).then((state) => {
    proving = null;
    if (state === "proven") provenAt = performance.now();
    return state === "proven";
  });
  return proving;
}

function waitForBackend(child = null) {
  return new Promise((resolve, reject) => {
    const deadline = Date.now() + STARTUP_TIMEOUT_MS;
    let settled = false;

    const finish = (error) => {
      if (settled) return;
      settled = true;
      if (child) {
        child.removeListener("error", onSpawnError);
        child.removeListener("exit", onEarlyExit);
      }
      if (error) reject(error);
      else resolve();
    };
    const onSpawnError = (error) => finish(new Error(`Backend spawn failed: ${error.message}`));
    const onEarlyExit = (code, signal) => {
      finish(new Error(`Backend exited before readiness (code=${code}, signal=${signal || "none"})`));
    };
    if (child) {
      child.once("error", onSpawnError);
      child.once("exit", onEarlyExit);
    }

    const poll = async () => {
      const state = await probeHealth();
      if (state === "proven") {
        provenAt = performance.now();
        backendReady = true;
        finish();
        return;
      }
      if (Date.now() >= deadline) {
        finish(new Error(state === "unproven" ? NO_PROOF : `Backend readiness timed out after ${STARTUP_TIMEOUT_MS} ms; /health remained unavailable`));
        return;
      }
      setTimeout(poll, 250);
    };
    poll();
  });
}

function installApiKeyInjection() {
  const apiKey = process.env.DAVE_API_KEY;
  if (!apiKey) {
    throw new Error("DAVE_API_KEY is required for the Electron desktop app");
  }
  session.defaultSession.webRequest.onBeforeSendHeaders(
    { urls: [`${API_BASE}/*`] },
    async (details, callback) => {
      if (!(await backendIsProven())) {
        callback({ cancel: true });
        return;
      }
      details.requestHeaders["X-API-Key"] = apiKey;
      callback({ requestHeaders: details.requestHeaders });
    },
  );
}

async function requestBackend(method, route) {
  if (!(await backendIsProven())) throw new Error("DaveLLM did not answer, or could not prove that it is this router");
  return new Promise((resolve, reject) => {
    const request = http.request(`${API_BASE}${route}`, {
      method, timeout: 2000, headers: { "X-API-Key": process.env.DAVE_API_KEY, "Content-Length": 0 },
    }, (response) => {
      let body = "";
      response.setEncoding("utf8");
      response.on("data", (chunk) => { body += chunk; });
      response.on("end", () => {
        if (response.statusCode < 200 || response.statusCode >= 300) {
          reject(new Error(`DaveLLM answered ${response.statusCode}`));
          return;
        }
        try { resolve(JSON.parse(body)); } catch (error) { reject(error); }
      });
    });
    request.on("timeout", () => request.destroy(new Error("DaveLLM did not answer")));
    request.on("error", reject);
    request.end();
  });
}

async function stopComputerUse() {
  for (let attempt = 1; ; attempt += 1) {
    try {
      await requestBackend("POST", "/computer/stop");
      return;
    } catch (error) {
      if (attempt === 3) {
        dialog.showErrorBox("Stop did not get through", `${error.message}. Press the hotkey again, or quit DaveLLM.`);
        return;
      }
    }
  }
}

// While Computer Use drives another app, the Live view's Stop button may be out of reach. The keys
// are taken only when Computer Use is on, and the page offers them only if the system really gave them.
async function registerStopHotkey() {
  try {
    if (!(await requestBackend("GET", "/computer/status")).enabled) return;
    if (globalShortcut.register("Control+Alt+Escape", stopComputerUse)) stopHotkey = "Ctrl+Alt+Esc";
  } catch (error) {
    console.error(`Stop hotkey is not available: ${error.message}`);
  }
}

// The page has its own menu for chats, projects and messages, and prevents this event there. A text field
// and selected text get the system's edit commands, and a link its address.
function editMenuItems(params) {
  const can = params.editFlags || {};
  if (params.isEditable) {
    return [
      { role: "undo", enabled: Boolean(can.canUndo) }, { role: "redo", enabled: Boolean(can.canRedo) }, { type: "separator" },
      { role: "cut", enabled: Boolean(can.canCut) }, { role: "copy", enabled: Boolean(can.canCopy) },
      { role: "paste", enabled: Boolean(can.canPaste) }, { type: "separator" }, { role: "selectAll" },
    ];
  }
  const items = params.selectionText?.trim() ? [{ role: "copy" }] : [];
  if (/^(https?:|mailto:)/i.test(params.linkURL || "")) {
    items.push({ label: "Copy link address", click: () => clipboard.writeText(params.linkURL) });
  }
  return items;
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1280,
    height: 900,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      // DLQ-41: said outright, so the page's process stays sandboxed whatever a later Electron
      // makes the default. A sandboxed preload can load only "electron"; preload.js needs no more.
      sandbox: true,
    },
  });
  // Reply links open in the default browser. The app window never opens a second window or
  // navigates away from the local backend, which is the only origin that receives the API key.
  const openOutside = (url) => {
    if (/^(https?:|mailto:)/i.test(url)) shell.openExternal(url);
  };
  win.webContents.setWindowOpenHandler(({ url }) => {
    openOutside(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    let origin = "";
    try { origin = new URL(url).origin; } catch (_) { /* unparsable: treat as outside */ }
    if (origin === API_BASE) return;
    event.preventDefault();
    openOutside(url);
  });
  win.webContents.on("context-menu", (_event, params) => {
    const items = editMenuItems(params);
    if (items.length) Menu.buildFromTemplate(items).popup({ window: win });
  });
  win.loadURL(API_BASE);
  return win;
}

async function startDesktop() {
  try {
    installApiKeyInjection();
    const child = BACKEND_MANAGED ? null : startBackend();
    await waitForBackend(child);
    child?.once("exit", (code, signal) => {
      backendReady = false;
      if (!shuttingDown) {
        dialog.showErrorBox(
          "DaveLLM backend stopped",
          `The backend exited (code=${code}, signal=${signal || "none"}).`,
        );
        app.quit();
      }
    });
    await registerStopHotkey();
    const win = createWindow();
    // Counted from the end of the page load, loaded or failed: on a slow machine the load alone can take seconds.
    const smokeExitMs = Number(process.env.DAVE_ELECTRON_SMOKE_EXIT_MS || 0);
    if (smokeExitMs > 0) win.webContents.once("did-stop-loading", () => setTimeout(() => app.quit(), smokeExitMs));
  } catch (error) {
    dialog.showErrorBox("DaveLLM startup failed", error.message);
    app.quit();
  }
}

// Detached launcher clicks can overlap before either backend binds its port.
// Take Electron's per-user instance lock before scheduling any backend startup.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    const win = BrowserWindow.getAllWindows()[0];
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    } else if (backendReady) {
      createWindow();
    }
  });

  // DLQ-13: a notification click asks to bring the sending window forward; it carries no data.
  ipcMain.on("dave:focus-window", (event) => {
    const win = BrowserWindow.fromWebContents(event.sender);
    if (!win) return;
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
  });

  ipcMain.handle("dave:stop-hotkey", () => stopHotkey);

  app.whenReady().then(() => {
    startDesktop();

    app.on("activate", () => {
      if (backendReady && BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });
}

app.on("will-quit", () => globalShortcut.unregisterAll());

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  shuttingDown = true;
  if (!BACKEND_MANAGED && backend && !backend.killed) backend.kill();
});
