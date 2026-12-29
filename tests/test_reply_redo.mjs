// DLQ-07: Regenerate and Continue are offered only on the last reply, and Continue only when it is incomplete.
// DLQ-24: a question left without a reply offers Ask again, which ends the way a first send does.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource();
function extract(name) {
    const start = source.search(new RegExp(`^(async )?function ${name}\\(`, "m"));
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

// ---------------------------------------------------------------------------
// DLQ-24: Ask again
// ---------------------------------------------------------------------------
test("a question left without a reply offers Ask again", () => {
    assert.deepEqual([...context.redoActions([asked], 0, false)], ["answer"]);
    assert.deepEqual([...context.redoActions([asked, reply, asked], 2, false)], ["answer"]);
    // An error note or an image record after the question is not a reply to it.
    assert.deepEqual([...context.redoActions([asked, { role: "error", content: "❌ Error: Node timed out" }], 0, false)], ["answer"]);
    const image = { role: "assistant", type: "image_ref", image_id: "x", content: "[image]" };
    assert.deepEqual([...context.redoActions([asked, image], 0, false)], ["answer"]);
});

test("Ask again is not offered while a reply streams, on an earlier or answered question, or on a tool run's question", () => {
    assert.deepEqual([...context.redoActions([asked], 0, true)], []);
    assert.deepEqual([...context.redoActions([asked, reply, asked], 0, false)], []);
    assert.deepEqual([...context.redoActions([asked, reply], 0, false)], []);
    assert.deepEqual([...context.redoActions([asked, { ...reply, isStreaming: true }], 0, false)], []);
    // A question that started a tool run recovers through that run's own actions.
    assert.deepEqual([...context.redoActions([asked], 0, false, true)], []);
});

test("Ask again is not offered on a message the router never accepted", () => {
    // The router holds no such question, so asking it again could only fail.
    // L17: one it refused, or never received, can only be sent again; `answer` needs the router's copy.
    assert.deepEqual([...context.redoActions([{ ...asked, unsent: true }], 0, false)], ["resend"]);
    assert.deepEqual([...context.redoActions([{ ...asked, unsent: true }, { role: "error", content: "❌ Error: x" }], 0, false)], ["resend"]);
    assert.deepEqual([...context.redoActions([{ role: "user", type: "image", content: "data:image/png;base64,AAAA", unsent: true }], 0, false)], ["resend"]);
    assert.deepEqual([...context.redoActions([{ ...asked, unsent: true }], 0, true)], []);
});

test("Ask again is offered only on a text question, because images are not kept to send again", () => {
    const picture = { role: "user", type: "image", content: "data:image/png;base64,AAAA" };
    assert.deepEqual([...context.redoActions([asked, picture], 0, false)], []);
    assert.deepEqual([...context.redoActions([asked, picture], 1, false)], []);
    assert.deepEqual([...context.redoActions([{ role: "user", content: "  " }], 0, false)], []);
});

// redoReply against stubs: the router's stream, the conversation and the selection.
const STREAM_STOPPED = "Stopped before the reply finished";
const labels = source.match(/^const REDO_LABELS = \{[^}]*\};$/m)?.[0] || "";
// DLQ-33: where the Thinking control keeps its choices, declared as the app declares it.
const thinkingState = ["THINKING_KEY", "thinkingChoices", "OUTPUT_LIMIT_REACHED"].map((name) => {
    const found = source.match(new RegExp(`^(const|let) ${name} = .*;.*$`, "m"));
    assert.ok(found, `${name} is declared`);
    return found[0];
}).join("\n");

function sse(...events) {
    return new TextEncoder().encode(events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""));
}

const stopError = () => Object.assign(new Error("stopped"), { name: "AbortError" });

// A router reply that sends `chunks`, then waits until the reader stops (as a model still writing does).
function streamThenHang(signal, ...chunks) {
    const queue = [...chunks];
    return {
        ok: true,
        body: { getReader: () => ({ read: () => {
            if (queue.length) return Promise.resolve({ done: false, value: queue.shift() });
            if (signal.aborted) return Promise.reject(stopError());
            return new Promise((_, reject) => signal.addEventListener("abort", () => reject(stopError())));
        } }) },
    };
}

