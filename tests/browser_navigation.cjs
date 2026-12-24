"use strict";

// Isolated navigation fixtures; never start the production backend or launcher.
const { app, BrowserWindow, ipcMain, session } = require("electron");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync, mkdtempSync, writeFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { tmpdir } = require("node:os");
const { HEADER, staticPolicy, staticHeaders } = require("./static_policy.cjs");

const root = path.resolve(__dirname, "..");
const baseline = "179a79c0459a77976249bbf1f7a3672496726dcc";
const views = { chat: "Chat", projects: "Projects", cluster: "Cluster", settings: "Settings" };
const assets = new Set([
    "index.html", "style.css", "console.js", "on-call.js", "prompt-contract.js", "anticipation.js", "image-tools.js",
    "tool-routing.js", "app.js", "runtime-picker.js", "composer.js", "run-ledger.js", "image-dialog.js", "command-palette.js", "notifications.js", "computer-use.js", "vendor/gsap/gsap.min.js", "vendor/lucide/lucide.svg", "brand.svg", "favicon.svg",
]);
const api = new Map([
    ["/tools", []], ["/projects", []], ["/conversations", []],
    ["/nodes", [{ id: "fixture", name: "Fixture node", url: "http://fixture.invalid" }]],
    ["/nodes/status", [{ node_id: "fixture", status: "online", latency: 1 }]],
    ["/nodes/fixture/models", { models: ["fixture-model"] }],
    ["/monitoring/health", { model_health: {}, recent_errors: [] }],
    ["/monitoring/on-call", { version: 1, current: null, history: [], error: "No hourly status has been recorded yet." }],
    ["/analytics/costs", { total_cost: 0, by_model: {} }],
    ["/monitoring/models", { days: 7, models: [] }],
    ["/monitoring/runs", { runs: [], write_failures: 0 }],
]);
// DLQ-41: the first script of the fixture page. It is a file of the page's own origin, because the
// content security policy refuses an inline script. It stores the fixture key and keeps every policy
// violation the page reports from then on.
const startScript = `sessionStorage.setItem("dave_api_key_session", "navigation-fixture-key");
window.__policyViolations = [];
document.addEventListener("securitypolicyviolation", (event) => {
    window.__policyViolations.push({ directive: event.effectiveDirective, blocked: event.blockedURI });
});
`;
// A second preload for the desktop bridge check only: it tells the page what kind of process the real
// preload ran in.
const sandboxProbe = `const { contextBridge } = require("electron");
let nodeRefused = false;
try { require("node:fs"); } catch { nodeRefused = true; }
contextBridge.exposeInMainWorld("__fixtureSandbox__", {
    sandboxed: process.sandboxed === true, contextIsolated: process.contextIsolated === true, nodeRefused,
});
`;
const blocked = [];
const unexpected = [];
const documentPolicies = [];
// DLQ-62: every header of the router's static mount as each page came with it, and each request that
// named the page it came from.
const documentHeaders = [];
const referrers = [];
let revision = baseline;
let server;
let window;
let origin;
let failed = false;
app.setPath("userData", mkdtempSync(path.join(tmpdir(), "davellm_navigation_")));
app.on("window-all-closed", () => {});
const deadline = setTimeout(() => { console.error("Navigation fixture deadline exceeded"); app.exit(1); }, 90000);

function staticFile(name) {
    let content = revision
        ? execFileSync("git", ["show", `${revision}:static/${name}`], { cwd: root })
        : readFileSync(path.join(root, "static", name));
    if (name === "index.html") {
        content = Buffer.from(content.toString().replace("<head>", '<head><script src="fixture-start.js"></script>'));
    }
    return content;
}

async function waitFor(check, label) {
    const until = Date.now() + 15000;
    while (Date.now() < until) {
        if (await check()) return;
        await new Promise((resolve) => setTimeout(resolve, 25));
    }
    throw new Error(`Timed out: ${label}`);
}

