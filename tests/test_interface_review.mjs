// DLQ-36: the interface review fixes. Each test runs the app's own functions, cut from the bundle.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

// console.js loads before the bundle and shares its globals, so its functions are cut the same way.
const source = `${appSource()}\n${readFileSync(new URL("../static/console.js", import.meta.url), "utf8")}`;

// The source of one top-level function of the app.
function fn(name) {
    const start = source.search(new RegExp(`^(async )?function ${name}\\(`, "m"));
    assert.ok(start >= 0, `${name} is defined`);
    return source.slice(start, source.indexOf("\n}\n", start) + 2);
}

function run(names, globals = {}) {
    const context = vm.createContext({ console, ...globals });
    vm.runInContext(names.map(fn).join("\n"), context);
    return context;
}

test("feedback is confirmed only after a successful response", async () => {
    const messages = [];
    const ui = run(["sendFeedback"], {
        routerEndpoint: path => path, authHeaders: x => x, complexityScoreClient: () => 1,
        notifyConsole: text => messages.push(text), fetch: async () => ({ ok: false })
    });
    await ui.sendFeedback(1, "Reply", "model");
    assert.match(messages.pop(), /could not save/i);
    ui.fetch = async () => ({ ok: true });
    await ui.sendFeedback(-1, "Reply", "model");
    assert.match(messages.pop(), /feedback saved/i);
});

test("transcription setup errors never show the local installation path", () => {
    const ui = run(["transcriptionMessage"]);
    assert.equal(ui.transcriptionMessage("Whisper binary not found at /local/foo"),
        "Transcription is not set up on this router. Type your message instead.");
    assert.match(ui.transcriptionMessage("Unsupported format"), /Unsupported format/);
});

test("a new project's fields are saved without the white space around them", () => {
    const context = run(["newProjectFields"]);
    const fields = new Map([["name", "  Show Ops "], ["description", "\n    "], ["instructions", "  Be brief.\n"]]);
    assert.deepEqual({ ...context.newProjectFields(fields) }, { name: "Show Ops", description: "", instructions: "Be brief." });
    assert.deepEqual({ ...context.newProjectFields(new Map()) }, { name: "", description: "", instructions: "" });
});

test("creating a project sends the trimmed fields to the router", async () => {
    const sent = [];
    const form = { reset() {}, values: { name: " Show Ops ", description: "    ", instructions: "\n  Be brief.  \n" } };
    const context = run(["newProjectFields", "createProjectFlow"], {
        keepNewProjectText: false,
        document: { getElementById: () => ({ querySelector: () => form }) },
        chooseDialog: async () => "create",
        FormData: class { constructor(target) { this.target = target; } get(key) { return this.target.values[key]; } },
        modelSelect: { value: "" },
        fetch: async (_url, init) => { sent.push(JSON.parse(init.body)); return { ok: true, json: async () => ({ project_id: "p1" }) }; },
        routerEndpoint: (path) => path,
        authHeaders: (headers) => headers,
        localStorage: { setItem() {} },
        loadProjects: async () => {},
        loadConversationsFromBackend: async () => {},
        state: {},
        updateAnticipationPreferences() {},
        renderConversationList() {},
        renderMessages() {},
        notifyConsole() {},
    });
    await context.createProjectFlow();
    assert.deepEqual(sent, [{ name: "Show Ops", system_prompt: "Be brief.", description: "" }]);
});

test("a project form with only white space for a name creates nothing", async () => {
    const sent = [];
    const form = { reset() {}, values: { name: "   ", description: "x", instructions: "y" } };
    const context = run(["newProjectFields", "createProjectFlow"], {
        keepNewProjectText: false,
        document: { getElementById: () => ({ querySelector: () => form }) },
        chooseDialog: async () => "create",
        FormData: class { constructor(target) { this.target = target; } get(key) { return this.target.values[key]; } },
        fetch: async (_url, init) => { sent.push(init); return { ok: true, json: async () => ({}) }; },
    });
    await context.createProjectFlow();
    assert.deepEqual(sent, []);
});

// ---- The sidebar project menu is a list filter ----

const chats = () => ({
    a1: { title: "A one", project_id: "A", updated_at: "2026-12-20T10:00:00Z" },
    b1: { title: "B one", project_id: "B", updated_at: "2026-12-21T10:00:00Z" },
    n1: { title: "No project", project_id: null, updated_at: "2026-12-22T10:00:00Z" },
});

test("the list filter shows every chat, or the chats of one project", () => {
    const context = run(["conversationsInFilter"]);
    const ids = (projectId) => Array.from(context.conversationsInFilter(chats(), projectId), ([cid]) => cid);
    assert.deepEqual(ids(""), ["a1", "b1", "n1"]);
    assert.deepEqual(ids("A"), ["a1"]);
    assert.deepEqual(ids("B"), ["b1"]);
    assert.deepEqual(ids("gone"), []);
});

test("the chat list is sorted from the filtered chats", () => {
    const context = run(["conversationTime", "conversationsInFilter", "getSortedConversations"], {
        state: { conversations: chats() }, convoSort: "recent", unreadConversations: new Set(), convoProjectFilter: "",
    });
    assert.deepEqual(Array.from(context.getSortedConversations(), ([cid]) => cid), ["n1", "b1", "a1"]);
    context.convoProjectFilter = "A";
    assert.deepEqual(Array.from(context.getSortedConversations(), ([cid]) => cid), ["a1"]);
});

test("loading the chat list keeps the chats of every project", async () => {
    const context = run(["loadConversationsFromBackend"], {
        state: { conversations: {} }, selectedProjectId: "A", convoProjectFilter: "B",
        routerEndpoint: (path) => path, authHeaders: () => ({}),
        fetch: async () => ({ ok: true, json: async () => [
            { conversation_id: "a1", title: "A one", project_id: "A" },
            { conversation_id: "b1", title: "B one", project_id: "B" },
            { conversation_id: "n1", title: "No project" },
        ] }),
    });
    assert.equal(await context.loadConversationsFromBackend(), true);
    assert.deepEqual(Object.keys(context.state.conversations), ["a1", "b1", "n1"]);
    assert.equal(context.state.conversations.n1.project_id, null);
});

