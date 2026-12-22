"use strict";

// Live Computer Use view fixture. Never starts a desktop driver or a model.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const root = path.resolve(__dirname, "../static");
const assets = new Set([
    "/", "/index.html", "/style.css", "/console.js", "/on-call.js", "/app.js", "/runtime-picker.js",
    "/composer.js", "/run-ledger.js", "/image-dialog.js", "/command-palette.js", "/notifications.js",
    "/computer-use.js", "/anticipation.js", "/image-tools.js", "/prompt-contract.js", "/tool-routing.js",
    "/brand.svg", "/favicon.svg", "/vendor/lucide/lucide.svg", "/vendor/gsap/gsap.min.js",
]);
const api = {
    "/tools": { tools: {} }, "/projects": { projects: [] }, "/conversations": [],
    "/nodes": [{ id: "fixture", name: "Fixture", url: "http://fixture.invalid" }],
    "/nodes/status": [{ node_id: "fixture", status: "online", latency: 1 }],
    "/nodes/fixture/models": { models: [{ id: "llava:latest", vision: true }] },
    "/monitoring/health": { model_health: {}, recent_errors: [] },
    "/monitoring/on-call": { version: 1, current: null, history: [], error: "No hourly status has been recorded yet." },
    "/analytics/costs": { total_cost: 0, by_model: {} },
    "/monitoring/models": { days: 7, models: [] },
    "/monitoring/runs": { runs: [], write_failures: 0 },
    "/computer/status": {
        enabled: true,
        capability: { available: true, driver: "mock", dpi_aware: true, monitors: [{ id: 0 }], reason: "" },
    },
};

const server = http.createServer((request, response) => {
    const pathname = new URL(request.url, "http://fixture.invalid").pathname;
    if (Object.hasOwn(api, pathname)) {
        response.setHeader("Content-Type", "application/json");
        response.end(JSON.stringify(api[pathname]));
        return;
    }
    if (!assets.has(pathname)) { response.writeHead(404).end(); return; }
    const file = path.join(root, pathname === "/" ? "index.html" : pathname);
    response.setHeader("Content-Type", ({ ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml" })[path.extname(file)] || "text/html");
    response.end(fs.readFileSync(file));
});

(async () => {
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const base = `http://127.0.0.1:${server.address().port}`;
    const browser = await chromium.launch({ headless: true });
    try {
        const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
        await context.addInitScript(() => sessionStorage.setItem("dave_api_key_session", "fixture-only"));
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", (error) => errors.push(error.message));
        await page.goto(base);
        await page.locator('button[data-view="live"]').click();
        await page.locator("#liveView").waitFor({ state: "visible" });
        assert.equal(await page.locator("#liveStatusPill").getAttribute("data-status"), "idle");
        assert.equal(await page.locator("#liveStop").innerText(), "Emergency Stop");
        await page.locator("#livePreflight").waitFor();
        const preflight = await page.locator("#livePreflight").innerText();
        assert.match(preflight, /Ready|vision-capable|Computer Use/);
        await page.setViewportSize({ width: 320, height: 256 });
        const overflow = await page.evaluate(() => ({
            width: document.documentElement.scrollWidth,
            height: document.documentElement.scrollHeight,
        }));
        assert.ok(overflow.width <= 320, `Live view overflowed width: ${overflow.width}`);
        assert.deepEqual(errors, []);
        console.log("Computer Use browser fixture passed.");
    } finally {
        await browser.close();
        server.close();
    }
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