function streamOf(...chunks) {
    const queue = [...chunks];
    return { ok: true, body: { getReader: () => ({ read: async () => (queue.length ? { done: false, value: queue.shift() } : { done: true }) }) } };
}

function redoContext(messages, respond, overrides = {}) {
    const requests = [];
    const notices = [];
    const reloaded = [];
    const listTitles = [];  // the chat's title each time the sidebar is drawn
    const headerTitles = [];  // and each time the bar above the chat is
    const warnings = [];
    const state = {
        streaming: false, preparingMessage: false, sessionId: "c1", abortController: null,
        conversations: { c1: { title: "Chat", messages } },
        nodes: [{ id: "walter" }, { id: "dominic" }], selectedNode: "dominic", autoScroll: false,
        modelMeta: {},  // the selected node's models, as the picker keeps them
    };
    const ctx = {
        approvalBusy: false, state, STREAM_STOPPED,
        currentConversation: () => state.conversations[state.sessionId],
        modelSelect: { value: "small:3b" },
        routerEndpoint: (path) => `http://router.test${path}`,
        authHeaders: (extra = {}) => extra,
        normalizeModelMeta: (model) => model,
        localStorage: { getItem: () => null, setItem: () => {} },  // DLQ-33: no Thinking choice unless a test stores one
        notifyConsole: (message) => notices.push(message),
        setStreamingUi: () => {}, renderMessages: () => {}, renderLiveMessage: () => {},
        renderConversationList: () => { listTitles.push(state.conversations.c1.title); },
        updateContextStrip: () => { headerTitles.push(state.conversations.c1.title); },
        console: { warn: (...args) => warnings.push(args.map(String).join(" ")) },
        streamStatusText: (data) => data.status,
        loadConversationHistory: async (cid) => { reloaded.push(cid); },
        fetch: async (url, init = {}) => {
            if (init.signal?.aborted) throw stopError();  // as fetch does for a signal already aborted
            requests.push({ url, body: init.body ? JSON.parse(init.body) : null });
            if (url.endsWith("/chat/redo")) return respond(init);
            if (url.endsWith("/conversations/c1") && ctx.titleReply) return ctx.titleReply();
            throw new Error(`unexpected request ${url}`);
        },
        AbortController, TextDecoder, TextEncoder,
        ...overrides,
    };
    vm.createContext(ctx);
    const names = ["redoReply", "routerFetch", "redoTarget", "chooseRedoTarget", "endReplyStopped", "endReplyWithError", "httpErrorMessage", "redoActions", "refreshConversationTitle", "refreshModelMemory",
        "getSelectedModelMeta", "thinkingValues", "thinkingLabel", "thinkingSetting", "savedThinkingChoices", "thinkField", "streamErrorText"];
    vm.runInContext(`${labels}\n${thinkingState}\n${names.map(extract).join("\n")}\n${names.map((name) => `globalThis.${name} = ${name};`).join("\n")}`, ctx);
    return { ctx, state, requests, notices, reloaded, listTitles, headerTitles, warnings, messages: () => state.conversations.c1.messages };
}

async function until(check) {
    for (let i = 0; i < 200 && !check(); i += 1) await new Promise((resolve) => setTimeout(resolve, 1));
    assert.ok(check(), "the awaited state was reached");
}

const earlier = { role: "assistant", content: "An earlier reply", origin: { node_id: "walter", model: "big:35b" } };

test("DLQ-129: a redo that reaches no router keeps the earlier reply and says so in the app's words", async () => {
    const { ctx, messages } = redoContext([asked, earlier], () => { throw new TypeError("Failed to fetch"); });
    await ctx.redoReply("regenerate");
    assert.equal(messages()[1].content, earlier.content);
    assert.equal(messages().at(-1).content,
        "Regenerate did not finish: The router cannot be reached. Check that it is running, then try again.");
});

