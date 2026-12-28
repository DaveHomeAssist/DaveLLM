"use strict";

// Run against a disposable backend with /tmp/project-output inside DAVE_TOOL_ROOTS.
// No model inference or installed desktop state is used.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { watchPolicy } = require("./policy_watch.cjs");
const { launchHeld } = require("./held_browser.cjs");
const base = process.env.PROJECT_FILES_URL || "http://127.0.0.1:18879";
const auth = { "X-API-Key": "project-files-fixture" };
(async () => {
    const browser = await launchHeld(chromium, { headless: true });
    try {
        const context = await browser.newContext();
        const created = await context.request.post(`${base}/projects`, {
            headers: auth, data: { name: "File destination acceptance" }
        });
        assert.equal(created.status(), 200);
        const project = await created.json();
        await context.addInitScript(() => sessionStorage.setItem("dave_api_key_session", "project-files-fixture"));
        const policy = await watchPolicy(context);  // DLQ-41
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", (error) => errors.push(error.message));
        await page.route(`${base}/nodes**`, (route) => route.fulfill({ json: [] }));
        await page.goto(base);
        // The page puts the focus on the instructions one frame after the load. A fill that starts before
        // that frame types into the instructions, so the folder stays as it was.
        const focusSettled = () => page.waitForFunction(() => document.activeElement?.id === "projectHomeInstructions");
        const old = { name: "proposal.DOC", mimeType: "application/msword", buffer: Buffer.from("old") };
        const warning = /old Word files.*\.docx or PDF/;
        await page.locator("#fileInput").setInputFiles(old);
        await page.locator("#fileStatus").filter({ hasText: warning }).waitFor();
        assert.equal(await page.locator("#fileInput").inputValue(), "");
        // DLQ-97: a PDF the browser itself wrote, read by the real router once, and a damaged one.
        const paper = await context.newPage();
        await paper.setContent("<h1>Rider</h1><p>The walrus code is 4417.</p>");
        const rider = { name: "rider.pdf", mimeType: "application/pdf", buffer: await paper.pdf() };
        await paper.close();
        const reads = [];
        page.on("request", (request) => { if (request.url().endsWith("/documents/text")) reads.push(request.method()); });
        await page.locator("#fileInput").setInputFiles(rider);
        const attached = await page.evaluate(async () => (await attachedFilePromptText()).text);
        assert.match(attached, /\[Attached file: rider\.pdf\]\n\[Page 1\]\s+Rider\s+The walrus code is 4417\./);
        await page.evaluate(() => attachedFilePromptText());
        assert.deepEqual(reads, ["POST"], "one read serves every use");
        await page.locator("#fileStatus button").click();
        await page.locator("#fileInput").setInputFiles({ ...rider, name: "cut.pdf", buffer: rider.buffer.subarray(0, 40) });
        await page.locator("#fileStatus").filter({ hasText: "cut.pdf: This document could not be read." }).waitFor();
        await page.locator("#fileStatus button").click();
        assert.equal(await page.locator("#fileStatus").textContent(), "");
        const draft = page.locator("#promptInput");
        await draft.fill("Compare the schedule and the photos.");
        await page.locator("#fileInput").setInputFiles(["one", "two"].map(name => ({
            name: name + ".txt", mimeType: "text/plain", buffer: Buffer.from(name)
        })));
        await draft.evaluate(input => {
            const paste = new DataTransfer();
            paste.items.add(new File(["three"], "three.md", { type: "text/markdown" }));
            input.dispatchEvent(new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: paste }));
            const drop = new DataTransfer();
            for (const name of ["a", "b", "c"]) {
                drop.items.add(new File([name], name + ".png", { type: "image/png" }));
            }
            input.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: drop }));
        });
        await page.locator("#imageStatus").filter({ hasText: "3 images attached" }).waitFor();
        const text = await page.evaluate(async () => (await attachedFilePromptText()).text);
        assert.match(text, /one\.txt[\s\S]+two\.txt[\s\S]+three\.md/);
        assert.equal(await draft.inputValue(), "Compare the schedule and the photos.");
        const remove = page.locator("#fileStatus button");
        assert.equal(await remove.count(), 6);
        for (let i = 0; i < 6; i++) await remove.first().click();
        assert.equal(await page.locator("#fileInput").inputValue(), "");
        await draft.fill("");
        await page.locator("#projectSelect").selectOption(project.project_id);
        await page.locator("#editProject").click();
        await page.locator("#projectHomeDialog[open]").waitFor();
        // L23: the dialog is open before its fields are loaded, and the load writes the field filled below.
        // A load that landed between the fill and the press of Save stored an empty folder.
        await page.locator("#projectHomeStatus").filter({ hasText: "All four project components are loaded." }).waitFor();
        await focusSettled();
        await page.locator('[data-open-part="files"]').click();
        await page.locator("#projectFileInput").setInputFiles({ ...old, name: "draft.doc", mimeType: "application/octet-stream" });
        await page.locator("#projectFilesStatus").filter({ hasText: warning }).waitFor();
        await page.locator("#uploadProjectFile").click();
        assert.match(await page.locator("#projectFilesStatus").textContent(), warning);
        await page.locator("#projectFileInput").setInputFiles([]);
        assert.equal(await page.locator("#projectFilesStatus").textContent(), "");
        await page.locator("#projectFileInput").setInputFiles(rider);
        await page.locator("#uploadProjectFile").click();
        await page.locator("#projectFilesStatus").filter({ hasText: "rider.pdf indexed for project context." }).waitFor();
        await page.locator('[data-open-part="instructions"]').click();
        await page.locator("#projectOutputDirectory").fill("/tmp/project-output");
        await page.locator("#saveProjectInstructions").click();
        await page.locator("#projectHomeStatus").filter({ hasText: "Project settings saved" }).waitFor();
        assert.equal((await (await context.request.get(`${base}/projects/${project.project_id}`, { headers: auth })).json()).output_directory, "/tmp/project-output");
        await page.locator("#projectHomeClose").click();
        await page.locator("#editProject").click();
        // Wait for the reopened dialog to finish loading, or the load overwrites the field filled below.
        await page.locator("#projectHomeStatus").filter({ hasText: "All four project components are loaded." }).waitFor();
        await focusSettled();
        assert.equal(await page.locator("#projectOutputDirectory").inputValue(), "/tmp/project-output");
        await page.locator("#projectOutputDirectory").fill("/outside");
        await page.locator("#saveProjectInstructions").click();
        await page.locator("#projectHomeStatus").filter({ hasText: "Save failed" }).waitFor();
        assert.equal((await (await context.request.get(`${base}/projects/${project.project_id}`, { headers: auth })).json()).output_directory, "/tmp/project-output");
        // The folder picker: it opens at the roots when the field holds a folder it cannot open, goes down
        // and up, fills the field without saving, and Escape closes it before it closes Project Home.
        const shows = "/tmp/project-output/Show files";
        require("node:fs").mkdirSync(`${shows}/Load in`, { recursive: true });
        const field = page.locator("#projectOutputDirectory");
        const picker = page.locator("#projectFolderPicker");
        const place = page.locator("#projectFolderPlace");
        const folder = (name) => page.locator("#projectFolderList button", { hasText: name });
        await page.locator("#chooseProjectFolder").click();
        await place.filter({ hasText: "Allowed folders" }).waitFor();
        await folder("/tmp/project-output").click();
        await folder("Show files").click();
        await folder("Load in").click();
        await place.filter({ hasText: "has no folders inside it" }).waitFor();
        await page.locator("#projectFolderUp").click();
        await folder("Load in").waitFor();
        assert.equal(await field.inputValue(), "/outside", "looking around changes nothing");
        await page.keyboard.press("Escape");
        assert.ok(await picker.isHidden());
        assert.ok(await page.locator("#projectHomeDialog").evaluate((el) => el.open), "Escape closes the picker only");
        await field.fill(shows);
        await page.locator("#chooseProjectFolder").click();
        await folder("Load in").click();
        await place.filter({ hasText: "Load in" }).waitFor();
        await page.locator("#useProjectFolder").click();
        assert.equal(await field.inputValue(), `${shows}/Load in`);
        assert.ok(await picker.isHidden());
        assert.ok(await page.locator('[data-open-part="instructions"] .unsaved-mark').isVisible(), "a chosen folder is unsaved until Save");
        await page.locator("#saveProjectInstructions").click();
        await page.locator("#projectHomeStatus").filter({ hasText: "Project settings saved" }).waitFor();
        await page.locator("#clearProjectFolder").click();
        assert.equal(await field.inputValue(), "");
        // While a folder loads, and after it could not be listed, the one shown before cannot be taken for it.
        await page.locator("#chooseProjectFolder").click();
        await folder("/tmp/project-output").click();
        await folder("Show files").waitFor();
        const use = page.locator("#useProjectFolder");
        assert.ok(await use.isEnabled());
        let answer;
        const held = new Promise((resolve) => { answer = resolve; });
        await page.route(`${base}/tool-folders**`, async (route) => { await held; await route.fulfill({ status: 404, json: { detail: "Folder fixture refusal" } }); });
        await folder("Show files").click();
        await place.filter({ hasText: "Loading folders" }).waitFor();
        assert.ok(await use.isDisabled(), "a folder that is still loading cannot be used");
        answer();
        await place.filter({ hasText: "Folders could not be listed" }).waitFor();
        assert.ok(await use.isDisabled(), "a folder that could not be listed cannot be used");
        await page.unroute(`${base}/tool-folders**`);
        await folder("Show files").click();
        await folder("Load in").waitFor();
        assert.ok(await use.isEnabled());
        await page.locator("#cancelProjectFolder").click();
        // At each size the open picker stays inside the dialog and every control of it can be reached.
        await page.locator("#chooseProjectFolder").click();
        await folder("/tmp/project-output").click();
        await folder("Show files").waitFor();
        for (const [width, height] of [[1440, 900], [390, 844], [320, 640]]) {
            await page.setViewportSize({ width, height });
            for (const id of ["chooseProjectFolder", "clearProjectFolder", "projectFolderUp", "useProjectFolder", "cancelProjectFolder"]) {
                await page.locator(`#${id}`).scrollIntoViewIfNeeded();
                const box = await page.locator(`#${id}`).boundingBox();
                assert.ok(box && box.x >= 0 && box.y >= 0 && box.x + box.width <= width && box.y + box.height <= height, `${id} is cut at ${width}x${height}`);
            }
            assert.ok(await page.locator("#projectHomeDialog").evaluate((el) => el.scrollWidth <= el.clientWidth + 1), `sideways scroll at ${width}`);
            await page.screenshot({ path: `${process.env.PROJECT_FILES_SCREENSHOTS || require("node:os").tmpdir()}/project-folder-picker-${width}.png` });
        }
        await page.locator("#cancelProjectFolder").click();
        // A router with no tool roots says what to do.
        await page.route(`${base}/tool-folders**`, (route) => route.fulfill({ json: { path: "", parent: null, folders: [], truncated: false } }));
        await page.locator("#chooseProjectFolder").click();
        await place.filter({ hasText: "No folders are allowed yet" }).waitFor();
        await page.unroute(`${base}/tool-folders**`);
        await page.locator("#cancelProjectFolder").click();
        await field.fill("/tmp/project-output");
        await page.locator("#saveProjectInstructions").click();
        await page.locator("#projectHomeStatus").filter({ hasText: "Project settings saved" }).waitFor();
        for (const theme of ["light", "dark"]) {
            await page.evaluate((value) => document.documentElement.dataset.theme = value, theme);
            for (const [width, height] of [[1440, 900], [375, 812], [844, 390], [320, 256], [3840, 1080]]) {
                await page.setViewportSize({ width, height });
                await page.locator("#projectOutputDirectory").scrollIntoViewIfNeeded();
                const sizes = await page.evaluate(() => ({
                    width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight,
                    clientWidth: document.documentElement.clientWidth, clientHeight: document.documentElement.clientHeight
                }));
                assert.ok(sizes.width <= sizes.clientWidth && sizes.height <= sizes.clientHeight,
                    `${theme} ${width}x${height}: root overflow ${JSON.stringify(sizes)}`);
                const box = await page.locator("#projectOutputDirectory").boundingBox();
                assert.ok(box && box.x >= 0 && box.y >= 0 && box.x + box.width <= width && box.y + box.height <= height,
                    `${theme} ${width}x${height}: output field is clipped`);
                await page.locator("#projectOutputDirectory").focus();
                assert.ok(await page.locator("#projectOutputDirectory").evaluate((el) => document.activeElement === el));
                await page.screenshot({ path: `${process.env.PROJECT_FILES_SCREENSHOTS || require("node:os").tmpdir()}/project-files-${theme}-${width}.png` });
            }
        }
        await page.locator("#projectHomeClose").click();
        await page.evaluate(() => {
            activeToolRunId = "run_folder_preview";
            renderToolRun({
                run_id: activeToolRunId, status: "approval_required", reason_code: "approval_required",
                context: { output_directory: "/tmp/project-output" },
                snapshot: { steps: 1, transcript: [], pending_call: {
                    call_id: "write_preview", tool_name: "file.write", permission: "write_files",
                    arguments: { path: "monitor.py", content: "print('ok')" },
                    expires_at: new Date(Date.now() + 300000).toISOString()
                } }
            });
        });
        assert.ok((await page.locator("#runLedgerApproval").innerText()).includes("Output folder: /tmp/project-output"));
        assert.deepEqual(errors, []);
        await policy.check(page, "project files fixture");
        console.log("PASS: project folder save/readback, folder picker, reopen, invalid-save preservation, keyboard focus, 10 theme/viewport checks, 0 content security policy violations");
    } finally {
        await browser.close();
    }
})().catch((error) => { console.error(error); process.exitCode = 1; });
