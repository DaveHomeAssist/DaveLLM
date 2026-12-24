"use strict";

// DLQ-65: the image dialog on the real page, with a router whose image generator is off and whose
// Enhance prompt has no model. A press on Generate and a press on Enhance each show the router's own
// fixed refusal in the dialog, word for word. Route tests hold those two texts
// (tests/test_comfy_image_generation.py); this fixture holds what a reader of the page gets to see.
//
// The fixture starts its router itself, because what it checks depends on that router's settings: an
// image generator address on another host, which the router refuses when it loads (DLQ-43), and no
// DAVE_IMAGE_ENHANCE_MODEL. Nothing is asked of that address, of a node or of a model.
//
// L24: nothing in the dialog is wider than the dialog. It was: rows of buttons did not wrap, so on a phone
// the dialog scrolled sideways, a press scrolled it to the button, and the refusal line was as wide as the
// widest row. The first form of this fixture compared the line with the screen alone. That passed with the
// default font it was written with, where the line ended 4 px inside the screen, and failed in CI; with
// DejaVu Sans as the default font the row is 15 px wider and the line starts 11 px off the screen. So "in
// view" means inside the part of the dialog that shows, the dialog must not be able to scroll sideways,
// and no two of its controls may lie on top of each other, as it opens and with the rows for a source
// image and a mask. A layout check has to hold with any default font.
// Run: node tests/browser_image_dialog.cjs (FIXTURE_PYTHON names the Python that has the router's packages).
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const assert = require("node:assert/strict");
const { watchPolicy } = require("./policy_watch.cjs");

const root = path.resolve(__dirname, "..");
const key = "image-dialog-fixture-key";
const auth = { "X-API-Key": key };
const prompt = "A road case on a loading dock";

const freePort = () => new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => { const { port } = probe.address(); probe.close(() => resolve(port)); });
});

