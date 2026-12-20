// DLQ-11: a reply names the project context it used in a collapsed "Sources" row, built from text only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/app.js", import.meta.url), "utf8");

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