test("Ask again asks the node and model selected now, then shows the router's copy", async () => {
    const { ctx, state, requests, reloaded } = redoContext(
        [asked, earlier, { role: "user", content: "And the second question?" }],
        () => streamOf(sse({ token: "New", done: false }, { token: "", done: true, message_count: 4 })),
    );
    await ctx.redoReply("answer");
    // The earlier reply's own node is not looked up: Ask again is a new answer, not a redo of that reply.
    assert.deepEqual(requests.map((r) => r.url), ["http://router.test/chat/redo"]);
    assert.deepEqual({ ...requests[0].body }, { conversation_id: "c1", mode: "answer", node_id: "dominic", model: "small:3b" });
    assert.deepEqual(reloaded, ["c1"]);
    assert.equal(state.streaming, false);
});

test("DLQ-33: Ask again and Regenerate carry the Thinking choice of the model that answers", async () => {
    const done = () => streamOf(sse({ token: "New", done: false }, { token: "", done: true, message_count: 2 }));
    const switched = { id: "small:3b", capabilities: ["completion", "thinking"], thinking: { values: [true, false], default: true } };
    const levels = { id: "big:35b", capabilities: ["completion", "thinking"], thinking: { values: ["low", "high"], default: "low" } };
    const stored = JSON.stringify({ "small:3b": false, "big:35b": "high" });
    const storage = { getItem: () => stored, setItem: () => {} };
    // Ask again uses the selection, so it carries the selected model's choice.
    const again = redoContext([asked], done, { localStorage: storage });
    again.state.modelMeta["small:3b"] = switched;
    await again.ctx.redoReply("answer");
    assert.deepEqual({ ...again.requests[0].body }, { conversation_id: "c1", mode: "answer", node_id: "dominic", model: "small:3b", think: false });
    // Regenerate asks the reply's own model while its node still lists it, with that model's choice.
    const redo = redoContext([asked, earlier], done, { localStorage: storage });
    redo.state.modelMeta["small:3b"] = switched;
    redo.ctx.fetch = async (url, init = {}) => {
        redo.requests.push({ url, body: init.body ? JSON.parse(init.body) : null });
        if (url.endsWith("/nodes/walter/models")) return { ok: true, json: async () => ({ models: [levels] }) };
        return done();
    };
    await redo.ctx.redoReply("regenerate");
    assert.deepEqual({ ...redo.requests.at(-1).body }, { conversation_id: "c1", mode: "regenerate", node_id: "walter", model: "big:35b", think: "high" });
    // Without a stored choice neither request carries the field.
    const plain = redoContext([asked], done);
    plain.state.modelMeta["small:3b"] = switched;
    await plain.ctx.redoReply("answer");
    assert.equal("think" in plain.requests[0].body, false);
});

test("Ask again that is refused shows the reason and stays available", async () => {
    const { ctx, messages } = redoContext([asked], () => ({
        ok: false, status: 409, text: async () => '{"detail":"There is no unanswered message to ask again"}',
    }));
    await ctx.redoReply("answer");
    assert.deepEqual(messages().map((m) => ({ ...m })), [
        asked, { role: "error", content: "❌ Error: There is no unanswered message to ask again", isStreaming: false,
            startedAt: messages()[1].startedAt },
    ]);
    assert.deepEqual([...ctx.redoActions(messages(), 0, false)], ["answer"]);
});

test("a failure after some text keeps it marked incomplete, as the router saves it", async () => {
    const { ctx, messages, reloaded } = redoContext([asked], () => streamOf(
        sse({ token: "Half an", done: false }, { error: "Node timed out", done: true }, { token: "", done: true, message_count: 2 }),
    ));
    await ctx.redoReply("answer");
    const last = messages().at(-1);
    assert.deepEqual([last.role, last.content, last.incomplete, last.error, last.isStreaming],
        ["assistant", "Half an", true, "Node timed out", false]);
    assert.deepEqual(reloaded, []);
    assert.deepEqual([...ctx.redoActions(messages(), 1, false)], ["regenerate", "continue"]);
});

