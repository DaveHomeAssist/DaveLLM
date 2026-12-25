"use strict";

// Isolated navigation fixtures; never start the production backend or launcher.
const { app, BrowserWindow, ipcMain, session } = require("electron");
const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");
const { createHmac } = require("node:crypto");
const { readFileSync, mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { tmpdir } = require("node:os");
const { HEADER, staticPolicy, staticHeaders } = require("./static_policy.cjs");

const root = path.resolve(__dirname, "..");
const baseline = "179a79c0459a77976249bbf1f7a3672496726dcc";
const views = { chat: "Chat", projects: "Projects", cluster: "Cluster", settings: "Settings" };
const assets = new Set([
    "index.html", "style.css", "console.js", "on-call.js", "prompt-contract.js", "anticipation.js", "image-tools.js",
    "tool-routing.js", "app.js", "runtime-picker.js", "composer.js", "run-ledger.js", "image-dialog.js", "command-palette.js", "notifications.js", "computer-use.js", "context-menu.js", "vendor/gsap/gsap.min.js", "vendor/hanken-grotesk/hanken-grotesk-latin-wght-normal.woff2", "vendor/lucide/lucide.svg", "brand.svg", "favicon.svg",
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
const fixtureKey = "navigation-fixture-key";
const startScript = `sessionStorage.setItem("dave_api_key_session", "${fixtureKey}");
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
// DLQ-67: what desktop/main.js itself asks its router for before it opens its window. Answered only
// while the real shell runs (shell is set then), so a page that asks for one of them in another case
// still counts as unexpected.
const shellApi = new Map([["/health", { status: "ok" }], ["/computer/status", { enabled: false }]]);
// How long the shell is watched after it opens its window.
const shellStartMs = 6000;
let shell = null;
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
// DLQ-67: the windows of this fixture ask for nothing but the fixture's own server, and the browser
// engine under them is held to this machine as well: it uses no proxy and no name resolves. Left to
// itself the engine downloads a spelling dictionary from a CDN for each session the fixture makes.
// A session follows the system's proxy setting for its first moment and gets the command line's only
// after that, so the switch alone leaves that moment open. On Linux the system's setting is read from
// the environment, so the proxy variables are taken out of this process before the engine reads them.
const proxyVariable = /^(all|https?|ftp|auto|no)_proxy$|^socks_(server|version)$/i;
for (const name of Object.keys(process.env).filter((name) => proxyVariable.test(name))) delete process.env[name];
const noNames = "MAP * ~NOTFOUND , EXCLUDE 127.0.0.1";
app.commandLine.appendSwitch("no-proxy-server");
app.commandLine.appendSwitch("host-resolver-rules", noNames);
// That hold is checked and not taken for granted. Before the fixture makes its first session, both
// switches have to be on the engine's command line and no proxy variable may be left. Each session is
// then asked in its first moment what its engine does: it names no proxy for an address on another
// machine, and not even this machine's own name resolves. So a run whose engine is not held fails by name.
function heldAtStart() {
    return app.commandLine.hasSwitch("no-proxy-server") && app.commandLine.getSwitchValue("host-resolver-rules") === noNames
        && !Object.keys(process.env).some((name) => proxyVariable.test(name));
}
async function heldToThisMachine(ses, label) {
    assert.equal(await ses.resolveProxy("https://held.fixture.invalid/"), "DIRECT",
        `the engine under the fixture's own windows names a proxy (session ${label})`);
    assert.equal(await ses.resolveHost("localhost").then(() => "resolves", () => "does not resolve"), "does not resolve",
        `a name resolves in the engine under the fixture's own windows (session ${label})`);
}
app.on("window-all-closed", () => {});
const deadline = setTimeout(() => { console.error("Navigation fixture deadline exceeded"); app.exit(1); }, 90000);
// DLQ-82: with nobody listening, Electron shows an uncaught error in a box and waits for a press, which
// on a CI machine is a hang with no word of why. Here it is printed and ends the run.
process.on("uncaughtException", (error) => { console.error(`Uncaught in the fixture: ${error.stack}`); app.exit(1); });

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
    // A window that is not held is closed at once, so that the run ends with that failure and loads nothing.
    try { await heldToThisMachine(window.webContents.session, partition); } catch (error) { window.destroy(); throw error; }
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

// DLQ-67: one address in the form host:port, from a URL, from the host:port of a CONNECT line or from
// the address of a connection.
function hostAndPort(value) {
    let url;
    try { url = new URL(value.includes("://") ? value : `tcp://${value}`); } catch { return value; }
    if (!url.hostname) return "";  // about:, data:, blob: and file: name no host
    const port = url.port || { "http:": "80", "https:": "443", "ws:": "80", "wss:": "443" }[url.protocol] || "";
    return port ? `${url.hostname}:${port}` : url.hostname;
}

// DLQ-67: every address the browser engine's network log names where the engine acts: a request it
// starts, a connection it asks a proxy for, a name it looks up by itself, a connection it opens and a
// UDP packet it sends.
function engineLogOf(file) {
    const text = readFileSync(file, "utf8");
    // A shell that is ended hard leaves the list of events open.
    try { return JSON.parse(text); } catch { return JSON.parse(`${text.trimEnd().replace(/,$/, "")}]}`); }
}

function engineHosts(log) {
    const named = (table) => Object.fromEntries(Object.entries(table).map(([name, id]) => [id, name]));
    const kind = named(log.constants.logEventTypes);
    const sourceKind = named(log.constants.logSourceType);
    const hosts = new Set();
    const udpPeer = new Map();
    const add = (value) => {
        const host = hostAndPort(value);
        // The resolver rule of the check gives every outside name this one, so the log cannot say which
        // name it was. A request names its host itself and goes to the dead end without a lookup, so
        // this is a name the engine looked up apart from any request.
        if (/^~notfound/i.test(host)) hosts.add("a name the engine looked up apart from any request");
        else if (host) hosts.add(host);
    };
    for (const event of log.events) {
        const params = event.params || {};
        const type = kind[event.type];
        if (type === "URL_REQUEST_START_JOB" && typeof params.url === "string") add(params.url);
        // The engine's network quality estimator looks up the host of a request it watches, and under
        // the resolver rule that shows as the hidden name too. The request is in the log under its own
        // name, so the estimator's lookups are left out.
        if (type === "HOST_RESOLVER_MANAGER_REQUEST" && typeof params.host === "string"
            && sourceKind[event.source.type] !== "NETWORK_QUALITY_ESTIMATOR") add(params.host);
        if (type === "HTTP_TRANSACTION_SEND_TUNNEL_HEADERS" && typeof params.line === "string") {
            const asked = /^CONNECT (\S+) /.exec(params.line);
            if (asked) add(asked[1]);
        }
        if (type === "TCP_CONNECT_ATTEMPT" && typeof params.address === "string") add(params.address);
        // The engine opens a UDP socket to see whether this machine has a route, and sends nothing:
        // only a socket that sent a packet counts.
        if (type === "UDP_CONNECT" && typeof params.address === "string") udpPeer.set(event.source.id, params.address);
        if (type === "UDP_BYTES_SENT") add(typeof params.address === "string" ? params.address : udpPeer.get(event.source.id) || "an unnamed UDP address");
    }
    return hosts;
}

// Every proxy setting the engine had, in the order it got them, each as the proxies it names. A
// session starts on the system's setting and gets the command line's a moment later, so the first
// moment is a setting of its own in the log.
function engineProxySettings(log) {
    const changed = log.constants.logEventTypes.PROXY_CONFIG_CHANGED;
    return log.events.filter((event) => event.type === changed && event.params && event.params.new_config).map(({ params }) => {
        const setting = params.new_config;
        const lists = [setting.single_proxy, ...Object.values(setting.proxy_per_scheme || {})].filter(Array.isArray).flat();
        return {
            automatic: Boolean(setting.pac_url || setting.auto_detect),
            proxies: [...new Set(lists.flatMap((chain) => String(chain).replace(/^\[|\]$/g, "").split(/,\s*/)).filter(Boolean)
                .map((proxy) => proxy.replace(/^http:\/\//i, "")))],
        };
    });
}

// The hosts docs/OPERATIONS.md lists for this system, from the table under its heading
// "What the desktop shell contacts at start".
function documentedShellHosts() {
    const text = readFileSync(path.join(root, "docs", "OPERATIONS.md"), "utf8");
    const start = text.indexOf("### What the desktop shell contacts at start");
    assert.notEqual(start, -1, "docs/OPERATIONS.md has no part on what the desktop shell contacts at start");
    const end = text.indexOf("\n#", start + 4);
    const system = { linux: "Linux", win32: "Windows", darwin: "macOS" }[process.platform];
    return text.slice(start, end === -1 ? undefined : end).split("\n")
        .filter((line) => /^\| `[^`]+` \|/.test(line)).map((line) => line.split("|").map((cell) => cell.trim()))
        .filter((cells) => cells[2].split(/,\s*|\s+and\s+/).includes(system)).map((cells) => cells[1].replace(/`/g, "")).sort();
}

// DLQ-67: every host the real desktop shell asks for at start. The shell is started the way npm start
// starts it, Electron with the repository as its app, so desktop/main.js and desktop/preload.js run as
// they are, with this fixture as the router and a profile of its own. Three records are kept. The
// browser engine sends every request for another host to a dead end on this machine (--proxy-server),
// which writes down where the request was meant to go and refuses it. The engine also writes its own
// network log (--log-net-log), which holds what every part of it asks for, the page's requests and the
// engine's own alike; no outside name resolves there, so a lookup apart from a request shows and
// reaches nothing. The shell's own Node code does not pass through the engine, so
// tests/shell_node_connections.cjs, loaded with --require, writes down every address that code connects
// to, looks up or sends to, and refuses the ones that are not on this machine. So nothing leaves this
// machine, and the records are the same everywhere: they hold each request the shell starts, and not
// where a server would send it next. Apart from this fixture's own address, the hosts must be the ones
// docs/OPERATIONS.md lists for this system, no more and no fewer.
async function verifyShellStart() {
    const work = mkdtempSync(path.join(tmpdir(), "davellm_shell_start_"));
    const engineLog = path.join(work, "engine-net-log.json");
    const nodeLog = path.join(work, "node-connections.jsonl");
    writeFileSync(nodeLog, "");
    const refused = [];
    const deadEnd = http.createServer((request, response) => {
        // A plain http request for another host arrives whole, with its address in its first line.
        refused.push(hostAndPort(/^[a-z]+:\/\//i.test(request.url) ? request.url : `http://${request.headers.host}`));
        response.writeHead(502, { Connection: "close" });
        response.end();
    });
    // Anything else asks for a connection to its host first.
    deadEnd.on("connect", (request, socket) => {
        // A shell that ends with the connection open resets it, as happens on Windows.
        socket.on("error", () => {});
        refused.push(hostAndPort(request.url));
        socket.end("HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n");
    });
    await new Promise((resolve) => deadEnd.listen(0, "127.0.0.1", resolve));
    const deadEndAddress = `127.0.0.1:${deadEnd.address().port}`;
    revision = null;
    shell = { requests: [] };
    const port = String(server.address().port);
    // A shell's own router settings must not reach it, so every DAVE_ name is left out first. The
    // shell's engine follows the system's proxy setting for the first moment of a session, and a request
    // can start in that moment: the engine's log of one run holds both settings and the start of the
    // dictionary download within one millisecond. Where that setting is read from the environment, as
    // on Linux without a desktop, the environment therefore names the dead end too, and nothing else.
    const env = Object.fromEntries(Object.entries(process.env)
        .filter(([name]) => !name.startsWith("DAVE_") && name !== "ELECTRON_RUN_AS_NODE"));
    Object.assign(env, { DAVE_PORT: port, DAVE_API_KEY: fixtureKey, DAVE_BACKEND_MANAGED: "true",
        DAVE_ELECTRON_SMOKE_EXIT_MS: String(shellStartMs), SHELL_START_NODE_LOG: nodeLog, all_proxy: `http://${deadEndAddress}` });
    assert.deepEqual(Object.keys(env).filter((name) => proxyVariable.test(name)).map((name) => `${name}=${env[name]}`),
        [`all_proxy=http://${deadEndAddress}`], "the environment handed to the desktop shell names another proxy than the dead end, or none");
    const child = spawn(process.execPath, [
        ...(app.commandLine.hasSwitch("no-sandbox") ? ["--no-sandbox"] : []),
        "--require", path.join(__dirname, "shell_node_connections.cjs"),
        `--user-data-dir=${path.join(work, "profile")}`, `--log-net-log=${engineLog}`,
        `--proxy-server=http://${deadEndAddress}`,
        `--host-resolver-rules=${noNames}`,
        root,
    ], { cwd: root, env, stdio: ["ignore", "pipe", "pipe"] });
    console.log("shell start check: the desktop shell is started");
    let output = "";
    child.stdout.on("data", (chunk) => { output += chunk; });
    child.stderr.on("data", (chunk) => { output += chunk; });
    const ended = await new Promise((resolve, reject) => {
        const limit = setTimeout(() => {
            child.kill("SIGKILL");
            reject(new Error(`The desktop shell did not end by itself\n${output.slice(-2000)}`));
        }, shellStartMs + 40000);
        child.once("error", (error) => { clearTimeout(limit); reject(error); });
        child.once("exit", (code, signal) => { clearTimeout(limit); resolve(signal || code); });
    });
    console.log(`shell start check: the desktop shell ended with ${ended}`);
    const { requests } = shell;
    shell = null;
    deadEnd.close();
    deadEnd.closeAllConnections();
    assert.equal(ended, 0, `the desktop shell ended with ${ended}\n${output.slice(-2000)}`);
    // The shell ran as it does for a reader: its own two questions to the router, then the page.
    for (const wanted of ["GET /health", "GET /computer/status", "GET /", "GET /nodes"]) {
        assert.equal(requests.includes(wanted), true, `the desktop shell never asked its router for ${wanted}`);
    }
    assert.deepEqual(unexpected, [], "no unknown or mutating fixture requests from the desktop shell");

    const router = `127.0.0.1:${port}`;
    const own = new Set([router, deadEndAddress]);
    const engineLogRead = engineLogOf(engineLog);
    const engine = engineHosts(engineLogRead);
    // The engine's log holds each proxy setting the shell's engine had. None may name another proxy
    // than the dead end. The log shows the system's setting only in a run whose first moment was long
    // enough to be written down, so this catches a setting from outside the environment, such as a
    // desktop's, in some runs and not in all.
    const settings = engineProxySettings(engineLogRead);
    const settingNames = settings.map((setting) => (setting.automatic ? "automatic" : setting.proxies.map((proxy) => (proxy === deadEndAddress ? "the dead end" : proxy)).join(", ") || "no proxy"));
    // DLQ-82: on Windows and macOS the system's proxy setting is not read from the environment, so the
    // first moment of a session can follow the system's own, which may be automatic. There the engine's
    // log below is the check that counts.
    const desktopSystem = process.platform !== "linux";
    assert.notEqual(settings.length, 0, "the engine's network log does not hold the proxy settings of the shell's engine");
    assert.deepEqual(settingNames.filter((name) => name !== "the dead end" && name !== "no proxy" && !(desktopSystem && name === "automatic")), [],
        "the shell's engine had a proxy setting that names another proxy than the dead end");
    // A name of this machine that is only looked up, as a listen does with its own address, reaches no
    // service, so it is no host of the list. An IPv6 address gets its brackets, as in the engine's record.
    const ownName = (host) => /^(localhost|::1|127\.\d+\.\d+\.\d+)$/i.test(host);
    const code = new Set(readFileSync(nodeLog, "utf8").split("\n").filter(Boolean).map((line) => JSON.parse(line))
        .filter((entry) => !(entry.kind === "lookup" && ownName(entry.host)))
        .map((entry) => ({ ...entry, host: entry.host.includes(":") ? `[${entry.host}]` : entry.host }))
        .map((entry) => (entry.port === null ? entry.host : `${entry.host}:${entry.port}`)));
    // Each record holds the one thing it must hold, so an empty record is not read as a quiet shell.
    assert.equal(engine.has(router), true, "the engine's network log does not hold the window's own page load");
    assert.equal(code.has(router), true, "the record of the shell's own Node code does not hold its health request");
    // The engine's log is the whole of it: what reached the dead end is in the log too.
    assert.deepEqual(refused.filter((host) => !engine.has(host)), [], "the engine's network log misses a host the dead end was asked for");
    // A name stands for all of its ports. Another port of this machine is another service, so it keeps its port.
    const onThisMachine = (host) => /^(127\.|localhost(:|$)|\[::1\])/.test(host);
    const outside = [...new Set([...engine, ...code, ...refused].filter((host) => !own.has(host))
        .map((host) => (onThisMachine(host) ? host : host.replace(/:\d+$/, ""))))].sort();
    try {
        assert.deepEqual(outside, documentedShellHosts(),
            "the hosts the desktop shell asked for at start, apart from its router, are not the ones docs/OPERATIONS.md lists for this system");
    } catch (error) {
        console.error(`The engine's network log and the record of the shell's Node code are kept in ${work}`);
        throw error;
    }
    // Nothing got past: each of those hosts was refused at the dead end or by the recorder.
    const stopped = new Set([...refused, ...code].map((host) => host.replace(/:\d+$/, "")));
    // On Windows and macOS a request of the first moment does not pass the dead end; the name rule
    // still keeps it from resolving, and it is in the list above either way.
    const notStopped = outside.filter((host) => !onThisMachine(host) && !stopped.has(host));
    if (desktopSystem && notStopped.length) console.log(`Asked for and not seen at the dead end: ${notStopped.join(", ")}`);
    if (!desktopSystem) assert.deepEqual(notStopped, [], "a host the desktop shell asked for was not stopped on this machine");
    rmSync(work, { recursive: true, force: true });
    const named = (hosts) => [...new Set([...hosts].map((host) => (own.has(host) ? (host === router ? "the router" : "the dead end") : host)))].sort();
    console.log(JSON.stringify({ shellStart: "real desktop/main.js and preload, started as npm start does", router: "this fixture",
        system: process.platform, electron: process.versions.electron, watchedForMs: shellStartMs, askedByTheEngine: named(engine), refusedAtTheDeadEnd: named(refused), askedByTheShellCode: named(code),
        proxySettingsOfTheEngine: settingNames, outsideHosts: outside, listedInTheOperationsDoc: true, leftThisMachine: "nothing: each outside host was refused here" }));
}

app.whenReady().then(async () => {
    assert.ok(heldAtStart(), "the engine under the fixture's own windows is not held to this machine");
    server = http.createServer((request, response) => {
        const pathname = new URL(request.url, "http://fixture.invalid").pathname;
        if (shell) shell.requests.push(`${request.method} ${pathname}`);
        if (request.method === "GET" && shell && shellApi.has(pathname)) {
            // The shell sends its key only to a router that proves it holds the same one (backend_proof in app.py).
            const question = `davellm-backend-proof-v1:127.0.0.1:${server.address().port}:${request.headers["x-dave-challenge"]}`;
            response.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store",
                ...(pathname === "/health" ? { "X-Dave-Proof": createHmac("sha256", fixtureKey).update(question).digest("hex") } : {}) });
            response.end(JSON.stringify(shellApi.get(pathname)));
            return;
        }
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
            const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" };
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
    // DLQ-82: the Windows and macOS jobs run the shell start case alone; the other cases are about the
    // page and run on Linux.
    console.log(`navigation fixture: started on ${process.platform}`);
    if (process.env.SHELL_START_ONLY !== "1") {
        await reproduceBaseline();
        await verifyCandidate();
        await verifyDesktopBridge();
    }
    await verifyShellStart();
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
    // DLQ-84: a passing run leaves no profile folder behind. A failed one keeps it.
    if (!failed) {
        try {
            rmSync(app.getPath("userData"), { recursive: true, force: true, maxRetries: 3 });
        } catch (error) {
            console.log(`The fixture's profile folder could not be removed: ${error.message}`);
        }
    }
    app.exit(failed ? 1 : 0);
});
