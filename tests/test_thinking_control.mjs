// DLQ-33: the Thinking control offers what the selected model lists, keeps the choice per model in this
// browser, and sends it as `think` only while the model still offers it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource();
const html = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");

function extract(name) {
    const start = source.search(new RegExp(`^(async )?function ${name}\\(`, "m"));
    assert.ok(start >= 0, `${name} is defined`);
    return source.slice(start, source.indexOf("\n}\n", start) + 2);
}

function declaration(name) {
    const found = source.match(new RegExp(`^(const|let) ${name} = .*;.*$`, "m"));
    assert.ok(found, `${name} is declared`);
    return found[0];
}

// The entries the router answers with, taken from its own route: tests/test_vision_capabilities.py holds
// `GET /nodes/{node_id}/models` to this file, so these tests read what the router sends and not a copy typed here.
const INVENTORY = JSON.parse(readFileSync(new URL("./fixtures/davellm/model_inventory.json", import.meta.url), "utf8")).models;
const listed = (id) => {
    const model = INVENTORY.find((entry) => entry.id === id);
    assert.ok(model, `${id} is in the inventory fixture`);
    return model;
};
// Named levels, a switch, the capability with no listed values, a model that does not think, and one the node did not describe.
const [GPT_OSS, QWEN, THINKER, LLAMA, FAILED] = ["gpt-oss:20b", "qwen3.5:4b", "thinker:8b", "llama3:latest", "flaky:latest"].map(listed);
const KEY = "dave_thinking_by_model";
const FUNCTIONS = ["modelIdLooksVisionCapable", "modelDetails", "normalizeModelMeta", "storeSetting", "thinkingValues",
    "thinkingLabel", "thinkingOptions", "thinkingSetting", "thinkingMark", "savedThinkingChoices", "chooseThinking",
    "thinkField", "getSelectedModelMeta", "renderThinkingControl", "chooseSelectedThinking", "chooseRedoTarget", "redoTarget"];

// One page: its storage, the two elements of the control, and the selected model.
function load({ stored, storage, selected = null, inventory = {} } = {}) {
    const store = new Map(stored === undefined ? [] : [[KEY, stored]]);
    const context = vm.createContext({
        store,
        localStorage: storage || { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) },
        state: { modelMeta: {}, selectedNode: "walter", nodes: [{ id: "walter" }, { id: "dominic" }] },
        modelSelect: { value: "" },
        thinkingRow: { hidden: true },
        thinkingSelect: { options: [], selectedIndex: 0, replaceChildren(...items) { this.options = items; } },
        document: { createElement: () => ({}) },
        strip: { updates: 0 },
        updateContextStrip() { context.strip.updates += 1; },
        routerEndpoint: (path) => path,
        authHeaders: () => ({}),
        // The router's inventory answer for one node, as `redoTarget` reads it.
        fetch: async (path) => {
            const node = decodeURIComponent(path.split("/")[2]);
            return Object.hasOwn(inventory, node)
                ? { ok: true, json: async () => ({ models: inventory[node], error: null }) }
                : { ok: false, json: async () => ({}) };
        },
    });
    vm.runInContext(`${declaration("THINKING_KEY")}\n${declaration("thinkingChoices")}\n${FUNCTIONS.map(extract).join("\n")}\n`
        + `Object.assign(globalThis, { ${FUNCTIONS.join(", ")} });`, context);
    if (selected) {
        const meta = context.normalizeModelMeta(selected);
        context.state.modelMeta[meta.id] = meta;
        context.modelSelect.value = meta.id;
    }
    return context;
}

const page = load();
const meta = (model) => page.normalizeModelMeta(model);
const options = (model) => JSON.parse(JSON.stringify(page.thinkingOptions(model && meta(model))));
const labels = (model) => options(model).map((option) => option.label);
const values = (model) => options(model).map((option) => option.value);

test("a model that lists thinking levels offers exactly those levels after Model default", () => {
    assert.deepEqual(values(GPT_OSS), [null, "low", "medium", "high"]);
    assert.deepEqual(labels(GPT_OSS), ["Model default (Medium)", "Low", "Medium", "High"]);
});

test("a model that lists a switch offers on and off, in the order the node listed them", () => {
    assert.deepEqual(values(QWEN), [null, false, true]);
    assert.deepEqual(labels(QWEN), ["Model default (On)", "Off", "On"]);
    // A default the node did not name is not guessed.
    assert.deepEqual(labels({ ...QWEN, thinking: { values: [true, false], default: null } }), ["Model default", "On", "Off"]);
});

