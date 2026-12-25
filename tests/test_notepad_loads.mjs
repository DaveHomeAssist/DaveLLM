// Backlog: "Prevent stale notepad loads from crossing project selections".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource();

function extract(name) {
    const start = source.search(new RegExp(`^(async )?function ${name}\\(`, "m"));
    assert.ok(start >= 0, `${name} is defined`);
    const end = source.indexOf("\n}\n", start);
    return source.slice(start, end + 2);
}

// loadProjectNotepad against stubs; each fetch waits until the test answers it.
function harness() {
    const pending = new Map();
    const context = {
        notepadLoadSequence: 0, notepadLoading: false, notepadLoadedProjectId: null,
        selectedProjectId: "", currentConversation: () => null,
        notepadInput: { value: "" }, notepadStatus: { textContent: "" }, notepadProjectName: { textContent: "" },
        projects: [{ project_id: "A", name: "Alpha" }, { project_id: "B", name: "Beta" }],
        routerEndpoint: (path) => path, authHeaders: () => ({}), encodeURIComponent,
        console: { error() {} },
        fetch: (url) => new Promise((resolve) => pending.set(url.split("/")[2], resolve)),
    };
    vm.createContext(context);
    vm.runInContext(`${extract("activeNotepadProjectId")}\n${extract("loadProjectNotepad")}\n`
        + "globalThis.loadProjectNotepad = loadProjectNotepad;", context);
    const answer = (projectId, content) => pending.get(projectId)({
        ok: true, json: async () => ({ content, updated_at: "t" }), text: async () => "",
    });
    const fail = (projectId) => pending.get(projectId)({ ok: false, status: 500, text: async () => "boom" });
    return { context, answer, fail };
}

test("a late answer for the previous project never replaces the current project's notes", async () => {
    const { context, answer } = harness();
    context.selectedProjectId = "A";
    const loadA = context.loadProjectNotepad("A");
    context.selectedProjectId = "B";  // fast switch before A answers
    context.notepadLoadedProjectId = null;
    const loadB = context.loadProjectNotepad("B");
    answer("B", "notes for B");
    await loadB;
    answer("A", "notes for A");
    await loadA;
    assert.equal(context.notepadInput.value, "notes for B");
    assert.equal(context.notepadLoadedProjectId, "B");  // autosave keeps writing to B
    assert.equal(context.notepadProjectName.textContent, "Beta");
    assert.equal(context.notepadLoading, false);
});

test("an older load finishing first does not end the newer load's loading state", async () => {
    const { context, answer } = harness();
    context.selectedProjectId = "A";
    const first = context.loadProjectNotepad("A");
    context.selectedProjectId = "B";
    const second = context.loadProjectNotepad("B");
    answer("A", "notes for A");
    await first;
    assert.equal(context.notepadLoading, true);  // B is still loading, so typing is not autosaved yet
    assert.equal(context.notepadLoadedProjectId, null);
    answer("B", "notes for B");
    await second;
    assert.equal(context.notepadLoading, false);
    assert.equal(context.notepadLoadedProjectId, "B");
});

test("a late failure for the previous project does not overwrite the current status", async () => {
    const { context, answer, fail } = harness();
    context.selectedProjectId = "A";
    const loadA = context.loadProjectNotepad("A");
    context.selectedProjectId = "B";
    const loadB = context.loadProjectNotepad("B");
    answer("B", "notes for B");
    await loadB;
    fail("A");
    await loadA;
    assert.equal(context.notepadStatus.textContent, "Saved");
});

test("a single load still fills the notepad for the active project", async () => {
    const { context, answer } = harness();
    context.selectedProjectId = "A";
    const load = context.loadProjectNotepad("A");
    answer("A", "notes for A");
    await load;
    assert.equal(context.notepadInput.value, "notes for A");
    assert.equal(context.notepadLoadedProjectId, "A");
});

// DLQ-75: Project Home opens at once and loads afterwards. Until the project's data is shown, its
// fields take no input, because the load writes over whatever they hold.
// openProjectHome against a dialog of three parts; each load waits until the test ends it.
function homeHarness() {
    const parts = [{ inert: false }, { inert: false }, { inert: false }];
    const loads = [];
    const context = {
        projectHomeOpening: 0, projectHomeProjectId: null, projectSelect: null,
        projectHomeStatus: { textContent: "" }, projectHomeInstructions: { focus() {} },
        projectHomeDialog: { open: false, showModal() { this.open = true; }, querySelectorAll: () => parts },
        refreshProjectHomepage: () => new Promise((resolve, reject) => loads.push({ resolve, reject })),
        animateProjectHomepageIn() {}, resetProjectHome() {}, requestAnimationFrame: (run) => run(), notifyConsole() {},
        console: { error() {} },
    };
    vm.createContext(context);
    vm.runInContext(`${extract("holdProjectHome")}\n${extract("openProjectHome")}\nglobalThis.openProjectHome = openProjectHome;`, context);
    const held = () => parts.map((part) => part.inert);
    return { context, loads, held };
}

test("Project Home opens at once, says it is loading and takes no input until the data is shown", async () => {
    const { context, loads, held } = homeHarness();
    const opened = context.openProjectHome("A");
    assert.equal(context.projectHomeDialog.open, true);
    assert.equal(context.projectHomeStatus.textContent, "Loading project context...");
    assert.deepEqual(held(), [true, true, true]);
    loads[0].resolve();
    await opened;
    assert.deepEqual(held(), [false, false, false]);
});

test("a load that another opening replaced does not let the fields take input", async () => {
    const { context, loads, held } = homeHarness();
    const first = context.openProjectHome("A");
    const second = context.openProjectHome("B");
    loads[0].resolve();
    await first;
    assert.deepEqual(held(), [true, true, true]);
    loads[1].resolve();
    await second;
    assert.deepEqual(held(), [false, false, false]);
});

test("after a failed load the fields, which hold nothing of this project, still take no input", async () => {
    const { context, loads, held } = homeHarness();
    const opened = context.openProjectHome("A");
    loads[0].reject(new Error("router unreachable"));
    await opened;
    assert.equal(context.projectHomeStatus.textContent, "Load failed: router unreachable");
    assert.deepEqual(held(), [true, true, true]);
});
