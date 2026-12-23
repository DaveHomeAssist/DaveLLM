// Backlog: "Fix vision capability detection for Ollama models" (frontend half).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource();

function extract(name) {
    const start = source.search(new RegExp(`^(async )?function ${name}\\(`, "m"));
    assert.ok(start >= 0, `${name} is defined`);
    const end = source.indexOf("\n}\n", start);
    return source.slice(start, end + 2);
}

const context = vm.createContext({});
vm.runInContext(["modelIdLooksVisionCapable", "modelDetails", "normalizeModelMeta", "contextSizeLabel",
    "modelAbilityMarks", "modelCapabilityMarks", "modelOptionLabel", "modelLacksTools"].map(extract).join("\n")
    + "\nObject.assign(globalThis, { normalizeModelMeta, contextSizeLabel, modelCapabilityMarks, modelOptionLabel, modelLacksTools });", context);
const plain = (value) => JSON.parse(JSON.stringify(value));
const meta = (model) => plain(context.normalizeModelMeta(model));
const marks = (model) => plain(context.modelCapabilityMarks(context.normalizeModelMeta(model)));
const option = (model) => context.modelOptionLabel(context.normalizeModelMeta(model));
// DLQ-31: what the router could not read is unknown, which every consumer can tell from "cannot".
const UNKNOWN = { capabilities: null, thinking: null, contextLength: null, quantization: null };
// The entries the router answers with, taken from its own route: tests/test_vision_capabilities.py holds
// `GET /nodes/{node_id}/models` to this file, so these tests read what the router sends and not a copy typed here.
const INVENTORY = JSON.parse(readFileSync(new URL("./fixtures/davellm/model_inventory.json", import.meta.url), "utf8")).models;
const listed = (id) => {
    const model = INVENTORY.find((entry) => entry.id === id);
    assert.ok(model, `${id} is in the inventory fixture`);
    return model;
};
const [GPT_OSS, QWEN, LLAMA, FAILED] = ["gpt-oss:20b", "qwen3.5:4b", "llama3:latest", "flaky:latest"].map(listed);

test("the router's Ollama capabilities win over the model name, both ways", () => {
    assert.deepEqual(meta({ id: "qwen3.5:4b", vision: true, capabilities_source: "ollama" }),
        { id: "qwen3.5:4b", vision: true, capabilitiesSource: "ollama", ...UNKNOWN });
    assert.deepEqual(meta({ id: "vision-helper:latest", vision: false, capabilities_source: "ollama" }),
        { id: "vision-helper:latest", vision: false, capabilitiesSource: "ollama", ...UNKNOWN });
});

test("without Ollama capabilities the name guess still applies and is labelled as a guess", () => {
    assert.deepEqual(meta({ id: "llava-vision:7b", vision: true, capabilities_source: "name" }),
        { id: "llava-vision:7b", vision: true, capabilitiesSource: "name", ...UNKNOWN });
    assert.deepEqual(meta("qwen2.5vl:7b"), { id: "qwen2.5vl:7b", vision: true, capabilitiesSource: "name", ...UNKNOWN });
    assert.deepEqual(meta({ id: "gemma3:27b", vision: false }),
        { id: "gemma3:27b", vision: false, capabilitiesSource: "name", ...UNKNOWN });
});

test("the model keeps what the router read from Ollama: abilities, thinking values, context size, quantization", () => {
    assert.deepEqual(meta(GPT_OSS), {
        id: "gpt-oss:20b", vision: false, capabilitiesSource: "ollama", capabilities: ["completion", "tools", "thinking"],
        thinking: { values: ["low", "medium", "high"], default: "medium" }, contextLength: 131072, quantization: "Q4_K_M",
    });
    assert.deepEqual(meta(FAILED), { id: "flaky:latest", vision: false, capabilitiesSource: "name", ...UNKNOWN });
    // Details of the wrong kind are dropped, so nothing downstream has to check them again.
    assert.deepEqual(meta({ ...GPT_OSS, capabilities: "tools", thinking: { values: "high" }, context_length: "131072", quantization: 4 }),
        { id: "gpt-oss:20b", vision: false, capabilitiesSource: "ollama", ...UNKNOWN });
    // A name guess never carries a capability list, whatever else the entry holds.
    assert.deepEqual(meta({ id: "plain:1b", capabilities_source: "name", capabilities: ["tools"] }),
        { id: "plain:1b", vision: false, capabilitiesSource: "name", ...UNKNOWN });
});

