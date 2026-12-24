"use strict";

// The image dialog on the real page, against two routers that this fixture starts itself, because what
// it checks depends on a router's settings.
//
// DLQ-65: with an image generator address on another host, which the router refuses when it loads
// (DLQ-43), and no DAVE_IMAGE_ENHANCE_MODEL, a press on Generate and a press on Enhance each show the
// router's own fixed refusal in the dialog, word for word. Route tests hold those two texts
// (tests/test_comfy_image_generation.py); this fixture holds what a reader of the page gets to see.
//
// DLQ-66: the dialog says what is off before a press. It reads GET /image/status once each time it
// opens and shows the router's own reasons at its top, and it opens at its top: both notes are in view
// at six sizes, and the first of them on a screen too short for both, where the prompt field that takes
// the focus lies below the part that shows. The second router has a generator that answers and a model
// for Enhance prompt: there the dialog says nothing, says the router's reason once that generator stops
// answering, says nothing again once it is back, and never lets an older answer replace a newer one.
// A reason with a word that cannot break stays inside its note, and a router that cannot be asked
// leaves no note. That generator is a stand-in in this file which answers the one request the status
// makes. No image is generated, and no node or model is asked.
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
const http = require("node:http");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const assert = require("node:assert/strict");
const { watchPolicy } = require("./policy_watch.cjs");
const { launchHeld } = require("./held_browser.cjs");

const root = path.resolve(__dirname, "..");
const key = "image-dialog-fixture-key";
const auth = { "X-API-Key": key };
const prompt = "A road case on a loading dock";
const routers = [];

const freePort = () => new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => { const { port } = probe.address(); probe.close(() => resolve(port)); });
});

// A router of the fixture's own. A shell's own router settings must not reach it, so every DAVE_ name
// is left out first.
function startRouter(name, port, settings) {
    const data = fs.mkdtempSync(path.join(os.tmpdir(), "image-dialog-"));
    const base = `http://127.0.0.1:${port}`;
    const log = [];
    const env = Object.fromEntries(Object.entries(process.env).filter(([variable]) => !variable.startsWith("DAVE_")));
    Object.assign(env, { DAVE_DATA_DIR: data, DAVE_API_KEY: key, DAVE_NODES: "[]", ...settings });
    const server = spawn(process.env.FIXTURE_PYTHON || "python3",
        ["-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", String(port)],
        { cwd: root, env, stdio: ["ignore", "pipe", "pipe"] });
    for (const stream of [server.stdout, server.stderr]) stream.on("data", (chunk) => log.push(String(chunk)));
    const failed = new Promise((_, reject) => {
        server.once("error", reject);
        server.once("exit", (code) => reject(new Error(`The ${name} router ended with code ${code}`)));
    });
    failed.catch(() => {});  // looked at only while the fixture waits for the router
    const listening = async () => {
        for (let waited = 0; waited < 60000; waited += 250) {
            try { if ((await fetch(`${base}/health`)).ok) return; } catch (_error) { /* not listening yet */ }
            await new Promise((resolve) => setTimeout(resolve, 250));
        }
        throw new Error(`The ${name} router did not answer /health within a minute`);
    };
    const stop = async () => {
        if (server.pid && server.exitCode === null && server.signalCode === null) {
            await new Promise((resolve) => { server.once("exit", resolve); server.kill("SIGTERM"); });
        }
        fs.rmSync(data, { recursive: true, force: true });
    };
    const router = { name, base, log, stop, ready: Promise.race([listening(), failed]) };
    router.ready.catch(() => {});  // awaited by the part that uses the router
    routers.push(router);
    return router;
}

