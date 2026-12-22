// DLQ-22: the residency line under the model picker says what the node reported, and nothing it did not.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/app.js", import.meta.url), "utf8");
const start = source.search(/^function modelLoadLabel\(/m);
assert.ok(start >= 0, "modelLoadLabel is defined");
const context = {};
vm.createContext(context);
vm.runInContext(`${source.slice(start, source.indexOf("\n}\n", start) + 2)}\nglobalThis.modelLoadLabel = modelLoadLabel;`, context);

test("loaded states read plainly", () => {
    assert.equal(context.modelLoadLabel({ loaded: true }), "Already loaded");
    assert.equal(context.modelLoadLabel({ loaded: true, warmed: true }), "Loaded and ready");
    assert.equal(context.modelLoadLabel({ loaded: false, warmed: true }), "Not loaded yet");
    assert.equal(context.modelLoadLabel({ loaded: null, warmed: true }), "Load requested");
});

test("errors show their message and unknown states show nothing", () => {
    assert.equal(context.modelLoadLabel({ error: "The node could not load that model" }), "The node could not load that model");
    assert.equal(context.modelLoadLabel({ loaded: null }), "");
    assert.equal(context.modelLoadLabel(null), "");
});

test("the button and state line exist and the line is announced", () => {
    const html = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
    assert.match(html, /id="warmModelBtn"[^>]*type="button"/);
    assert.match(html, /id="modelLoadState"[^>]*aria-live="polite"/);
});