const evaluate = (source) => window.webContents.executeJavaScript(source);
async function key(keyCode) {
    const enter = keyCode === "Enter";
    const options = { windowsVirtualKeyCode: enter ? 13 : 9, code: keyCode, key: keyCode };
    for (let attempt = 0; attempt < 3; attempt += 1) {
        window.focus();
        window.webContents.focus();
        await window.webContents.debugger.sendCommand("Page.bringToFront");
        assert.equal(window.isFocused(), true, "fixture window must own native focus before input");
        assert.equal(await evaluate("document.hasFocus()"), true, "fixture page must own focus before input");
        const before = await evaluate("window.__navigationEventCount");
        await window.webContents.debugger.sendCommand("Input.dispatchKeyEvent", { type: "rawKeyDown", ...options });
        if (enter) await window.webContents.debugger.sendCommand("Input.dispatchKeyEvent", {
            type: "char", ...options, text: "\r", unmodifiedText: "\r",
        });
        await window.webContents.debugger.sendCommand("Input.dispatchKeyEvent", { type: "keyUp", ...options });
        await evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
        if (await evaluate(`window.__navigationEventCount > ${before}`)) return;
        await new Promise((resolve) => setTimeout(resolve, 100));
    }
    assert.fail(`native ${keyCode} input never reached the renderer`);
}

async function openFixture(sourceRevision, { partition = `navigation-${sourceRevision || "candidate"}`, preload } = {}) {
    revision = sourceRevision;
    const errors = [];
    let ready = false;
    documentPolicies.length = 0;
    documentHeaders.length = 0;
    referrers.length = 0;
    window = new BrowserWindow({ width: 1440, height: 900, useContentSize: true,
        webPreferences: { ...(preload ? { preload } : {}), sandbox: true, contextIsolation: true, nodeIntegration: false,
            backgroundThrottling: false, partition } });
    window.webContents.session.webRequest.onBeforeRequest((details, callback) => {
        const allowed = details.url.startsWith(`${origin}/`);
        if (!allowed) blocked.push(details.url);
        callback({ cancel: !allowed });
    });
    // The policy each page of the window came with, as the window received it.
    window.webContents.session.webRequest.onHeadersReceived((details, callback) => {
        if (details.resourceType === "mainFrame") {
            const received = (wanted) => {
                const sent = Object.entries(details.responseHeaders || {}).find(([name]) => name.toLowerCase() === wanted.toLowerCase());
                return sent ? sent[1].join(", ") : null;
            };
            documentPolicies.push(received(HEADER));
            documentHeaders.push(Object.fromEntries(Object.keys(staticHeaders()).map((name) => [name, received(name)])));
        }
        callback({});
    });
    window.webContents.session.webRequest.onSendHeaders((details) => {
        const named = Object.entries(details.requestHeaders || {}).find(([name]) => name.toLowerCase() === "referer");
        if (named) referrers.push(`${details.method} ${details.url} from ${named[1]}`);
    });
    window.webContents.on("console-message", (details) => {
        if (details.message === "✅ DaveLLM UI ready") ready = true;
        if (details.level === "error") errors.push(details.message);
    });
    window.webContents.on("render-process-gone", (_event, details) => errors.push(`Renderer exited: ${details.reason}`));
    await window.loadURL(origin);
    await waitFor(() => ready, "fixture startup");
    assert.deepEqual(errors, [], "fixture must initialize without renderer errors");
    window.focus();
    window.webContents.focus();
    await waitFor(() => window.isFocused(), "native fixture focus");
    await waitFor(() => evaluate("document.hasFocus()"), "renderer fixture focus");
    await evaluate(`window.__navigationEvents = []; window.__navigationEventCount = 0;
        for (const type of ["keydown", "keypress", "keyup"]) document.addEventListener(type, event => {
            window.__navigationEventCount += 1;
            window.__navigationEvents.push({ type, key: event.key, trusted: event.isTrusted, tag: event.target.tagName,
                id: event.target.id, view: event.target.dataset.view });
            window.__navigationEvents = window.__navigationEvents.slice(-12);
        }, true)`);
    window.webContents.debugger.attach("1.3");
    await window.webContents.debugger.sendCommand("Page.bringToFront");
    return errors;
}

