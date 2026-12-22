// DLQ-19: Edit is offered on your own past messages only, never on images or while a reply streams.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/app.js", import.meta.url), "utf8");
const start = source.search(/^function canEditMessage\(/m);
assert.ok(start >= 0, "canEditMessage is defined");
const context = {};
vm.createContext(context);
vm.runInContext(`${source.slice(start, source.indexOf("\n}\n", start) + 2)}\nglobalThis.canEditMessage = canEditMessage;`, context);

test("user messages with text can be edited", () => {
    assert.equal(context.canEditMessage({ role: "user", content: "Name three lights" }, false), true);
});

test("replies, images, empty text, streaming and missing messages cannot", () => {
    assert.equal(context.canEditMessage({ role: "assistant", content: "a" }, false), false);
    assert.equal(context.canEditMessage({ role: "user", type: "image_ref", content: "[image]" }, false), false);
    assert.equal(context.canEditMessage({ role: "user", content: "   " }, false), false);
    assert.equal(context.canEditMessage({ role: "user", content: "q" }, true), false);
    assert.equal(context.canEditMessage({ role: "user", content: "q", isStreaming: true }, false), false);
    assert.equal(context.canEditMessage(undefined, false), false);
});

test("editing forks through the router and never rewrites the open chat", () => {
    const body = source.slice(source.search(/^async function editAndResend\(/m));
    const fn = body.slice(0, body.indexOf("\n}\n"));
    assert.match(fn, /\/fork`/);
    assert.doesNotMatch(fn, /convo\.messages\s*=|messages\.splice|\/clear/);
});