test("the marks name what a model can do, its largest context and its quantization", () => {
    assert.deepEqual(marks(QWEN), ["vision", "tools", "thinking", "up to 256K context", "Q4_K_M"]);
    assert.deepEqual(marks(GPT_OSS), ["tools", "thinking", "up to 128K context", "Q4_K_M"]);
    // Known and plain is its own answer, so it never reads like a missing one.
    assert.deepEqual(marks(LLAMA), ["chat only", "up to 8K context", "Q4_0"]);
    assert.deepEqual(marks({ ...LLAMA, context_length: null, quantization: null }), ["chat only"]);
});

test("a model the node did not describe reads unknown, never chat only", () => {
    assert.deepEqual(marks(FAILED), ["tools and thinking unknown"]);
    assert.deepEqual(marks("llava-vision:7b"), ["vision (guessed from the name)", "tools and thinking unknown"]);
    assert.deepEqual(marks(null), []);
});

test("DLQ-32: only a model Ollama described without tools reads as unable to call them", () => {
    const lacks = (model) => context.modelLacksTools(context.normalizeModelMeta(model));
    assert.equal(lacks(LLAMA), true);
    assert.equal(lacks(GPT_OSS), false);
    assert.equal(lacks(QWEN), false);
    // Unknown is not "cannot": a failed lookup, a name guess and no selection all stay able.
    assert.equal(lacks(FAILED), false);
    assert.equal(lacks("llava-vision:7b"), false);
    assert.equal(context.modelLacksTools(null), false);
    assert.equal(context.modelLacksTools(undefined), false);
});

test("context sizes read as the usual round names", () => {
    const label = (value) => context.contextSizeLabel(value);
    assert.equal(label(4096), "4K");
    assert.equal(label(8192), "8K");
    assert.equal(label(131072), "128K");
    assert.equal(label(1048576), "1M");
    assert.equal(label(2097152), "2M");
    assert.equal(label(1500000), "1.4M");
    assert.equal(label(512), "512");
    for (const bad of [0, -5, 1.5, "8192", null, undefined, NaN]) assert.equal(label(bad), "", String(bad));
});

test("the picker lists each model with the same ability marks, short enough for a dropdown", () => {
    assert.equal(option(QWEN), "qwen3.5:4b · vision, tools, thinking");
    assert.equal(option(GPT_OSS), "gpt-oss:20b · tools, thinking");
    assert.equal(option(LLAMA), "llama3:latest · chat only");
    assert.equal(option(FAILED), "flaky:latest · unknown");
    assert.equal(option("llava-vision:7b"), "llava-vision:7b · vision (guessed), unknown");
    // A long repository path keeps its last part, as before.
    assert.equal(option({ ...LLAMA, id: "hf.co/org/" + "m".repeat(60) }), `${"m".repeat(40)} · chat only`);
});

test("the picker and the Cluster view build their marks from the one helper", () => {
    const picker = readFileSync(new URL("../static/runtime-picker.js", import.meta.url), "utf8");
    const cluster = readFileSync(new URL("../static/console.js", import.meta.url), "utf8");
    assert.match(picker, /modelOptionLabel\(meta\)/);
    assert.match(picker, /modelCapabilityMarks\(/);
    assert.match(cluster, /modelCapabilityMarks\(model\)/);
    // The old marks are gone from both.
    assert.doesNotMatch(picker, /👁️/);
    assert.doesNotMatch(cluster, /· vision/);
});