test("Stop during Ask again keeps the text shown, marked stopped", async () => {
    const { ctx, state, messages } = redoContext([asked], (init) => streamThenHang(init.signal, sse({ token: "Half", done: false })));
    const running = ctx.redoReply("answer");
    await until(() => messages().at(-1).content === "Half");
    state.abortController.abort();
    await running;
    const last = messages().at(-1);
    assert.deepEqual([last.role, last.content, last.incomplete, last.error, last.isStreaming],
        ["assistant", "Half", true, STREAM_STOPPED, false]);
    assert.equal(messages().length, 2);
    assert.equal(state.streaming, false);
});

test("Stop during Ask again before any text leaves the question as it was", async () => {
    const { ctx, state, messages } = redoContext([asked], (init) => streamThenHang(init.signal, sse({ status: "thinking", done: false })));
    const running = ctx.redoReply("answer");
    await until(() => messages().at(-1).statusText === "thinking");  // the model is thinking; no word yet
    state.abortController.abort();
    await running;
    assert.deepEqual(messages().map((m) => ({ ...m })), [asked]);
    assert.deepEqual([...ctx.redoActions(messages(), 0, false)], ["answer"]);
});

test("a redo waits for a live tool run and for a message being prepared, as Send does", async () => {
    const busy = redoContext([asked], () => streamOf(sse({ token: "", done: true })), { approvalBusy: true });
    await busy.ctx.redoReply("answer");
    assert.deepEqual(busy.requests, []);
    assert.deepEqual(busy.notices, ["Finish or stop the active tool run first."]);
    assert.deepEqual(busy.messages().map((m) => ({ ...m })), [asked]);

    const preparing = redoContext([asked, reply], () => streamOf(sse({ token: "", done: true })));
    preparing.state.preparingMessage = true;
    await preparing.ctx.redoReply("regenerate");
    assert.deepEqual(preparing.requests, []);
});

test("Ask again with no model selected says so instead of asking the router", async () => {
    const { ctx, requests, messages } = redoContext([asked], () => streamOf(sse({ token: "", done: true })));
    ctx.modelSelect.value = "";
    await ctx.redoReply("answer");
    assert.deepEqual(requests, []);
    assert.equal(messages().at(-1).content, "❌ Error: Select a node and one of that node's loaded models first.");
});

test("Regenerate that does not finish still keeps the reply and says so", async () => {
    const { ctx, messages } = redoContext([asked, reply], () => ({ ok: false, status: 503, text: async () => "busy" }));
    await ctx.redoReply("regenerate");
    assert.deepEqual(messages().map((m) => ({ ...m })), [asked, reply, { role: "system", content: "Regenerate did not finish: busy" }]);
});

// DLQ-58: a redo whose reply used its whole output limit before any answer. The error events are the ones
// the real routes send (tests/test_vision_thinking_budget.py holds /chat/redo to this file's error events).
const OUTPUT_LIMIT = JSON.parse(readFileSync(new URL("./fixtures/davellm/output_limit.json", import.meta.url), "utf8")).cases;
const limitStream = (name) => () => streamOf(sse(...OUTPUT_LIMIT[name].events));
const PLAIN_LIMIT = "The reply reached its length limit before the model gave an answer.";
const lowered = (choice) => "The model used its whole reply length for thinking and gave no answer. "
    + `Press Model beside the message box, set Thinking to ${choice}, then try again.`;

test("DLQ-58: Ask again whose reply used its whole limit for thinking names the Thinking setting to choose", async () => {
    const { ctx, state, messages } = redoContext([asked], limitStream("switch"));
    state.modelMeta["small:3b"] = { id: "small:3b", capabilities: ["completion", "thinking"], thinking: { values: [false, true], default: true } };
    await ctx.redoReply("answer");
    // As after a first send: the question stays, with the error under it and Ask again still offered.
    assert.deepEqual(messages().map((m) => [m.role, m.content]), [["user", "q"], ["error", `❌ Error: ${lowered("Off")}`]]);
    assert.equal(messages()[1].isStreaming, false);
    assert.deepEqual([...ctx.redoActions(messages(), 0, state.streaming)], ["answer"]);
});