async function mainLandmarks() {
    const { nodes } = await window.webContents.debugger.sendCommand("Accessibility.getFullAXTree");
    return nodes.filter((node) => !node.ignored && node.role?.value === "main").map((node) => node.name?.value || "");
}

async function activateView(view) {
    await evaluate(`document.querySelector('button[data-view="${view}"]').focus()`);
    assert.equal(await evaluate("document.activeElement.dataset.view"), view, "rail button must own DOM focus before Enter");
    await key("Enter");
    assert.equal(await evaluate('window.__navigationEvents.some(event => event.type === "keypress" && event.key === "Enter" && event.trusted)'), true,
        "native Enter keypress must reach the renderer");
    await waitFor(() => evaluate(`document.body.dataset.view === "${view}"`), `${view} activation`);
}

async function reproduceBaseline() {
    await openFixture(baseline);
    assert.deepEqual(await mainLandmarks(), ["Chat"]);
    assert.equal(await evaluate('document.querySelector("main").parentElement.closest("[role=region]").id'), "chatView");
    await activateView("projects");
    assert.deepEqual(await mainLandmarks(), [], "baseline Projects has no main landmark");
    assert.equal(await evaluate('document.activeElement.dataset.view'), "projects", "baseline leaves focus on rail");
    assert.equal(await evaluate('document.querySelector(".skip-link").getAttribute("href")'), "#chatPanel");
    assert.equal(await evaluate('document.getElementById("chatPanel").getClientRects().length'), 0, "baseline skip target is hidden");
    window.destroy();
    console.log(JSON.stringify({ baseline, reproduced: ["nested Chat main", "missing Projects main", "hidden skip target", "rail focus retained"] }));
}

// DLQ-41: the page reported no violation of its content security policy, and the policy is in force
// in this window: an inline script put into the page does not run and is reported.
async function policyHolds(label) {
    assert.deepEqual(await evaluate("window.__policyViolations"), [], `${label}: content security policy violations`);
    await evaluate(`(() => {
        const probe = document.createElement("script");
        probe.textContent = "window.__policyProbeRan = true";
        document.head.appendChild(probe);
        probe.remove();
    })()`);
    await waitFor(() => evaluate("window.__policyViolations.length > 0"), `${label}: the refused inline script is reported`);
    assert.equal(await evaluate("window.__policyProbeRan === true"), false, `${label}: an inline script ran`);
    assert.deepEqual(await evaluate("[...new Set(window.__policyViolations.map(v => v.directive + ' ' + v.blocked))]"),
        ["script-src-elem inline"], `${label}: the refusal of the inline script reads otherwise`);
    // DLQ-62: the page came with the other headers of the static mount, and the window did what two
    // of them say. No request named the page it came from, and the page's own feature policy says for
    // each feature what the Permissions-Policy says, which fails for a name this window does not know.
    assert.deepEqual(documentHeaders, [staticHeaders()], `${label}: the page comes with every header of the router's static mount`);
    assert.deepEqual(referrers, [], `${label}: a request named the page it came from`);
    const stated = Object.fromEntries(staticHeaders()["Permissions-Policy"].split(", ").map((part) => part.split("=")));
    assert.deepEqual(await evaluate(`(() => {
        const policy = document.featurePolicy;
        const known = policy.features();
        return Object.fromEntries(${JSON.stringify(Object.keys(stated))}.map((name) => [name,
            !known.includes(name) ? "not known to this browser" : policy.allowsFeature(name) ? "(self)" : "()"]));
    })()`), stated, `${label}: the page's own feature policy says otherwise than the header`);
}