// One page on one router, with what both parts ask of the dialog.
async function openPage(browser, base) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    context.setDefaultTimeout(8000);
    await context.addInitScript((value) => sessionStorage.setItem("dave_api_key_session", value), key);
    const policy = await watchPolicy(context);  // DLQ-41
    const page = await context.newPage();
    const seen = { errors: [], outside: [], status: 0 };
    page.on("pageerror", (error) => seen.errors.push(error.message));
    page.on("request", (request) => {
        const url = new URL(request.url());
        if (url.origin !== base) seen.outside.push(request.url());  // a request that leaves this router
        if (url.pathname === "/image/status") seen.status += 1;      // the page asks the router what is off
    });
    await page.goto(base);

    const dialog = page.locator("#imageDialog");
    const api = async (route) => {
        const response = await context.request.get(`${base}${route}`, { headers: auth });
        assert.equal(response.status(), 200, `GET ${route}`);
        return response.json();
    };
    const statusAnswer = () => page.waitForResponse((response) => new URL(response.url()).pathname === "/image/status");
    const settle = () => page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 60)));
    // The way a reader takes: Attach, beside the message box, shows the row that holds the image button.
    const open = async () => {
        if (!(await page.locator("#generateImageBtn").isVisible())) await page.locator("#attachToolsToggle").click();
        await page.locator("#generateImageBtn").click();
        await dialog.locator("#imagePrompt").waitFor({ state: "visible" });
        assert.equal(await dialog.evaluate((element) => element.open), true);
    };
    // The dialog, open, once the router has answered its one question and the page has read the answer.
    const opened = async () => {
        const answer = statusAnswer();
        await open();
        await (await answer).finished();
        await settle();
    };
    const close = async () => {
        await dialog.locator('[data-close-dialog="imageDialog"]').click();
        await dialog.waitFor({ state: "hidden" });
    };
    // What the dialog says is off, and which buttons name a note as their description.
    const notes = () => page.evaluate(() => {
        const note = (id) => {
            const element = document.getElementById(id);
            return element ? { text: element.textContent, shown: element.getClientRects().length > 0 } : null;
        };
        const described = (id) => document.getElementById(id).getAttribute("aria-describedby");
        return {
            generate: note("imageGenerateOff"), enhance: note("imageEnhanceOff"),
            described: { generate: described("imageGenerateBtn"), variations: described("imageVariationsBtn"), enhance: described("imageEnhanceBtn") },
        };
    });
    // Inside the part of the dialog that shows, without scrolling.
    const inView = (locator) => locator.evaluate((element) => {
        const box = element.getBoundingClientRect();
        const frame = element.closest("dialog").getBoundingClientRect();
        const edge = 0.5;
        return box.width > 0 && box.height > 0
            && box.left >= Math.max(0, frame.left) - edge && box.right <= Math.min(innerWidth, frame.right) + edge
            && box.top >= Math.max(0, frame.top) - edge && box.bottom <= Math.min(innerHeight, frame.bottom) + edge;
    });
    const fits = (locator) => locator.evaluate((element) => element.scrollWidth <= element.clientWidth + 1);
    // Its first line is inside the part of the dialog that shows; the rest may reach below it.
    const startsInView = (locator) => locator.evaluate((element) => {
        const box = element.getBoundingClientRect();
        const frame = element.closest("dialog").getBoundingClientRect();
        return box.height > 0 && box.top >= Math.max(0, frame.top) - 0.5 && box.top + 16 <= Math.min(innerHeight, frame.bottom);
    });
    // How far down the dialog is scrolled. The notes are at its top.
    const scrolledDown = () => dialog.evaluate((element) => element.scrollTop);
    // With the dialog at its top, this part starts below what shows of it.
    const belowWhatShows = (locator) => locator.evaluate((element) => {
        const frame = element.closest("dialog");
        const box = frame.getBoundingClientRect();
        return element.getBoundingClientRect().top + frame.scrollTop >= Math.min(innerHeight, box.bottom);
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
    return { context, page, policy, seen, dialog, api, statusAnswer, settle, open, opened, close, notes, inView, startsInView, fits, scrolledDown, belowWhatShows, sideways, overlapping };
}

// What notes() gives when the dialog says exactly these two reasons; an empty reason is a note that does not show.
const said = (generate, enhance) => ({
    generate: { text: generate, shown: Boolean(generate) },
    enhance: { text: enhance, shown: Boolean(enhance) },
    described: {
        generate: generate ? "imageGenerateOff" : null, variations: generate ? "imageGenerateOff" : null,
        enhance: enhance ? "imageEnhanceOff" : null,
    },
});

// A router whose generator address is refused and that has no model for Enhance prompt.
async function bothOff(browser, router) {
    await router.ready;
    const { page, policy, seen, dialog, api, opened, close, notes, inView, startsInView, fits, scrolledDown, belowWhatShows, sideways, overlapping } = await openPage(browser, router.base);
    const line = page.locator("#imageDialogStatus");
    const generateOff = page.locator("#imageGenerateOff");
    const enhanceOff = page.locator("#imageEnhanceOff");

    // What this router says about itself: the generator is off, for the reason it gives every request,
    // and Enhance prompt has no model.
    const status = await api("/image/status");
    assert.equal(status.available, false);
    assert.match(status.reason, /^Image generation is off: DAVE_COMFY_URL must be an http address on localhost or a loopback IP/);
    assert.equal(status.enhance.model_set, false);
    assert.match(status.enhance.reason, /^Enhance prompt has no model set\. Set DAVE_IMAGE_ENHANCE_MODEL to a text model/);
    assert.notEqual(status.enhance.reason, status.reason);
    assert.equal(seen.status, 0, "the page asks what is off only when the dialog opens");

    // DLQ-66: the dialog says both before any press, in the router's words, at its top and in view.
    await opened();
    await generateOff.waitFor({ state: "visible" });  // the page has read the answer
    const off = said(status.reason, status.enhance.reason);
    assert.deepEqual(await notes(), off);
    assert.equal(seen.status, 1, "opening the dialog asks the router once what is off");
    assert.equal(await inView(generateOff), true, "why Generate is off is in view when the dialog opens");
    assert.equal(await inView(enhanceOff), true, "why Enhance prompt is off is in view when the dialog opens");
    assert.equal(await line.innerText(), "", "the line that answers a press is empty before a press");
    assert.deepEqual(await page.evaluate(() => ["imageGenerateOff", "imageEnhanceOff"].map((id) => document.getElementById(id).closest("[role]").getAttribute("role"))),
        ["status", "status"], "the notes are read out when they arrive");
    // The buttons stay usable: a press is answered by the router as it is then.
    const usable = () => page.evaluate(() => ["imageGenerateBtn", "imageVariationsBtn", "imageEnhanceBtn"].map((id) => document.getElementById(id).disabled));
    assert.deepEqual(await usable(), [false, false, false]);
    await dialog.locator("#imagePrompt").fill(prompt);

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

    // DLQ-65. Generate: the generator is off, and the dialog says so in the router's words.
    const generate = await press("#imageGenerateBtn", "/image/jobs");
    assert.equal(generate.code, 503);
    assert.equal(generate.detail, status.reason);
    assert.equal(generate.shown, generate.detail);
    assert.equal(await inView(line), true, "the refusal of Generate is in view");

    // Enhance prompt: no model is set, and the dialog says so in the router's words.
    const enhance = await press("#imageEnhanceBtn", "/image/enhance");
    assert.equal(enhance.code, 503);
    assert.equal(enhance.detail, status.enhance.reason);
    assert.equal(enhance.shown, enhance.detail);
    assert.equal(await inView(line), true, "the refusal of Enhance prompt is in view");

    assert.equal(await sideways(), 0, "the dialog scrolls sideways at desktop width");
    // A press asks the router about that press and nothing else: the notes are as they were.
    assert.deepEqual(await notes(), off);
    assert.equal(seen.status, 1, "a press does not ask again what is off");

    // Seven sizes, the dialog opened anew at each. Each opening asks the router once more and leaves the
    // dialog at its top, where the notes are, whole and in view without scrolling (DLQ-66), and nothing in
    // the dialog is wider than the dialog (L24). The notes are there from the opening before, so the
    // prompt field, which takes the focus, lies further down than at a first opening. On the last screen it
    // lies below the part of the dialog that shows, and the notes are taller than that part: the dialog
    // still opens at its top, with the first note in view. At the three phone sizes before it, where the
    // dialog is as wide as the screen, the two refusals of DLQ-65 are read again: each shows whole once it
    // is scrolled to.
    let asked = seen.status;
    for (const [width, height] of [[1440, 900], [1280, 720], [1024, 768], [390, 844], [375, 667], [320, 568], [320, 440]]) {
        const size = `${width}x${height}`;
        const short = height < 500;
        await close();
        await page.setViewportSize({ width, height });
        await opened();
        asked += 1;
        assert.equal(seen.status, asked, `${size}: opening the dialog asks the router once`);
        assert.deepEqual(await notes(), off, size);
        assert.equal(await page.evaluate(() => document.activeElement.id), "imagePrompt", `${size}: the prompt field has the focus`);
        if (short) assert.equal(await belowWhatShows(dialog.locator("#imagePrompt")), true, `${size}: this screen is too short to show the prompt field below the notes`);
        assert.equal(await scrolledDown(), 0, `${size}: the dialog opens at its top`);
        for (const [note, about] of [[generateOff, "Generate"], [enhanceOff, "Enhance prompt"]]) {
            if (!short) assert.equal(await inView(note), true, `${size}: why ${about} is off is in view when the dialog opens`);
            assert.equal(await fits(note), true, `${size}: why ${about} is off is not cut off at the side`);
        }
        assert.equal(await startsInView(generateOff), true, `${size}: the first note is in view when the dialog opens`);
        assert.equal(await sideways(), 0, `${size}: the dialog scrolls sideways`);
        assert.deepEqual(await overlapping(), [], `${size}: controls of the dialog overlap`);
        const overflow = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight, innerWidth, innerHeight]);
        assert.ok(overflow[0] <= overflow[2] && overflow[1] <= overflow[3], `${size}: the page overflows with the dialog open ${JSON.stringify(overflow)}`);
        if (width > 400 || short) continue;

        for (const [button, route, expected] of [["#imageGenerateBtn", "/image/jobs", generate.detail], ["#imageEnhanceBtn", "/image/enhance", enhance.detail]]) {
            const again = await press(button, route);
            assert.deepEqual([again.code, again.shown], [503, expected], `${size} ${route}`);
            await line.scrollIntoViewIfNeeded();
            assert.equal(await inView(line), true, `${size} ${route}: the refusal can be brought into view`);
            assert.equal(await fits(line), true, `${size} ${route}: the refusal is not cut off at the side`);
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
        assert.equal(seen.status, asked, `${size}: a press does not ask again what is off`);
    }

    // A refusal loses nothing and starts nothing: the dialog is still open with the reader's words,
    // the buttons can be pressed again, no result is shown, and the router queued no job.
    assert.equal(await dialog.evaluate((element) => element.open), true);
    assert.equal(await dialog.locator("#imagePrompt").inputValue(), prompt);
    assert.deepEqual(await usable(), [false, false, false]);
    assert.equal(await dialog.locator("#imageReview").isVisible(), false);
    assert.deepEqual((await api("/image/jobs")).jobs, []);
    assert.deepEqual(seen.outside, [], "a request left the fixture's router");
    assert.deepEqual(seen.errors, []);
    // DLQ-74: a 422 with one sentence shows that sentence. "Add to chat" is the dialog's request that
    // words a refusal as the composer and the model picker do; the answer is one a real image route
    // gave (held by tests/test_refusal_words.py).
    const refused = JSON.parse(fs.readFileSync(path.join(root, "tests/fixtures/davellm/refused_422.json"), "utf8")).answers.image_without_mask;
    await page.route("**/conversations/*/images", (route) => route.fulfill({ status: refused.status, json: refused.body }));
    await page.evaluate(() => {
        imageState.current = { id: "fixture-image", seed: 1 };
        document.getElementById("imageToChatBtn").disabled = false;
        return imageAddToChat();
    });
    assert.equal(await line.innerText(), refused.body.detail);

    await policy.check(page, "image dialog fixture, both off");
}

