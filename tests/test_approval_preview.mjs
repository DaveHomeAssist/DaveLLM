import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

// A minimal DOM: elements record text and children. There is no innerHTML, so
// any attempt to render markup would throw instead of passing silently.
class FakeElement {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.children = [];
        this.textContent = "";
        this.className = "";
    }
    appendChild(child) { this.children.push(child); return child; }
    append(...children) { this.children.push(...children); }
}

function loadPreview() {
    const source = appSource();
    const start = source.indexOf("function approvalPreview(pending) {");
    const end = source.indexOf("\nfunction renderToolRun(run)", start);
    assert.ok(start >= 0 && end > start);
    const context = { document: { createElement: (tag) => new FakeElement(tag) } };
    vm.createContext(context);
    vm.runInContext(`${source.slice(start, end)}\nglobalThis.approvalPreview = approvalPreview;`, context);
    return context.approvalPreview;
}

const summary = (element) => element.children.map((child) => [child.tagName, child.className, child.textContent]);

test("a pending file.edit shows the path, count, and exact before and after text", () => {
    const approvalPreview = loadPreview();
    const hostile = "<img src=x onerror=alert(1)>\n</pre><script>alert(2)</script>";
    const preview = approvalPreview({
        tool_name: "file.edit",
        arguments: { path: "notes/plan.md", old_text: hostile, new_text: "status: final\n", expected_count: 3 },
    });
    assert.deepEqual(summary(preview), [
        ["P", "edit-preview-target", "Edit notes/plan.md · replaces 3 occurrences"],
        ["H5", "", "Before"],
        ["PRE", "edit-preview-before", hostile],
        ["H5", "", "After"],
        ["PRE", "edit-preview-after", "status: final\n"],
    ]);
    assert.equal(preview.className, "edit-preview");
    assert.ok(preview.children.every((child) => child.children.length === 0));
});

test("the default count reads as one occurrence and an empty replacement reads as a deletion", () => {
    const approvalPreview = loadPreview();
    const preview = approvalPreview({
        tool_name: "file.edit", arguments: { path: "a.txt", old_text: "remove me", new_text: "" },
    });
    assert.deepEqual(summary(preview), [
        ["P", "edit-preview-target", "Edit a.txt · replaces 1 occurrence"],
        ["H5", "", "Before"],
        ["PRE", "edit-preview-before", "remove me"],
        ["H5", "", "After"],
        ["P", "edit-preview-empty", "Nothing: the text above is deleted."],
    ]);
});

test("other tools and malformed edit arguments keep the plain argument view", () => {
    const approvalPreview = loadPreview();
    for (const name of ["file.write", "file.append"]) {
        const preview = approvalPreview({ tool_name: name, arguments: { path: "a", content: "<b>text</b>" } });
        assert.match(preview.children[0].textContent, name === "file.write" ? /replace a/ : /Append to a/);
        assert.equal(preview.children[2].textContent, "<b>text</b>");
    }
    assert.equal(approvalPreview({ tool_name: "file.edit", arguments: { path: "a", old_text: 1, new_text: "b" } }), null);
    assert.equal(approvalPreview({ tool_name: "file.edit", arguments: { old_text: "a", new_text: "b" } }), null);
    assert.equal(approvalPreview({ tool_name: "file.edit" }), null);
});

test("a pending notion.page.append lists the page and every block as text", () => {
    const approvalPreview = loadPreview();
    const hostile = "<img src=x onerror=alert(1)>";
    const preview = approvalPreview({
        tool_name: "notion.page.append",
        arguments: {
            page: "adapter-test",
            blocks: [
                { type: "heading_2", text: "Findings" },
                { type: "to_do", text: hostile, checked: true },
                { type: "to_do", text: "Open item" },
                { type: "paragraph", text: "" },
            ],
        },
    });
    assert.equal(preview.className, "edit-preview");
    assert.deepEqual(summary(preview), [
        ["P", "edit-preview-target", "Append to Notion page adapter-test · 4 blocks at the end"],
        ["OL", "edit-preview-blocks", ""],
    ]);
    assert.deepEqual(preview.children[1].children.map((item) => [item.tagName, item.textContent]), [
        ["LI", "Heading 2: Findings"],
        ["LI", `To-do [x]: ${hostile}`],
        ["LI", "To-do [ ]: Open item"],
        ["LI", "Paragraph: (empty)"],
    ]);
    assert.ok(preview.children[1].children.every((item) => item.children.length === 0));
});

test("a pending notion.block.update shows the block, the text before and after, and the to-do change", () => {
    const approvalPreview = loadPreview();
    const preview = approvalPreview({
        tool_name: "notion.block.update",
        arguments: { page: "adapter-test", block: "b3", old_text: "</pre><b>x</b>", new_text: "", checked: true },
    });
    assert.deepEqual(summary(preview), [
        ["P", "edit-preview-target", "Edit Notion page adapter-test · block b3"],
        ["H5", "", "Before"],
        ["PRE", "edit-preview-before", "</pre><b>x</b>"],
        ["H5", "", "After"],
        ["P", "edit-preview-empty", "Nothing: the text above is deleted."],
        ["P", "edit-preview-checked", "Mark the to-do as done."],
    ]);
    const unchecked = approvalPreview({
        tool_name: "notion.block.update",
        arguments: { page: "adapter-test", block: "b4", checked: false, block_text: "<i>Ship v1</i>" },
    });
    assert.deepEqual(summary(unchecked), [
        ["P", "edit-preview-target", "Edit Notion page adapter-test · block b4"],
        ["P", "edit-preview-checked", "Mark this to-do as not done:"],
        ["PRE", "edit-preview-todo", "<i>Ship v1</i>"],
    ]);
});

