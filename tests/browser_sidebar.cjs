"use strict";

// DLQ-36: the sidebar project menu is a list filter. Run against a disposable backend, such as the
// project files fixture's router. Every project and chat is made through the real routes, and the
// page is the real page. No model inference or installed desktop state is used.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const base = process.env.SIDEBAR_URL || "http://127.0.0.1:18879";
const key = process.env.SIDEBAR_KEY || "project-files-fixture";
const auth = { "X-API-Key": key };
const stamp = Date.now();
const titles = { a1: `Alpha one ${stamp}`, a2: `Alpha two ${stamp}`, b1: `Beta one ${stamp}`, n1: `Loose one ${stamp}` };

(async () => {
    const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_BIN || undefined });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        context.setDefaultTimeout(8000);
        const api = async (method, path, data) => {
            const response = await context.request[method](`${base}${path}`, { headers: auth, data });
            assert.equal(response.status(), 200, `${method} ${path}`);
            return response.json();
        };
        const alpha = await api("post", "/projects", { name: `Alpha ${stamp}`, system_prompt: "Alpha rules." });
        const beta = await api("post", "/projects", { name: `Beta ${stamp}`, system_prompt: "Beta rules." });
        const chats = {};
        for (const [name, projectId] of [["a1", alpha.project_id], ["a2", alpha.project_id], ["b1", beta.project_id], ["n1", null]]) {
            const made = await api("post", "/conversations/from_template", { template_name: "general", project_id: projectId || undefined });
            chats[name] = made.conversation_id;
            await api("post", `/conversations/${made.conversation_id}/rename`, { title: titles[name] });
        }
        const projectOf = async (conversationId) => (await api("get", `/conversations/${conversationId}`)).project_id;

        await context.addInitScript((value) => sessionStorage.setItem("dave_api_key_session", value), key);
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", (error) => errors.push(error.message));
        await page.route(`${base}/nodes**`, (route) => route.fulfill({ json: [] }));
        await page.goto(base);
        const row = (name) => page.locator("#convoList .convo-item").filter({ hasText: titles[name] });
        // The actions of a row cover part of it on hover, so a chat is opened by its preview line.
        const open = (name) => row(name).locator(".convo-preview").click();
        const shown = async () => {
            const text = await page.locator("#convoList").innerText();
            return Object.keys(titles).filter((name) => text.includes(titles[name]));
        };
        const appState = () => page.evaluate(() => ({
            open: state.sessionId, next: selectedProjectId, filter: convoProjectFilter,
            stored: localStorage.getItem("dave_convo_project_filter"), menu: document.getElementById("projectSelect").value,
        }));
        await row("n1").waitFor();
        assert.deepEqual(await shown(), ["a1", "a2", "b1", "n1"]);

        // The menu lists every chat or one project's chats, and holds no action.
        const options = await page.locator("#projectSelect option").evaluateAll((items) => items.map((item) => [item.value, item.textContent]));
        assert.deepEqual(options[0], ["", "All Projects"]);
        assert.ok(options.some(([value]) => value === alpha.project_id) && options.some(([value]) => value === beta.project_id));
        assert.ok(!options.some(([value, text]) => value === "__create__" || /new project/i.test(text)), "the filter offers no action");
        assert.equal(await page.locator("#projectSelect").getAttribute("aria-label"), "Show chats from");

        // Filtering narrows the list. The open chat stays open and the next chat's project does not change.
        await open("n1");
        await page.locator("#viewTitle").filter({ hasText: titles.n1 }).waitFor();
        await page.locator("#projectSelect").selectOption(alpha.project_id);
        assert.deepEqual(await shown(), ["a1", "a2"]);
        assert.deepEqual(await appState(), { open: chats.n1, next: "", filter: alpha.project_id, stored: alpha.project_id, menu: alpha.project_id });
        assert.equal(await page.locator("#viewTitle").innerText(), titles.n1);
        assert.equal(await page.locator("#contextProjectValue").innerText(), "None");

        // A new chat does not take the filter's project. It would be hidden, so the filter clears.
        await page.locator("#newConvoBtn").click();
        await page.waitForFunction((previous) => state.sessionId && state.sessionId !== previous, chats.n1);
        const fresh = (await appState()).open;
        assert.equal(await projectOf(fresh), null);
        assert.deepEqual(await appState(), { open: fresh, next: "", filter: "", stored: "", menu: "" });
        assert.deepEqual(await shown(), ["a1", "a2", "b1", "n1"]);
        assert.equal(await page.locator("#convoList .convo-item.active-convo").count(), 1);

        // Applying instructions again is a labelled action on the open chat's own project.
        const reapply = page.locator("#resyncProject");
        assert.equal((await reapply.innerText()).trim(), "Re-apply instructions");
        assert.equal(await reapply.isDisabled(), true, "a chat without a project has nothing to apply again");
        await open("a1");
        await page.locator("#viewTitle").filter({ hasText: titles.a1 }).waitFor();
        assert.equal(await reapply.isDisabled(), false);
        await page.locator("#projectSelect").selectOption(beta.project_id);
        assert.deepEqual(await shown(), ["b1"]);
        assert.equal((await appState()).open, chats.a1, "filtering leaves the open chat open");
        await reapply.click();
        await page.locator("#consoleNotice").filter({ hasText: "Project instructions applied again to this chat." }).waitFor();
        const applied = await api("get", `/conversations/${chats.a1}`);
        assert.equal(applied.project_id, alpha.project_id, "the chat stays in its own project, whatever the filter shows");
        assert.deepEqual(applied.context_events.map((event) => [event.type, event.from_project_id, event.project_id]),
            [["project_resynced", alpha.project_id, alpha.project_id]]);
        await page.locator("#consoleNotice button").click();

        // Project Home, beside the menu, opens the filtered project and changes nothing.
        await page.locator("#editProject").click();
        await page.locator("#projectHomeDialog[open]").waitFor();
        await page.locator("#projectHomeStatus").filter({ hasText: "All four project components are loaded." }).waitFor();
        assert.equal(await page.evaluate(() => projectHomeProjectId), beta.project_id);
        await page.locator("#projectHomeClose").click();
        assert.deepEqual(await appState(), { open: chats.a1, next: "", filter: beta.project_id, stored: beta.project_id, menu: beta.project_id });

        // Project, beside the message box, moves the open chat. The filter stays, so the chat joins the list.
        await page.locator("#contextProjectBtn").click();
        await page.locator("#projectPickerDialog[open]").waitFor();
        await page.locator("#chatProjectPicker").selectOption(beta.project_id);
        await page.locator("#applyChatProject").click();
        await page.locator("#projectPickerDialog").waitFor({ state: "hidden" });
        assert.equal(await projectOf(chats.a1), beta.project_id);
        assert.deepEqual(await shown(), ["a1", "b1"]);
        assert.deepEqual(await appState(), { open: chats.a1, next: beta.project_id, filter: beta.project_id, stored: beta.project_id, menu: beta.project_id });

        // The filter comes back after a reload, as a project ID kept in this browser.
        await page.reload();
        await row("b1").waitFor();
        assert.deepEqual(await shown(), ["a1", "b1"]);
        assert.equal((await appState()).menu, beta.project_id);

        // The palette's Open project lands on a new chat in that project, with its chats listed.
        await page.keyboard.press("Control+K");
        await page.locator("#commandPalette[open]").waitFor();
        await page.locator("#commandPaletteInput").fill(`Open project Alpha ${stamp}`);
        await page.keyboard.press("Enter");
        await page.waitForFunction((id) => convoProjectFilter === id && selectedProjectId === id, alpha.project_id);
        assert.deepEqual(await shown(), ["a2"]);
        assert.equal((await appState()).open, null);
        assert.equal(await page.locator("#contextProjectValue").innerText(), `Alpha ${stamp}`);
        await page.locator("#newConvoBtn").click();
        await page.waitForFunction(() => Boolean(state.sessionId));
        const inAlpha = (await appState()).open;
        assert.equal(await projectOf(inAlpha), alpha.project_id);
        assert.equal((await appState()).filter, alpha.project_id, "a new chat inside the filter keeps the filter");
        assert.equal(await page.locator("#convoList .convo-item.active-convo").count(), 1);

        // Search has one home, the box above the list. Enter runs it, and the palette's command lands in it.
        assert.equal(await page.locator("#searchToggle").count(), 0, "the top bar holds no second search control");
        const searchInput = page.locator("#globalSearchBox input");
        await searchInput.fill(`no such words ${stamp}`);
        await searchInput.press("Enter");
        await page.locator("#searchResults").filter({ hasText: "No results" }).waitFor();
        await page.locator("#historyToggle").click();
        await page.locator("#historyPanel").waitFor({ state: "hidden" });
        await page.keyboard.press("Control+K");
        await page.locator("#commandPalette[open]").waitFor();
        await page.locator("#commandPaletteInput").fill("Search conversations");
        await page.keyboard.press("Enter");
        await page.waitForFunction(() => document.activeElement === document.querySelector("#globalSearchBox input"));
        assert.equal(await page.locator("#historyPanel").isVisible(), true);

        // The row fits the sidebar and the page itself does not scroll, in both themes and at three widths.
        for (const theme of ["light", "dark"]) {
            await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
            for (const [width, height] of [[1440, 900], [390, 844], [5120, 1440]]) {
                await page.setViewportSize({ width, height });
                // The page closes the chat list when it turns narrow and opens it when it turns wide.
                await page.waitForFunction((wide) => historyVisible === wide, width > 1024);
                if (width <= 1024) await page.evaluate(() => setMobileTab("history"));
                await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
                const sizes = await page.evaluate(() => ({
                    width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight,
                    clientWidth: document.documentElement.clientWidth, clientHeight: document.documentElement.clientHeight,
                }));
                assert.ok(sizes.width <= sizes.clientWidth && sizes.height <= sizes.clientHeight, `${theme} ${width}: page overflow ${JSON.stringify(sizes)}`);
                const panel = await page.locator("#historyPanel").boundingBox();
                for (const id of ["projectSelect", "editProject", "resyncProject"]) {
                    const box = await page.locator(`#${id}`).boundingBox();
                    assert.ok(box && box.x >= panel.x && box.x + box.width <= panel.x + panel.width + 0.5, `${theme} ${width}: #${id} leaves the sidebar`);
                }
                if (process.env.SIDEBAR_SCREENSHOTS) await page.screenshot({ path: `${process.env.SIDEBAR_SCREENSHOTS}/sidebar-${theme}-${width}.png` });
            }
        }
        assert.deepEqual(errors, []);
        console.log("PASS: sidebar filter, new chat outside and inside the filter, re-apply on the chat's own project, Project Home target, chat project change, reload, palette, search by Enter and from the palette, 6 theme and width checks");
    } finally {
        await browser.close();
    }
})().catch((error) => { console.error(error); process.exitCode = 1; });
