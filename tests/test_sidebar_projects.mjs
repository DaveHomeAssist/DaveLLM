// DLQ-50: with every chat shown, each project in the sidebar is a row that opens to show its chats.
// Each test runs the app's own functions, cut from the bundle.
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

// Values built inside the app's context, copied into this one so they compare as plain data.
const local = (value) => JSON.parse(JSON.stringify(value));
const ids = (entries) => Array.from(entries, ([cid]) => cid);

const projects = () => [{ project_id: "A", name: "Alpha" }, { project_id: "B", name: "Beta" }, { project_id: "E", name: "Empty" }];

// Alpha holds three chats whose four sort orders all differ. g1 names a project that is not in the list.
const chats = () => ({
    a1: { title: "Mixer notes", project_id: "A", updated_at: "2026-12-18T10:00:00Z", created_at: "2026-12-18T10:00:00Z", band: "old" },
    a2: { title: "Zoom levels", project_id: "A", updated_at: "2026-12-22T09:00:00Z", created_at: "2026-12-22T09:00:00Z" },
    a3: { title: "Audio patch", project_id: "A", updated_at: "2026-12-20T10:00:00Z", created_at: "2026-12-20T10:00:00Z" },
    b1: { title: "Beta one", project_id: "B", updated_at: "2026-12-21T10:00:00Z", created_at: "2026-12-21T10:00:00Z" },
    n1: { title: "No project", project_id: null, updated_at: "2026-12-22T10:00:00Z", created_at: "2026-12-22T10:00:00Z" },
    g1: { title: "Gone project", project_id: "gone", updated_at: "2026-12-10T10:00:00Z", created_at: "2026-12-10T10:00:00Z", band: "old" },
});
const inAlpha = () => Object.entries(chats()).filter(([, chat]) => chat.project_id === "A");

// ---- What the list holds ----

test("with every chat shown, each project is a row that holds its chats", () => {
    const context = run(["conversationListLayout"]);
    const layout = context.conversationListLayout(Object.entries(chats()), "", projects());
    assert.deepEqual(Array.from(layout.rows, ({ project, chats: held }) => [project.project_id, ...ids(held)]),
        [["A", "a1", "a2", "a3"], ["B", "b1"], ["E"]], "one row for each project, in the order of the project list");
    assert.deepEqual(ids(layout.loose), ["n1", "g1"], "the chats in no project stay listed by themselves");
});

test("a chat whose project is not in the project list stays with the chats in no project", () => {
    const context = run(["conversationListLayout"]);
    const layout = context.conversationListLayout(Object.entries(chats()), "", [{ project_id: "B", name: "Beta" }]);
    assert.deepEqual(Array.from(layout.rows, ({ project, chats: held }) => [project.project_id, ...ids(held)]), [["B", "b1"]]);
    assert.deepEqual(ids(layout.loose), ["a1", "a2", "a3", "n1", "g1"], "no chat drops out of the list");
});

test("with the filter on one project the list is that project's chats, with no rows", () => {
    const context = run(["conversationListLayout"]);
    const layout = context.conversationListLayout(inAlpha(), "A", projects());
    assert.deepEqual(local(layout.rows), []);
    assert.deepEqual(ids(layout.loose), ["a1", "a2", "a3"]);
});

test("the sort of the list holds inside each project", () => {
    const context = run(["conversationTime", "conversationsInFilter", "getSortedConversations", "conversationListLayout"], {
        state: { conversations: chats() }, convoSort: "recent", unreadConversations: new Set(["a1"]), convoProjectFilter: "",
    });
    const alpha = (sort) => {
        context.convoSort = sort;
        return ids(context.conversationListLayout(context.getSortedConversations(), "", projects()).rows[0].chats);
    };
    assert.deepEqual(alpha("recent"), ["a2", "a3", "a1"]);
    assert.deepEqual(alpha("oldest"), ["a1", "a3", "a2"]);
    assert.deepEqual(alpha("title"), ["a3", "a1", "a2"]);
    assert.deepEqual(alpha("unread"), ["a1", "a2", "a3"]);
});

// ---- Which rows are open ----

