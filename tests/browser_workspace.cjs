"use strict";

// Synthetic API fixture. Never starts the installed backend or contacts a node.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { watchPolicy } = require("./policy_watch.cjs");
const { launchHeld } = require("./held_browser.cjs");
const { staticHeaders } = require("./static_policy.cjs");
const root = path.resolve(__dirname, "../static");
const tools = Object.fromEntries(Array.from({ length: 35 }, (_, i) => [i === 0 ? "calc.eval" : `fixture.tool${i}`, {
    description: "Read bounded information without changing anything. This deliberately long description must remain one line.", permission: "read",
}]));
const assets = new Set(["/", "/index.html", "/style.css", "/console.js", "/on-call.js", "/app.js", "/runtime-picker.js", "/composer.js", "/run-ledger.js", "/image-dialog.js", "/command-palette.js", "/notifications.js", "/computer-use.js", "/context-menu.js", "/anticipation.js", "/image-tools.js", "/prompt-contract.js", "/tool-routing.js", "/brand.svg", "/favicon.svg", "/vendor/lucide/lucide.svg", "/vendor/gsap/gsap.min.js", "/vendor/hanken-grotesk/hanken-grotesk-latin-wght-normal.woff2"]);
const api = {
    "/tools": { tools }, "/projects": { projects: [] }, "/conversations": [],
    "/nodes": [{ id: "fixture", name: "Fixture", url: "http://fixture.invalid" }],
    "/nodes/status": [{ node_id: "fixture", status: "online", latency: 1 }],
    "/nodes/fixture/models": { models: [{ id: "fixture-model" }] },
    "/monitoring/health": { model_health: {}, recent_errors: [] },
    "/monitoring/on-call": { version: 1, current: null, history: [], error: "No hourly status has been recorded yet." },
    "/analytics/costs": { total_cost: 0, by_model: {} },
    "/monitoring/models": { days: 7, models: [] },
    "/monitoring/runs": { runs: [], write_failures: 0 },
};
// What a project's homepage route answers, cut to what the dialog reads.
const homepage = {
    project_id: "fixture-project",
    project: { project_id: "fixture-project", name: "Fixture project", description: "", output_directory: "" },
    attached_conversation_ids: [],
    context_budget: { total: 16384, quotas: { project_instructions: 4096, brain: 4096, file_context: 4915, artifact_history: 3277 },
        usage: { project_instructions: 3, brain: 0, file_context: 0, artifact_history: 0 } },
    components: {
        project_instructions: { content: "Saved instructions", token_count: 3 }, file_context_uploads: [], artifact_history: [],
        brain: { pinned_text: "", active_text: "", recent_text: "", compact_threshold: 3072, token_count: 0, revision: 1, deleted_at: null, should_compact: false },
    },
};
const rejected = [];
const server = http.createServer((request, response) => {
    const pathname = new URL(request.url, "http://fixture.invalid").pathname;
    if (request.method !== "GET") { rejected.push(`${request.method} ${pathname}`); response.writeHead(405).end(); return; }
    if (Object.hasOwn(api, pathname)) { response.setHeader("Content-Type", "application/json"); response.end(JSON.stringify(api[pathname])); return; }
    if (!assets.has(pathname)) { rejected.push(pathname); response.writeHead(404).end(); return; }
    const file = path.join(root, pathname === "/" ? "index.html" : pathname);
    // DLQ-41, DLQ-62: this fixture serves the bundle itself, so it sends the policy and the three other headers the router sends.
    for (const [name, value] of Object.entries(staticHeaders())) response.setHeader(name, value);
    response.setHeader("Content-Type", ({ ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" })[path.extname(file)] || "text/html");
    response.end(fs.readFileSync(file));
});

(async () => {
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const base = `http://127.0.0.1:${server.address().port}`;
    const browser = await launchHeld(chromium, { headless: true });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        context.setDefaultTimeout(8000);
        await context.addInitScript(() => sessionStorage.setItem("dave_api_key_session", "fixture-only"));
        const policy = await watchPolicy(context);
        const page = await context.newPage();
        const errors = [];
        let submitted = null;
        let recorded = 0;
        page.on("pageerror", (error) => errors.push(error.message));
        await page.route("**/*", (route) => {
            if (new URL(route.request().url()).origin !== base) { rejected.push("external request"); return route.abort(); }
            const pathname = new URL(route.request().url()).pathname;
            if (pathname === "/tools/agent/runs" && route.request().method() === "POST") {
                submitted = route.request().postDataJSON();
                return route.fulfill({ json: { run_id: "run_fixture", status: "completed", reason_code: "completed", snapshot: { transcript: [], pending_call: null } } });
            }
            if (pathname === "/tools/agent/runs/run_fixture") return route.fulfill({ json: { run_id: "run_fixture", status: "completed", reason_code: "completed", snapshot: { transcript: [], pending_call: null } } });
            if (pathname === "/tools/agent/runs/run_fixture/events") return route.fulfill({ contentType: "text/event-stream", body: 'data: {"run_id":"run_fixture","sequence":1,"kind":"terminal","status":"completed"}\n\n' });
            // DL-TOOLUX-01 B1: a run opens a conversation first and saves its answer there when it ends.
            if (pathname === "/conversations/from_template" && route.request().method() === "POST") {
                return route.fulfill({ json: { conversation_id: "conv_fixture", project_id: null, system_prompt: "" } });
            }
            if (pathname === "/tools/agent/runs/run_fixture/record" && route.request().method() === "POST") {
                recorded += 1;
                return route.fulfill({ json: { recorded: true, conversation_id: "conv_fixture", messages: 1 } });
            }
            if (pathname === "/conversations/conv_fixture") {
                return route.fulfill({ json: { title: "Fixture tool selection only.", project_id: null, messages: [{ role: "user", content: "Fixture tool selection only." }] } });
            }
            return route.continue();
        });
        await page.goto(base);
        await page.locator("#toolPickerToggle").waitFor({ state: "visible" });
        await page.locator("#toolPickerToggle").click();
        assert.equal(await page.locator(".tool-picker-option").count(), 35);
        await page.locator("#toolSearch").fill("calc.eval");
        assert.equal(await page.locator(".tool-picker-option").count(), 1);
        await page.getByRole("option", { name: /calc.eval/ }).click();
        assert.equal(await page.locator("#selectedTools").innerText(), "calc.eval ×");
        await page.locator("#toolSearch").fill("");
        await page.locator(".tool-picker-option").first().focus();
        await page.keyboard.press("ArrowDown");
        assert.equal(await page.evaluate(() => document.activeElement.dataset.toolName), "fixture.tool1");
        await page.keyboard.press("Enter");
        assert.equal(await page.evaluate(() => document.activeElement.dataset.toolName), "fixture.tool1");
        await page.keyboard.press("Enter");
        const row = await page.locator(".tool-picker-option").first().evaluate((element) => {
            const label = element.querySelector("strong").getBoundingClientRect();
            const detail = element.querySelector("small").getBoundingClientRect();
            return { aligned: Math.abs(label.y - detail.y) < 4, height: element.getBoundingClientRect().height,
                nowrap: getComputedStyle(element.querySelector("small")).whiteSpace, title: element.title };
        });
        assert.ok(row.aligned && row.height <= 44 && row.nowrap === "nowrap" && row.title.includes("deliberately long"));
        await page.locator("#toolPickerToggle").click();
        // DLQ-75: with the project's data held back, Project Home opens at once, says that it is loading
        // and takes nothing that is typed into it, so the load has nothing of the reader's to replace.
        let release;
        const held = new Promise((resolve) => { release = resolve; });
        await page.route(`${base}/projects/fixture-project/**`, async (route) => {
            if (route.request().url().endsWith("/brain/revisions")) return route.fulfill({ json: { revisions: [] } });
            await held;
            return route.fulfill({ json: homepage });
        });
        await page.evaluate(() => { openProjectHome("fixture-project"); });
        await page.locator("#projectHomeDialog[open]").waitFor();
        assert.equal(await page.locator("#projectHomeStatus").innerText(), "Loading project context...");
        const instructions = page.locator("#projectHomeInstructions");
        await instructions.click({ force: true });
        await page.keyboard.type("typed during the load");
        await new Promise((resolve) => setTimeout(resolve, 2000));
        assert.equal(await instructions.inputValue(), "");
        assert.equal(await instructions.evaluate((field) => document.activeElement === field), false);
        release();
        await page.locator("#projectHomeStatus").filter({ hasText: "All four project components are loaded." }).waitFor();
        assert.equal(await instructions.inputValue(), homepage.components.project_instructions.content);
        await instructions.fill("typed after the load");
        assert.equal(await instructions.inputValue(), "typed after the load");
        await page.locator("#projectHomeClose").click();
        await page.locator("#discardProjectText").click();
        await page.locator("#inspectorToggle").click();
        const history = page.locator("#historyResize");
        const inspector = page.locator("#inspectorResize");
        const width = (name) => page.locator(name).evaluate((element) => element.getBoundingClientRect().width);
        const start = await width("#historyPanel");
        await history.focus();
        await page.keyboard.press("ArrowRight");
        assert.equal(await width("#historyPanel"), start + 10);
        await page.reload();
        await page.locator("#toolPickerToggle").waitFor();
        assert.equal(await width("#historyPanel"), start + 10);
        await page.locator("#inspectorToggle").click();
        await history.focus(); await page.keyboard.press("Enter");
        assert.equal(await width("#historyPanel"), start);
        const oldInspector = await width("#inspectorPanel");
        const handle = await inspector.boundingBox();
        await page.mouse.move(handle.x + handle.width / 2, handle.y + 60);
        await page.mouse.down(); await page.mouse.move(handle.x - 80, handle.y + 60); await page.mouse.up();
        assert.ok(await width("#inspectorPanel") > oldInspector + 60);
        assert.ok(await width("#chatPanel") >= 480);
        await inspector.focus(); await page.keyboard.press("End");
        assert.ok(await width("#chatPanel") >= 480);
        await page.keyboard.press("Enter");
        await page.locator("#historyToggle").click();
        assert.equal(await history.isVisible(), false);
        assert.equal(await inspector.isVisible(), true);
        await page.locator("#historyToggle").click();
        for (const theme of ["light", "dark"]) {
            if (await page.locator("html").getAttribute("data-theme") !== theme) await page.locator("#themeToggle").click();
            for (const [w, h] of [[1440, 900], [375, 812], [844, 390], [320, 256], [3840, 1080]]) {
                await page.setViewportSize({ width: w, height: h });
                if (await page.locator("#inspectorClose").isVisible()) await page.locator("#inspectorClose").click();
                await page.locator("#toolPickerToggle").click();
                const geometry = await page.evaluate(() => ({
                    root: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
                    viewport: [innerWidth, innerHeight],
                    send: document.getElementById("sendBtn").getBoundingClientRect().bottom,
                    pickerBackground: getComputedStyle(document.getElementById("toolPicker")).backgroundColor,
                    outside: Array.from(document.querySelectorAll("body *")).filter((el) => {
                        const r = el.getBoundingClientRect();
                        return r.width && r.height && r.bottom > innerHeight && !el.closest(".tool-picker-list");
                    }).slice(0,8).map((el) => ({id:el.id,cls:el.className,bottom:el.getBoundingClientRect().bottom})),
                }));
                assert.ok(geometry.root[0] <= w && geometry.root[1] <= h, `${theme} ${w}x${h}: ${JSON.stringify(geometry)}`);
                assert.ok(geometry.send <= h, `${theme} ${w}x${h}: Send clipped`);
                assert.notEqual(geometry.pickerBackground, "rgba(0, 0, 0, 0)", "Tool menu must be opaque");
                const lastTool = page.locator(".tool-picker-option").last();
                await lastTool.focus();
                const lastBounds = await lastTool.boundingBox();
                assert.ok(lastBounds.y >= 0 && lastBounds.y + lastBounds.height <= h, "Last tool reachable inside bounded list");
                if (process.env.CONSOLE_SCREENSHOTS) {
                    fs.mkdirSync(process.env.CONSOLE_SCREENSHOTS, { recursive: true });
                    await page.screenshot({ path: path.join(process.env.CONSOLE_SCREENSHOTS, `${theme}-${w}.png`) });
                }
                await page.locator("#closeToolsBtn").click();
                // DLQ-36: an empty chat has one control for its starting mode at every size: the cards, or in a
                // short window, which has no room for them, the Mode chip of the Context and mode sheet.
                assert.equal(await page.locator("#startingModes").isVisible(), h > 500, `${theme} ${w}x${h}: starting mode cards`);
                assert.equal(await page.locator("#contextTemplateBtn").isVisible(), false, `${theme} ${w}x${h}: Mode chip before the sheet opens`);
                if (w === 3840) {
                    await page.locator("#inspectorToggle").click();
                    assert.equal(await width("#historyPanel"), 360);
                    assert.equal(await width("#inspectorPanel"), 560);
                    assert.ok(await width(".footer-inputs") >= 1100);
                    assert.ok(await width("#chatPanel") >= 480);
                    if (process.env.CONSOLE_SCREENSHOTS) await page.screenshot({ path: path.join(process.env.CONSOLE_SCREENSHOTS, `${theme}-ultrawide-panels.png`) });
                    await page.locator("#inspectorClose").click();
                }
                if (h <= 500) {
                    const originalLabels = await page.locator("#contextStrip strong").evaluateAll((labels) => labels.map((label) => {
                        const original = label.textContent;
                        label.textContent = "A deliberately long project or model name with enough detail to wrap onto several lines";
                        return original;
                    }));
                    await page.locator("#contextDisclosure summary").click();
                    assert.equal(await page.locator("#contextTemplateBtn").isVisible(), true);
                    const contextBounds = await page.locator(".compact-context-body").boundingBox();
                    assert.ok(contextBounds.y >= 0 && contextBounds.y + contextBounds.height <= h);
                    await page.locator("#contextModelBtn").focus();
                    const modelBounds = await page.locator("#contextModelBtn").boundingBox();
                    assert.ok(modelBounds.y >= contextBounds.y && modelBounds.y + modelBounds.height <= contextBounds.y + contextBounds.height);
                    await page.locator("#closeCompactContext").focus();
                    const doneBounds = await page.locator("#closeCompactContext").boundingBox();
                    assert.ok(doneBounds.y >= contextBounds.y && doneBounds.y + doneBounds.height <= contextBounds.y + contextBounds.height);
                    await page.locator("#closeCompactContext").click();
                    await page.locator("#contextStrip strong").evaluateAll((labels, originals) => labels.forEach((label, index) => { label.textContent = originals[index]; }), originalLabels);
                }
            }
        }
        await page.locator("#promptInput").fill("/calc");
        await page.getByRole("option", { name: /calc.eval/ }).click();
        assert.equal(await page.locator("#promptInput").inputValue(), "");
        await page.locator("#promptInput").fill("Fixture tool selection only.");
        // The app refuses a send until the node's model list has loaded; on a slow runner it can still be in flight here.
        await page.waitForFunction(() => document.getElementById("modelSelect")?.value === "fixture-model");
        // The ledger leaves the chat when a later render no longer has a live turn for it, which can
        // happen before a visibility wait sees it, so watch the status element for "completed" instead.
        await page.evaluate(() => {
            const status = document.getElementById("runLedgerStatus");
            window.__runCompleted = /completed/.test(status.textContent);
            new MutationObserver(() => { if (/completed/.test(status.textContent)) window.__runCompleted = true; })
                .observe(status, { childList: true, characterData: true, subtree: true });
        });
        await page.locator("#sendBtn").click();
        await page.waitForFunction(() => window.__runCompleted === true);
        assert.deepEqual(submitted.selected_tools, ["calc.eval"]);
        assert.equal(submitted.messages.at(-1).content, "Fixture tool selection only.");
        assert.equal(submitted.conversation_id, "conv_fixture");
        assert.equal(await page.locator("#promptInput").inputValue(), "");
        for (let attempt = 0; attempt < 40 && recorded === 0; attempt += 1) await page.waitForTimeout(50);
        assert.equal(recorded, 1);
        assert.deepEqual(errors, []);
        assert.deepEqual(rejected, []);
        await policy.check(page, "workspace fixture");
        console.log("Workspace fixture passed: tool rows, keyboard/pointer resize, reset, persistence, clamping, two themes/five viewports, 0 content security policy violations.");
    } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; }).finally(() => { server.closeAllConnections(); server.close(); });
