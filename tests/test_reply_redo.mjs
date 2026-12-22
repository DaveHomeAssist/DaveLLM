// DLQ-07: Regenerate and Continue are offered only on the last reply, and Continue only when it is incomplete.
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
const context = {};
vm.createContext(context);
vm.runInContext(`${extract("redoActions")}\nglobalThis.redoActions = redoActions;`, context);

const asked = { role: "user", content: "q" };
const reply = { role: "assistant", content: "a" };

test("the last reply offers Regenerate, and Continue when it is incomplete", () => {
    assert.deepEqual([...context.redoActions([asked, reply], 1, false)], ["regenerate"]);
    const partial = { ...reply, incomplete: true };
    assert.deepEqual([...context.redoActions([asked, partial], 1, false)], ["regenerate", "continue"]);
    const image = { role: "assistant", type: "image_ref", image_id: "x", content: "[image]" };
    assert.deepEqual([...context.redoActions([asked, reply, image], 1, false)], ["regenerate"]);
});

test("earlier replies, images, streaming and system notes offer nothing", () => {
    assert.deepEqual([...context.redoActions([asked, reply, asked, reply], 1, false)], []);
    assert.deepEqual([...context.redoActions([asked, reply], 1, true)], []);
    assert.deepEqual([...context.redoActions([asked, { ...reply, isStreaming: true }], 1, false)], []);
    const image = { role: "assistant", type: "image_ref", image_id: "x", content: "[image]" };
    assert.deepEqual([...context.redoActions([asked, image], 1, false)], []);
    assert.deepEqual([...context.redoActions([asked, { role: "system", content: "note" }], 1, false)], []);
});

test("redo uses the reply's own model while its node still lists it, else the selection", () => {
    vm.runInContext(`${extract("chooseRedoTarget")}\nglobalThis.chooseRedoTarget = chooseRedoTarget;`, context);
    const nodes = [{ id: "walter" }, { id: "dominic" }];
    const selected = { node_id: "dominic", model: "small:3b" };
    const origin = { node_id: "walter", model: "big:35b" };
    const pick = (o, listed) => ({ ...context.chooseRedoTarget(o, nodes, listed, selected) });
    assert.deepEqual(pick(origin, ["big:35b", "x"]), { node_id: "walter", model: "big:35b", original: true });
    assert.deepEqual(pick(origin, ["x"]), { node_id: "dominic", model: "small:3b", original: false });
    assert.deepEqual(pick(origin, null), { node_id: "dominic", model: "small:3b", original: false });
    assert.deepEqual(pick({ node_id: "gone", model: "big:35b" }, ["big:35b"]), { node_id: "dominic", model: "small:3b", original: false });
    assert.deepEqual(pick(undefined, ["big:35b"]), { node_id: "dominic", model: "small:3b", original: false });
});