test("which rows are open is read from this browser as a list of project IDs", () => {
    const read = (getItem) => local(run(["storedIds"], { localStorage: { getItem } }).storedIds("dave_open_project_rows"));
    const asked = [];
    assert.deepEqual(read((key) => { asked.push(key); return '["A","B"]'; }), ["A", "B"]);
    assert.deepEqual(asked, ["dave_open_project_rows"]);
    assert.deepEqual(read(() => null), []);
    assert.deepEqual(read(() => "not a list"), []);
    assert.deepEqual(read(() => '{"A":true}'), []);
    assert.deepEqual(read(() => '["A",7,null,{"name":"Alpha"},"B"]'), ["A", "B"], "anything that is not an ID is dropped");
    assert.deepEqual(read(() => { throw new Error("storage blocked"); }), []);
    assert.match(source, /^const OPEN_PROJECT_ROWS_KEY = "dave_open_project_rows";$/m);
    assert.match(source, /^const openProjectRows = new Set\(storedIds\(OPEN_PROJECT_ROWS_KEY\)\);$/m);
});

function rowsHarness(extra = {}) {
    const stored = {};
    const context = run(["storeSetting", "setProjectRowOpen", "toggleProjectRow", "showProjectRowOf", "revealConversation"], {
        OPEN_PROJECT_ROWS_KEY: "dave_open_project_rows", CONVO_PROJECT_FILTER_KEY: "dave_convo_project_filter",
        localStorage: { setItem(key, value) { stored[key] = value; } },
        openProjectRows: new Set(), projects: projects(), projectSelect: { value: "" },
        convoProjectFilter: "", selectedProjectId: "B", renders: 0,
        state: { sessionId: "n1", conversations: chats() },
        ...extra,
    });
    vm.runInContext("function renderConversationList() { renders += 1; }", context);
    return { context, stored, open: () => [...context.openProjectRows] };
}

test("opening and closing a row keeps the open rows in this browser as project IDs", () => {
    const { context, stored, open } = rowsHarness();
    context.toggleProjectRow("A");
    assert.deepEqual(open(), ["A"]);
    assert.equal(stored.dave_open_project_rows, '["A"]');
    context.toggleProjectRow("B");
    assert.equal(stored.dave_open_project_rows, '["A","B"]');
    context.toggleProjectRow("A");
    assert.deepEqual(open(), ["B"]);
    assert.equal(stored.dave_open_project_rows, '["B"]');
    assert.equal(context.renders, 3, "the list is drawn again after each press");
});

test("opening a row moves no chat, changes no project and opens no chat", () => {
    const { context, stored } = rowsHarness();
    const before = JSON.stringify(context.state);
    context.toggleProjectRow("A");
    context.toggleProjectRow("A");
    context.toggleProjectRow("E");
    assert.equal(JSON.stringify(context.state), before, "every chat is where it was and the open chat is the same");
    assert.equal(context.selectedProjectId, "B", "the project of the next chat stays");
    assert.equal(context.convoProjectFilter, "", "the list filter stays");
    assert.equal(context.projectSelect.value, "");
    assert.deepEqual(Object.keys(stored), ["dave_open_project_rows"], "nothing else is written to this browser");
});

test("a chat that opens shows in the list: the row of its project opens", () => {
    const { context, stored, open } = rowsHarness();
    context.revealConversation("b1");
    assert.deepEqual(open(), ["B"]);
    assert.equal(stored.dave_open_project_rows, '["B"]');
    context.revealConversation("a1");
    assert.deepEqual(open(), ["B", "A"]);
    context.revealConversation("a2");
    assert.equal(stored.dave_open_project_rows, '["B","A"]');
    assert.equal(context.renders, 0, "the caller draws the list");
});

test("a chat in no project, in a project that is gone, or that does not exist opens no row", () => {
    const { context, stored, open } = rowsHarness();
    for (const cid of ["n1", "g1", "missing"]) context.revealConversation(cid);
    assert.deepEqual(open(), []);
    assert.deepEqual(stored, {});
});

test("a chat that opens outside the filter clears the filter and has its row opened", () => {
    const { context, open } = rowsHarness({ convoProjectFilter: "A", projectSelect: { value: "A" } });
    context.revealConversation("b1");
    assert.deepEqual([context.convoProjectFilter, context.projectSelect.value], ["", ""]);
    assert.deepEqual(open(), ["B"]);
    // One inside the filter keeps the filter. Its row is open for when every chat is shown again.
    context.convoProjectFilter = "A";
    context.revealConversation("a1");
    assert.equal(context.convoProjectFilter, "A");
    assert.deepEqual(open(), ["B", "A"]);
});

