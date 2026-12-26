// DLQ-85: no dialog is wider than the screen or scrolls sideways on a phone. Every dialog of the page is
// opened at 390 and at 320 pixels wide, the ones that load something by the page's own function. A dialog
// that is added to the page has
// to be added here.
const assert = require("node:assert/strict");

const OPEN = {
    projectHomeDialog: "openProjectHome(projects[0].project_id)",
    instructionsDialog: "document.getElementById('instructionsDialog').showModal()",
    commandPalette: "openCommandPalette()",
    runtimeDialog: "document.getElementById('runtimeDialog').showModal()",
    projectPickerDialog: "openChatProjectPicker()",
    templateDialog: "document.getElementById('templateDialog').showModal()",
    imageDialog: "openImageDialog()",
    credentialDialog: "document.getElementById('credentialDialog').showModal()",
    newProjectDialog: "document.getElementById('newProjectDialog').showModal()",
};
const WIDTHS = [390, 320];

async function holdDialogWidths(page) {
    const before = page.viewportSize();
    // This disposable phone page is closed after these checks. Use the real
    // picker and project renderers with unbroken names, including the chat.
    const names = { project: "P".repeat(80), chat: "C".repeat(80), model: "M".repeat(80) };
    await page.evaluate(({ project, chat, model }) => {
        projects[0].name = project;
        const conversation = currentConversation();
        conversation.title = chat;
        conversation.project_id = projects[0].project_id;
        modelSelect.add(new Option(model, model, true, true));
    }, names);
    assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll("dialog")].map((dialog) => dialog.id).sort()),
        Object.keys(OPEN).sort(), "tests/dialog_widths.cjs names every dialog of the page");
    const wide = [];
    for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: before.height });
        for (const [id, open] of Object.entries(OPEN)) {
            await page.evaluate(`void ${open}`);
            await page.locator(`#${id}[open]`).waitFor();
            if (id === "projectHomeDialog") {
                await page.locator("#projectHomeStatus").filter({ hasText: "All four project components are loaded." }).waitFor();
                await page.evaluate(project => {
                    projectHomeData.project.name = project;
                    populateProjectHomepage(projectHomeData);
                }, names.project);
                await page.locator("#projectHomeHeading").filter({ hasText: names.project }).waitFor();
                await page.locator("#projectAttachmentState").filter({ hasText: names.chat }).waitFor();
            }
            if (id === "runtimeDialog") assert.equal(await page.locator("#modelSelect").inputValue(), names.model);
            if (id === "projectPickerDialog") assert.ok((await page.locator("#chatProjectPicker").textContent()).includes(names.project));
            await page.waitForLoadState("networkidle");
            const found = await page.evaluate((dialogId) => {
                const dialog = document.getElementById(dialogId);
                const frame = dialog.getBoundingClientRect();
                const name = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : el.classList.length ? `.${el.classList[0]}` : ""}`;
                const problems = [];
                const parts = [dialog, ...dialog.querySelectorAll("*")].filter((el) => el.checkVisibility());
                // What scrolls sideways: the dialog, or a part of it that scrolls. Code and tables may.
                const scrolls = parts.filter((el) => el.scrollWidth > el.clientWidth + 1
                    && !el.matches("pre, table, textarea, input, select")
                    && (el === dialog || ["auto", "scroll"].includes(getComputedStyle(el).overflowX)));
                const off = frame.left < -0.5 || frame.right > innerWidth + 0.5;
                if (off || scrolls.length) {
                    // Widths from the layout, which an opening animation that scales the dialog does not change.
                    const room = Math.min(dialog.clientWidth, innerWidth);
                    const widest = parts.slice(1).filter((el) => el.offsetWidth > room).sort((x, y) => y.offsetWidth - x.offsetWidth)[0]
                        || parts.slice(1).find((el) => el.getBoundingClientRect().right > Math.min(frame.right, innerWidth) + 1);
                    problems.push(`${off ? "is wider than the screen" : `${name(scrolls[0])} scrolls sideways`}; widest element: ${widest ? `${name(widest)} (${widest.offsetWidth}px of ${room}px)` : "none past the edge"}`);
                }
                dialog.close();
                return problems;
            }, id);
            wide.push(...found.map((problem) => `${id} at ${width}px: ${problem}`));
        }
    }
    await page.setViewportSize(before);
    assert.deepEqual(wide, [], `a dialog is too wide:\n${wide.join("\n")}`);
}

module.exports = { holdDialogWidths };