test("a model known to think whose values the node did not list offers the plain switch", () => {
    assert.deepEqual(values(THINKER), [null, true, false]);
    assert.deepEqual(labels(THINKER), ["Model default", "On", "Off"]);
});

test("a model that does not think, or that the node did not describe, offers nothing", () => {
    for (const model of [LLAMA, FAILED, null]) assert.deepEqual(options(model), []);
    // One value leaves nothing to choose. Ollama lists only `false` for a model that cannot think.
    assert.deepEqual(options({ ...QWEN, thinking: { values: [false], default: false } }), []);
    assert.deepEqual(options({ ...QWEN, thinking: { values: [true], default: true } }), []);
    assert.deepEqual(options({ ...GPT_OSS, thinking: { values: ["low", "low"], default: "low" } }), []);
});

test("the choice is kept per model in this browser and sent as think for that model only", () => {
    const first = load();
    assert.equal(first.thinkField(first.normalizeModelMeta(GPT_OSS)), undefined);
    first.chooseThinking("gpt-oss:20b", "high");
    first.chooseThinking("qwen3.5:4b", false);
    assert.deepEqual(JSON.parse(first.store.get(KEY)), { "gpt-oss:20b": "high", "qwen3.5:4b": false });
    // A later page load reads the same choices.
    const later = load({ stored: first.store.get(KEY) });
    assert.equal(later.thinkField(later.normalizeModelMeta(GPT_OSS)), "high");
    // Off is a choice: it is sent, never dropped as if nothing were chosen.
    assert.equal(later.thinkField(later.normalizeModelMeta(QWEN)), false);
    assert.equal(later.thinkField(later.normalizeModelMeta(THINKER)), undefined);
    // Model default forgets the choice.
    later.chooseThinking("gpt-oss:20b", null);
    assert.equal(later.thinkField(later.normalizeModelMeta(GPT_OSS)), undefined);
    assert.deepEqual(JSON.parse(later.store.get(KEY)), { "qwen3.5:4b": false });
});

test("a saved choice the model no longer offers is not sent", () => {
    const send = (stored, model) => {
        const context = load({ stored: JSON.stringify(stored) });
        return context.thinkField(context.normalizeModelMeta(model));
    };
    assert.equal(send({ "gpt-oss:20b": "max" }, GPT_OSS), undefined);
    assert.equal(send({ "gpt-oss:20b": true }, GPT_OSS), undefined);
    // A switch is not the word for it: the router compares the type as well.
    assert.equal(send({ "qwen3.5:4b": "true" }, QWEN), undefined);
    assert.equal(send({ "qwen3.5:4b": true }, QWEN), true);
    // The same model on a node that lists no levels offers the switch only.
    assert.equal(send({ "thinker:8b": "high" }, THINKER), undefined);
    assert.equal(send({ "llama3:latest": true }, LLAMA), undefined);
    assert.equal(send({ "gpt-oss:20b": "high" }, null), undefined);
});

test("storage that cannot be read, or holds something else, means no choice", () => {
    for (const stored of ["not json", "[1,2]", '"high"', "null", '{"gpt-oss:20b":{"level":"high"}}', '{"gpt-oss:20b":3}', '{"gpt-oss:20b":""}']) {
        const context = load({ stored });
        assert.equal(context.thinkField(context.normalizeModelMeta(GPT_OSS)), undefined, stored);
        context.chooseThinking("gpt-oss:20b", "low");
        assert.equal(context.thinkField(context.normalizeModelMeta(GPT_OSS)), "low", stored);
    }
});

test("with storage blocked the choice still holds for this page", () => {
    const blocked = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
    const context = load({ storage: blocked });
    assert.equal(context.thinkField(context.normalizeModelMeta(QWEN)), undefined);
    context.chooseThinking("qwen3.5:4b", false);
    assert.equal(context.thinkField(context.normalizeModelMeta(QWEN)), false);
});

