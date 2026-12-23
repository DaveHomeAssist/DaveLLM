// DLQ-17: Auto node is off unless chosen, and the reply says which node Auto picked.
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
const statusStart = source.indexOf("const STREAM_STATUS_TEXT");
const statusTable = source.slice(statusStart, source.indexOf("};", statusStart) + 2);

function load(stored) {
    const store = new Map(stored ? [["dave_node_auto", stored]] : []);
    const context = {
        state: { nodes: [{ id: "walter", name: "Walter" }] },
        localStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
        store,
    };
    vm.createContext(context);
    vm.runInContext(`const NODE_AUTO_KEY = "dave_node_auto";\n${statusTable}\n${extract("nodeAutoEnabled")}\n${extract("setNodeAuto")}\n${extract("autoNodeNote")}\n${extract("streamStatusText")}\n`
        + "Object.assign(globalThis, { nodeAutoEnabled, setNodeAuto, streamStatusText });", context);
    return context;
}

test("Auto node is off by default and remembers an explicit choice", () => {
    const context = load();
    assert.equal(context.nodeAutoEnabled(), false);
    context.setNodeAuto(true);
    assert.equal(context.store.get("dave_node_auto"), "on");
    assert.equal(context.nodeAutoEnabled(), true);
    context.setNodeAuto(false);
    assert.equal(context.nodeAutoEnabled(), false);
});

test("the waiting status names the node Auto picked, by name when known", () => {
    const context = load("on");
    assert.equal(context.streamStatusText({ status: "waiting", node_id: "walter", model_loaded: true }),
        "Auto picked Walter. Reading your message…");
    assert.equal(context.streamStatusText({ status: "waiting", node_id: "gone" }).startsWith("Auto picked gone."), true);
    assert.equal(context.streamStatusText({ status: "waiting" }).startsWith("Auto"), false);
});

test("the stream body sends node_policy only when Auto is on", () => {
    assert.match(source, /node_policy: nodeAutoEnabled\(\) \? "auto" : undefined/);
});

// DLQ-38: the label says the order the router uses, so the words and pick_auto_node change together.
test("the Auto node label names the order: a node that answers, GPU before CPU, memory, fewer replies", () => {
    const page = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
    const label = page.match(/<label class="node-auto-row" title="([^"]*)"/);
    assert.ok(label, "the Auto node row carries its description");
    const words = label[1];
    assert.match(words, /^Off: replies always go to the node you picked\. On: /);
    const steps = ["answers", "a GPU node before a CPU node", "in memory", "fewer replies running"];
    const places = steps.map((step) => words.indexOf(step));
    assert.ok(places.every((place) => place >= 0), `every step is named: ${JSON.stringify(places)}`);
    assert.deepEqual(places, [...places].sort((a, b) => a - b), "in the order the router compares them");
    assert.match(words, /says which one it used\.$/);
    assert.doesNotMatch(words, /[\u2013\u2014]/);
});
