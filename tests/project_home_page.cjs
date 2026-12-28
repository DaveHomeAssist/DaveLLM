// The project page on the real router: one part at a time beside a menu that is the budget, unsaved text
// that no other action touches, a question before it is lost, and no scrolling to reach a Save button.
const assert = require("node:assert/strict");

const PARTS = ["instructions", "brain", "files", "artifacts", "request"];

async function holdProjectHomePage(page, context, projectId) {
    const base = new URL(page.url()).origin;
    const auth = await page.evaluate(() => authHeaders());
    const before = page.viewportSize();
    const router = `${base}/projects/${projectId}`;
    for (const name of ["one.md", "two.md"]) {
        const sent = await context.request.post(`${router}/files`, { headers: auth, multipart: { file: { name, mimeType: "text/markdown", buffer: Buffer.from("# Notes") } } });
        assert.equal(sent.status(), 200);
    }
    const dialog = page.locator("#projectHomeDialog");
    const instructions = page.locator("#projectHomeInstructions");
    const active = page.locator("#brainActive");
    const status = page.locator("#projectHomeStatus");
    const question = page.locator("#projectHomeUnsaved");
    const part = (name) => page.locator(`[data-open-part="${name}"]`).click();
    const open = async () => {
        await page.evaluate((id) => { openProjectHome(id); }, projectId);
        await status.filter({ hasText: "loaded" }).waitFor();
    };
    const marks = () => page.evaluate(() => [...document.querySelectorAll("[data-open-part]")]
        .filter((button) => !button.querySelector(".unsaved-mark").hidden).map((button) => button.dataset.openPart));
    const isOpen = () => dialog.evaluate((el) => el.open);

    // It opens at Instructions with the focus in the text, also while the opening moves.
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await open();
    await page.waitForFunction(() => document.activeElement === projectHomeInstructions, null, { timeout: 2000 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    for (const name of PARTS) {
        await part(name);
        assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll("[data-project-part]")].filter((el) => el.checkVisibility()).map((el) => el.dataset.projectPart)), [name]);
        assert.equal(await page.locator('[data-open-part][aria-current="true"]').getAttribute("data-open-part"), name);
    }

    // Every control of every part is inside the dialog, or in the one part that scrolls; Save, the menu and Close always show.
    for (const [width, height] of [[1280, 900], [800, 700], [390, 844], [320, 640]]) {
        await page.setViewportSize({ width, height });
        for (const name of PARTS) {
            await part(name);
            const found = await page.evaluate(() => {
                const problems = [];
                const frame = projectHomeDialog.getBoundingClientRect();
                if (projectHomeDialog.scrollHeight > projectHomeDialog.clientHeight + 1) problems.push("the dialog scrolls");
                const parts = [...projectHomeDialog.querySelectorAll("button, input, select, textarea")].filter((el) => el.checkVisibility());
                const boxes = parts.map((el) => [el, el.getBoundingClientRect()]);
                for (const [el, box] of boxes) {
                    const name = el.id || el.textContent.trim();
                    if (box.left < frame.left - .5 || box.right > frame.right + .5) problems.push(`${name} is past the side`);
                    if (!el.closest(".project-part-scroll") && (box.top < frame.top || box.bottom > frame.bottom)) problems.push(`${name} is out of view`);
                    for (const [other, second] of boxes) {
                        if (el === other || Boolean(el.closest(".project-part-scroll")) !== Boolean(other.closest(".project-part-scroll"))) continue;
                        if (box.left < second.right - 1 && second.left < box.right - 1 && box.top < second.bottom - 1 && second.top < box.bottom - 1) problems.push(`${name} covers ${other.id || other.textContent.trim()}`);
                    }
                }
                const scroll = document.querySelector("[data-project-part]:not([hidden]) .project-part-scroll");
                if (scroll.clientHeight < 80) problems.push(`the part has ${scroll.clientHeight}px`);
                return problems;
            });
            assert.deepEqual(found, [], `${name} at ${width}x${height}`);
        }
    }
    await page.setViewportSize(before);

    // Text in two parts: the menu marks both, and neither a file action nor the other part's Save changes it.
    await part("instructions");
    await instructions.fill("Unsaved instructions");
    await part("brain");
    await active.fill("Unsaved goal");
    assert.deepEqual(await marks(), ["instructions", "brain"]);
    await part("files");
    const row = page.locator("#projectFilesList .project-record").filter({ hasText: "one.md" });
    await row.getByRole("button", { name: "Detach" }).focus();
    await page.keyboard.press("Enter");
    await page.locator("#projectFilesStatus").filter({ hasText: "one.md detached." }).waitFor();
    assert.equal(await row.getByRole("button", { name: "Attach" }).evaluate((el) => el === document.activeElement), true, "the focus stays on the pressed action");
    assert.equal(await instructions.inputValue(), "Unsaved instructions");
    assert.equal(await active.inputValue(), "Unsaved goal");
    await part("instructions");
    await page.locator("#saveProjectInstructions").click();
    await status.filter({ hasText: "Project settings saved" }).waitFor();
    assert.deepEqual(await marks(), ["brain"]);
    assert.equal(await active.inputValue(), "Unsaved goal");

    // Text typed while a save is on its way stays, and stays unsaved.
    let release;
    const held = new Promise((resolve) => { release = resolve; });
    const saveRoute = async (route) => { if (route.request().method() === "PUT") await held; await route.continue(); };
    await page.route(router, saveRoute);
    await instructions.fill("First");
    await page.locator("#saveProjectInstructions").click();
    await instructions.fill("First and more");
    release();
    await status.filter({ hasText: "Project settings saved" }).waitFor();
    await page.unroute(router, saveRoute);
    assert.equal(await instructions.inputValue(), "First and more");
    assert.deepEqual(await marks(), ["instructions", "brain"]);

    // Escape, twice, and Close never drop text without a yes. The question goes when the text is saved.
    await instructions.focus();
    await page.keyboard.press("Escape");
    assert.equal(await question.innerText().then((text) => text.split("\n")[0]), "Unsaved changes in Instructions and BRAIN.");
    assert.equal(await page.locator("#keepProjectText").evaluate((el) => el === document.activeElement), true);
    await page.keyboard.press("Escape");
    assert.equal(await question.isVisible(), false);
    assert.equal(await instructions.evaluate((el) => el === document.activeElement), true);
    await page.keyboard.press("Escape");
    await page.keyboard.press("Escape");
    await page.keyboard.press("Escape");
    assert.equal(await isOpen(), true);
    await page.locator("#saveProjectInstructions").click();
    await status.filter({ hasText: "Project settings saved" }).waitFor();
    await page.locator("#startProjectChat").click();
    assert.equal(await page.locator("#discardProjectText").innerText(), "Discard and start chat");
    await part("brain");
    await page.locator("#saveProjectBrain").click();
    await page.locator("#projectBrainStatus").filter({ hasText: "saved" }).waitFor();
    assert.equal(await question.isVisible(), false);
    assert.deepEqual(await marks(), []);

    // BRAIN text that another window changed is not written over by text that started from the older revision.
    await active.fill("Mine");
    const theirs = await context.request.put(`${router}/brain`, { headers: auth, data: { active_text: "Theirs" } });
    assert.equal(theirs.status(), 200);
    await part("files");
    await row.getByRole("button", { name: "Attach" }).click();
    await page.locator("#projectFilesStatus").filter({ hasText: "one.md attached." }).waitFor();
    assert.match(await page.locator("#projectBrainStatus").textContent(), /changed somewhere else/);
    await part("brain");
    await page.locator("#saveProjectBrain").click();
    await page.locator("#projectBrainStatus").filter({ hasText: "Save failed" }).waitFor();
    assert.equal(await active.inputValue(), "Mine");
    assert.equal((await (await context.request.get(`${router}/brain`, { headers: auth })).json()).active_text, "Theirs");

    // Discard closes, and the page opens again at the saved text.
    await page.locator("#projectHomeClose").click();
    await page.locator("#discardProjectText").click();
    assert.equal(await isOpen(), false);
    await open();
    assert.equal(await active.inputValue(), "Theirs");
    assert.equal(await instructions.inputValue(), "First and more");
    assert.deepEqual(await marks(), []);
    await instructions.fill("");
    await page.locator("#saveProjectInstructions").click();
    await status.filter({ hasText: "Project settings saved" }).waitFor();
    await page.locator("#projectHomeClose").click();
    assert.equal(await isOpen(), false);
}