// The statement that wires the menu, run with stand-ins for everything a wider handler could reach.
function menuHarness() {
    const start = source.indexOf('projectSelect.addEventListener("change"');
    assert.ok(start >= 0, "the menu is wired");
    const reached = [];
    const note = (name) => (...args) => { reached.push([name, ...args]); };
    let listener = null;
    const context = vm.createContext({
        console, reached,
        projectSelect: { addEventListener(type, handler) { assert.equal(type, "change"); listener = handler; } },
        selectedProjectId: "A", state: { sessionId: "a1", nodes: [], nodeStatus: {} },
        localStorage: { setItem: note("localStorage.setItem") },
        notepadPanel: { hidden: true }, templateSelect: { value: "general" }, TEMPLATES: { general: {} },
        anticipationRecord: { preferences: { projectDefaults: {} } },
        captureControlSnapshot: () => ({}), clearUndoState() {}, flushProjectNotepadSave: async () => {},
        createProjectFlow: note("createProjectFlow"), loadConversationsFromBackend: note("loadConversationsFromBackend"),
        applyProjectSupportDefault: note("applyProjectSupportDefault"), updateAnticipationPreferences: note("updateAnticipationPreferences"),
        renderConversationList: note("renderConversationList"), renderMessages: note("renderMessages"), updateContextStrip: note("updateContextStrip"),
        setConvoProjectFilter: note("setConvoProjectFilter"),
    });
    vm.runInContext(source.slice(start, source.indexOf("\n}\n", start)), context);
    return { context, reached, choose: (value) => listener({ target: { value } }) };
}

test("choosing a project in the sidebar menu filters the list and changes nothing else", async () => {
    const { context, reached, choose } = menuHarness();
    await choose("B");
    assert.equal(context.selectedProjectId, "A", "the project of the next chat is not the menu's business");
    assert.equal(context.state.sessionId, "a1", "the open chat stays open");
    assert.deepEqual(reached, [["setConvoProjectFilter", "B"]]);
    await choose("");
    assert.deepEqual(reached.at(-1), ["setConvoProjectFilter", ""]);
});

function filterHarness(extra = {}) {
    const stored = {};
    const context = run(["storeSetting", "setConvoProjectFilter", "setProjectRowOpen", "showProjectRowOf", "revealConversation"], {
        CONVO_PROJECT_FILTER_KEY: "dave_convo_project_filter", OPEN_PROJECT_ROWS_KEY: "dave_open_project_rows", openProjectRows: new Set(),
        localStorage: { setItem(key, value) { stored[key] = value; } },
        projects: [{ project_id: "A", name: "Alpha" }, { project_id: "B", name: "Beta" }],
        projectSelect: { value: "" }, convoProjectFilter: "", renders: 0, selectedProjectId: "A",
        state: { sessionId: "a1", conversations: chats() },
        ...extra,
    });
    vm.runInContext("function renderConversationList() { renders += 1; }", context);
    return { context, stored };
}

test("the filter is kept in this browser as a project ID and shown on the menu", () => {
    const { context, stored } = filterHarness();
    context.setConvoProjectFilter("B");
    assert.equal(context.convoProjectFilter, "B");
    assert.deepEqual(stored, { dave_convo_project_filter: "B" });
    assert.equal(context.projectSelect.value, "B");
    assert.equal(context.renders, 1);
    assert.equal(context.selectedProjectId, "A");
    assert.equal(context.state.sessionId, "a1");
    context.setConvoProjectFilter("");
    assert.deepEqual([context.convoProjectFilter, stored.dave_convo_project_filter, context.projectSelect.value], ["", "", ""]);
});

test("a filter for a project that no longer exists shows every chat", () => {
    const { context, stored } = filterHarness();
    context.setConvoProjectFilter("gone");
    assert.deepEqual([context.convoProjectFilter, stored.dave_convo_project_filter, context.projectSelect.value], ["", "", ""]);
});

test("a chat that opens outside the filter clears the filter, and one inside keeps it", () => {
    const { context } = filterHarness({ convoProjectFilter: "A", projectSelect: { value: "A" } });
    context.revealConversation("a1");
    assert.equal(context.convoProjectFilter, "A");
    context.revealConversation("missing");
    assert.equal(context.convoProjectFilter, "A");
    context.revealConversation("n1");
    assert.deepEqual([context.convoProjectFilter, context.projectSelect.value], ["", ""]);
    context.convoProjectFilter = "A";
    context.revealConversation("b1");
    assert.equal(context.convoProjectFilter, "");
});

test("opening a chat and starting one both reveal it in the list", () => {
    assert.match(fn("switchConversation"), /state\.sessionId = cid;[\s\S]*revealConversation\(cid\);[\s\S]*renderConversationList\(\);/);
    assert.match(fn("createConversationFromTemplate"), /state\.sessionId = id;[\s\S]*revealConversation\(id\);[\s\S]*renderConversationList\(\);/);
});

function menuOptionsHarness(extra = {}) {
    const option = () => ({ value: "", textContent: "", selected: false });
    const select = { children: [], value: "", replaceChildren(...items) { this.children = items; }, appendChild(item) { this.children.push(item); if (item.selected) this.value = item.value; } };
    const stored = {};
    const context = run(["replaceSelectOptions", "storeSetting", "forgetMissingProjectRows", "loadProjects"], {
        document: { createElement: option }, projectSelect: select, projects: [], selectedProjectId: "A", convoProjectFilter: "",
        CONVO_PROJECT_FILTER_KEY: "dave_convo_project_filter", localStorage: { setItem(key, value) { stored[key] = value; } },
        OPEN_PROJECT_ROWS_KEY: "dave_open_project_rows", openProjectRows: new Set(),
        routerEndpoint: (path) => path, authHeaders: () => ({}),
        fetch: async () => ({ ok: true, json: async () => ({ projects: [{ project_id: "A", name: "Alpha" }, { project_id: "B", name: "Beta" }] }) }),
        ...extra,
    });
    return { context, select, stored };
}