test("the control is hidden for a model with nothing to choose and lists the options otherwise", () => {
    const plain = load({ selected: LLAMA });
    plain.thinkingRow.hidden = false;
    plain.renderThinkingControl();
    assert.equal(plain.thinkingRow.hidden, true);
    assert.equal(plain.thinkingSelect.options.length, 0);

    const levels = load({ selected: GPT_OSS, stored: JSON.stringify({ "gpt-oss:20b": "high" }) });
    levels.renderThinkingControl();
    assert.equal(levels.thinkingRow.hidden, false);
    assert.deepEqual(levels.thinkingSelect.options.map((option) => option.textContent), ["Model default (Medium)", "Low", "Medium", "High"]);
    assert.deepEqual(levels.thinkingSelect.options.map((option) => option.selected), [false, false, false, true]);

    // No model selected: nothing to offer.
    const none = load();
    none.renderThinkingControl();
    assert.equal(none.thinkingRow.hidden, true);
});

test("choosing an option saves it for the selected model and refreshes the Model chip", () => {
    const context = load({ selected: QWEN });
    context.renderThinkingControl();
    context.thinkingSelect.selectedIndex = 1;  // Off
    context.chooseSelectedThinking();
    assert.deepEqual(JSON.parse(context.store.get(KEY)), { "qwen3.5:4b": false });
    assert.equal(context.thinkField(context.getSelectedModelMeta()), false);
    assert.equal(context.strip.updates, 1);
    context.thinkingSelect.selectedIndex = 0;  // Model default
    context.chooseSelectedThinking();
    assert.deepEqual(JSON.parse(context.store.get(KEY)), {});
    assert.equal(context.thinkField(context.getSelectedModelMeta()), undefined);
});

test("the Model chip names a choice other than the model default", () => {
    assert.equal(page.thinkingMark(null), "");
    assert.equal(page.thinkingMark(undefined), "");
    assert.equal(page.thinkingMark(false), "Thinking off");
    assert.equal(page.thinkingMark(true), "Thinking on");
    assert.equal(page.thinkingMark("high"), "Thinking high");
});

test("a redo carries the choice of the model that answers, which can differ from the selected model", async () => {
    // The reply came from gpt-oss on walter; the picker has since moved to qwen on dominic.
    const stored = JSON.stringify({ "gpt-oss:20b": "low", "qwen3.5:4b": false });
    const context = load({ selected: QWEN, stored, inventory: { walter: [GPT_OSS, LLAMA] } });
    context.state.selectedNode = "dominic";
    const original = await context.redoTarget({ origin: { node_id: "walter", model: "gpt-oss:20b" } });
    assert.deepEqual([original.node_id, original.model, original.original], ["walter", "gpt-oss:20b", true]);
    assert.equal(context.thinkField(original.meta), "low");
    // The origin node no longer lists the model, so the selection answers, with its own choice.
    const moved = await context.redoTarget({ origin: { node_id: "walter", model: "gone:1b" } });
    assert.deepEqual([moved.node_id, moved.model, moved.original], ["dominic", "qwen3.5:4b", false]);
    assert.equal(context.thinkField(moved.meta), false);
    // Ask again has no earlier reply: it uses the selection, as Send does.
    const asked = await context.redoTarget(null);
    assert.deepEqual([asked.node_id, asked.model, asked.original], ["dominic", "qwen3.5:4b", false]);
    assert.equal(context.thinkField(asked.meta), false);
    // An inventory that could not be read falls back the same way.
    const unread = await context.redoTarget({ origin: { node_id: "dominic", model: "gpt-oss:20b" } });
    assert.deepEqual([unread.model, unread.original], ["qwen3.5:4b", false]);
    assert.equal(context.thinkField(unread.meta), false);
});

// DLQ-58: a reply that used its whole output limit before any answer. The router's sentence names request
// fields for other clients (thinking, max_tokens), and the app sets no limit, so the reader is told of a
// step this page offers: the Thinking control, or nothing but the plain fact.
// The events are the ones the real route sends: tests/test_vision_thinking_budget.py holds it to this file.
const OUTPUT_LIMIT = JSON.parse(readFileSync(new URL("./fixtures/davellm/output_limit.json", import.meta.url), "utf8")).cases;
const limitEvent = (name) => {
    const event = OUTPUT_LIMIT[name].events.find((sent) => sent.error);
    assert.equal(event.reason, "output_limit", `${name} is an output limit event`);
    return event;
};
const PLAIN_LIMIT = "The reply reached its length limit before the model gave an answer.";
const lowered = (choice) => "The model used its whole reply length for thinking and gave no answer. "
    + `Press Model beside the message box, set Thinking to ${choice}, then try again.`;

// The words the reader gets for a stream's error event. `answered` is the inventory entry of the model
// that answered, and the Thinking control shows `selected`.
function readerText(event, answered, selected = answered) {
    const context = load({ selected });
    vm.runInContext(`${declaration("OUTPUT_LIMIT_REACHED")}\n${extract("streamErrorText")}\nglobalThis.streamErrorText = streamErrorText;`, context);
    return context.streamErrorText(event, answered && context.normalizeModelMeta(answered));
}