(async () => {
    const data = fs.mkdtempSync(path.join(os.tmpdir(), "image-dialog-"));
    const log = [];
    let server, browser;
    try {
        const base = `http://127.0.0.1:${await freePort()}`;
        // A shell's own router settings must not reach this router, so every DAVE_ name is left out first.
        const settings = Object.fromEntries(Object.entries(process.env).filter(([name]) => !name.startsWith("DAVE_")));
        Object.assign(settings, {
            DAVE_DATA_DIR: data, DAVE_API_KEY: key, DAVE_NODES: "[]", DAVE_COMFY_URL: "http://image-host.invalid:8188",
        });
        server = spawn(process.env.FIXTURE_PYTHON || "python3",
            ["-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", new URL(base).port],
            { cwd: root, env: settings, stdio: ["ignore", "pipe", "pipe"] });
        for (const stream of [server.stdout, server.stderr]) stream.on("data", (chunk) => log.push(String(chunk)));
        const failed = new Promise((_, reject) => {
            server.once("error", reject);
            server.once("exit", (code) => reject(new Error(`The router ended with code ${code}`)));
        });
        failed.catch(() => {});  // looked at only while the fixture waits for the router
        const listening = async () => {
            for (let waited = 0; waited < 60000; waited += 250) {
                try { if ((await fetch(`${base}/health`)).ok) return; } catch (_error) { /* not listening yet */ }
                await new Promise((resolve) => setTimeout(resolve, 250));
            }
            throw new Error("The router did not answer /health within a minute");
        };
        await Promise.race([listening(), failed]);

        browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_BIN || undefined });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        context.setDefaultTimeout(8000);
        const api = async (route) => {
            const response = await context.request.get(`${base}${route}`, { headers: auth });
            assert.equal(response.status(), 200, `GET ${route}`);
            return response.json();
        };
        // What this router says about itself: the generator is off, for the reason it gives every request.
        const status = await api("/image/status");
        assert.equal(status.available, false);
        assert.match(status.reason, /^Image generation is off: DAVE_COMFY_URL must be an http address on localhost or a loopback IP/);

        await context.addInitScript((value) => sessionStorage.setItem("dave_api_key_session", value), key);
        const policy = await watchPolicy(context);  // DLQ-41
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", (error) => errors.push(error.message));
        const outside = [];  // a request that leaves this router
        page.on("request", (request) => { if (new URL(request.url()).origin !== base) outside.push(request.url()); });
        await page.goto(base);

        const dialog = page.locator("#imageDialog");
        const line = page.locator("#imageDialogStatus");
        const refusal = (route) => page.waitForResponse((response) =>
            new URL(response.url()).pathname === route && response.request().method() === "POST");
        // A press, the router's answer to it, and the dialog once the press is over.
        const press = async (button, route) => {
            const answered = refusal(route);
            await page.locator(button).click();
            const response = await answered;
            const body = await response.json();
            await page.waitForFunction((id) => !document.querySelector(id).disabled, button);
            return { code: response.status(), detail: body.detail, shown: await line.innerText() };
        };
        // Inside the part of the dialog that shows, and on the screen: a part that the dialog's own edge
        // cuts off is not in view, wherever it is on the screen.
        const inView = (locator) => locator.evaluate((element) => {
            const box = element.getBoundingClientRect();
            const frame = element.closest("dialog").getBoundingClientRect();
            const edge = 0.5;
            return box.width > 0 && box.height > 0
                && box.left >= Math.max(0, frame.left) - edge && box.right <= Math.min(innerWidth, frame.right) + edge
                && box.top >= Math.max(0, frame.top) - edge && box.bottom <= Math.min(innerHeight, frame.bottom) + edge;
        });
        // How far the dialog can be scrolled sideways. Anything above 0 means a part of it is wider than
        // the dialog.
        const sideways = () => dialog.evaluate((element) => element.scrollWidth - element.clientWidth);
        // Controls of the dialog that lie on top of each other. A field that is wider than its column does
        // not make the dialog scroll: it covers the control beside it.
        const overlapping = () => dialog.evaluate((element) => {
            const boxes = [...element.querySelectorAll("button, input, select, textarea")]
                .filter((control) => control.checkVisibility())
                .map((control) => [control.id || control.textContent.trim(), control.getBoundingClientRect()])
                .filter(([, box]) => box.width > 0 && box.height > 0);
            const pairs = [];
            boxes.forEach(([first, a], index) => boxes.slice(index + 1).forEach(([second, b]) => {
                const shared = [Math.min(a.right, b.right) - Math.max(a.left, b.left), Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)];
                if (shared[0] > 1 && shared[1] > 1) pairs.push(`${first} and ${second}`);
            }));
            return pairs;
        });

        // The way a reader takes: Attach, beside the message box, shows the row that holds the image button.
        await page.locator("#attachToolsToggle").click();
        await page.locator("#generateImageBtn").click();
        await dialog.locator("#imagePrompt").waitFor({ state: "visible" });
        assert.equal(await dialog.evaluate((element) => element.open), true);
        await dialog.locator("#imagePrompt").fill(prompt);

        // Generate: the generator is off, and the dialog says so in the router's words.
        const generate = await press("#imageGenerateBtn", "/image/jobs");
        assert.equal(generate.code, 503);
        assert.equal(generate.detail, status.reason);
        assert.equal(generate.shown, generate.detail);
        assert.equal(await inView(line), true, "the refusal of Generate is in view");

        // Enhance prompt: no model is set, and the dialog says so in the router's words.
        const enhance = await press("#imageEnhanceBtn", "/image/enhance");
        assert.equal(enhance.code, 503);
        assert.match(enhance.detail, /^Enhance prompt has no model set\. Set DAVE_IMAGE_ENHANCE_MODEL to a text model/);
        assert.equal(enhance.shown, enhance.detail);
        assert.equal(await inView(line), true, "the refusal of Enhance prompt is in view");
        assert.notEqual(enhance.detail, generate.detail);
        assert.equal(await sideways(), 0, "the dialog scrolls sideways at desktop width");

        // The same two answers at three phone sizes, where the dialog is as wide as the screen. Nothing in
        // it is wider than the dialog, so each refusal shows whole once it is scrolled to.
        for (const [width, height] of [[390, 844], [375, 667], [320, 568]]) {
            const size = `${width}x${height}`;
            await page.setViewportSize({ width, height });
            assert.equal(await sideways(), 0, `${size}: the dialog scrolls sideways`);
            assert.deepEqual(await overlapping(), [], `${size}: controls of the dialog overlap`);
            for (const [button, route, expected] of [["#imageGenerateBtn", "/image/jobs", generate.detail], ["#imageEnhanceBtn", "/image/enhance", enhance.detail]]) {
                const again = await press(button, route);
                assert.deepEqual([again.code, again.shown], [503, expected], `${size} ${route}`);
                await line.scrollIntoViewIfNeeded();
                assert.equal(await inView(line), true, `${size} ${route}: the refusal can be brought into view`);
                const fit = await line.evaluate((element) => element.scrollWidth <= element.clientWidth + 1);
                assert.equal(fit, true, `${size} ${route}: the refusal is not cut off at the side`);
            }
            assert.equal(await sideways(), 0, `${size}: the dialog scrolls sideways after the presses`);
            // Inpaint shows two more rows, for the source image and for the mask. The file field of the
            // first is the widest single part the dialog has.
            await dialog.locator("#imageMode").selectOption("inpaint");
            await dialog.locator("#imageSourceFile").waitFor({ state: "visible" });
            await dialog.locator("#imageMaskClear").waitFor({ state: "visible" });
            assert.equal(await sideways(), 0, `${size}: the dialog scrolls sideways with the source image rows`);
            assert.deepEqual(await overlapping(), [], `${size}: controls of the dialog overlap with the source image rows`);
            await dialog.locator("#imageMode").selectOption("txt2img");
            await dialog.locator("#imageSourceFile").waitFor({ state: "hidden" });
        }
        const overflow = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight, innerWidth, innerHeight]);
        assert.ok(overflow[0] <= overflow[2] && overflow[1] <= overflow[3], `the page overflows with the dialog open ${JSON.stringify(overflow)}`);

        // A refusal loses nothing and starts nothing: the dialog is still open with the reader's words,
        // both buttons can be pressed again, no result is shown, and the router queued no job.
        assert.equal(await dialog.evaluate((element) => element.open), true);
        assert.equal(await dialog.locator("#imagePrompt").inputValue(), prompt);
        assert.deepEqual(await page.evaluate(() => ["imageGenerateBtn", "imageEnhanceBtn"].map((id) => document.getElementById(id).disabled)), [false, false]);
        assert.equal(await dialog.locator("#imageReview").isVisible(), false);
        assert.deepEqual((await api("/image/jobs")).jobs, []);
        assert.deepEqual(outside, [], "a request left the fixture's router");
        assert.deepEqual(errors, []);
        await policy.check(page, "image dialog fixture");
        console.log("PASS: with image generation off and no Enhance model, Generate and Enhance prompt each show the router's own refusal in the image dialog at desktop width and at three phone sizes, where the dialog never scrolls sideways and none of its controls overlap, also with the rows for a source image. Nothing is queued, the prompt is kept, no request leaves the router, and 0 content security policy violations.");
    } catch (error) {
        if (log.length) console.error(`Router output:\n${log.join("").split("\n").slice(-30).join("\n")}`);
        throw error;
    } finally {
        if (browser) await browser.close();
        if (server && server.exitCode === null) {
            await new Promise((resolve) => { server.once("exit", resolve); server.kill("SIGTERM"); });
        }
        fs.rmSync(data, { recursive: true, force: true });
    }
})().catch((error) => { console.error(error); process.exitCode = 1; });