test("moving the open chat to another project opens that project's row and leaves the filter alone", () => {
    const { context, open } = rowsHarness({ convoProjectFilter: "B", projectSelect: { value: "B" } });
    context.state.conversations.n1.project_id = "A";
    context.showProjectRowOf("n1");
    assert.deepEqual(open(), ["A"]);
    assert.deepEqual([context.convoProjectFilter, context.projectSelect.value], ["B", "B"]);
    assert.equal(context.renders, 0, "the caller draws the list");
    // Both places that move the open chat do this before they draw the list again.
    assert.match(fn("applyChatProject"), /Object\.assign\(currentConversation\(\)[\s\S]*showProjectRowOf\(state\.sessionId\);[\s\S]*renderConversationList\(\);/);
    assert.match(fn("toggleActiveChatProject"), /conversation\.project_id = data\.project_id;[\s\S]*showProjectRowOf\(state\.sessionId\);[\s\S]*renderConversationList\(\);/);
});

function projectListHarness(answer, open) {
    const option = () => ({ value: "", textContent: "", selected: false });
    const select = { children: [], value: "", replaceChildren(...items) { this.children = items; }, appendChild(item) { this.children.push(item); } };
    const stored = {};
    const context = run(["replaceSelectOptions", "storeSetting", "forgetMissingProjectRows", "loadProjects"], {
        document: { createElement: option }, projectSelect: select, projects: [], selectedProjectId: "", convoProjectFilter: "",
        CONVO_PROJECT_FILTER_KEY: "dave_convo_project_filter", OPEN_PROJECT_ROWS_KEY: "dave_open_project_rows",
        openProjectRows: new Set(open), localStorage: { setItem(key, value) { stored[key] = value; } },
        routerEndpoint: (path) => path, authHeaders: () => ({}),
        fetch: async () => answer,
    });
    return { context, stored };
}

test("the rows of projects that are gone are forgotten when the project list loads", async () => {
    const { context, stored } = projectListHarness({ ok: true, json: async () => ({ projects: projects() }) }, ["deleted", "B", "also deleted"]);
    await context.loadProjects();
    assert.deepEqual([...context.openProjectRows], ["B"]);
    assert.deepEqual(stored, { dave_open_project_rows: '["B"]' });
});

test("a project list that loads with every open row in it writes nothing", async () => {
    const { context, stored } = projectListHarness({ ok: true, json: async () => ({ projects: projects() }) }, ["A", "B"]);
    await context.loadProjects();
    assert.deepEqual([...context.openProjectRows], ["A", "B"]);
    assert.deepEqual(stored, {});
});

test("a project list that could not be loaded forgets no row", async () => {
    const { context, stored } = projectListHarness({ ok: false, status: 503 }, ["A", "B"]);
    context.console = { error() {} };
    await context.loadProjects();
    assert.deepEqual([...context.openProjectRows], ["A", "B"]);
    assert.deepEqual(stored, {});
});

// ---- The row ----

// A stand-in element that records what the app builds and lets a test press it.
function fakeElement(tag) {
    const listeners = {};
    const classes = new Set();
    return {
        tag, attributes: {}, dataset: {}, style: {}, children: [], textContent: "", title: "",
        get className() { return [...classes].join(" "); },
        set className(value) { classes.clear(); String(value).split(/\s+/).filter(Boolean).forEach((name) => classes.add(name)); },
        classList: { add: (...names) => names.forEach((name) => classes.add(name)), toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)), contains: (name) => classes.has(name) },
        setAttribute(name, value) { this.attributes[name] = String(value); },
        append(...nodes) { this.children.push(...nodes); },
        appendChild(node) { this.children.push(node); return node; },
        replaceChildren(...nodes) { this.children = nodes; },
        addEventListener(type, handler) { (listeners[type] ||= []).push(handler); },
        click() { (listeners.click || []).forEach((handler) => handler({ target: this })); },
    };
}

function rowHarness({ open = [], unread = [], writing = null } = {}) {
    const pressed = [];
    const context = run(["uiElement", "projectRow"], {
        document: { createElement: fakeElement },
        openProjectRows: new Set(open), unreadConversations: new Set(unread),
        state: { streaming: Boolean(writing), streamingConversationId: writing },
        setLucideIcon: (element, icon) => { element.icon = icon; },
        conversationAge: () => ({ band: "fresh", label: "Updated under 24 hours", text: "1h" }),
        conversationRow: (cid) => ({ chat: cid }),
        toggleProjectRow: (projectId) => pressed.push(`toggle ${projectId}`),
    });
    return { context, pressed };
}
const part = (element, className) => element.children.find((child) => child.tag && child.classList.contains(className));