test("the sidebar menu lists All Projects and each project, and holds no action", async () => {
    const { context, select } = menuOptionsHarness();
    await context.loadProjects();
    assert.deepEqual(select.children.map((item) => [item.value, item.textContent]), [["", "All Projects"], ["A", "Alpha"], ["B", "Beta"]]);
    assert.deepEqual(select.children.filter((item) => item.selected).map((item) => item.value), [], "the project of the next chat is not marked on the menu");
});

test("the menu shows the stored filter, and forgets one whose project is gone", async () => {
    const kept = menuOptionsHarness({ convoProjectFilter: "B" });
    await kept.context.loadProjects();
    assert.deepEqual(kept.select.children.filter((item) => item.selected).map((item) => item.value), ["B"]);
    assert.equal(kept.context.convoProjectFilter, "B");
    const gone = menuOptionsHarness({ convoProjectFilter: "deleted" });
    await gone.context.loadProjects();
    assert.equal(gone.context.convoProjectFilter, "");
    assert.deepEqual(gone.stored, { dave_convo_project_filter: "" });
    assert.deepEqual(gone.select.children.filter((item) => item.selected), []);
});

// ---- The action that applies project instructions again ----

function reapplyHarness(conversation) {
    const sent = [];
    const notices = [];
    const context = run(["resyncConversationInstructions"], {
        state: { sessionId: "c1", conversations: { c1: conversation } }, selectedProjectId: "B",
        routerEndpoint: (path) => path, authHeaders: (headers) => headers,
        fetch: async (url, init) => { sent.push([url, JSON.parse(init.body)]); return { ok: true, json: async () => ({ project_id: "A", system_prompt: "fresh" }) }; },
        renderConversationList() {}, updateContextStrip() {}, notifyConsole: (text) => notices.push(text),
    });
    return { context, sent, notices };
}

test("re-applying instructions uses the open chat's own project, whatever else is selected", async () => {
    const { context, sent, notices } = reapplyHarness({ title: "Chat", project_id: "A", system_prompt: "stale" });
    await context.resyncConversationInstructions();
    assert.deepEqual(sent, [["/conversations/c1/resync_project", { project_id: "A" }]]);
    assert.equal(context.state.conversations.c1.system_prompt, "fresh");
    assert.equal(context.state.conversations.c1.project_id, "A");
    assert.deepEqual(notices, ["Project instructions applied again to this chat."]);
});

test("re-applying instructions on a chat without a project sends nothing and says why", async () => {
    const { context, sent, notices } = reapplyHarness({ title: "Chat", project_id: null });
    await context.resyncConversationInstructions();
    assert.deepEqual(sent, []);
    assert.deepEqual(notices, ["This chat has no project. Choose one with Project, beside the message box."]);
});

// ---- Project Home, the next chat's project and the palette ----

test("Project Home opens the filtered project, then the open chat's, then the next chat's", () => {
    const context = run(["projectHomeTarget"], {
        convoProjectFilter: "F", selectedProjectId: "S", open: { project_id: "C" },
    });
    vm.runInContext("function currentConversation() { return open; }", context);
    assert.equal(context.projectHomeTarget(), "F");
    context.convoProjectFilter = "";
    assert.equal(context.projectHomeTarget(), "C");
    context.open = { project_id: null };
    assert.equal(context.projectHomeTarget(), "S");
    context.open = null;
    assert.equal(context.projectHomeTarget(), "S");
    context.selectedProjectId = "";
    assert.equal(context.projectHomeTarget(), "");
});

function workingProjectHarness(extra = {}) {
    const reached = [];
    const note = (name) => (...args) => { reached.push([name, ...args]); };
    const stored = {};
    const context = run(["setWorkingProject"], {
        reached, selectedProjectId: "", convoProjectFilter: "A",
        projects: [{ project_id: "A" }, { project_id: "B" }],
        state: { sessionId: null, nodes: [{ id: "n1" }], nodeStatus: { n1: { status: "online" } }, selectedNode: "n0", restoredSelection: true, selectionFallback: true },
        localStorage: { setItem(key, value) { stored[key] = value; } },
        notepadPanel: { hidden: true }, templateSelect: { value: "general" }, nodeSelect: { value: "n0" },
        TEMPLATES: { general: {}, code_review: {} },
        anticipationRecord: { preferences: { projectDefaults: { B: { template: "code_review", nodeId: "n1", modelId: "m1" } } } },
        captureControlSnapshot: () => ({ snapshot: true }), clearUndoState: note("clearUndoState"), flushProjectNotepadSave: async () => {},
        currentConversation: () => null, loadProjectNotepad: note("loadProjectNotepad"), closeProjectNotepad: note("closeProjectNotepad"),
        loadModelsFromNode: note("loadModelsFromNode"), exposeUndo: note("exposeUndo"),
        applyProjectSupportDefault: note("applyProjectSupportDefault"), updateAnticipationPreferences: note("updateAnticipationPreferences"),
        updateContextStrip: note("updateContextStrip"), loadConversationsFromBackend: note("loadConversationsFromBackend"),
        ...extra,
    });
    return { context, reached, stored };
}

