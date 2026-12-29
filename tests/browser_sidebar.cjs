"use strict";

// DLQ-36: the sidebar project menu is a list filter. DLQ-50: with every chat shown, each project is a
// row that opens to show its chats. Run against a disposable backend, such as the project files
// fixture's router. Every project and chat is made through the real routes, and the page is the real
// page. No model inference or installed desktop state is used. The one stand-in is the answer of a
// search, because a chat gets words only from a model.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { holdProjectHomePage, holdProjectRenameAndDelete } = require("./project_home_page.cjs");
const { watchPolicy } = require("./policy_watch.cjs");
const { launchHeld } = require("./held_browser.cjs");
const base = process.env.SIDEBAR_URL || "http://127.0.0.1:18879";
const key = process.env.SIDEBAR_KEY || "project-files-fixture";
const auth = { "X-API-Key": key };
const stamp = Date.now();
const titles = { a1: `Alpha one ${stamp}`, a2: `Alpha two ${stamp}`, b1: `Beta one ${stamp}`, n1: `Loose one ${stamp}` };

(async () => {
    const browser = await launchHeld(chromium, { headless: true });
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
        const policy = await watchPolicy(context);  // DLQ-41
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

        // DLQ-50: with every chat shown, each project is a row that holds its chats and is closed until it
        // is opened. The chats in no project are listed by themselves, as before.
        const projectRow = (project) => page.locator("#convoList .project-toggle").filter({ hasText: `${project} ${stamp}` });
        const chatsIn = (project) => page.locator("#convoList .project-group").filter({ hasText: `${project} ${stamp}` }).locator(".convo-title").allInnerTexts();
        const rowSays = async (project) => [await projectRow(project).getAttribute("aria-expanded"), await projectRow(project).getAttribute("aria-label")];
        const openRows = () => page.evaluate(() => JSON.parse(localStorage.getItem("dave_open_project_rows") || "[]"));
        assert.deepEqual(await shown(), ["n1"]);
        assert.equal(await page.locator("#convoList .list-heading").first().textContent(), "Projects");
        assert.deepEqual(await rowSays("Alpha"), ["false", `Alpha ${stamp}, 2 chats`]);
        assert.deepEqual(await rowSays("Beta"), ["false", `Beta ${stamp}, 1 chat`]);

        // A press opens the row and shows its chats. It opens no chat and moves none, and it leaves the list
        // filter and the project of the next chat as they were.
        const untouched = await appState();
        await projectRow("Alpha").click();
        assert.deepEqual(await rowSays("Alpha"), ["true", `Alpha ${stamp}, 2 chats`]);
        assert.deepEqual(await shown(), ["a1", "a2", "n1"]);
        assert.deepEqual(await appState(), untouched);
        assert.deepEqual(await openRows(), [alpha.project_id], "the open rows are kept as project IDs");
        assert.equal(await projectOf(chats.a1), alpha.project_id);
        assert.equal(await page.locator("#convoList .convo-item.active-convo").count(), 0, "a press on a row opens no chat");

        // The row works from the keyboard. Enter and Space close and open it, it says which of the two it
        // is, and it keeps the focus, so the next key still lands on it. Tab goes on to its first chat.
        const focused = () => page.evaluate(() => [document.activeElement.className, document.activeElement.getAttribute("aria-expanded"), document.activeElement.dataset.projectId]);
        await projectRow("Alpha").focus();
        await page.keyboard.press("Enter");
        assert.deepEqual(await focused(), ["project-toggle", "false", alpha.project_id]);
        assert.deepEqual(await shown(), ["n1"]);
        assert.deepEqual(await openRows(), []);
        await page.keyboard.press("Space");
        assert.deepEqual(await focused(), ["project-toggle", "true", alpha.project_id]);
        assert.deepEqual(await shown(), ["a1", "a2", "n1"]);
        // The list is drawn again whenever a reply starts or ends. The row keeps the focus through that too.
        await page.evaluate(() => renderConversationList());
        assert.deepEqual(await focused(), ["project-toggle", "true", alpha.project_id]);
        await page.keyboard.press("Tab");
        assert.equal(await page.evaluate(() => document.activeElement.classList.contains("convo-item") && Boolean(document.activeElement.closest(".project-chats"))), true);

        // Sort, the compact view and unread marks work inside a project. A sort that draws no age headings
        // names the chats in no project.
        assert.deepEqual(await chatsIn("Alpha"), [titles.a2, titles.a1]);
        await page.locator("#convoSort").selectOption("title");
        assert.deepEqual(await chatsIn("Alpha"), [titles.a1, titles.a2]);
        assert.deepEqual(await page.locator("#convoList .list-heading").allTextContents(), ["Projects", "No project"]);
        await page.locator("#convoSort").selectOption("recent");
        assert.deepEqual(await page.locator("#convoList .list-heading").allTextContents(), ["Projects"]);
        await page.locator('[data-convo-density="compact"]').click();
        assert.equal(await row("a1").locator(".convo-preview").isVisible(), false);
        await page.locator('[data-convo-density="detailed"]').click();
        assert.equal(await row("a1").locator(".convo-preview").isVisible(), true);
        await page.evaluate((cid) => { markConversationUnread(cid); renderConversationList(); }, chats.a1);
        assert.equal(await row("a1").locator(".unread-dot").count(), 1);
        assert.deepEqual(await rowSays("Alpha"), ["true", `Alpha ${stamp}, 2 chats, 1 unread reply`]);
        await projectRow("Alpha").click();
        assert.deepEqual(await shown(), ["n1"]);
        assert.equal(await projectRow("Alpha").locator(".unread-dot").count(), 1, "a closed row still shows the unread reply inside it");

        // Search works inside a project: a result that opens a chat in a closed row opens that row. The
        // answer is a stand-in in the shape the route sends.
        await page.route(`${base}/search`, (route) => route.fulfill({ json: [{ conversation_id: chats.a1, title: titles.a1, role: "user", content: "relay timing", similarity: 0.2 }] }));
        await page.locator("#globalSearchBox input").fill("relay timing");
        await page.locator("#globalSearchBox input").press("Enter");
        await page.locator("#searchResults .search-result").click();
        await page.locator("#viewTitle").filter({ hasText: titles.a1 }).waitFor();
        assert.deepEqual(await rowSays("Alpha"), ["true", `Alpha ${stamp}, 2 chats`]);
        assert.equal(await row("a1").evaluate((item) => item.classList.contains("active-convo")), true);
        assert.equal(await row("a1").locator(".unread-dot").count(), 0, "the chat that opened is read");
        await page.unroute(`${base}/search`);

        // The open rows come back after a reload, as project IDs kept in this browser.
        await page.reload();
        await row("n1").waitFor();
        assert.deepEqual(await rowSays("Alpha"), ["true", `Alpha ${stamp}, 2 chats`]);
        assert.deepEqual(await rowSays("Beta"), ["false", `Beta ${stamp}, 1 chat`]);
        assert.deepEqual(await openRows(), [alpha.project_id]);
        assert.deepEqual(await shown(), ["a1", "a2", "n1"]);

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
        assert.equal(await page.locator("#convoList .project-toggle").count(), 0, "one project's chats are a plain list, with no rows");
        assert.deepEqual(await appState(), { open: chats.n1, next: "", filter: alpha.project_id, stored: alpha.project_id, menu: alpha.project_id });
        assert.equal(await page.locator("#viewTitle").innerText(), titles.n1);
        assert.equal(await page.locator("#contextProjectValue").innerText(), "None");

        // A new chat does not take the filter's project. It would be hidden, so the filter clears.
        await page.locator("#newConvoBtn").click();
        await page.waitForFunction((previous) => state.sessionId && state.sessionId !== previous, chats.n1);
        const fresh = (await appState()).open;
        assert.equal(await projectOf(fresh), null);
        assert.deepEqual(await appState(), { open: fresh, next: "", filter: "", stored: "", menu: "" });
        // Every chat is shown again: Alpha's row is open and Beta's is closed, as they were left.
        assert.deepEqual(await shown(), ["a1", "a2", "n1"]);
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
        assert.deepEqual(await openRows(), [alpha.project_id, beta.project_id], "the row of the project the chat went to opens");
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

        // With every chat shown again, each chat is in the row of its project and the open chat shows in its row.
        await page.locator("#projectSelect").selectOption("");
        assert.deepEqual(await shown(), ["a1", "a2", "b1", "n1"]);
        assert.deepEqual((await chatsIn("Beta")).sort(), [titles.a1, titles.b1].sort());
        assert.equal((await chatsIn("Alpha")).includes(titles.a2), true);
        assert.equal(await page.locator("#convoList .project-chats .convo-item.active-convo").count(), 1);
        assert.deepEqual(await appState(), { open: inAlpha, next: alpha.project_id, filter: "", stored: "", menu: "" });

        // DLQ-57: the list is built again whenever a reply starts or ends and whenever a chat opens. A chat
        // row that has the focus has it again afterwards, and so has an action inside it. `actions` says
        // whether the row shows its actions.
        const focusedChat = () => page.evaluate(() => {
            const active = document.activeElement;
            const item = active.closest(".convo-item");
            return {
                chat: item ? item.querySelector(".convo-title").textContent : null,
                on: active === item ? "row" : active.title || active.tagName,
                actions: item ? getComputedStyle(item.querySelector(".convo-actions")).visibility : null,
            };
        });
        await projectRow("Beta").focus();
        await page.keyboard.press("Tab");
        const firstInBeta = (await focusedChat()).chat;
        assert.ok([titles.a1, titles.b1].includes(firstInBeta), "Tab from a project row lands on its first chat");
        const onRow = { chat: firstInBeta, on: "row", actions: "visible" };
        assert.deepEqual(await focusedChat(), onRow);
        await page.evaluate(() => renderConversationList());
        assert.deepEqual(await focusedChat(), onRow, "a chat row keeps the focus when the list is drawn again");
        // Enter opens the chat, which draws the list again. The next key still lands on the row.
        await page.keyboard.press("Enter");
        await page.locator("#viewTitle").filter({ hasText: firstInBeta }).waitFor();
        assert.deepEqual(await focusedChat(), onRow, "opening a chat from the keyboard leaves the focus on its row");
        await page.keyboard.press("Tab");
        const onAction = { chat: firstInBeta, on: "Rename conversation", actions: "visible" };
        assert.deepEqual(await focusedChat(), onAction);
        await page.evaluate(() => renderConversationList());
        assert.deepEqual(await focusedChat(), onAction, "an action of a chat row keeps the focus when the list is drawn again");
        // A row that is pressed with the pointer keeps the focus too. Its actions show under the pointer
        // only, as before: they stay shown without it for a focus that the keyboard reached.
        await open("n1");
        await page.locator("#viewTitle").filter({ hasText: titles.n1 }).waitFor();
        await page.mouse.move(900, 500);
        assert.deepEqual(await focusedChat(), { chat: titles.n1, on: "row", actions: "hidden" });
        // DLQ-129: the bin deletes a chat, and clearing its messages has a sign of its own.
        assert.deepEqual(await row("n1").locator("[data-action]").evaluateAll((buttons) => Object.fromEntries(buttons
            .map((button) => [button.dataset.action, button.querySelector("use").getAttribute("href").split("#")[1]]))),
        { rename: "pencil", clear: "eraser", delete: "trash-2", export: "download" });
        // The navigation never scrolls sideways, which shows as a bar where scroll bars always show.
        assert.equal(await page.locator(".app-nav").evaluate((nav) => getComputedStyle(nav).overflowX === "hidden" || nav.scrollWidth <= nav.clientWidth), true);
        // In a narrow window a pressed chat closes the list. The keyboard focus leaves the list before it hides.
        await page.setViewportSize({ width: 900, height: 900 });
        await page.locator("#historyPanel").waitFor({ state: "hidden" });
        await page.locator("#historyToggle").click();
        await page.evaluate(() => {
            const panel = document.getElementById("historyPanel");
            window.hiddenWithFocus = 0;
            const setAttribute = panel.setAttribute.bind(panel);
            panel.setAttribute = (name, value) => {
                if (name === "aria-hidden" && value === "true" && panel.contains(document.activeElement)) window.hiddenWithFocus += 1;
                setAttribute(name, value);
            };
        });
        await row("n1").focus();
        await page.keyboard.press("Enter");
        await page.locator("#historyPanel").waitFor({ state: "hidden" });
        assert.equal(await page.evaluate(() => window.hiddenWithFocus), 0, "the list hid while it held the focus");
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.locator("#historyPanel").waitFor();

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

        // DLQ-50: the list scrolls inside its own panel, and the page itself does not scroll.
        await page.setViewportSize({ width: 1440, height: 420 });
        await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
        const scrolled = await page.evaluate(() => {
            const panel = document.getElementById("historyPanel");
            panel.scrollTop = panel.scrollHeight;
            const last = Array.from(document.querySelectorAll("#convoList .convo-item")).at(-1).getBoundingClientRect();
            return {
                listTaller: panel.scrollHeight > panel.clientHeight, moved: panel.scrollTop > 0,
                lastInPanel: last.bottom <= panel.getBoundingClientRect().bottom + 0.5,
                page: [document.documentElement.scrollHeight <= document.documentElement.clientHeight, scrollY],
            };
        });
        assert.deepEqual(scrolled, { listTaller: true, moved: true, lastInPanel: true, page: [true, 0] });

        // The rows fit the sidebar and the page itself does not scroll, in both themes and at three widths.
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
                const rows = await page.locator("#convoList .project-toggle, #convoList .project-chats .convo-item").evaluateAll((items) => items.map((item) => {
                    const box = item.getBoundingClientRect();
                    return [box.left, box.right];
                }));
                assert.ok(rows.length >= 4, `${theme} ${width}: the project rows and their chats are drawn`);
                assert.deepEqual(rows.filter(([left, right]) => left < panel.x - 0.5 || right > panel.x + panel.width + 0.5), [], `${theme} ${width}: a project row leaves the sidebar`);
                if (process.env.SIDEBAR_SCREENSHOTS) await page.screenshot({ path: `${process.env.SIDEBAR_SCREENSHOTS}/sidebar-${theme}-${width}.png` });
            }
        }
        // Inline project creation inside Project for this chat creates a project and attaches it to the open
        // chat without switching to Projects, via either + Add project… in the menu or Add project.
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForFunction(() => historyVisible === true);
        await open("n1");
        await page.locator("#viewTitle").filter({ hasText: titles.n1 }).waitFor();
        assert.equal(await projectOf(chats.n1), null);
        await page.locator("#contextProjectBtn").click();
        await page.locator("#projectPickerDialog[open]").waitFor();
        // Moving through the closed menu with the arrow keys reaches + Add project without opening the form.
        await page.locator("#chatProjectPicker").focus();
        const steps = await page.locator("#chatProjectPicker option").count();
        for (let step = 0; step < steps; step += 1) await page.keyboard.press("ArrowDown");
        assert.equal(await page.locator("#inlineProjectForm").isVisible(), false);
        // The page counts a change in the same turn as an arrow press as moving, so let that turn end.
        await page.evaluate(() => new Promise((done) => { setTimeout(done, 0); }));
        await page.locator("#chatProjectPicker").selectOption("");
        await page.locator("#chatProjectPicker").selectOption("+new");
        await page.locator("#inlineProjectForm").waitFor({ state: "visible" });
        assert.equal(await page.evaluate(() => document.activeElement?.id), "inlineProjectName");
        await page.locator("#cancelInlineProject").click();
        await page.locator("#chatProjectChoose").waitFor({ state: "visible" });
        assert.equal(await page.locator("#chatProjectPicker").inputValue(), "");
        await page.locator("#openInlineProject").click();
        await page.locator("#inlineProjectForm").waitFor({ state: "visible" });
        await page.setViewportSize({ width: 320, height: 568 });
        const inlineFit = await page.evaluate(() => {
            const dialog = document.getElementById("projectPickerDialog");
            const frame = dialog.getBoundingClientRect();
            return frame.left >= -0.5 && frame.right <= innerWidth + 0.5 && dialog.scrollWidth <= dialog.clientWidth + 1;
        });
        assert.equal(inlineFit, true, "inline project creation fits at 320px without sideways scroll");
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForFunction(() => historyVisible === true);
        assert.equal(await page.locator("#inlineProjectInstructionsCount").innerText(), "0 characters, about 0 of 4,096 tokens");
        const gammaName = `Gamma ${stamp}`;
        await page.locator("#inlineProjectName").fill(`  ${gammaName}  `);
        await page.locator("#inlineProjectDescription").fill("  Created from chat modal  ");
        await page.locator("#inlineProjectInstructions").fill("  Gamma rules.  ");
        assert.equal(await page.locator("#inlineProjectInstructionsCount").innerText(), "12 characters, about 3 of 4,096 tokens");
        await page.locator("#createInlineProject").click();
        await page.locator("#projectPickerDialog").waitFor({ state: "hidden" });
        assert.equal(await page.evaluate(() => consoleView), "chat");
        assert.equal((await appState()).open, chats.n1);
        assert.equal(await page.locator("#contextProjectValue").innerText(), gammaName);
        const attached = await api("get", `/conversations/${chats.n1}`);
        assert.ok(attached.project_id && attached.project_id !== alpha.project_id && attached.project_id !== beta.project_id);
        assert.match(attached.system_prompt, /Gamma rules\./);
        assert.deepEqual(await rowSays("Gamma"), ["true", `${gammaName}, 1 chat`]);
        assert.deepEqual(await chatsIn("Gamma"), [titles.n1]);

        // The same count, with the project's own limit, in Session instructions and in Project Home.
        await page.evaluate(() => openInstructionsDialog());
        await page.locator("#instructionsDialog[open]").waitFor();
        // The page puts the focus on the session field one frame after the window opens. A fill that starts
        // before that frame types into the session field, so wait until the focus is there.
        await page.waitForFunction(() => document.activeElement?.id === "sessionInstructions");
        await page.locator("#projectInstructions").fill("\u{1F600}".repeat(100));
        assert.equal(await page.locator("#projectInstructionsCount").innerText(), "100 characters, about 25 of 4,096 tokens");
        assert.equal(await page.locator("#sessionInstructionsCount").innerText(), "0 characters, about 0 tokens");
        await page.locator("#instructionsClose").click();
        await holdProjectHomePage(page, context, attached.project_id);
        await page.evaluate((id) => openProjectHome(id), attached.project_id);
        await page.locator("#projectHomeStatus").filter({ hasText: "loaded" }).waitFor();
        await page.locator("#projectHomeInstructions").fill("x".repeat(16385));
        assert.equal(await page.locator("#projectHomeInstructionsCount").innerText(), "16,385 characters, about 4,097 of 4,096 tokens. Too long by about 1.");
        await page.locator("#projectHomeClose").click();
        await page.locator("#discardProjectText").click();
        const working = await page.evaluate(() => [convoProjectFilter, selectedProjectId]);
        await holdProjectRenameAndDelete(page, context);
        await page.evaluate(async ([filter, project]) => { await setWorkingProject(project); setConvoProjectFilter(filter); }, working);

        // New project dialog also shows its characters and tokens, guards over-budget instructions, and resets on open.
        await page.locator('[data-view="projects"]').click();
        await page.locator("#newProjectButton").click();
        await page.locator("#newProjectDialog[open]").waitFor();
        assert.equal(await page.locator("#newProjectInstructionsCount").innerText(), "0 characters, about 0 of 4,096 tokens");
        await page.locator("#newProjectInstructions").fill("Dave LLM Development of Agent Harness, Computer Use Skills, and Associated Project Notes");
        assert.equal(await page.locator("#newProjectInstructionsCount").innerText(), "88 characters, about 22 of 4,096 tokens");
        assert.equal(await page.locator("#createNewProjectBtn").isDisabled(), false);
        await page.locator("#newProjectInstructions").fill("x".repeat(16385));
        assert.equal(await page.locator("#newProjectInstructionsCount").innerText(), "16,385 characters, about 4,097 of 4,096 tokens. Too long by about 1.");
        assert.equal(await page.locator("#newProjectInstructionsCount").evaluate((el) => el.classList.contains("over-budget")), true);
        assert.equal(await page.locator("#createNewProjectBtn").isDisabled(), true);
        await page.locator('#newProjectDialog button[value="cancel"]').click();
        await page.locator("#newProjectDialog").waitFor({ state: "hidden" });
        await page.locator("#newProjectButton").click();
        await page.locator("#newProjectDialog[open]").waitFor();
        assert.equal(await page.locator("#newProjectInstructionsCount").innerText(), "0 characters, about 0 of 4,096 tokens");
        assert.equal(await page.locator("#createNewProjectBtn").isDisabled(), false);
        await page.locator('#newProjectDialog button[value="cancel"]').click();
        await page.locator("#newProjectDialog").waitFor({ state: "hidden" });

        // The right click menu. Its entries press the item's own buttons, so what they do is held above.
        const menu = page.locator(".context-menu");
        const entries = () => menu.getByRole("menuitem").allInnerTexts();
        const choose = (label) => menu.getByRole("menuitem", { name: label, exact: true }).click();
        const focusAt = () => page.evaluate(() => document.activeElement?.closest(".convo-item")?.dataset.conversationId || document.activeElement?.dataset.projectId || document.activeElement?.id);
        await page.locator('[data-view="chat"]').click();
        await row("n1").locator(".convo-preview").click({ button: "right" });
        assert.deepEqual(await entries(), ["Open", "Rename", "Export as markdown", "Clear messages…", "Delete chat…"]);
        assert.equal(await menu.getAttribute("aria-label"), `Chat ${titles.n1}`);
        // Delete asks first, as its button does, and a refusal keeps the chat.
        const asked = [];
        const refuse = (dialog) => { asked.push(dialog.message()); return dialog.dismiss(); };
        page.once("dialog", refuse);
        await choose("Delete chat…");
        assert.deepEqual([asked.length, await menu.count()], [1, 0]);
        assert.match(asked[0], /cannot be undone/);
        assert.equal(await projectOf(chats.n1), attached.project_id);
        // By keyboard: Shift F10 and the menu key open it, arrows, Home and End move, and Escape gives the focus back.
        for (const press of ["Shift+F10", "ContextMenu"]) {
            await row("n1").focus();
            await page.keyboard.press(press);
            await menu.waitFor();
            const at = () => page.evaluate(() => document.activeElement.textContent);
            assert.equal(await at(), "Open");
            await page.keyboard.press("ArrowUp");
            assert.equal(await at(), "Delete chat…");
            await page.keyboard.press("Home");
            await page.keyboard.press("ArrowDown");
            assert.equal(await at(), "Rename");
            await page.keyboard.press("Escape");
            assert.deepEqual([await menu.count(), await focusAt()], [0, chats.n1]);
        }
        // The list is drawn again while the menu is open: the menu and the chosen action stay with the chat.
        await page.keyboard.press("Shift+F10");
        await page.evaluate(() => renderConversationList());
        await choose("Rename");
        await page.locator(".rename-input").waitFor();
        // A press that accepts a composed word neither renames nor sends.
        const composing = (selector) => page.locator(selector).evaluate((el) => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", isComposing: true, bubbles: true, cancelable: true })));
        assert.equal(await composing(".rename-input"), true);
        assert.equal(await page.locator(".rename-input").count(), 1);
        // A text field keeps the system's own menu.
        await page.locator(".rename-input").click({ button: "right" });
        assert.equal(await menu.count(), 0);
        await page.keyboard.press("Escape");
        await row("n1").waitFor();
        await page.locator("#promptInput").fill("composed");
        assert.equal(await composing("#promptInput"), true);
        assert.equal(await page.locator("#promptInput").inputValue(), "composed");
        await page.locator("#promptInput").fill("");
        // The menu goes when its chat goes.
        await row("n1").click({ button: "right" });
        await page.evaluate((id) => { window.keptChat = state.conversations[id]; delete state.conversations[id]; renderConversationList(); }, chats.n1);
        await menu.waitFor({ state: "detached" });
        await page.evaluate((id) => { state.conversations[id] = window.keptChat; renderConversationList(); }, chats.n1);
        // A project row.
        await projectRow("Beta").click({ button: "right" });
        assert.deepEqual((await entries()).slice(1), ["Open project page", "Start a chat in this project", "Show only this project's chats"]);
        await choose("Show only this project's chats");
        assert.equal((await appState()).filter, beta.project_id);
        await page.locator("#projectSelect").selectOption("");
        // A message: its own buttons, without Add to notepad, which needs selected text. Selected text keeps the system's menu.
        await page.evaluate(() => {
            currentConversation().messages = [{ role: "user", content: "A question", routerIndex: 0 }, { role: "assistant", content: "A saved answer", routerIndex: 1 }];
            renderMessages();
        });
        const answer = page.locator("#responseBox .message-assistant");
        await answer.locator(".message-content").click({ button: "right" });
        const said = await entries();
        assert.ok(["Copy", "Regenerate", "Good answer", "Bad answer"].every((label) => said.includes(label)) && !said.includes("Add to notepad"), said.join());
        await page.keyboard.press("Escape");
        await answer.locator(".message-content").evaluate((el) => window.getSelection().selectAllChildren(el));
        await answer.locator(".message-content").click({ button: "right", position: { x: 8, y: 8 } });
        assert.equal(await menu.count(), 0);
        await page.evaluate(() => window.getSelection().removeAllRanges());
        // A project card, then a file inside the Project Home dialog, where Escape closes the menu and not the dialog.
        const note = await context.request.post(`${base}/projects/${beta.project_id}/files`, { headers: auth, multipart: { file: { name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("# Notes") } } });
        assert.equal(note.status(), 200);
        await page.locator('[data-view="projects"]').click();
        await page.locator("#projectCards .card").filter({ hasText: `Beta ${stamp}` }).click({ button: "right" });
        await choose("Open project page");
        const file = page.locator("#projectFilesList .project-record");
        await page.locator('[data-open-part="files"]').click();
        await file.waitFor();
        await page.waitForFunction(() => /loaded/.test(projectHomeStatus.textContent) && !gsap.globalTimeline.getChildren().some((tween) => tween.isActive()));
        await file.locator("strong").click({ button: "right" });
        assert.deepEqual(await entries(), ["Reindex", "Detach", "Delete"]);
        const inView = await menu.evaluate((el) => {
            const frame = el.getBoundingClientRect();
            return frame.left >= 0 && frame.right <= innerWidth && frame.top >= 0 && frame.bottom <= innerHeight
                && el.contains(document.elementFromPoint(frame.left + 20, frame.top + 20));
        });
        assert.equal(inView, true, "the menu shows whole, on top of the dialog");
        await page.keyboard.press("Escape");
        assert.deepEqual([await menu.count(), await page.locator("#projectHomeDialog[open]").count()], [0, 1]);
        await file.locator("strong").click({ button: "right" });
        await choose("Detach");
        await file.filter({ hasText: "detached" }).waitFor();
        // A shortcut does nothing behind the open dialog.
        await page.keyboard.press("Control+K");
        assert.equal(await page.locator("#commandPalette[open]").count(), 0);
        await page.locator("#projectHomeClose").click();
        // A node that is offline offers the same refusal its button does.
        await page.route(`${base}/nodes**`, (route) => route.fulfill({
            json: route.request().url().endsWith("/nodes") ? [{ id: "n9", name: "Nine", url: "http://nine.invalid" }] : [],
        }));
        await page.locator('[data-view="cluster"]').click();
        await page.locator('.node-card[data-node-id="n9"]').waitFor();
        await page.waitForFunction(() => document.getElementById("clusterChecked").textContent !== "Checking cluster…");
        await page.locator('.node-card[data-node-id="n9"]').click({ button: "right" });
        assert.deepEqual(await entries(), ["Selected for chat", "Show connection details", "Check all nodes again"]);
        assert.equal(await menu.getByRole("menuitem").first().getAttribute("aria-disabled"), "true");
        await choose("Show connection details");
        assert.equal(await page.locator('.node-card[data-node-id="n9"] details').getAttribute("open"), "");
        // Settings lists the shortcuts, and the palette leads there.
        await page.keyboard.press("Control+K");
        await page.locator("#commandPaletteInput").fill("keyboard shortcuts");
        await page.keyboard.press("Enter");
        assert.equal(await focusAt(), "shortcutsHeading");
        assert.deepEqual((await page.locator("#shortcutList kbd").allInnerTexts()).slice(0, 2), ["Ctrl K", "Enter"]);
        // On a touch screen the entries are 44 px tall and the menu stays on the screen.
        const phone = await browser.newContext({ viewport: { width: 320, height: 568 }, hasTouch: true, isMobile: true });
        await phone.addInitScript((value) => sessionStorage.setItem("dave_api_key_session", value), key);
        phone.setDefaultTimeout(8000);
        const small = await phone.newPage();
        await small.route(`${base}/nodes**`, (route) => route.fulfill({ json: [] }));
        await small.goto(base);
        await small.waitForFunction(() => projects.length > 0);
        await small.evaluate(() => setConsoleView("projects"));
        await small.locator("#projectCards .card").first().click({ button: "right", position: { x: 250, y: 20 } });
        const fit = await small.locator(".context-menu").evaluate((el) => {
            const frame = el.getBoundingClientRect();
            return { inside: frame.left >= 0 && frame.right <= innerWidth && frame.bottom <= innerHeight, tall: Math.min(...[...el.querySelectorAll("button")].map((item) => item.getBoundingClientRect().height)) };
        });
        assert.ok(fit.inside && fit.tall >= 44, JSON.stringify(fit));
        await phone.close();

        // DLQ-127: a chat deleted in one window leaves the list of the other when the reader comes back to it.
        const other = await context.newPage();
        await other.route(`${base}/nodes**`, (route) => route.fulfill({ json: [] }));
        await other.goto(base);
        await other.waitForFunction((id) => Boolean(state.conversations[id]), chats.b1);
        const deleted = await other.evaluate((id) => deleteConversationFromBackend(id), chats.b1);
        assert.equal(deleted, true);
        assert.equal(await page.evaluate((id) => Boolean(state.conversations[id]), chats.b1), true, "the first window still lists it");
        await other.close();
        await page.evaluate(() => window.dispatchEvent(new Event("focus")));
        await page.waitForFunction((id) => !state.conversations[id], chats.b1);
        assert.deepEqual(await page.evaluate((id) => [Boolean(state.conversations[id]), state.sessionId !== null], chats.a1), [true, true]);

        assert.deepEqual(errors, []);
        await policy.check(page, "sidebar fixture");
        console.log("PASS: project rows closed and opened by pointer and keyboard, sort, compact view, unread marks and search inside a project, open rows after a reload, sidebar filter, new chat outside and inside the filter, re-apply on the chat's own project, Project Home target, chat project change, reload, palette, a chat row and its action that keep the focus when the list is drawn again, search by Enter and from the palette, list scroll inside its panel, the right click menu of chats, projects, messages, files and nodes by pointer and keyboard, shortcuts behind a dialog, a chat deleted in another window, a project renamed and deleted, 6 theme and width checks, 0 content security policy violations.");
    } finally {
        await browser.close();
    }
})().catch((error) => { console.error(error); process.exitCode = 1; });