test("a project row is a button that says whether it is open and how many chats it holds", () => {
    const { context, pressed } = rowHarness();
    const group = context.projectRow(projects()[0], inAlpha());
    const button = group.children[0];
    assert.equal(button.tag, "button");
    assert.equal(button.type, "button");
    assert.ok(button.classList.contains("project-toggle"));
    assert.equal(button.dataset.projectId, "A");
    assert.equal(button.attributes["aria-expanded"], "false");
    assert.equal(button.attributes["aria-label"], "Alpha, 3 chats");
    assert.equal(part(button, "project-toggle-name").textContent, "Alpha");
    assert.equal(part(button, "project-toggle-count").textContent, "3");
    assert.equal(part(button, "project-toggle-icon").icon, "chevron-down");
    assert.equal(group.children.length, 1, "a closed row lists no chat");
    button.click();
    assert.deepEqual(pressed, ["toggle A"], "a press opens or closes the row and does nothing else");
});

test("an open row lists its chats under the button", () => {
    const { context } = rowHarness({ open: ["A"] });
    const group = context.projectRow(projects()[0], inAlpha());
    assert.equal(group.children[0].attributes["aria-expanded"], "true");
    const list = group.children[1];
    assert.ok(list.classList.contains("project-chats"));
    assert.equal(list.attributes.role, "group");
    assert.equal(list.attributes["aria-label"], "Chats in Alpha");
    assert.deepEqual(local(list.children), [{ chat: "a1" }, { chat: "a2" }, { chat: "a3" }]);
});

test("a row counts its chats in words, and an open row with none says so", () => {
    const { context } = rowHarness({ open: ["E"] });
    const one = context.projectRow(projects()[1], [["b1", chats().b1]]);
    assert.equal(one.children[0].attributes["aria-label"], "Beta, 1 chat");
    const none = context.projectRow(projects()[2], []);
    assert.equal(none.children[0].attributes["aria-label"], "Empty, no chats");
    assert.equal(part(none.children[0], "project-toggle-count").textContent, "0");
    assert.deepEqual(none.children[1].children.map((child) => [child.tag, child.textContent]), [["p", "No chats in this project yet."]]);
});

test("a row shows the unread replies inside it, open or closed", () => {
    for (const open of [[], ["A"]]) {
        const { context } = rowHarness({ open, unread: ["a1", "a3", "b1"] });
        const button = context.projectRow(projects()[0], inAlpha()).children[0];
        assert.equal(button.attributes["aria-label"], "Alpha, 3 chats, 2 unread replies");
        assert.ok(button.classList.contains("unread"));
        assert.ok(part(button, "unread-dot"), "the same dot a chat with an unread reply shows");
    }
    const { context } = rowHarness({ unread: ["a2"] });
    assert.equal(context.projectRow(projects()[0], inAlpha()).children[0].attributes["aria-label"], "Alpha, 3 chats, 1 unread reply");
    const quiet = rowHarness().context.projectRow(projects()[0], inAlpha()).children[0];
    assert.equal(quiet.classList.contains("unread"), false);
    assert.equal(part(quiet, "unread-dot"), undefined);
});

test("a closed row shows that a reply is being written inside it", () => {
    const closed = rowHarness({ writing: "a2" }).context.projectRow(projects()[0], inAlpha()).children[0];
    assert.equal(closed.attributes["aria-label"], "Alpha, 3 chats, reply in progress");
    assert.equal(part(closed, "convo-writing").textContent, "Writing…");
    // An open row leaves that to the chat itself, which shows it right below.
    const open = rowHarness({ open: ["A"], writing: "a2" }).context.projectRow(projects()[0], inAlpha()).children[0];
    assert.equal(open.attributes["aria-label"], "Alpha, 3 chats");
    assert.equal(part(open, "convo-writing"), undefined);
    const elsewhere = rowHarness({ writing: "b1" }).context.projectRow(projects()[0], inAlpha()).children[0];
    assert.equal(part(elsewhere, "convo-writing"), undefined);
});

// ---- The list ----

