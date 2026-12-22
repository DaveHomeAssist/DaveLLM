// DLQ-36: the interface review fixes. Each test runs the app's own functions, cut from the bundle.
import assert from "node:assert/strict";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource();

// The source of one top-level function of the bundle.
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
        document: { getElementById: () => ({ querySelector: () => form }) },
        chooseDialog: async () => "create",
        FormData: class { constructor(target) { this.target = target; } get(key) { return this.target.values[key]; } },
        fetch: async (_url, init) => { sent.push(init); return { ok: true, json: async () => ({}) }; },
    });
    await context.createProjectFlow();
    assert.deepEqual(sent, []);
});
