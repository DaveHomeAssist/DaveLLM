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

// A run the router already holds, waiting on a click at (640, 360) after an earlier action at (10, 10).
const picture = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAIAAAB7QOjdAAAADUlEQVR4nGMQkdMAIgACVQC1QSC/MwAAAABJRU5ErkJggg==", "base64");
const posts = [];
let run = null;
const waiting = {
    run_id: "run_fixture", mode: "step", status: "waiting_approval", step: 2, elapsed_s: 3, thought: "", summary: "", error: "",
    frame: { scaled_width: 1280, scaled_height: 640, physical_width: 1280, physical_height: 640, dpi: 96, scale: 1, captured_at: 1 },
    overlay: { action: "computer.move", result: "moved to 10,10", frame_x: 10, frame_y: 10 },
    history: [{ action: "computer.move", preview: "computer.move", result: "moved to 10,10", window: "Notes", screen_x: 10, screen_y: 10 }],
    pending: { call_id: "c", tool_name: "computer.click", preview: "Approval required: computer.click", window: "Notes", points: [{ frame_x: 640, frame_y: 320 }] },
};

const server = http.createServer((request, response) => {
    const pathname = new URL(request.url, "http://fixture.invalid").pathname;
    if (pathname.startsWith("/computer/") && pathname !== "/computer/status") {
        if (request.method === "POST") {
            posts.push(pathname);
            if (run) run = { ...run, status: "stopped", pending: undefined };
        }
        if (pathname.endsWith("/frame")) { response.setHeader("Content-Type", "image/png"); response.end(picture); return; }
        if (pathname.endsWith("/events")) { response.setHeader("Content-Type", "text/event-stream"); response.write(": open\n\n"); return; }
        response.setHeader("Content-Type", "application/json");
        const live = run && run.status !== "stopped" ? run : null;
        response.end(JSON.stringify(pathname === "/computer/active" ? { run: live } : pathname === "/computer/stop" ? { run } : run));
        return;
    }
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

        // A reloaded page finds the run again, marks the waiting click, and can stop it.
        run = waiting;
        await page.reload();
        await page.locator("#liveApproval").waitFor({ state: "visible" });
        await page.locator('#liveReticle[data-waiting="true"]').waitFor({ state: "visible" });
        const [mark, shown] = await page.evaluate(() => {
            const image = document.getElementById("liveFrame");
            return [parseFloat(document.getElementById("liveReticle").style.left), image.clientWidth];
        });
        assert.ok(shown > 100 && Math.abs(mark - shown / 2) < 1, `The marker is at ${mark} of ${shown}, not on the waiting click`);
        assert.match(await page.locator("#liveApprovalPreview").innerText(), /Window: Notes/);
        if (process.env.LIVE_SCREENSHOT) await page.screenshot({ path: process.env.LIVE_SCREENSHOT });
        await page.locator("#liveStop").click();
        await page.locator('#liveStatusPill[data-status="stopped"]').waitFor();
        assert.deepEqual(posts, ["/computer/stop"]);
        assert.equal(await page.locator("#liveApproval").isVisible(), false);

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
