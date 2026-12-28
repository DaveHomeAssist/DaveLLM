"use strict";

// DLQ-100: a backup from the Settings view of one router, restored in the Settings view of another that has
// no chats and no projects. Both routers are this fixture's own, and both ends are the real page.
// No node or model is asked.
// Run: node tests/browser_backup.cjs (FIXTURE_PYTHON names the Python that has the router's packages).
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { watchPolicy } = require("./policy_watch.cjs");
const { launchHeld } = require("./held_browser.cjs");
const { freePort, startRouter, stopRouters, printLogs, key, auth } = require("./own_router.cjs");

(async () => {
    let browser;
    try {
        const first = startRouter("first", await freePort(), {});
        const second = startRouter("second", await freePort(), {});
        await Promise.all([first.ready, second.ready]);
        browser = await launchHeld(chromium, { headless: true });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        context.setDefaultTimeout(8000);
        await context.addInitScript((value) => sessionStorage.setItem("dave_api_key_session", value), key);
        const policy = await watchPolicy(context);
        const errors = [];
        const settings = async (router) => {
            const page = await context.newPage();
            page.on("pageerror", (error) => errors.push(error.message));
            await page.goto(`${router.base}/#settings`);
            await page.locator("#downloadBackup").waitFor();
            return page;
        };
        const post = async (path, data) => {
            const response = await context.request.post(`${first.base}${path}`, { headers: auth, data });
            assert.equal(response.status(), 200, path);
            return response.json();
        };
        const project = await post("/projects", { name: "Juniper tour", system_prompt: "Answer in feet." });
        const chat = await post("/conversations/from_template", { template_name: "general", project_id: project.project_id });
        await post(`/conversations/${chat.conversation_id}/rename`, { title: "Rigging plan" });
        const upload = await context.request.post(`${first.base}/projects/${project.project_id}/files`, {
            headers: auth, multipart: { file: { name: "plot.md", mimeType: "text/markdown", buffer: Buffer.from("Trim at 7 m") } } });
        assert.equal(upload.status(), 200);

        const from = await settings(first);
        const download = from.waitForEvent("download");
        await from.locator("#downloadBackup").click();
        const saved = await download;
        assert.match(saved.suggestedFilename(), /^davellm-backup-\d{4}-\d\d-\d\d\.zip$/);
        const file = await saved.path();
        const said = (page, words) => page.locator("#backupStatus").filter({ hasText: words }).waitFor();
        await said(from, "was handed to your downloads");
        // The router that has these chats refuses them, and still has them.
        const choose = async (page, chosen) => {
            const picker = page.waitForEvent("filechooser");
            await page.locator("#restoreBackup").click();
            await (await picker).setFiles(chosen);
        };
        await choose(from, file);
        await said(from, "Not restored: A backup is only restored to a DaveLLM with no chats and no projects");

        const to = await settings(second);
        await choose(to, { name: "notes.zip", mimeType: "application/zip", buffer: Buffer.from("not a zip") });
        await said(to, "Not restored: This is not a DaveLLM backup");
        await choose(to, file);
        await said(to, "Restored 1 chat and 1 project.");
        await to.evaluate(() => setConsoleView("chat"));
        const row = to.locator("#convoList .project-toggle").filter({ hasText: "Juniper tour" });
        await row.click();
        await to.locator("#convoList .convo-item").filter({ hasText: "Rigging plan" }).waitFor();
        const files = await (await context.request.get(`${second.base}/projects/${project.project_id}/files`, { headers: auth })).json();
        assert.deepEqual(files.files.map((item) => [item.display_name, item.status]), [["plot.md", "indexed"]]);

        // On a phone both buttons are inside the screen and tall enough to press.
        for (const width of [390, 320]) {
            await to.setViewportSize({ width, height: 700 });
            await to.evaluate(() => setConsoleView("settings"));
            for (const id of ["#downloadBackup", "#restoreBackup"]) {
                const box = await to.locator(id).evaluate((element) => {
                    const { left, right } = element.getBoundingClientRect();
                    return { left, right, cut: element.scrollWidth > element.clientWidth };
                });
                assert.ok(box.left >= 0 && box.right <= width && !box.cut, `${id} at ${width}: ${JSON.stringify(box)}`);
            }
        }
        assert.deepEqual(errors, []);
        for (const page of [from, to]) await policy.check(page, "backup fixture");
        console.log("PASS: a backup downloaded from one router is refused where chats are, a wrong file is refused by name, and the backup brings the project, its chat and its file back on an empty router, 0 content security policy violations.");
    } catch (error) {
        printLogs();
        throw error;
    } finally {
        if (browser) await browser.close();
        await stopRouters();
    }
})().catch((error) => { console.error(error); process.exitCode = 1; });