async function verifyCandidate() {
    const errors = await openFixture(null);
    assert.deepEqual(documentPolicies, [staticPolicy()], "the candidate page comes with the router's content security policy");
    assert.equal(await evaluate("document.activeElement.tagName"), "BODY", "startup must not steal focus");
    let cases = 0;
    for (const [width, height] of [[1440, 900], [375, 812], [3840, 1080]]) {
        window.setContentSize(width, height);
        await waitFor(() => evaluate(`innerWidth === ${width} && innerHeight === ${height}`), "viewport resize");
        for (const theme of ["light", "dark"]) {
            await evaluate(`if (document.documentElement.dataset.theme !== "${theme}") document.getElementById("themeToggle").click()`);
            for (const view of ["projects", "cluster", "settings", "chat"]) {
                await activateView(view);
                const label = `${width}x${height} ${theme} ${view}`;
                const result = await evaluate(`(() => {
                    const main = document.getElementById("${view}View");
                    return {
                        active: document.activeElement.id,
                        mains: [...document.querySelectorAll("main")].filter(el => !el.hidden).map(el => el.id),
                        tag: main.tagName, parent: main.parentElement.tagName,
                        heading: document.getElementById(main.getAttribute("aria-labelledby")).textContent.trim(),
                        current: [...document.querySelectorAll('button[data-view][aria-current="page"]')].map(el => el.dataset.view),
                        skip: document.querySelector(".skip-link").getAttribute("href"),
                        theme: document.documentElement.dataset.theme,
                        overflow: [document.documentElement.scrollWidth > document.documentElement.clientWidth,
                            document.documentElement.scrollHeight > document.documentElement.clientHeight]
                    };
                })()`);
                assert.deepEqual(result, { active: `${view}View`, mains: [`${view}View`], tag: "MAIN", parent: "BODY",
                    heading: views[view], current: [view], skip: `#${view}View`, theme, overflow: [false, false] }, label);
                assert.deepEqual(await mainLandmarks(), [views[view]], `${label} accessibility tree`);
                const before = await evaluate("location.href");
                await evaluate('document.querySelector(".skip-link").focus()');
                assert.equal(await evaluate('getComputedStyle(document.querySelector(".skip-link")).top'), "8px", "keyboard skip link is visible");
                await key("Enter");
                assert.equal(await evaluate("document.activeElement.id"), `${view}View`, `${label} skip focus`);
                assert.equal(await evaluate("location.href"), before, "skip activation must not add fragment history");
                await key("Tab");
                assert.equal(await evaluate(`(() => {
                    const el = document.activeElement;
                    return document.getElementById("${view}View").contains(el) && el.id !== "${view}View"
                        && !el.disabled && el.getClientRects().length > 0;
                })()`), true, `${label} Tab enters active content`);
                cases += 1;
            }
        }
    }
    await evaluate('document.getElementById("promptInput").focus(); setConsoleView("chat")');
    assert.equal(await evaluate("document.activeElement.id"), "promptInput", "same-view update preserves draft focus");
    await evaluate('setConsoleView("unknown")');
    assert.equal(await evaluate("document.activeElement.id"), "promptInput", "invalid same-view fallback preserves focus");
    assert.deepEqual(errors, [], "no renderer errors during navigation");
    assert.deepEqual(unexpected, [], "no unknown or mutating fixture requests");
    assert.deepEqual(blocked, [], "no external network attempts");
    await policyHolds("candidate");
    window.destroy();
    console.log(JSON.stringify({ candidate: "working tree", navigationCases: cases, keyboard: "Enter, skip Enter, Tab",
        landmarks: "one named top-level main per active view via Chromium accessibility tree", externalRequests: 0, backendWrites: 0, inference: "not run",
        contentSecurityPolicy: "sent with the page, 0 violations, inline script refused",
        otherHeaders: "nosniff, no referrer in any request, features as the Permissions-Policy says" }));
}