test("malformed Notion arguments keep the plain argument view", () => {
    const approvalPreview = loadPreview();
    for (const args of [
        {}, { page: "p" }, { page: "p", blocks: [] }, { page: "p", blocks: [{ type: "image", text: "x" }] },
        { page: "p", blocks: [{ type: "paragraph" }] }, { page: "p", blocks: [null] },
        { page: "p", blocks: [{ type: "toString", text: "x" }] },
    ]) {
        assert.equal(approvalPreview({ tool_name: "notion.page.append", arguments: args }), null);
    }
    for (const args of [
        {}, { page: "p", block: "b1" }, { page: "p", block: "b1", old_text: "a" },
        { page: 1, block: "b1", checked: true }, { page: "p", block: "b1", checked: "yes" },
    ]) {
        assert.equal(approvalPreview({ tool_name: "notion.block.update", arguments: args }), null);
    }
});

function loadContextPreview() {
    const source = appSource();
    const start = source.indexOf("function approvalPreview(pending) {");
    const end = source.indexOf("\nfunction renderToolRun(run)", start);
    const context = { document: { createElement: (tag) => new FakeElement(tag) } };
    vm.createContext(context);
    vm.runInContext(`${source.slice(start, end)}\nglobalThis.notionContextPreview = notionContextPreview;`, context);
    return context.notionContextPreview;
}

test("the server's whole-block context renders as text, and a refusal warns before approval", () => {
    const notionContextPreview = loadContextPreview();
    const hostile = "<b onclick=x>Status: draft</b>";
    const context = notionContextPreview({ page: "adapter-test", block: "b1", type: "paragraph",
        before: hostile, after: "Status: final", formatted: true });
    assert.deepEqual(summary(context), [
        ["H5", "", "Whole block now"],
        ["PRE", "edit-preview-context", hostile],
        ["H5", "", "Whole block after"],
        ["PRE", "edit-preview-context", "Status: final"],
        ["P", "edit-preview-note", "Its formatting, links, and mentions are kept."],
    ]);
    const refused = notionContextPreview({ refused: "Unknown block ref b7; refs come from notion.page.read in this run" });
    assert.deepEqual(summary(refused), [
        ["P", "edit-preview-refused", "This call will be refused, so approving it writes nothing: Unknown block ref b7; refs come from notion.page.read in this run"],
    ]);
    assert.equal(notionContextPreview(null), null);
});

function loadQueued() {
    const source = appSource();
    const start = source.indexOf("function queuedEdits(snapshot) {");
    const end = source.indexOf("\nfunction renderToolRun(run)", start);
    assert.ok(start >= 0 && end > start);
    const context = { document: { createElement: (tag) => new FakeElement(tag) } };
    vm.createContext(context);
    vm.runInContext(`${source.slice(start, end)}\nglobalThis.queuedEdits = queuedEdits; globalThis.queuedEditsView = queuedEditsView;`, context);
    return context;
}

test("DLQ-23: file.edit calls waiting behind the pending one are listed for review, with no decision buttons", () => {
    const { queuedEdits, queuedEditsView } = loadQueued();
    const hostile = "<img src=x onerror=alert(1)>";
    // DLQ-49: a paused run keeps the calls behind the pending one on that pending call.
    const snapshot = { queued_calls: [], pending_call: { call_id: "c1", tool_name: "file.edit", remaining_calls: [
        { call_id: "c2", name: "file.edit", arguments: { path: "a.md", old_text: hostile, new_text: "b", expected_count: 1 } },
        { call_id: "c3", name: "file.read", arguments: { path: "a.md" } },
        { call_id: "c4", name: "file.edit", arguments: { path: "b.md", old_text: "x", new_text: "y", expected_count: 1 } },
        null, { call_id: "c5", name: "file.edit", arguments: "not an object" },
    ] } };
    const upcoming = queuedEdits(snapshot);
    assert.deepEqual(JSON.parse(JSON.stringify(upcoming)).map((call) => call.call_id), ["c2", "c4"]);
    assert.deepEqual([...queuedEdits({})], []);
    assert.deepEqual([...queuedEdits(null)], []);
    assert.deepEqual([...queuedEdits({ pending_call: null })], []);
    assert.deepEqual([...queuedEdits({ pending_call: { remaining_calls: "not a list" } })], []);
    const view = queuedEditsView(upcoming);
    assert.equal(view.tagName, "DETAILS");
    assert.equal(view.children[0].textContent, "2 more edits next in this step");
    assert.match(view.children[1].textContent, /Each one still asks for its own approval/);
    const flat = JSON.stringify(view);
    assert.doesNotMatch(flat, /BUTTON/);
    assert.ok(flat.includes(JSON.stringify(hostile).slice(1, -1)), "hostile text is carried as text");
});

test("DLQ-49: the waiting edit is listed from the paused run exactly as the router reports it", () => {
    const { queuedEdits, queuedEditsView } = loadQueued();
    // The same fixture tests/test_queued_edit_review.py holds the router to.
    const paused = JSON.parse(readFileSync(new URL("./fixtures/davellm/approval_pause_two_edits.json", import.meta.url), "utf8"));
    assert.equal(paused.status, "approval_required");
    assert.deepEqual(paused.queued_calls, [], "a paused run lists nothing outside its pending call");
    const upcoming = queuedEdits(paused);
    assert.deepEqual(JSON.parse(JSON.stringify(upcoming)), [{
        call_id: "call_second", tool_name: "file.edit",
        arguments: { new_text: "GAMMA", old_text: "gamma", path: "notes.txt" },
    }]);
    assert.equal(queuedEditsView(upcoming).children[0].textContent, "1 more edit next in this step");
});