test("DLQ-58: Regenerate names the control only while it shows the model that answered", async () => {
    const levels = { id: "big:35b", capabilities: ["completion", "thinking"], thinking: { values: ["low", "medium", "high"], default: "medium" } };
    const inventory = (context) => async (url, init = {}) => {
        context.requests.push({ url, body: init.body ? JSON.parse(init.body) : null });
        if (url.endsWith("/nodes/walter/models")) return { ok: true, json: async () => ({ models: [levels] }) };
        return limitStream("levels")();
    };
    // The picker shows the model that wrote the reply, so its control is the one to change.
    const shown = redoContext([asked, earlier], limitStream("levels"), { modelSelect: { value: "big:35b" } });
    shown.ctx.fetch = inventory(shown);
    await shown.ctx.redoReply("regenerate");
    assert.deepEqual(shown.messages().map((m) => ({ ...m })),
        [asked, earlier, { role: "system", content: `Regenerate did not finish: ${lowered("Low or Medium")}` }]);
    // The picker has moved to another model: the reply's own model answered, and the control shows the other one.
    const moved = redoContext([asked, earlier], limitStream("levels"));
    moved.ctx.fetch = inventory(moved);
    await moved.ctx.redoReply("regenerate");
    assert.equal(moved.requests.at(-1).body.model, "big:35b", "the reply's own model was asked");
    assert.deepEqual(moved.messages().map((m) => ({ ...m })),
        [asked, earlier, { role: "system", content: `Regenerate did not finish: ${PLAIN_LIMIT}` }]);
});

// DLQ-25: a redo that saves a reply also titles a chat the router had left as "New Conversation".
test("a redo draws the sidebar again, with the title its reload brought", async () => {
    const stopped = { role: "assistant", content: "Fresnel, ", incomplete: true, error: STREAM_STOPPED };
    const { ctx, state, listTitles, requests } = redoContext([asked, stopped],
        () => streamOf(sse({ token: "PAR.", done: false }, { token: "", done: true, message_count: 2 })));
    state.conversations.c1.title = "New Conversation";
    ctx.loadConversationHistory = async (cid) => { state.conversations[cid].title = "Name three lights"; };
    await ctx.redoReply("continue");
    assert.equal(listTitles.at(-1), "Name three lights");
    assert.deepEqual(requests.map((r) => r.url), ["http://router.test/chat/redo"], "the reload already brought the title");
});

test("Ask again that keeps only part of a reply asks the router for the chat's title", async () => {
    const { ctx, state, listTitles, headerTitles, warnings, reloaded, messages } = redoContext([asked], () => streamOf(
        sse({ token: "Half an", done: false }, { error: "Node timed out", done: true }, { token: "", done: true, message_count: 2 }),
    ), { titleReply: async () => ({ ok: true, json: async () => ({ title: "Name three lights" }) }) });
    state.conversations.c1.title = "New Conversation";
    await ctx.redoReply("answer");
    await until(() => headerTitles.at(-1) === "Name three lights");
    assert.equal(state.conversations.c1.title, "Name three lights");
    assert.equal(listTitles.at(-1), "Name three lights");
    assert.deepEqual(warnings, []);
    assert.deepEqual(reloaded, [], "the partial reply and its error stay as this window shows them");
    assert.equal(messages().at(-1).content, "Half an");
});