test("choosing the next chat's project restores that project's last template, node and model, with Undo", async () => {
    const { context, reached, stored } = workingProjectHarness();
    await context.setWorkingProject("B");
    assert.equal(context.selectedProjectId, "B");
    assert.deepEqual(stored, { dave_project_id: "B" });
    assert.equal(context.templateSelect.value, "code_review");
    assert.deepEqual([context.state.selectedNode, context.nodeSelect.value], ["n1", "n1"]);
    assert.deepEqual(reached.filter(([name]) => name === "loadModelsFromNode"), [["loadModelsFromNode", "m1"]]);
    assert.deepEqual(reached.filter(([name]) => name === "exposeUndo"), [["exposeUndo", { snapshot: true }, "Using last selection · Undo available"]]);
    assert.equal(context.state.restoredSelection, true);
    assert.equal(context.convoProjectFilter, "A", "the list filter is not touched");
    assert.deepEqual(reached.filter(([name]) => name === "loadConversationsFromBackend"), []);
    assert.deepEqual(reached.slice(-3).map(([name]) => name), ["applyProjectSupportDefault", "updateAnticipationPreferences", "updateContextStrip"]);
});

test("a stored node that is offline falls back and says so", async () => {
    const { context, reached } = workingProjectHarness();
    context.state.nodeStatus.n1.status = "offline";
    await context.setWorkingProject("B");
    assert.equal(context.state.selectedNode, "n0");
    assert.equal(context.state.selectionFallback, true);
    assert.deepEqual(reached.filter(([name]) => name === "exposeUndo").map((entry) => entry[2]), ["Stored selection unavailable; using safe fallback · Undo available"]);
});

test("a project without stored choices, no project, and an unknown project change only the project", async () => {
    for (const [chosen, expected] of [["A", "A"], ["", ""], ["gone", ""]]) {
        const { context, reached, stored } = workingProjectHarness();
        await context.setWorkingProject(chosen);
        assert.equal(context.selectedProjectId, expected);
        assert.deepEqual(stored, { dave_project_id: expected });
        assert.equal(context.templateSelect.value, "general");
        assert.deepEqual(reached.filter(([name]) => name === "exposeUndo"), []);
        assert.deepEqual([context.state.restoredSelection, context.state.selectionFallback], [false, false]);
    }
});

test("with no chat open, an open notepad follows the next chat's project", async () => {
    const shown = workingProjectHarness({ notepadPanel: { hidden: false } });
    await shown.context.setWorkingProject("A");
    assert.deepEqual(shown.reached.filter(([name]) => name.endsWith("Notepad")), [["loadProjectNotepad", "A"]]);
    const cleared = workingProjectHarness({ notepadPanel: { hidden: false } });
    await cleared.context.setWorkingProject("");
    assert.deepEqual(cleared.reached.filter(([name]) => name.endsWith("Notepad")), [["closeProjectNotepad"]]);
    const chatOpen = workingProjectHarness({ notepadPanel: { hidden: false }, currentConversation: () => ({ project_id: "B" }) });
    await chatOpen.context.setWorkingProject("A");
    assert.deepEqual(chatOpen.reached.filter(([name]) => name.endsWith("Notepad")), [], "an open chat keeps its own project's notepad");
});

test("the palette's Open project shows that project's chats and starts the next chat there", async () => {
    const reached = [];
    const note = (name) => (...args) => { reached.push([name, ...args]); };
    const context = run(["openProjectWorkspace"], {
        state: { sessionId: "a1" }, setConsoleView: note("setConsoleView"), flushProjectNotepadSave: async () => {},
        setWorkingProject: async (id) => { reached.push(["setWorkingProject", id, context.state.sessionId]); },
        setConvoProjectFilter: note("setConvoProjectFilter"), renderMessages: note("renderMessages"), updateContextStrip: note("updateContextStrip"),
    });
    await context.openProjectWorkspace("B");
    assert.equal(context.state.sessionId, null, "it lands on a new chat in that project");
    assert.deepEqual(reached, [["setWorkingProject", "B", null], ["setConvoProjectFilter", "B"], ["renderMessages"], ["updateContextStrip"]]);
    const palette = source.slice(source.indexOf("for (const project of projects || [])"));
    assert.match(palette.slice(0, palette.indexOf("\n    }\n")), /openProjectWorkspace\(project\.project_id\)/);
    assert.doesNotMatch(palette.slice(0, palette.indexOf("\n    }\n")), /projectSelect/);
});

function chatProjectHarness(sessionId) {
    const reached = [];
    const note = (name) => (...args) => { reached.push([name, ...args]); };
    const elements = { chatProjectPicker: { value: "B" }, chatProjectStatus: { textContent: "" }, applyChatProject: { disabled: false }, projectPickerDialog: { close: note("close") } };
    const open = sessionId ? { project_id: "A", system_prompt: "old" } : null;
    const context = run(["applyChatProject"], {
        reached, open, selectedProjectId: "A", convoProjectFilter: "A", notepadLoadedProjectId: "A",
        document: { getElementById: (id) => elements[id] }, state: { sessionId },
        flushProjectNotepadSave: async () => {}, routerEndpoint: (path) => path, authHeaders: (headers) => headers,
        fetch: async (url, init) => { reached.push(["fetch", url, init.method, JSON.parse(init.body)]); return { ok: true, json: async () => ({ project_id: "B", system_prompt: "new" }) }; },
        apiError: async () => "failed", setWorkingProject: note("setWorkingProject"), closeProjectNotepad: note("closeProjectNotepad"),
        updateAnticipationPreferences: note("updateAnticipationPreferences"), renderConversationList: note("renderConversationList"), updateContextStrip: note("updateContextStrip"),
        showProjectRowOf: note("showProjectRowOf"),
    });
    vm.runInContext("function currentConversation() { return open; }", context);
    return { context, reached, elements };
}

test("Project beside the message box, with no chat open, sets the next chat's project and asks the router nothing", async () => {
    const { context, reached } = chatProjectHarness(null);
    await context.applyChatProject();
    assert.deepEqual(reached, [["setWorkingProject", "B"], ["updateContextStrip"], ["close"]]);
    assert.equal(context.convoProjectFilter, "A");
});