// A router whose generator answers and whose Enhance prompt has a model. The generator is a stand-in
// that answers the one request the status makes, and can be made to stop answering.
async function nothingOff(browser, router, generator) {
    await router.ready;
    const { page, policy, seen, api, statusAnswer, settle, open, opened, close, notes, fits, sideways } = await openPage(browser, router.base);
    const generateOff = page.locator("#imageGenerateOff");

    const status = await api("/image/status");
    assert.deepEqual([status.available, "reason" in status, status.enhance], [true, false, { model_set: true, reason: null }]);
    // Nothing is off, so the dialog says nothing and no button names a note.
    await opened();
    assert.deepEqual(await notes(), said("", ""));
    assert.equal(seen.status, 1);

    // The generator stops answering. The next opening says so, in the words the router has for it, and
    // says nothing about Enhance prompt, which still has its model.
    await generator.silence();
    const down = await api("/image/status");
    assert.deepEqual([down.available, down.reason, down.enhance], [false, "Local image generator is unavailable", { model_set: true, reason: null }]);
    await close();
    await opened();
    await generateOff.waitFor({ state: "visible" });
    assert.deepEqual(await notes(), said(down.reason, ""));
    assert.equal(seen.status, 2);

    // It answers again. The next opening takes the note away: a note is what the router says now.
    await generator.listen();
    await close();
    await opened();
    await generateOff.waitFor({ state: "hidden" });
    assert.deepEqual(await notes(), said("", ""));
    assert.equal(seen.status, 3);

    // An older answer never replaces a newer one. The first of two readings is held back here and then
    // answered with a made up status in which both parts are off; the second goes to the router at once.
    await close();
    let held = null;
    await page.route("**/image/status", (route) => { if (held) return route.continue(); held = route; return undefined; });
    await open();
    for (let waited = 0; !held && waited < 8000; waited += 25) await new Promise((resolve) => setTimeout(resolve, 25));
    assert.ok(held, "the dialog asked the router what is off");
    await close();
    const newer = statusAnswer();
    await open();
    await (await newer).finished();
    await settle();
    assert.deepEqual(await notes(), said("", ""));
    const older = page.waitForResponse((response) => response.request() === held.request());
    await held.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({ available: false, reason: "An older answer", enhance: { model_set: false, reason: "An older answer" } }),
    });
    await (await older).finished();
    await settle();
    assert.deepEqual(await notes(), said("", ""), "an older answer replaced a newer one");
    await page.unroute("**/image/status");
    assert.equal(seen.status, 5);

    // A reason is the router's text, and the page does not know its words. A made up one with a word
    // that has no place to break still stays inside its note on a small phone, and the dialog does not
    // scroll sideways.
    await close();
    await page.setViewportSize({ width: 320, height: 568 });
    const made = `Image generation is off: DAVE_${"SETTING_".repeat(9)}NAME is not set.`;
    await page.route("**/image/status", (route) => route.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({ available: false, reason: made, enhance: { model_set: true, reason: null } }),
    }));
    await opened();
    await generateOff.waitFor({ state: "visible" });
    assert.deepEqual(await notes(), said(made, ""));
    assert.equal(await fits(generateOff), true, "a long word in a reason is cut off at the side");
    assert.equal(await sideways(), 0, "a long word in a reason makes the dialog scroll sideways");
    await page.unroute("**/image/status");
    assert.equal(seen.status, 6);

    // A router that cannot be asked leaves no note. What the dialog said at the opening before is not
    // what is known now, whether the question got no answer or an answer that is an error.
    const madeAnswer = { status: 200, contentType: "application/json", body: JSON.stringify({ available: false, reason: made, enhance: { model_set: true, reason: null } }) };
    const errorAnswer = { status: 503, contentType: "application/json", body: JSON.stringify({ available: false, reason: "From an answer that is an error" }) };
    for (const [failure, answer] of [["gets no answer", (route) => route.abort()], ["gets an error", (route) => route.fulfill(errorAnswer)]]) {
        assert.deepEqual(await notes(), said(made, ""), `the note before the question ${failure}`);
        await close();
        await page.route("**/image/status", answer);
        await open();
        await generateOff.waitFor({ state: "hidden" });
        assert.deepEqual(await notes(), said("", ""), `a question that ${failure} leaves a note`);
        await page.unroute("**/image/status");
        // The made up reason again, for the next turn of this loop.
        await close();
        await page.route("**/image/status", (route) => route.fulfill(madeAnswer));
        await opened();
        await generateOff.waitFor({ state: "visible" });
        await page.unroute("**/image/status");
    }
    assert.equal(seen.status, 10);

    // DLQ-78: a router that answers a press with a server error has been reached, and the dialog says
    // what it said before. A press that reaches no router says so in the app's own words, never in the
    // browser's, on Generate and on Enhance prompt.
    const line = page.locator("#imageDialogStatus");
    await close();
    await page.setViewportSize({ width: 1440, height: 900 });
    await opened();
    await page.locator("#imagePrompt").fill("A lighthouse at dusk");
    const read = async (button) => {
        await page.evaluate(() => { document.getElementById("imageDialogStatus").textContent = ""; });
        await page.locator(button).click();
        await page.waitForFunction((id) => {
            const text = document.getElementById("imageDialogStatus").textContent;
            return !document.querySelector(id).disabled && text && !text.startsWith("Asking");
        }, button);
        return line.innerText();
    };
    for (const route of ["**/image/jobs", "**/image/enhance"]) {
        await page.route(route, (request) => (request.request().method() === "POST"
            ? request.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" }) : request.continue()));
    }
    assert.equal(await read("#imageGenerateBtn"), "Image generation failed");
    assert.equal(await read("#imageEnhanceBtn"), "Prompt enhancement failed");
    await page.unroute("**/image/jobs");
    await page.unroute("**/image/enhance");
    assert.deepEqual((await api("/image/jobs")).jobs, []);
    await router.stop();
    const unreachable = "The router cannot be reached. Check that it is running, then try again.";
    for (const [width, height] of [[1440, 900], [390, 844]]) {
        await page.setViewportSize({ width, height });
        for (const button of ["#imageGenerateBtn", "#imageVariationsBtn", "#imageEnhanceBtn"]) {
            assert.equal(await read(button), unreachable, `${width}x${height} ${button}`);
        }
        await line.scrollIntoViewIfNeeded();
        assert.equal(await fits(line), true, `${width}x${height}: the sentence is cut off at the side`);
        assert.equal(await sideways(), 0, `${width}x${height}: the dialog scrolls sideways`);
    }
    // A press whose request has no handler of its own says the same, and leaves no error behind.
    // Delete all is off in an empty gallery, so it is turned on by hand.
    page.on("dialog", (question) => question.accept());
    for (const id of ["imagePresetReset", "imagePurgeBtn"]) {
        await page.evaluate((button) => { document.getElementById("imageDialogStatus").textContent = ""; document.getElementById(button).disabled = false; document.getElementById(button).click(); }, id);
        await page.waitForFunction((text) => document.getElementById("imageDialogStatus").textContent === text, unreachable);
    }
    // Opened again with no router, the dialog says nothing about what is off (DLQ-66).
    await close();
    await open();
    await settle();
    assert.deepEqual(await notes(), said("", ""));
    assert.deepEqual(seen.errors, []);

    // The router asked the generator for its state and for nothing else, and queued no job.
    assert.deepEqual([...new Set(generator.asked)], ["GET /system_stats"]);
    assert.deepEqual(seen.outside, [], "a request left the fixture's router");
    assert.deepEqual(seen.errors, []);
    await policy.check(page, "image dialog fixture, nothing off");
}

function standInGenerator(port) {
    const asked = [];
    const server = http.createServer((request, response) => {
        asked.push(`${request.method} ${request.url}`);
        if (request.method === "GET" && request.url === "/system_stats") {
            response.writeHead(200, { "Content-Type": "application/json" });
            response.end(JSON.stringify({ system: { comfyui_version: "fixture" }, devices: [{ name: "fixture" }] }));
        } else {
            response.writeHead(404);
            response.end();
        }
    });
    const listen = () => new Promise((resolve, reject) => {
        server.once("error", reject);
        server.listen(port, "127.0.0.1", () => { server.off("error", reject); resolve(); });
    });
    const silence = () => new Promise((resolve) => {
        if (!server.listening) { resolve(); return; }
        server.close(() => resolve());
        server.closeAllConnections();
    });
    return { asked, listen, silence };
}

(async () => {
    let browser, generator;
    try {
        const ports = [await freePort(), await freePort(), await freePort()];
        generator = standInGenerator(ports[2]);
        await generator.listen();
        const off = startRouter("both off", ports[0], { DAVE_COMFY_URL: "http://image-host.invalid:8188" });
        const on = startRouter("nothing off", ports[1], {
            DAVE_COMFY_URL: `http://127.0.0.1:${ports[2]}`, DAVE_IMAGE_ENHANCE_MODEL: "fixture-model:latest",
        });
        browser = await launchHeld(chromium, { headless: true });
        await bothOff(browser, off);
        await nothingOff(browser, on, generator);
        console.log("PASS: the image dialog asks the router once at each opening what is off and says it before a press, in the router's words, at its top: in view at six sizes, and still at its top on a screen too short for its prompt field. With image generation off and no Enhance model, Generate and Enhance prompt each show the router's own refusal, at desktop width and at three phone sizes, where the dialog never scrolls sideways and none of its controls overlap. An older answer never replaces a newer one, a router that cannot be asked leaves no note, a long word stays inside its note, nothing is queued, no request leaves a router, and 0 content security policy violations.");
    } catch (error) {
        for (const router of routers) {
            if (router.log.length) console.error(`Output of the ${router.name} router:\n${router.log.join("").split("\n").slice(-30).join("\n")}`);
        }
        throw error;
    } finally {
        if (browser) await browser.close();
        for (const router of routers) await router.stop();
        if (generator) await generator.silence();
    }
})().catch((error) => { console.error(error); process.exitCode = 1; });
