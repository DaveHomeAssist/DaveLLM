// DLQ-37: four controls that did nothing were removed. What they kept in this browser is cleared at startup.
import assert from "node:assert/strict";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource();

// The source of one top-level function of the app.
function fn(name) {
    const start = source.search(new RegExp(`^(async )?function ${name}\\(`, "m"));
    assert.ok(start >= 0, `${name} is defined`);
    return source.slice(start, source.indexOf("\n}\n", start) + 2);
}

// The source of one top-level constant of the app that fits on a line.
function constant(name) {
    const match = source.match(new RegExp(`^const ${name} = .*;$`, "m"));
    assert.ok(match, `${name} is defined`);
    return match[0];
}

function startupCleanup(localStorage) {
    const context = vm.createContext({ localStorage });
    vm.runInContext(`${constant("RETIRED_STORAGE_KEYS")}\n${fn("purgeRetiredSettings")}`, context);
    return context;
}

test("startup clears what the removed controls kept in this browser and leaves every other setting", () => {
    const stored = new Map([
        ["dave_route_max_cost", "0.02"],
        ["dave_route_min_quality", "0.9"],
        ["dave_routing_stats", '{"decisions":[],"totalTokens":12,"totalMessages":3}'],
        ["dave_theme", "dark"],
        ["dave_project_id", "p1"],
        ["dave_node_auto", "1"],
        ["dave_thinking_by_model", "{}"],
        ["davellm.toolMode", "auto"],
    ]);
    startupCleanup({ removeItem: (key) => stored.delete(key) }).purgeRetiredSettings();
    assert.deepEqual([...stored.keys()].sort(), ["dave_node_auto", "dave_project_id", "dave_theme", "dave_thinking_by_model", "davellm.toolMode"]);
});

test("a browser that refuses storage does not stop startup", () => {
    const context = startupCleanup({ removeItem() { throw new Error("storage is off"); } });
    assert.doesNotThrow(() => context.purgeRetiredSettings());
});

test("the cleanup runs at startup, before the chats load", () => {
    const init = fn("init");
    const cleanup = init.indexOf("purgeRetiredSettings();");
    assert.ok(cleanup >= 0, "init calls the cleanup");
    assert.ok(cleanup < init.indexOf("await loadConversationsFromBackend();"));
});
