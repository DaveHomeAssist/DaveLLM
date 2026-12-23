// DLQ-11: a reply names the project context it used in a collapsed "Sources" row, built from text only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource();

function extract(name) {
    const start = source.search(new RegExp(`^function ${name}\\(`, "m"));
    assert.ok(start >= 0, `${name} is defined`);
    return source.slice(start, source.indexOf("\n}\n", start) + 2);
}

function element(tag) {
    return {
        tag, className: "", textContent: "", children: [], open: false,
        append(...nodes) { this.children.push(...nodes); },
        appendChild(node) { this.children.push(node); return node; },
        set innerHTML(_) { throw new Error("innerHTML is not allowed"); },
    };
}

const context = { document: { createElement: element } };
vm.createContext(context);
vm.runInContext(`${extract("replySourcesView")}\nglobalThis.replySourcesView = replySourcesView;`, context);

test("sources render collapsed, with names as text only", () => {
    const view = context.replySourcesView({
        brain_revision: 4, files: ["launch.md", "<img src=x onerror=alert(1)>"], artifacts: ["Run of show"],
    });
    assert.equal(view.tag, "details");
    assert.equal(view.open, false);
    assert.equal(view.className, "message-sources");
    assert.equal(view.children[0].tag, "summary");
    assert.equal(view.children[0].textContent, "Sources (4)");
    const items = view.children[1].children.map(li => li.textContent);
    assert.deepEqual(items, ["BRAIN revision 4", "File: launch.md", "File: <img src=x onerror=alert(1)>", "Artifact: Run of show"]);
});

test("no sources means no row", () => {
    assert.equal(context.replySourcesView(null), null);
    assert.equal(context.replySourcesView({ brain_revision: null, files: [], artifacts: [] }), null);
});

// SHOT-1. Seen on 2026-12-20: opening Sources on the last reply pushed its action row below the visible
// part of the chat, and Jump to latest did not show. The box below stands in for the message list; the
// real page is measured in tests/browser_console.cjs.
function chatBox({ scrollTop, autoScroll }) {
    const replies = [{ name: "older" }, { name: "last" }];
    const box = {
        clientHeight: 500, scrollHeight: 1000, scrollTop,
        querySelectorAll: (selector) => { assert.equal(selector, ".message-assistant"); return replies; },
    };
    const button = { shown: null, classList: { toggle: (name, on) => { assert.equal(name, "visible"); button.shown = on; } } };
    const chat = { responseBox: box, scrollBottomBtn: button, state: { autoScroll }, FOLLOW_THRESHOLD_PX: 40 };
    vm.createContext(chat);
    const names = ["distanceFromBottom", "updateScrollBottomButton", "followLatest", "sourcesToggled"];
    vm.runInContext(`${names.map(extract).join("\n")}\nglobalThis.sourcesToggled = sourcesToggled;`, chat);
    return { chat, box, button, older: replies[0], last: replies[1] };
}

test("SHOT-1: a reader at the end of the chat stays there when the last reply's Sources open", () => {
    const { chat, box, last } = chatBox({ scrollTop: 500, autoScroll: true });
    box.scrollHeight += 200;  // the open list
    chat.sourcesToggled(last);
    assert.equal(box.scrollTop, box.scrollHeight);
    assert.equal(chat.state.autoScroll, true);
});

test("SHOT-1: a reader who scrolled up is not moved, and Jump to latest says the end is out of view", () => {
    const { chat, box, button, last } = chatBox({ scrollTop: 300, autoScroll: false });
    box.scrollHeight += 200;
    chat.sourcesToggled(last);
    assert.equal(box.scrollTop, 300);
    assert.equal(button.shown, true);
});

test("SHOT-1: an older reply's Sources never move the reader, and closing them brings the end back", () => {
    const { chat, box, button, older } = chatBox({ scrollTop: 500, autoScroll: true });
    box.scrollHeight += 200;
    chat.sourcesToggled(older);
    assert.equal(box.scrollTop, 500);
    assert.equal(button.shown, true);
    assert.equal(chat.state.autoScroll, false, "the next redraw must not jump to the end either");
    box.scrollHeight -= 200;
    chat.sourcesToggled(older);
    assert.equal(button.shown, false);
    assert.equal(chat.state.autoScroll, true);
});