test("Project beside the message box, with a chat open, moves that chat and leaves the list filter alone", async () => {
    const { context, reached } = chatProjectHarness("c1");
    await context.applyChatProject();
    assert.deepEqual(reached[0], ["fetch", "/conversations/c1/project", "PUT", { project_id: "B" }]);
    assert.deepEqual({ ...context.open }, { project_id: "B", system_prompt: "new" });
    assert.equal(context.selectedProjectId, "B", "the next chat starts in the same project");
    assert.equal(context.convoProjectFilter, "A");
    // DLQ-50: the row of the project the chat went to opens before the list is drawn, so the chat still shows.
    assert.deepEqual(reached.slice(1).map(([name]) => name), ["closeProjectNotepad", "updateAnticipationPreferences", "showProjectRowOf", "renderConversationList", "updateContextStrip", "close"]);
    assert.deepEqual(reached.find(([name]) => name === "showProjectRowOf"), ["showProjectRowOf", "c1"]);
    assert.deepEqual(reached.filter(([name]) => name === "setWorkingProject"), []);
});

function inlineChatProjectHarness({ sessionId = "c1", fields = { name: "  Erosyn v2  ", description: "  Agent ops ", instructions: "  Stay concise.\n" }, listFails = false, attachFails = 0 } = {}) {
    const reached = [];
    const note = (name) => (...args) => { reached.push([name, ...args]); };
    const options = [];
    let focused = null;
    const elements = {
        chatProjectPicker: {
            value: "A",
            replaceChildren() { options.length = 0; },
            append(option) { options.push(option); },
            focus() { focused = "chatProjectPicker"; },
        },
        chatProjectChoose: { hidden: false },
        chatProjectActions: { hidden: false },
        inlineProjectForm: { hidden: true, values: fields, reset() { reached.push(["reset"]); } },
        inlineProjectActions: { hidden: true },
        inlineProjectName: { focus() { focused = "inlineProjectName"; } },
        chatProjectStatus: { textContent: "" },
        createInlineProject: { disabled: false },
        cancelInlineProject: { disabled: false },
        applyChatProject: { disabled: false },
        projectPickerDialog: { showModal: note("showModal"), close: note("close") },
    };
    const open = sessionId ? { project_id: "A", system_prompt: "old" } : null;
    const list = [{ project_id: "A", name: "Alpha" }];
    const context = run([
        "uiElement", "newProjectFields", "instructionBudgetStatus", "populateChatProjectPicker", "showInlineProjectForm",
        "noteChatProjectPickerKey", "handleChatProjectPickerChange", "openInlineFormIfChosen", "openChatProjectPicker", "createInlineChatProject", "applyChatProject",
    ], {
        NEW_PROJECT_INSTRUCTION_LIMIT: 4096, chatProjectPickerStepping: false, setTimeout,
        reached, open, projects: list, selectedProjectId: "A", convoProjectFilter: "A", notepadLoadedProjectId: "A",
        modelSelect: { value: "gpt-oss:20b" },
        document: {
            getElementById: (id) => elements[id],
            createElement: (tag) => ({ tag, className: "", textContent: "", value: "" }),
        },
        FormData: class { constructor(target) { this.target = target; } get(key) { return this.target.values[key]; } },
        state: { sessionId },
        flushProjectNotepadSave: async () => {},
        routerEndpoint: (path) => path,
        authHeaders: (headers) => headers,
        apiError: async () => "failed",
        fetch: async (url, init) => {
            const body = JSON.parse(init.body);
            reached.push(["fetch", url, init.method, body]);
            if (url === "/projects") {
                if (!listFails) list.push({ project_id: "P_NEW", name: body.name });
                return { ok: true, json: async () => ({ project_id: "P_NEW", name: body.name }) };
            }
            if (attachFails > 0) { attachFails -= 1; return { ok: false }; }
            return { ok: true, json: async () => ({ project_id: body.project_id, system_prompt: "Stay concise." }) };
        },
        loadProjects: async () => { reached.push(["loadProjects"]); },
        renderProjectCards: note("renderProjectCards"),
        renderConversationList: note("renderConversationList"),
        setWorkingProject: note("setWorkingProject"),
        closeProjectNotepad: note("closeProjectNotepad"),
        updateAnticipationPreferences: note("updateAnticipationPreferences"),
        updateContextStrip: note("updateContextStrip"),
        showProjectRowOf: note("showProjectRowOf"),
    });
    vm.runInContext("function currentConversation() { return open; }", context);
    return { context, reached, elements, options, open, focused: () => focused };
}

test("choosing + Add project in the chat project dialog opens the inline form and restores the previous selection on cancel", async () => {
    const { context, elements, options, focused } = inlineChatProjectHarness();
    await context.openChatProjectPicker();
    assert.deepEqual(options.map((opt) => [opt.value, opt.textContent]), [["", "No project"], ["A", "Alpha"], ["+new", "+ Add project…"]]);
    assert.equal(elements.chatProjectPicker.value, "A");
    elements.chatProjectPicker.value = "+new";
    context.handleChatProjectPickerChange();
    assert.equal(elements.chatProjectPicker.value, "A", "cancelling returns to the chat's current project");
    assert.deepEqual([elements.chatProjectChoose.hidden, elements.inlineProjectForm.hidden, focused()], [true, false, "inlineProjectName"]);
    context.showInlineProjectForm(false);
    assert.deepEqual([elements.chatProjectChoose.hidden, elements.inlineProjectForm.hidden, focused()], [false, true, "chatProjectPicker"]);
});

test("creating a project inline attaches it to the open chat without closing the chat", async () => {
    const { context, reached, open } = inlineChatProjectHarness({ sessionId: "c1" });
    let prevented = false;
    await context.createInlineChatProject({ preventDefault() { prevented = true; } });
    assert.equal(prevented, true);
    assert.equal(context.state.sessionId, "c1", "the open chat stays open");
    assert.deepEqual(reached[0], ["fetch", "/projects", "POST", {
        name: "Erosyn v2", system_prompt: "Stay concise.", preferred_model: "gpt-oss:20b", description: "Agent ops",
    }]);
    assert.deepEqual(reached.find(([kind, url]) => kind === "fetch" && url === "/conversations/c1/project"),
        ["fetch", "/conversations/c1/project", "PUT", { project_id: "P_NEW" }]);
    assert.deepEqual({ ...open }, { project_id: "P_NEW", system_prompt: "Stay concise." });
    assert.equal(context.selectedProjectId, "P_NEW");
    assert.equal(reached.at(-1)[0], "close");
});