// The real list function, with stand-ins for the two row builders. Each line is one child of the list.
function drawnList({ sort = "recent", filter = "", projectList = projects(), conversations = chats(), density = "detailed", focusOn = null, renaming = false } = {}) {
    const convoList = fakeElement("div");
    const refocused = [];
    const context = run(["uiElement", "conversationTime", "conversationsInFilter", "getSortedConversations", "conversationListLayout", "focusedChatRow", "renderConversationList"], {
        document: { createElement: fakeElement, activeElement: focusOn },
        focusProjectRow: (projectId) => refocused.push(projectId),
        focusChatRow: () => assert.fail("no chat row had the focus"),
        convoList, state: { renaming, conversations }, projects: projectList,
        convoSort: sort, convoDensity: density, convoProjectFilter: filter, unreadConversations: new Set(),
        CONVO_SORTS: { recent: { grouped: true }, oldest: { grouped: true }, created: { grouped: false }, title: { grouped: false }, unread: { grouped: false } },
        conversationAge: (convo) => ({ band: convo.band || "fresh", label: `Updated ${convo.band || "fresh"}`, text: "1h" }),
        projectRow: (project, held) => ({ row: `row ${project.project_id}: ${ids(held).join(" ")}`.trim() }),
        conversationRow: (cid, convo, age) => ({ row: `chat ${cid} ${age.band}` }),
    });
    context.renderConversationList();
    return { lines: convoList.children.map((child) => (child.tag ? `${child.tag}.${child.className}: ${child.textContent}` : child.row)), convoList, refocused };
}

test("the list shows the projects first, then the chats in no project under their age headings", () => {
    assert.deepEqual(drawnList().lines, [
        "h3.list-heading: Projects",
        "row A: a2 a3 a1", "row B: b1", "row E:",
        "h3.age-heading age-fresh: Updated fresh", "chat n1 fresh",
        "h3.age-heading age-old: Updated old", "chat g1 old",
    ]);
});

test("a sort that draws no age headings names the chats in no project", () => {
    assert.deepEqual(drawnList({ sort: "title" }).lines, [
        "h3.list-heading: Projects",
        "row A: a3 a1 a2", "row B: b1", "row E:",
        "h3.list-heading: No project", "chat g1 old", "chat n1 fresh",
    ]);
});

test("when every chat is in a project the list ends with the rows", () => {
    const { a1, b1 } = chats();
    assert.deepEqual(drawnList({ sort: "title", conversations: { a1, b1 } }).lines,
        ["h3.list-heading: Projects", "row A: a1", "row B: b1", "row E:"]);
});

test("with no projects the list is the chats, as before", () => {
    assert.deepEqual(drawnList({ projectList: [] }).lines, [
        "h3.age-heading age-fresh: Updated fresh", "chat n1 fresh", "chat a2 fresh", "chat b1 fresh", "chat a3 fresh",
        "h3.age-heading age-old: Updated old", "chat a1 old", "chat g1 old",
    ]);
    assert.deepEqual(drawnList({ projectList: [], sort: "title" }).lines,
        ["chat a3 fresh", "chat b1 fresh", "chat g1 old", "chat a1 old", "chat n1 fresh", "chat a2 fresh"]);
});

test("with the filter on one project the list is that project's chats and no row", () => {
    assert.deepEqual(drawnList({ filter: "A" }).lines, [
        "h3.age-heading age-fresh: Updated fresh", "chat a2 fresh", "chat a3 fresh",
        "h3.age-heading age-old: Updated old", "chat a1 old",
    ]);
});

// The list is built again each time it is drawn, so the row that had the keyboard focus would lose it.
test("a row that has the keyboard focus keeps it when the list is drawn again", () => {
    const row = (projectId) => { const button = fakeElement("button"); button.className = "project-toggle"; button.dataset.projectId = projectId; return button; };
    assert.deepEqual(drawnList({ focusOn: row("B") }).refocused, ["B"]);
    const elsewhere = fakeElement("textarea");
    assert.deepEqual(drawnList({ focusOn: elsewhere }).refocused, [], "the focus is left alone when it is not on a row");
    assert.deepEqual(drawnList({ focusOn: null }).refocused, []);
    assert.deepEqual(drawnList({ focusOn: row("B"), renaming: true }).refocused, [], "a rename in progress keeps the list as it is");
    // The row is found again by its project, and nothing is focused when that project left the list.
    const built = ["A", "B"].map(row);
    const focusedIds = [];
    built.forEach((button) => { button.focus = (options) => focusedIds.push([button.dataset.projectId, { ...options }]); });
    const context = run(["focusProjectRow"], { convoList: { querySelectorAll: (selector) => (selector === ".project-toggle" ? built : []) } });
    context.focusProjectRow("B");
    context.focusProjectRow("gone");
    assert.deepEqual(focusedIds, [["B", { preventScroll: true }]], "taking the focus back never scrolls the list");
});

