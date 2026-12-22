// DLQ-20: the palette filters commands by every typed word, and the console views are addressable.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/command-palette.js", import.meta.url), "utf8");
const context = {};
vm.createContext(context);
vm.runInContext(`${source}\nglobalThis.paletteMatches = paletteMatches; globalThis.viewFromHash = viewFromHash;`, context);
const labels = (list) => [...list].map((command) => command.label);
const commands = [
    { label: "Go to Chat", keywords: "view" }, { label: "Go to Cluster", keywords: "view" },
    { label: "New chat", keywords: "conversation" }, { label: "Use node Walter", keywords: "node runtime walter online" },
    { label: "Open project Show Ops", keywords: "project" },
];

test("an empty query lists every command in order", () => {
    assert.deepEqual(labels(context.paletteMatches(commands, "")), labels(commands));
});

test("every word must match the label or keywords, and label prefixes rank first", () => {
    assert.deepEqual(labels(context.paletteMatches(commands, "chat")), ["Go to Chat", "New chat"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "new")), ["New chat"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "walter online")), ["Use node Walter"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "CLUSTER")), ["Go to Cluster"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "zebra")), []);
});

test("only the console views come from a hash", () => {
    for (const view of ["chat", "projects", "cluster", "live", "settings"]) assert.equal(context.viewFromHash(`#${view}`), view);
    for (const other of ["", "#", "#admin", "#constructor", "#__proto__", "cluster"]) {
        assert.equal(context.viewFromHash(other), other === "cluster" ? "cluster" : null);
    }
});

test("the palette builds its rows with DOM text only", () => {
    assert.doesNotMatch(source, /innerHTML|insertAdjacentHTML|outerHTML/);
});