test("creating a project inline with no chat open sets the next chat's project, and a blank name creates nothing", async () => {
    const nextChat = inlineChatProjectHarness({ sessionId: null });
    await nextChat.context.createInlineChatProject({ preventDefault() {} });
    assert.deepEqual(nextChat.reached.filter(([name]) => name === "setWorkingProject"), [["setWorkingProject", "P_NEW"]]);

    const blank = inlineChatProjectHarness({ fields: { name: "   ", description: "x", instructions: "y" } });
    await blank.context.createInlineChatProject({ preventDefault() {} });
    assert.deepEqual(blank.reached.filter(([name]) => name === "fetch"), []);
    assert.equal(blank.elements.chatProjectStatus.textContent, "Enter a project name.");

    const tooLong = inlineChatProjectHarness({ fields: { name: "DaveLLM", description: "", instructions: "x".repeat(16385) } });
    await tooLong.context.createInlineChatProject({ preventDefault() {} });
    assert.deepEqual(tooLong.reached.filter(([name]) => name === "fetch"), []);
    assert.equal(tooLong.elements.chatProjectStatus.textContent, "The instructions are too long for a new project. Shorten them to create it.");
});

test("one count gives characters and the router's own estimate, and says in words when text is too long", () => {
    const context = run(["instructionBudgetStatus", "renderInstructionBudget"]);
    const say = (value, limit) => context.instructionBudgetStatus(value, limit).text;
    assert.equal(say("", 4096), "0 characters, about 0 of 4,096 tokens");
    assert.equal(say("a", 4096), "1 character, about 1 of 4,096 tokens");
    assert.equal(say("Dave LLM Development of Agent Harness, Computer Use Skills, and Associated Project Notes", 4096), "88 characters, about 22 of 4,096 tokens");
    assert.equal(say("a".repeat(16384), 4096), "16,384 characters, about 4,096 of 4,096 tokens");
    assert.equal(say("a".repeat(16385), 4096), "16,385 characters, about 4,097 of 4,096 tokens. Too long by about 1.");
    // The router counts an emoji as one character. White space it will keep counts too.
    assert.equal(say("\u{1F600}".repeat(100)), "100 characters, about 25 tokens");
    assert.equal(say("  ab  "), "6 characters, about 2 tokens");
    const classes = new Set();
    const count = { textContent: "", classList: { toggle(name, on) { if (on) classes.add(name); else classes.delete(name); } } };
    const field = { setAttribute(name, value) { this[name] = value; } };
    const submit = { disabled: false };
    context.renderInstructionBudget("a".repeat(16385), 4096, count, field, submit);
    assert.deepEqual([classes.has("over-budget"), submit.disabled, field["aria-invalid"]], [true, true, "true"]);
    context.renderInstructionBudget("Short prompt", 4096, count, field, submit);
    assert.deepEqual([classes.has("over-budget"), submit.disabled, field["aria-invalid"]], [false, false, "false"]);
});

test("the Instructions dialog measures project text against the attached project's own budget", () => {
    const list = [{ project_id: "A", context_budget_tokens: 8192 }];
    const limit = (projectId) => run(["projectBudgetQuotas", "attachedInstructionLimit"], {
        projects: list, currentConversation: () => ({ project_id: projectId }),
    }).attachedInstructionLimit();
    assert.deepEqual([limit("A"), limit(null), limit("gone")], [2048, null, null]);
});

test("moving through the closed project menu with the arrow keys does not open the form until Apply", async () => {
    const { context, elements } = inlineChatProjectHarness();
    await context.openChatProjectPicker();
    context.noteChatProjectPickerKey({ key: "ArrowDown" });
    elements.chatProjectPicker.value = "+new";
    context.handleChatProjectPickerChange();
    assert.deepEqual([elements.inlineProjectForm.hidden, elements.chatProjectPicker.value], [true, "+new"]);
    await context.applyChatProject();
    assert.deepEqual([elements.inlineProjectForm.hidden, elements.chatProjectPicker.value], [false, "A"]);
});

test("a created project that the list does not hold yet is still the one the chat gets", async () => {
    const { context, reached } = inlineChatProjectHarness({ listFails: true });
    await context.createInlineChatProject({ preventDefault() {} });
    assert.deepEqual(reached.filter(([name, url]) => name === "fetch" && url.endsWith("/project")).map((call) => call[3]), [{ project_id: "P_NEW" }]);
});

test("a chat that did not get its new project keeps it chosen, so another press attaches and creates nothing", async () => {
    const { context, reached, elements } = inlineChatProjectHarness({ attachFails: 1 });
    await context.createInlineChatProject({ preventDefault() {} });
    assert.equal(elements.chatProjectStatus.textContent, "Project change failed: failed");
    assert.deepEqual([elements.chatProjectPicker.value, elements.inlineProjectForm.hidden], ["P_NEW", true]);
    await context.applyChatProject();
    assert.equal(reached.filter(([name, url]) => name === "fetch" && url === "/projects").length, 1);
    assert.equal(reached.at(-1)[0], "close");
});