test("SHOT-2: Continue shows the router's text as it came, so the join is the router's alone", () => {
    // `continuation_gap` in app.py puts the space into the first token. A second rule here would add another.
    const body = extract("redoReply");
    assert.match(body, /content: mode === "continue" \? String\(previous\?\.content \|\| ""\) : ""/);
    assert.match(body, /if \(data\.token\) \{ draft\.content \+= data\.token;/);
});

// ---------------------------------------------------------------------------
// DLQ-59: a redo asks with the text of the question alone, and the page says so before the press
// ---------------------------------------------------------------------------
const picture = { role: "user", type: "image", content: "data:image/png;base64,AAAA" };

test("DLQ-59: the images of a question are counted from this window's bubbles or from the router's mark", () => {
    vm.runInContext(`${extract("questionImageCount")}\nglobalThis.questionImageCount = questionImageCount;`, context);
    const count = (messages, index) => context.questionImageCount(messages, index);
    assert.equal(count([asked, reply], 1), 0);
    assert.equal(count([asked, picture, picture, reply], 3), 2);  // sent in this window: the page shows a bubble for each
    assert.equal(count([picture, reply], 1), 1);  // an image sent without text
    assert.equal(count([{ ...asked, image_count: 2 }, reply], 1), 2);  // loaded from the router, which keeps the number only
    assert.equal(count([{ role: "user", content: "[image]", image_count: 1 }, reply], 1), 1);
    // Only the question this reply answers counts.
    assert.equal(count([{ ...asked, image_count: 3 }, reply, asked, reply], 3), 0);
    assert.equal(count([asked, picture, reply, asked, reply], 4), 0);
    // A line that is no chat turn (an image record, an error line) does not hide the question.
    const record = { role: "assistant", type: "image_ref", image_id: "x", content: "[image]" };
    assert.equal(count([{ ...asked, image_count: 1 }, record, { role: "error", content: "x" }, reply], 3), 1);
    // A mark that is no whole number is no mark.
    assert.equal(count([{ ...asked, image_count: "2" }, reply], 1), 0);
    assert.equal(count([{ ...asked, image_count: -1 }, reply], 1), 0);
});

test("DLQ-59: Regenerate and Continue say before the press that the images are not sent", () => {
    const hints = source.match(/^const REDO_HINTS = \{[\s\S]*?^\};$/m)?.[0] || "";
    assert.ok(labels && hints, "the labels and hints are declared");
    vm.runInContext(`${labels}\n${hints}\n${extract("redoWording")}\nglobalThis.redoWording = redoWording;`, context);
    const wording = (mode, images) => ({ ...context.redoWording(mode, images) });
    assert.deepEqual(wording("regenerate", 0), { label: "Regenerate", hint: "Regenerate this reply with the selected node and model" });
    assert.deepEqual(wording("continue", 0), { label: "Continue", hint: "Continue this incomplete reply" });
    assert.deepEqual(wording("regenerate", 1), {
        label: "Regenerate without image",
        hint: "Regenerate this reply with the selected node and model. The attached image is not kept, so the model gets only the text of your message",
    });
    assert.deepEqual(wording("continue", 3), {
        label: "Continue without images",
        hint: "Continue this incomplete reply. The attached images are not kept, so the model gets only the text of your message",
    });
    // Ask again and Send again are worded as they were: neither asks with the text alone.
    assert.equal(wording("answer", 2).label, "Ask again");
    assert.equal(wording("resend", 2).label, "Send again");
});

test("DLQ-59: the buttons of a reply take their words from the images of its question", () => {
    // The loop that builds the buttons of a message, in renderMessages.
    const loop = source.slice(source.indexOf("for (const mode of redoModes) {"));
    const body = loop.slice(0, loop.indexOf("\n        }\n") + 1);
    assert.match(source, /const redoImages = redoModes\.length \? questionImageCount\(convo\.messages, index\) : 0;\n\s+for \(const mode of redoModes\) \{/);
    assert.match(body, /const wording = redoWording\(mode, redoImages\);/);
    assert.match(body, /redo\.textContent = wording\.label;/);
    assert.match(body, /redo\.setAttribute\("aria-label", wording\.hint\);/);
});

test("DLQ-59: Ask again is not offered on a question the router marks as sent with images", () => {
    // In this window the image bubble is the last turn and offers nothing. After a reload the bubble
    // is gone, and the router's mark says that the question came with images.
    assert.deepEqual([...context.redoActions([{ ...asked, image_count: 1 }], 0, false)], []);
    assert.deepEqual([...context.redoActions([{ role: "user", content: "[image]", image_count: 1 }], 0, false)], []);
    assert.deepEqual([...context.redoActions([{ ...asked, image_count: 0 }], 0, false)], ["answer"]);
    assert.deepEqual([...context.redoActions([asked], 0, false)], ["answer"]);
});

// ---------------------------------------------------------------------------
// DLQ-77: a saved question says what became of its images
// ---------------------------------------------------------------------------
function drawn(message) {
    const parts = [];
    const ctx = vm.createContext({
        window: {},
        appendMarkdown: (target, text) => target.appendChild({ textContent: text }),
        uiElement: (tag, className, textContent) => ({ className, textContent, setAttribute() {} }),
        document: { createElement: () => ({ style: {}, setAttribute() {} }) },
    });
    vm.runInContext(`${extract("fillMessageContent")}\nglobalThis.fill = fillMessageContent;`, ctx);
    ctx.fill({ replaceChildren: () => { parts.length = 0; }, appendChild: (node) => parts.push(node) }, message);
    return parts.map((node) => [node.className || "", node.textContent]);
}
const oneKept = ["message-images-note", "1 image was attached. It was not kept."];

test("DLQ-77: a question that was only an image shows the note in place of [image]", () => {
    assert.deepEqual(drawn({ role: "user", content: "[image]", image_count: 1 }), [oneKept]);
    assert.deepEqual(drawn({ role: "user", content: "[image]", image_count: 3 }),
        [["message-images-note", "3 images were attached. They were not kept."]]);
});

test("DLQ-77: a question with words and images shows both", () => {
    assert.deepEqual(drawn({ role: "user", content: "What is this?", image_count: 1 }), [["", "What is this?"], oneKept]);
});

test("DLQ-77: an unmarked question, a reply and a mark that is no whole number read as before", () => {
    assert.deepEqual(drawn({ role: "user", content: "[image]" }), [["", "[image]"]]);
    assert.deepEqual(drawn({ role: "assistant", content: "[image]", image_count: 1 }), [["", "[image]"]]);
    assert.deepEqual(drawn({ role: "user", content: "[image]", image_count: "1" }), [["", "[image]"]]);
    assert.deepEqual(drawn({ role: "user", content: "[image]", image_count: 0 }), [["", "[image]"]]);
});

// ---------------------------------------------------------------------------
// DLQ-112: a reply without a word that an older router saved
// ---------------------------------------------------------------------------
test("DLQ-112: a saved reply without a word says so in place of an empty bubble", () => {
    const said = [["message-empty-note", "The model returned no text."]];
    for (const content of ["", "  \n", null]) assert.deepEqual(drawn({ role: "assistant", content }), said);
    assert.deepEqual(drawn({ role: "assistant", content: "Fresnel" }), [["", "Fresnel"]]);
    const live = drawn({ role: "assistant", content: "", isStreaming: true, statusText: "Waiting" });
    assert.equal(live.some(([className]) => className === "message-empty-note"), false, "a reply still being written is not empty");
});

// ---------------------------------------------------------------------------
// DLQ-113: Ask again whose chat changed while the model wrote
// ---------------------------------------------------------------------------
const NOT_KEPT = JSON.parse(readFileSync(new URL("./fixtures/davellm/reply_not_kept.json", import.meta.url), "utf8"));
test("DLQ-113: Ask again keeps the text of a reply the router did not keep, and offers nothing that cannot work", async () => {
    const { ctx, messages, reloaded } = redoContext([asked], () => streamOf(sse(...NOT_KEPT.events)));
    await ctx.redoReply("answer");
    const shown = messages().at(-1);
    assert.deepEqual([shown.role, shown.content, shown.notKept, shown.incomplete, shown.error, shown.isStreaming],
        ["assistant", "Late answer", true, undefined, NOT_KEPT.events.find((event) => event.error).error, false]);
    assert.deepEqual(messages().map((_, index) => [...ctx.redoActions(messages(), index, false)]), [[], []]);
    assert.deepEqual(reloaded, []);
});