test("the compact view is still set on the list", () => {
    assert.equal(drawnList({ density: "compact" }).convoList.classList.contains("compact"), true);
    assert.equal(drawnList().convoList.classList.contains("compact"), false);
});

// ---- DLQ-57: the focus on a chat row ----

// The real row builder. Nothing is pressed here, so the actions need no stand-ins.
function chatRow(cid) {
    const context = run(["uiElement", "plainPreview", "conversationRow"], {
        document: { createElement: fakeElement }, unreadConversations: new Set(),
        state: { sessionId: null, streaming: false, streamingConversationId: null, renaming: false },
        setLucideIcon: (element, icon) => { element.icon = icon; },
    });
    return context.conversationRow(cid, chats()[cid], { band: "fresh", text: "1h" });
}

test("a chat row names its chat, and each action in it names itself", () => {
    const row = chatRow("a1");
    assert.ok(row.classList.contains("convo-item"));
    assert.equal(row.dataset.conversationId, "a1");
    assert.deepEqual(part(row, "convo-actions").children.map((button) => button.dataset.action), ["rename", "clear", "delete", "export"]);
});

// A stand-in for an element of a drawn row: the row itself, or something inside it.
const drawnChatRow = (cid) => { const row = fakeElement("div"); row.className = "convo-item"; row.dataset.conversationId = cid; row.closest = (selector) => (selector === ".convo-item" ? row : null); return row; };
const insideRow = (row, tag, action) => { const element = fakeElement(tag); if (action) element.dataset.action = action; element.closest = (selector) => (selector === ".convo-item" ? row : null); return element; };

test("the focus is read as a chat row, or as an action inside one", () => {
    const { focusedChatRow } = run(["focusedChatRow"]);
    const row = drawnChatRow("a1");
    assert.deepEqual(local(focusedChatRow(row)), { conversationId: "a1", action: null });
    assert.deepEqual(local(focusedChatRow(insideRow(row, "button", "delete"))), { conversationId: "a1", action: "delete" });
    assert.deepEqual(local(focusedChatRow(insideRow(row, "input"))), { conversationId: "a1", action: null }, "the rename box gives the focus back to its row");
    const outside = fakeElement("button");
    outside.closest = () => null;
    assert.equal(focusedChatRow(outside), null);
    assert.equal(focusedChatRow(fakeElement("textarea")), null);
    assert.equal(focusedChatRow(null), null);
});

test("the focus goes back to the chat row, then to the action inside it, and never scrolls the list", () => {
    const taken = [];
    const built = ["a1", "b1"].map((cid) => {
        const actions = ["rename", "clear", "delete", "export"].map((action) => ({ dataset: { action }, focus: (options) => taken.push([cid, action, { ...options }]) }));
        return { dataset: { conversationId: cid }, focus: (options) => taken.push([cid, "row", { ...options }]), querySelectorAll: (selector) => (selector === ".action-icon" ? actions : []) };
    });
    const { focusChatRow } = run(["focusChatRow"], { convoList: { querySelectorAll: (selector) => (selector === ".convo-item" ? built : []) } });
    const quiet = { preventScroll: true };
    focusChatRow({ conversationId: "b1", action: null });
    assert.deepEqual(taken.splice(0), [["b1", "row", quiet]]);
    // The actions of a row show only while the row holds the focus, so the row takes it first.
    focusChatRow({ conversationId: "a1", action: "export" });
    assert.deepEqual(taken.splice(0), [["a1", "row", quiet], ["a1", "export", quiet]]);
    focusChatRow({ conversationId: "a1", action: "gone" });
    assert.deepEqual(taken.splice(0), [["a1", "row", quiet]], "an action the row no longer has leaves the focus on the row");
    focusChatRow({ conversationId: "gone", action: null });
    assert.deepEqual(taken, [], "nothing is focused when the chat left the list");
});