// DLQ-41: the real desktop/preload.js in a window with the web preferences desktop/main.js sets. A
// sandboxed preload can load only "electron", so this fails when the preload starts to need more.
async function verifyDesktopBridge() {
    process.env.DAVE_API_BASE = origin;  // desktop/main.js sets it before it opens its window
    const partition = "navigation-desktop-bridge";
    const probe = path.join(app.getPath("userData"), "sandbox-probe.js");
    writeFileSync(probe, sandboxProbe);
    session.fromPartition(partition).registerPreloadScript({ type: "frame", filePath: probe });
    const focusCalls = [];
    ipcMain.on("dave:focus-window", (event, ...args) => {
        focusCalls.push({ fromThisWindow: event.sender === window.webContents, arguments: args.length });
    });
    const errors = await openFixture(null, { partition, preload: path.join(root, "desktop", "preload.js") });
    assert.deepEqual(documentPolicies, [staticPolicy()], "the desktop page comes with the router's content security policy");
    assert.deepEqual(await evaluate("window.__fixtureSandbox__"), { sandboxed: true, contextIsolated: true, nodeRefused: true },
        "the preload runs in a sandboxed, isolated process without Node modules");
    assert.deepEqual(await evaluate(`({ base: window.__API_BASE__, desktop: window.__DAVE_DESKTOP__, focus: typeof window.__DAVE_FOCUS_WINDOW__,
        node: [typeof require, typeof process, typeof module] })`),
        { base: origin, desktop: true, focus: "function", node: ["undefined", "undefined", "undefined"] },
        "the page gets the API base, the desktop mark and the focus call, and no Node");
    assert.equal(await evaluate("ROUTER_BASE"), origin, "the page sends its requests to the API base of the preload");
    await evaluate("window.__DAVE_FOCUS_WINDOW__()");
    await waitFor(() => focusCalls.length > 0, "the focus call reaches the main process");
    assert.deepEqual(focusCalls, [{ fromThisWindow: true, arguments: 0 }], "one focus call from this window, with no arguments");
    assert.deepEqual(errors, [], "no renderer errors with the desktop bridge");
    assert.deepEqual(unexpected, [], "no unknown or mutating fixture requests");
    assert.deepEqual(blocked, [], "no external network attempts");
    await policyHolds("desktop bridge");
    window.destroy();
    console.log(JSON.stringify({ desktopBridge: "real preload, sandbox: true", apiBase: "the fixture origin", desktopMark: true,
        focusCall: "reached the main process with no arguments", nodeInPage: false, preloadProcess: "sandboxed, isolated, no Node modules",
        contentSecurityPolicy: "sent with the page, 0 violations, inline script refused",
        otherHeaders: "nosniff, no referrer in any request, features as the Permissions-Policy says" }));
}

app.whenReady().then(async () => {
    server = http.createServer((request, response) => {
        const pathname = new URL(request.url, "http://fixture.invalid").pathname;
        if (request.method === "GET" && api.has(pathname)) {
            response.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store" });
            response.end(JSON.stringify(api.get(pathname)));
            return;
        }
        const name = pathname === "/" ? "index.html" : pathname.slice(1);
        // The candidate is served as the router serves it, with the content security policy and the
        // three other headers of the static mount (DLQ-62). The baseline revision is older than the
        // policy and comes without them.
        const policy = revision === null ? staticHeaders() : {};
        if (request.method === "GET" && name === "fixture-start.js") {
            response.writeHead(200, { "Content-Type": "text/javascript", "Cache-Control": "no-store", ...policy });
            response.end(startScript);
            return;
        }
        if (request.method === "GET" && assets.has(name)) {
            const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml" };
            response.writeHead(200, { "Content-Type": types[path.extname(name)], "Cache-Control": "no-store", ...policy });
            response.end(staticFile(name));
            return;
        }
        unexpected.push(`${request.method} ${pathname}`);
        response.writeHead(404);
        response.end("Unexpected fixture request");
    });
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    origin = `http://127.0.0.1:${server.address().port}`;
    await reproduceBaseline();
    await verifyCandidate();
    await verifyDesktopBridge();
}).catch(async (error) => {
    failed = true;
    console.error(error.stack);
    if (window && !window.isDestroyed()) {
        console.error(JSON.stringify(await evaluate('({ view: document.body.dataset.view, focus: document.activeElement.id, tag: document.activeElement.tagName, focused: document.hasFocus(), keys: window.__navigationEvents, title: document.title })').catch(() => ({}))));
    }
    console.error(JSON.stringify({ unexpected, blocked }));
}).finally(async () => {
    clearTimeout(deadline);
    if (window && !window.isDestroyed()) window.destroy();
    if (server) {
        const closed = new Promise((resolve) => server.close(resolve));
        server.closeAllConnections();
        await closed;
    }
    app.exit(failed ? 1 : 0);
});