test("New project keeps its text after a create that failed, and starts empty otherwise", async () => {
    let resets = 0;
    let ok = false;
    const notices = [];
    const form = { reset() { resets += 1; }, values: { name: "Show Ops", description: "", instructions: "Be brief." } };
    const context = run(["newProjectFields", "createProjectFlow"], {
        keepNewProjectText: false, console: { error() {} }, notifyConsole: (text) => notices.push(text),
        document: { getElementById: () => ({ querySelector: () => form }) }, chooseDialog: async () => "create",
        FormData: class { constructor(target) { this.target = target; } get(key) { return this.target.values[key]; } },
        modelSelect: { value: "" }, routerEndpoint: (path) => path, authHeaders: (headers) => headers,
        fetch: async () => ({ ok, status: 503, json: async () => ({ project_id: "p1" }) }),
        localStorage: { setItem() {} }, loadProjects: async () => {}, loadConversationsFromBackend: async () => {}, state: {},
        updateAnticipationPreferences() {}, renderConversationList() {}, renderMessages() {},
    });
    await context.createProjectFlow();
    assert.deepEqual([resets, notices], [1, ["Could not create the project. New project still holds your text."]]);
    ok = true;
    await context.createProjectFlow();
    assert.equal(resets, 1, "the text of the failed create is still there");
    await context.createProjectFlow();
    assert.equal(resets, 2);
});

test("nothing but the filter writes to the sidebar menu", () => {
    const writes = [...source.matchAll(/projectSelect\.value = [^;]+;/g)].map((match) => match[0]);
    assert.ok(writes.length >= 1);
    assert.deepEqual([...new Set(writes)], ["projectSelect.value = convoProjectFilter;"]);
    assert.doesNotMatch(source, /__create__/);
});

// ---- One home for search: the box above the chat list ----

const page = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
const styles = readFileSync(new URL("../static/style.css", import.meta.url), "utf8");

// A stand-in element that records what the app builds and lets a test press keys and buttons.
function fakeElement(tag) {
    const listeners = {};
    return {
        tag, style: {}, attributes: {}, children: [], value: "", textContent: "",
        setAttribute(name, value) { this.attributes[name] = value; },
        appendChild(child) { this.children.push(child); return child; },
        replaceChildren(...nodes) { this.children = nodes; this.textContent = ""; },
        addEventListener(type, handler) { (listeners[type] ||= []).push(handler); },
        press(key) { const event = { key, prevented: false, preventDefault() { this.prevented = true; } }; (listeners.keydown || []).forEach((handler) => handler(event)); return event; },
        click() { return this.onclick?.(); },
    };
}

function searchBoxHarness(answer = []) {
    const built = [];
    const requests = [];
    const panel = { querySelector: () => null, firstChild: null, insertBefore: () => {} };
    const context = run(["renderSearchBox"], {
        document: {
            querySelector: (selector) => (selector === ".panel.conversations" ? panel : null),
            getElementById: () => null,
            createElement: (tag) => { const element = fakeElement(tag); built.push(element); return element; },
            createTextNode: (text) => ({ text }),
        },
        setLucideIcon: () => {}, routerEndpoint: (path) => path, authHeaders: (headers) => headers,
        fetch: async (url, options) => { requests.push([url, options.method, options.body]); return { ok: true, json: async () => answer }; },
        switchConversation: async () => {},
    });
    context.renderSearchBox();
    return { requests, input: built.find((element) => element.tag === "input"), results: built.find((element) => element.id === "searchResults"),
        button: built.find((element) => element.tag === "button") };
}
const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

test("search has one home: the top bar holds no search control and no key hint for one", () => {
    assert.doesNotMatch(page, /searchToggle/);
    assert.doesNotMatch(page, /<kbd/);
    assert.doesNotMatch(source, /searchToggle/);
    assert.doesNotMatch(styles, /searchToggle/);
});

test("Enter in the search box runs the search, as its button does", async () => {
    const byKey = searchBoxHarness();
    byKey.input.value = "  relay timing  ";
    assert.equal(byKey.input.press("a").prevented, false);
    await settled();
    assert.deepEqual(byKey.requests, [], "typing alone searches nothing");
    assert.equal(byKey.input.press("Enter").prevented, true);
    await settled();
    assert.deepEqual(byKey.requests, [["/search", "POST", JSON.stringify({ query: "relay timing" })]]);
    assert.equal(byKey.results.textContent, "No results");

    const byButton = searchBoxHarness();
    byButton.input.value = "relay timing";
    await byButton.button.click();
    assert.deepEqual(byButton.requests, byKey.requests);
});

test("Enter on an empty search box asks the router nothing", async () => {
    const { input, requests } = searchBoxHarness();
    input.value = "   ";
    input.press("Enter");
    await settled();
    assert.deepEqual(requests, []);
});

test("searching from anywhere opens the chat list and puts the cursor in its search box", () => {
    const reached = [];
    const context = run(["focusConversationSearch"], {
        showHistory: (show) => reached.push(["showHistory", show]),
        renderSearchBox: () => reached.push("renderSearchBox"),
        document: { querySelector: (selector) => ({ focus: () => reached.push(["focus", selector]) }) },
    });
    context.focusConversationSearch();
    assert.deepEqual(reached, [["showHistory", true], "renderSearchBox", ["focus", "#globalSearchBox input"]]);
});

test("the palette's Search conversations command goes to that box", () => {
    const reached = [];
    const context = run(["buildPaletteCommands"], {
        VIEW_NAMES: {}, state: { nodes: [], nodeStatus: {} }, projects: [],
        focusConversationSearch: () => reached.push("search"),
        document: { getElementById: (id) => { throw new Error(`the command looked up #${id}`); } },
    });
    Array.from(context.buildPaletteCommands()).find((command) => command.label === "Search conversations").run();
    assert.deepEqual(reached, ["search"]);
});

// ---- One home for routing: the Node and Model chips beside the message box ----

// A stand-in for an element whose text, class and hidden flag the app sets.
const shown = () => ({ textContent: "", className: "", hidden: false, classList: { toggle() {} } });