// The real list function, drawn with nothing in it: only what it does with the focus is looked at.
function redrawn(focusOn, { renaming = false } = {}) {
    const toProject = [];
    const toChat = [];
    const context = run(["focusedChatRow", "renderConversationList"], {
        document: { activeElement: focusOn }, convoList: fakeElement("div"), state: { renaming },
        convoDensity: "detailed", convoSort: "recent", convoProjectFilter: "", projects: [], CONVO_SORTS: {},
        getSortedConversations: () => [], conversationListLayout: () => ({ rows: [], loose: [] }),
        focusProjectRow: (projectId) => toProject.push(projectId),
        focusChatRow: (place) => toChat.push(local(place)),
    });
    context.renderConversationList();
    return { toProject, toChat };
}

test("a chat row that has the focus, or an action inside it, has it again when the list is drawn again", () => {
    assert.deepEqual(redrawn(drawnChatRow("n1")), { toProject: [], toChat: [{ conversationId: "n1", action: null }] });
    assert.deepEqual(redrawn(insideRow(drawnChatRow("a2"), "button", "clear")), { toProject: [], toChat: [{ conversationId: "a2", action: "clear" }] });
    assert.deepEqual(redrawn(drawnChatRow("n1"), { renaming: true }), { toProject: [], toChat: [] }, "a rename in progress keeps the list as it is");
    // A project row still goes back by its project, and the focus is left alone anywhere else.
    const projectButton = fakeElement("button");
    projectButton.className = "project-toggle";
    projectButton.dataset.projectId = "B";
    assert.deepEqual(redrawn(projectButton), { toProject: ["B"], toChat: [] });
    assert.deepEqual(redrawn(fakeElement("textarea")), { toProject: [], toChat: [] });
    assert.deepEqual(redrawn(null), { toProject: [], toChat: [] });
});

// ---- Chats deleted in another window (DLQ-127) and presses the router did not carry out ----

function listCheck(answer, more = {}) {
    let draws = 0;
    const state = { sessionId: "n1", streamingConversationId: null, conversations: chats(), ...more };
    const context = run(["dropDeletedConversations"], {
        state, listCheck: null, document: { hidden: false }, routerEndpoint: (path) => path, authHeaders: () => ({}),
        console: { error() {} }, renderConversationList: () => { draws += 1; }, fetch: () => answer(state),
    });
    return { state, context, draws: () => draws };
}
const listed = (...kept) => async () => ({ ok: true, json: async () => kept.map((cid) => ({ conversation_id: cid })) });

test("a chat another window deleted leaves the list, the open chat and one with a reply stay", async () => {
    const page = listCheck(listed("a1", "a3", "g1"), { streamingConversationId: "b1" });
    await page.context.dropDeletedConversations();
    assert.deepEqual(Object.keys(page.state.conversations), ["a1", "a3", "b1", "n1", "g1"], "a2 is gone");
    assert.equal(page.draws(), 1);
});

test("a chat made while the list was read stays", async () => {
    const page = listCheck(async (state) => {
        state.conversations.fresh = { title: "Fresh" };
        return listed(...Object.keys(chats()))();
    });
    await page.context.dropDeletedConversations();
    assert.ok(page.state.conversations.fresh);
    assert.equal(page.draws(), 0, "nothing changed, so nothing is drawn");
});

test("a list that cannot be read changes nothing, and the next look asks again", async () => {
    for (const answer of [async () => ({ ok: false }), async () => { throw new Error("offline"); }]) {
        const page = listCheck(answer);
        await page.context.dropDeletedConversations();
        assert.deepEqual(local(page.state.conversations), local(chats()));
        assert.equal(page.context.listCheck, null);
    }
});

test("a delete or a clear the router did not carry out leaves the chat as it was and says so", async () => {
    const notes = [], waits = [];
    const state = { sessionId: "a1", conversations: chats() };
    state.conversations.a1.messages = [{ role: "user", content: "hello" }];
    const context = run(["deleteConversation", "clearConversation"], {
        state, confirm: () => true, console: { log() {}, error() {} }, setTimeout: (work) => waits.push(work()),
        deleteConversationFromBackend: async () => false, clearConversationOnBackend: async () => false,
        notifyConsole: (text, options) => notes.push([text, options.failure]),
    });
    const element = { style: {} };
    await context.deleteConversation("a2", element);
    await Promise.all(waits);
    await context.clearConversation("a1");
    assert.ok(state.conversations.a2);
    assert.equal(element.style.opacity, "1");
    assert.equal(state.conversations.a1.messages.length, 1);
    assert.deepEqual(notes, [["Failed to delete conversation", true], ["Failed to clear conversation", true]]);
});