// DLQ-99: a rename shows everywhere the project is named, and Delete asks first, removes the project and
// keeps its chat. Works on a project and a chat of its own.
async function holdProjectRenameAndDelete(page, context) {
    const base = new URL(page.url()).origin;
    const auth = await page.evaluate(() => authHeaders());
    const made = await (await context.request.post(`${base}/projects`, { headers: auth, data: { name: "Before the rename" } })).json();
    const id = made.project_id;
    const chat = await (await context.request.post(`${base}/conversations/from_template`, { headers: auth, data: { template_name: "general", project_id: id } })).json();
    const cid = chat.conversation_id;
    await page.evaluate(async () => { await loadProjects(); await loadConversationsFromBackend(); renderConversationList(); });
    await page.waitForFunction((known) => Boolean(state.conversations[known]), cid);
    const status = page.locator("#projectHomeStatus");
    const name = page.locator("#projectHomeName");
    const listed = () => page.locator(`#projectSelect option[value="${id}"]`);
    await page.evaluate(async (known) => { await setWorkingProject(known); setConvoProjectFilter(known); openProjectHome(known); }, id);
    await status.filter({ hasText: "loaded" }).waitFor();
    assert.equal(await name.inputValue(), "Before the rename");

    // A blank name is not sent.
    await name.fill("   ");
    await page.locator("#saveProjectInstructions").click();
    assert.equal(await status.innerText(), "Give the project a name first.");
    assert.equal(await name.evaluate((el) => el === document.activeElement), true);
    await name.fill("  After the rename ");
    await page.locator("#saveProjectInstructions").click();
    await status.filter({ hasText: "Project settings saved" }).waitFor();
    assert.equal(await page.locator("#projectHomeHeading").innerText(), "After the rename");
    assert.equal(await name.inputValue(), "After the rename");
    assert.equal(await page.evaluate(() => unsavedProjectParts().length), 0, "the saved name is not marked as unsaved");
    assert.equal(await listed().textContent(), "After the rename");
    assert.equal(await page.locator(`#projectCards [data-project-id="${id}"] h3`).textContent(), "After the rename");

    // No leaves everything; a refusal says so and leaves the page open; yes deletes the project alone.
    const press = async (answer) => {
        let question = "";
        page.once("dialog", async (dialog) => { question = dialog.message(); await (answer ? dialog.accept() : dialog.dismiss()); });
        await page.locator("#deleteProject").click();
        return question;
    };
    const question = await press(false);
    assert.match(question, /"After the rename"/);
    assert.match(question, /Its chat stays in the list, with no project\./);
    assert.equal((await context.request.get(`${base}/projects/${id}`, { headers: auth })).status(), 200);
    const refuse = (route) => (route.request().method() === "DELETE" ? route.fulfill({ status: 500, json: { detail: "disk full" } }) : route.continue());
    await page.route(`${base}/projects/${id}`, refuse);
    await press(true);
    await status.filter({ hasText: "Delete failed: disk full" }).waitFor();
    assert.equal(await listed().count(), 1);
    await page.unroute(`${base}/projects/${id}`, refuse);
    await name.fill("Unsaved name");
    await press(true);
    await page.waitForFunction(() => !projectHomeDialog.open);
    assert.equal((await context.request.get(`${base}/projects/${id}`, { headers: auth })).status(), 404);
    assert.equal(await listed().count(), 0);
    assert.equal(await page.locator(`#projectCards [data-project-id="${id}"]`).count(), 0);
    assert.deepEqual(await page.evaluate((known) => [state.conversations[known].project_id, convoProjectFilter, selectedProjectId, localStorage.getItem("dave_project_id")], cid), [null, "", "", ""]);
    assert.equal(await page.locator(`[data-conversation-id="${cid}"]`).count(), 1, "the chat is in the list");
    const kept = await context.request.get(`${base}/conversations/${cid}`, { headers: auth });
    assert.equal(kept.status(), 200);
    await context.request.delete(`${base}/conversations/${cid}`, { headers: auth });
}

module.exports = { holdProjectHomePage, holdProjectRenameAndDelete };