function contextStripHarness({ node = null, status = undefined, model = "" } = {}) {
    const parts = { contextNodeValue: shown(), contextNodeDot: shown(), contextNodeState: shown(), contextModelValue: shown() };
    const context = run(["updateContextStrip"], {
        ...parts,
        updateConsoleContext: () => {}, schedulePromptSizeCheck: () => {}, promptSizeContextKey: "",
        state: { sessionId: null, selectedNode: node?.id || "", nodes: node ? [node] : [], nodeStatus: node && status ? { [node.id]: { status } } : {},
            restoredSelection: false, selectionFallback: false, lastPredictionUndo: null },
        modelSelect: { value: model }, templateSelect: { value: "general" }, TEMPLATE_LABELS: { general: "General" },
        currentConversation: () => null, projects: [], selectedProjectId: "",
        contextProjectValue: shown(), resyncBtn: shown(), contextTemplateValue: shown(), contextModelMarker: shown(),
        contextThinkingMarker: shown(), contextStatus: shown(),
        thinkingMark: () => "", thinkField: () => undefined, getSelectedModelMeta: () => null,
    });
    context.updateContextStrip();
    return parts;
}

test("routing has one home: the page holds no second node and model display in the top bar", () => {
    for (const text of [page, source, styles]) assert.doesNotMatch(text, /topbarRuntime|topbarStatus|topbarNodeValue|topbarModelValue|topbar-runtime|topbar-state/);
    const chip = page.slice(page.indexOf('<button id="contextNodeBtn"'), page.indexOf('<button id="contextModelBtn"'));
    assert.match(chip, /id="contextNodeDot" class="status-dot status-unknown" aria-hidden="true" hidden/);
    assert.match(chip, /id="contextNodeState" class="context-state" hidden/);
});

test("the Node chip says whether the chosen node is online, offline or unknown, in words", () => {
    const walter = { id: "walter", name: "Walter" };
    for (const [status, word] of [["online", "Online"], ["offline", "Offline"], ["degraded", "Unknown"], [undefined, "Unknown"]]) {
        const { contextNodeValue, contextNodeDot, contextNodeState } = contextStripHarness({ node: walter, status, model: "qwen" });
        assert.equal(contextNodeValue.textContent, "Walter");
        assert.equal(contextNodeDot.className, `status-dot status-${word.toLowerCase()}`);
        assert.equal(contextNodeState.textContent, word);
        assert.deepEqual([contextNodeDot.hidden, contextNodeState.hidden], [false, false]);
    }
});

test("with no node chosen the Node chip shows no status", () => {
    const { contextNodeValue, contextNodeDot, contextNodeState, contextModelValue } = contextStripHarness();
    assert.deepEqual([contextNodeValue.textContent, contextModelValue.textContent], ["None", "None"]);
    assert.deepEqual([contextNodeDot.hidden, contextNodeState.hidden], [true, true]);
});

function emptyChatHarness({ node = null, model = "" } = {}) {
    const detail = shown();
    const elements = { viewTitle: shown(), chatPanel: shown(), startingModes: shown(), emptyRuntime: detail };
    const context = run(["updateConsoleContext"], {
        document: { getElementById: (id) => elements[id] || null, querySelectorAll: () => [] },
        consoleView: "chat", currentConversation: () => null, conversationHasMessages: () => false,
        templateSelect: { value: "general" }, modelSelect: { value: model },
        state: { nodes: node ? [node] : [], selectedNode: node?.id || "" }, projects: [{ project_id: "p1", name: "Alpha" }], selectedProjectId: "p1",
    });
    context.updateConsoleContext();
    return detail;
}

test("an empty chat does not repeat the node, the model or the project the chips already show", () => {
    const detail = emptyChatHarness({ node: { id: "walter", name: "Walter" }, model: "qwen" });
    assert.equal(detail.textContent, "");
    assert.equal(detail.hidden, true);
});

test("an empty chat with no node or model says what to choose", () => {
    for (const setup of [{}, { node: { id: "walter", name: "Walter" } }]) {
        const detail = emptyChatHarness(setup);
        assert.equal(detail.textContent, "Choose a node and model to start a conversation.");
        assert.equal(detail.hidden, false);
    }
});

// ---- One home for the starting mode: the cards of an empty chat ----

// The style rules of the sheet as [media query or "", selector, declarations].
function styleRules(css) {
    const rules = [];
    const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
    let media = "";
    let depth = 0;
    let start = 0;
    for (let index = 0; index < text.length; index += 1) {
        if (text[index] === "{") {
            const prelude = text.slice(start, index).trim();
            if (depth === 0 && prelude.startsWith("@media")) media = prelude;
            else if (!prelude.startsWith("@")) rules.push([depth === 0 ? "" : media, prelude, text.slice(index + 1, text.indexOf("}", index)).trim()]);
            depth += 1;
            start = index + 1;
        } else if (text[index] === "}") {
            depth -= 1;
            if (depth === 0) media = "";
            start = index + 1;
        }
    }
    return rules;
}

test("the starting mode chip shows only where the cards cannot: in a short window", () => {
    const chipRules = styleRules(styles).filter(([, selector]) => selector.split(",").some((part) => part.trim() === "#contextTemplateBtn"));
    assert.deepEqual(chipRules, [
        ["", "#contextTemplateBtn", "display: none;"],
        ["@media (max-height: 500px)", "#contextTemplateBtn", "display: inline-flex;"],
    ]);
    const cardsHidden = styleRules(styles).filter(([, selector, body]) => selector.split(",").some((part) => part.trim() === ".starting-modes") && /display:\s*none/.test(body));
    assert.deepEqual(cardsHidden.map(([media]) => media), ["@media (max-height: 500px)"]);
});

test("the chip, its sheet and the cards all call it a starting mode", () => {
    assert.match(page, /<button id="contextTemplateBtn"[^>]*><span>Mode<\/span><strong id="contextTemplateValue">/);
    assert.match(page, /<select id="templateSelect" aria-label="Starting mode">/);
    assert.match(page, /<h2 id="templateDialogHeading">Starting mode<\/h2>/);
    assert.match(page, /<button id="createFromTemplate"[^>]*title="Start a chat in this mode" aria-label="Start a chat in this mode">/);
    assert.match(source, /"Choose a starting mode"/);
    assert.doesNotMatch(page, />Template</);
});