test("DLQ-58: a reply that used its whole limit for thinking names the Thinking setting to choose", () => {
    assert.equal(readerText(limitEvent("switch"), QWEN), lowered("Off"));
    assert.equal(readerText(limitEvent("plain_switch"), THINKER), lowered("Off"));
    // The levels are named as the control labels them, in the control's order.
    assert.equal(readerText(limitEvent("levels"), GPT_OSS), lowered("Low or Medium"));
});

test("DLQ-58: with no lower setting to choose the reader gets the plain fact", () => {
    for (const [name, model] of [["lowest", GPT_OSS], ["no_thinking", LLAMA], ["not_described", FAILED]]) {
        assert.equal(readerText(limitEvent(name), model), PLAIN_LIMIT, name);
    }
});

test("DLQ-58: the control is named only while it shows the model that answered and offers the setting", () => {
    // Regenerate asked the reply's own model while the picker shows another one, whose setting the control holds.
    assert.equal(readerText(limitEvent("switch"), QWEN, GPT_OSS), PLAIN_LIMIT);
    assert.equal(readerText(limitEvent("levels"), GPT_OSS, QWEN), PLAIN_LIMIT);
    // The model that answered is not known to this page.
    assert.equal(readerText(limitEvent("switch"), null, QWEN), PLAIN_LIMIT);
    // The router lists off for a model this page offers no switch for.
    assert.equal(readerText(limitEvent("switch"), LLAMA), PLAIN_LIMIT);
    // Of two lower levels the page names the one its control offers.
    const twoLevels = { ...GPT_OSS, thinking: { values: ["medium", "high"], default: "high" } };
    assert.equal(readerText(limitEvent("levels"), twoLevels), lowered("Medium"));
    // A value is matched with its type, as the router matches it: the name "false" is not the switch.
    assert.equal(readerText({ ...limitEvent("switch"), lower_thinking: ["false"] }, QWEN), PLAIN_LIMIT);
    // A list in the wrong shape offers nothing.
    assert.equal(readerText({ ...limitEvent("switch"), lower_thinking: "off" }, QWEN), PLAIN_LIMIT);
});

test("DLQ-58: the reader's words name no request field, and every other error is the router's own text", () => {
    for (const [name, stored] of Object.entries(OUTPUT_LIMIT)) {
        assert.match(limitEvent(name).error, /max_tokens/, "the router's sentence is for a client that sets the limit");
        assert.doesNotMatch(readerText(limitEvent(name), listed(stored.model)), /max_tokens|[Dd]isable thinking|Lower thinking/, name);
    }
    assert.equal(readerText({ error: "Node timed out", done: true }, QWEN), "Node timed out");
    // A reason this page does not know is shown as the router wrote it.
    assert.equal(readerText({ error: "Something else ended it", reason: "another_reason", done: true }, QWEN), "Something else ended it");
});

test("DLQ-58: both streams word their errors through the one function, for the model that answers", () => {
    // Send: the model the message went to, read before the request leaves.
    assert.match(source, /const answering = getSelectedModelMeta\(\);/);
    assert.match(source, /if \(data\.error\) throw new Error\(streamErrorText\(data, answering\)\);/);
    // Regenerate, Continue and Ask again: the model the redo asked.
    assert.match(source, /if \(data\.error\) \{ failure = streamErrorText\(data, target\.meta\); continue; \}/);
    // The page holds what the words point to: the Model chip opens the dialog with the Thinking control.
    assert.match(html, /<button id="contextModelBtn"[^>]*data-context-target="modelSelect"><span>Model<\/span>/);
    assert.match(html, /<label for="thinkingSelect">Thinking<\/label>/);
});

test("both chat requests send the field, and the page holds the control hidden until a model offers it", () => {
    assert.match(source, /think: thinkField\(getSelectedModelMeta\(\)\)/);
    assert.match(source, /think: thinkField\(target\.meta\)/);
    assert.match(html, /<div id="thinkingRow"[^>]* hidden>\s*<label for="thinkingSelect">Thinking<\/label>\s*<select id="thinkingSelect"[^>]*aria-describedby="thinkingHint"/);
    assert.match(html, /<small id="contextThinkingMarker" class="context-marker hidden"><\/small>/);
});
