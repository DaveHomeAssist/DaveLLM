"use strict";

// Live Computer Use view fixture. Never starts a desktop driver or a model.
const { chromium } = require("playwright");
const { launchHeld } = require("./held_browser.cjs");
const { watchPolicy } = require("./policy_watch.cjs");
const { staticHeaders } = require("./static_policy.cjs");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const root = path.resolve(__dirname, "../static");
const assets = new Set([
    "/", "/index.html", "/style.css", "/console.js", "/on-call.js", "/app.js", "/runtime-picker.js",
    "/composer.js", "/run-ledger.js", "/image-dialog.js", "/command-palette.js", "/notifications.js",
    "/computer-use.js", "/context-menu.js", "/anticipation.js", "/image-tools.js", "/prompt-contract.js", "/tool-routing.js",
    "/brand.svg", "/favicon.svg", "/vendor/lucide/lucide.svg", "/vendor/gsap/gsap.min.js", "/vendor/hanken-grotesk/hanken-grotesk-latin-wght-normal.woff2",
]);
const api = {
    "/tools": { tools: {} }, "/projects": { projects: [] }, "/conversations": [],
    "/nodes": [{ id: "fixture", name: "Fixture", url: "http://fixture.invalid" }],
    "/nodes/status": [{ node_id: "fixture", status: "online", latency: 1 }],
    "/nodes/fixture/models": { models: [{ id: "qwen3-vl:8b", vision: true, capabilities: ["vision", "tools"] }] },
    "/monitoring/health": { model_health: {}, recent_errors: [] },
    "/monitoring/on-call": { version: 1, current: null, history: [], error: "No hourly status has been recorded yet." },
    "/analytics/costs": { total_cost: 0, by_model: {} },
    "/monitoring/models": { days: 7, models: [] },
    "/monitoring/runs": { runs: [], write_failures: 0 },
    "/computer/status": {
        enabled: true,
        active_run_id: "run_1",
        capability: { available: true, driver: "mock", dpi_aware: true, monitors: [{ id: 0 }], reason: "" },
    },
};

// A run that is already waiting for approval when the page opens, after more steps than fit on a screen.
const run = {
    run_id: "run_1", mode: "live", prompt: "Tidy the notes", status: "waiting_approval", reason: "", finished: false, can_continue: false,
    step: 13, elapsed_s: 40, thought: "", summary: "", frame: null, overlay: null, click_check: null,
    pending: { call_id: "c", digest: "d", definition_fingerprint: "f", permission: "p", nonce: "n", preview: "Click “Send”. Asking first because the control is “Send”.", consequential: true },
    history: Array.from({ length: 12 }, () => ({ action: "computer.click", preview: "Click “Notes”", status: "done", result: "left click x1", window: "Notes" })),
};
api["/computer/runs/run_1"] = run;
let stops = 0;

const server = http.createServer((request, response) => {
    const pathname = new URL(request.url, "http://fixture.invalid").pathname;
    if (request.method === "POST" && pathname === "/computer/stop") {
        stops += 1;
        Object.assign(run, { status: "stopped", reason: "You stopped it. Nothing more will be sent.", finished: true, can_continue: true, pending: null });
        response.setHeader("Content-Type", "application/json");
        response.end(JSON.stringify({ stopped: ["run_1"] }));
        return;
    }
    if (Object.hasOwn(api, pathname)) {
        response.setHeader("Content-Type", "application/json");
        // DLQ-84: the models arrive after the reader has opened Live, as they can from a slow node.
        if (pathname === "/nodes/fixture/models") return void setTimeout(() => response.end(JSON.stringify(api[pathname])), 800);
        response.end(JSON.stringify(api[pathname]));
        return;
    }
    if (!assets.has(pathname)) { response.writeHead(404).end(); return; }
    const file = path.join(root, pathname === "/" ? "index.html" : pathname);
    response.setHeader("Content-Type", ({ ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" })[path.extname(file)] || "text/html");
    // DLQ-83: the page comes with the router's own headers, and the fixture holds it to them.
    for (const [name, value] of Object.entries(staticHeaders())) response.setHeader(name, value);
    response.end(fs.readFileSync(file));
});

(async () => {
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const base = `http://127.0.0.1:${server.address().port}`;
    const browser = await launchHeld(chromium, { headless: true });
    try {
        const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
        await context.addInitScript(() => sessionStorage.setItem("dave_api_key_session", "fixture-only"));
        const policy = await watchPolicy(context);  // DLQ-41, DLQ-62
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", (error) => errors.push(error.message));
        await page.goto(base);
        await page.locator('button[data-view="live"]').click();
        await page.locator("#liveView").waitFor({ state: "visible" });
        await page.locator('#liveStatusPill[data-status="waiting_approval"]').waitFor();
        assert.equal(await page.locator("#liveStop").innerText(), "Emergency Stop");
        // The line is on the page before the models are, so its text is waited for.
        await page.waitForFunction(() => document.getElementById("livePreflight").innerText === "Ready · qwen3-vl:8b");
        // Stop and the approval stay on screen, wherever the page is scrolled to.
        const onScreen = (id) => page.locator(id).evaluate((element) => {
            const box = element.getBoundingClientRect();
            const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
            return box.height > 0 && box.top >= 0 && box.bottom <= innerHeight && element.contains(top);
        });
        for (const size of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
            await page.setViewportSize(size);
            for (const spot of ["#liveHeading", "#liveTimeline li:last-child"]) {
                await page.locator(spot).evaluate((element) => element.scrollIntoView({ block: "center" }));
                for (const id of ["#liveStop", "#liveApprove", "#liveReject"]) {
                    assert.ok(await onScreen(id), `${id} is out of sight at ${size.width} px with ${spot} in view`);
                }
            }
        }
        await page.locator("#liveStop").click();
        await page.locator('#liveStatusPill[data-status="stopped"]').waitFor();
        assert.equal(stops, 1);
        assert.match(await page.locator("#liveSummary").innerText(), /You stopped it/);
        await page.setViewportSize({ width: 320, height: 256 });
        const overflow = await page.evaluate(() => ({
            width: document.documentElement.scrollWidth,
            height: document.documentElement.scrollHeight,
        }));
        assert.ok(overflow.width <= 320, `Live view overflowed width: ${overflow.width}`);
        assert.deepEqual(errors, []);
        await policy.check(page, "Computer Use fixture");
        console.log("Computer Use browser fixture passed, with 0 content security policy violations.");
    } finally {
        await browser.close();
        server.close();
    }
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
