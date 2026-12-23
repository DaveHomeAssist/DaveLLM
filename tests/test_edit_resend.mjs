// DLQ-19: Edit is offered on your own past messages only, never on images or while a reply streams.
// DLQ-55: Edit names a message by its place in the router's copy of the chat, never by its place on
// the screen, because the page shows bubbles the router does not keep.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { appSource } from "./app_source.mjs";

const source = appSource().replaceAll("\r\n", "\n");

// One top-level function of the app, so it runs against stubs without the DOM.
function extract(name) {
    const start = source.search(new RegExp(`^(async )?function ${name}\\(`, "m"));
    assert.ok(start >= 0, `${name} is defined`);
    const end = source.indexOf("\n}\n", start);
    assert.ok(end > start, `${name} ends`);
    return source.slice(start, end + 2);
}

function load(names, context) {
    vm.createContext(context);
    vm.runInContext(`${names.map(extract).join("\n")}\n${names.map((name) => `globalThis.${name} = ${name};`).join("\n")}`, context);
    return context;
}

const { canEditMessage } = load(["canEditMessage"], {});

test("a question the router keeps can be edited", () => {
    assert.equal(canEditMessage({ role: "user", content: "Name three lights", routerIndex: 4 }, false), true);
    assert.equal(canEditMessage({ role: "user", content: "First question", routerIndex: 0 }, false), true);
});

test("DLQ-55: a question with no place keeps Edit, which asks the router for it; a tool run's question does not", () => {
    // Stop came before the router's answer, so this window was never told the place.
    const question = { role: "user", content: "Name three lights" };
    assert.equal(canEditMessage(question, false), true);
    // The router keeps a tool run's question only when the run is recorded, and the chat is loaded again then.
    assert.equal(canEditMessage(question, false, true), false);
    assert.equal(canEditMessage({ ...question, routerIndex: 2 }, false, true), true);
});

test("DLQ-55: an attached image is no message of its own in the router's copy, so it offers no Edit", () => {
    const image = { role: "user", type: "image", content: "data:image/png;base64,AAAA" };
    assert.equal(canEditMessage(image, false), false);
    assert.equal(canEditMessage(image, false, true), false);
    assert.equal(canEditMessage({ ...image, routerIndex: 2 }, false), false);
});

test("a message the router refused keeps the Edit that moves it back to the message box", () => {
    assert.equal(canEditMessage({ role: "user", content: "q", unsent: true }, false), true);
    assert.equal(canEditMessage({ role: "user", type: "image", content: "data:image/png;base64,AAAA", unsent: true }, false), true);
    assert.equal(canEditMessage({ role: "user", content: "q", unsent: true }, true), false);
});

test("replies, image records, empty text, streaming and missing messages cannot", () => {
    assert.equal(canEditMessage({ role: "assistant", content: "a", routerIndex: 1 }, false), false);
    assert.equal(canEditMessage({ role: "user", type: "image_ref", content: "[image]", routerIndex: 2 }, false), false);
    assert.equal(canEditMessage({ role: "user", content: "   ", routerIndex: 0 }, false), false);
    assert.equal(canEditMessage({ role: "user", content: "q", routerIndex: 0 }, true), false);
    assert.equal(canEditMessage({ role: "user", content: "q", routerIndex: 0, isStreaming: true }, false), false);
    assert.equal(canEditMessage(undefined, false), false);
});

test("editing forks through the router and never rewrites the open chat", () => {
    const fn = extract("editAndResend");
    assert.match(fn, /\/fork`/);
    assert.doesNotMatch(fn, /convo\.messages\s*=|messages\.splice|\/clear/);
});

const COPY = {
    conversation_id: "copy1", title: "Chat (edited)", project_id: null, system_prompt: "", draft: "Third question",
    messages: [{ role: "user", content: "First question" }, { role: "assistant", content: "First answer" }],
};

// `shown` is the chat as this window holds it, and `routerCopy` what a reload brings (null: the reload fails).
function editContext(answer, { shown = [], routerCopy = [] } = {}) {
    const requests = [];
    const notices = [];
    const reloads = [];
    const opened = [];
    const drawn = [];
    const state = {
        sessionId: "c1", streaming: false, preparingMessage: false,
        conversations: { c1: { title: "Chat", messages: shown } },
    };
    const promptInput = { value: "", focused: false, focus() { this.focused = true; } };
    const context = load(["editAndResend", "withRouterPlaces"], {
        state, promptInput,
        routerEndpoint: (path) => `http://router.test${path}`,
        authHeaders: (extra = {}) => extra,
        fetch: async (url, init) => { requests.push([url, JSON.parse(init.body)]); return answer(JSON.parse(init.body)); },
        httpErrorMessage: (status) => `refused ${status}`,
        switchConversation: async (cid) => { opened.push(cid); state.sessionId = cid; },
        loadConversationHistory: async (cid) => {
            reloads.push(cid);
            if (!routerCopy) return false;
            state.conversations[cid] = { title: "Chat", messages: routerCopy.map((m, place) => ({ ...m, routerIndex: place })) };
            return true;
        },
        renderMessages: () => { drawn.push(state.sessionId); },
        resizeComposer: () => {}, persistSessionDraft: () => {},
        notifyConsole: (message, options) => notices.push([message, options?.failure === true]),
    });
    return { context, requests, notices, reloads, opened, drawn, state, promptInput };
}
const copied = () => ({ ok: true, status: 200, json: async () => structuredClone(COPY) });
const moved = () => ({ ok: false, status: 409, text: async () => '{"detail":"This chat no longer matches what is shown here."}' });
const chat = (state) => state.conversations.c1.messages.map((m) => [m.role, m.content, m.routerIndex ?? null, m.unsent === true]);

test("DLQ-55: Edit sends the place the router gave the message and the text it shows", async () => {
    const { context, requests, opened, promptInput, notices } = editContext(copied);
    await context.editAndResend({ role: "user", content: "Third question", routerIndex: 3 });
    assert.deepEqual(requests, [["http://router.test/conversations/c1/fork", { message_index: 3, content: "Third question" }]]);
    assert.deepEqual(opened, ["copy1"]);
    assert.equal(promptInput.value, "Third question");
    assert.deepEqual(notices, [["Editing in a copy of this chat. The original is unchanged.", false]]);
});

test("DLQ-55: a last question the page was given no place for is named by its text alone", async () => {
    const { context, requests } = editContext(copied);
    await context.editAndResend({ role: "user", content: "Third question" });
    assert.deepEqual(requests[0][1], { content: "Third question" });
});

test("DLQ-55: the messages of the copy carry their places, so Edit works in the copy at once", async () => {
    const { context, state } = editContext(copied);
    await context.editAndResend({ role: "user", content: "Third question", routerIndex: 2 });
    assert.deepEqual(state.conversations.copy1.messages.map((m) => [m.content, m.routerIndex]),
        [["First question", 0], ["First answer", 1]]);
});

test("DLQ-55: a chat the router holds differently is loaded again, and no copy is opened", async () => {
    // Another window cleared this chat and asked the questions again: the question sits at another place.
    const question = { role: "user", content: "Third question", routerIndex: 3 };
    const routerCopy = [{ role: "user", content: "Third question" }, { role: "assistant", content: "Third answer" }];
    const { context, state, requests, reloads, opened, drawn, notices, promptInput } = editContext(moved, { shown: [question], routerCopy });
    await context.editAndResend(question);
    assert.deepEqual(reloads, ["c1"]);
    assert.equal(requests.length, 1, "a place this window was told is not tried a second time by its text");
    assert.deepEqual(drawn, ["c1"], "the chat is drawn again from the router's copy");
    assert.deepEqual(chat(state), [["user", "Third question", 0, false], ["assistant", "Third answer", 1, false]]);
    assert.deepEqual(opened, []);
    assert.equal(promptInput.value, "", "the message box is left alone");
    assert.equal(notices.length, 1);
    assert.match(notices[0][0], /loaded again.*Press Edit once more/);
    assert.equal(notices[0][1], true, "it stays until it is dismissed");
});

const WENT_ON = [
    { role: "user", content: "Kept" }, { role: "assistant", content: "Reply" },
    { role: "user", content: "Stopped early" }, { role: "assistant", content: "Answered in another window" },
];

test("DLQ-55: a question with no place that is not the last turn is found in the fresh copy and edited in one press", async () => {
    // By its text alone the router takes the chat's last turn, which this question no longer is.
    const stopped = { role: "user", content: "Stopped early" };
    const shown = [{ role: "user", content: "Kept", routerIndex: 0 }, { role: "assistant", content: "Reply" }, stopped, { role: "user", content: "Next", routerIndex: 4 }];
    const { context, state, requests, reloads, opened, notices, promptInput } = editContext(
        (body) => (Number.isInteger(body.message_index) ? copied() : moved()), { shown, routerCopy: WENT_ON });
    await context.editAndResend(stopped);
    assert.deepEqual(requests.map(([, body]) => body), [{ content: "Stopped early" }, { message_index: 2, content: "Stopped early" }]);
    assert.deepEqual(reloads, ["c1"]);
    assert.deepEqual(chat(state).map((row) => [row[2], row[3]]), [[0, false], [1, false], [2, false], [3, false]], "the original is as the router holds it");
    assert.deepEqual(opened, ["copy1"]);
    assert.equal(promptInput.value, "Third question");
    assert.deepEqual(notices, [["Editing in a copy of this chat. The original is unchanged.", false]]);
});

test("DLQ-55: the question is looked for only after the last place this window was told of", async () => {
    // The same words were asked before; the stopped question is the later one.
    const stopped = { role: "user", content: "yes" };
    const shown = [{ role: "user", content: "yes", routerIndex: 0 }, { role: "assistant", content: "Reply", routerIndex: 1 }, stopped, { role: "user", content: "Next", routerIndex: 4 }];
    const routerCopy = [
        { role: "user", content: "yes" }, { role: "assistant", content: "Reply" }, { role: "user", content: "yes" },
        { role: "assistant", content: "Part of a reply" }, { role: "user", content: "Next" },
    ];
    const { context, requests } = editContext((body) => (Number.isInteger(body.message_index) ? copied() : moved()), { shown, routerCopy });
    await context.editAndResend(stopped);
    assert.deepEqual(requests.map(([, body]) => body), [{ content: "yes" }, { message_index: 2, content: "yes" }]);
});

test("DLQ-55: a second refusal after the reload asks for one more press", async () => {
    const stopped = { role: "user", content: "Stopped early" };
    const shown = [{ role: "user", content: "Kept", routerIndex: 0 }, { role: "assistant", content: "Reply" }, stopped];
    const { context, requests, opened, notices } = editContext(moved, { shown, routerCopy: WENT_ON });
    await context.editAndResend(stopped);
    assert.equal(requests.length, 2);
    assert.deepEqual(opened, []);
    assert.equal(notices.length, 1);
    assert.match(notices[0][0], /Press Edit once more/);
    assert.equal(notices[0][1], true);
});

test("DLQ-55: a question the router never took keeps its words, as a message that was not sent", async () => {
    // Stop came before the router's answer, and the router had not saved the question either.
    const stopped = { role: "user", content: "Stopped early", timestamp: 7 };
    const shown = [{ role: "user", content: "Kept", routerIndex: 0 }, { role: "assistant", content: "Reply" }, stopped];
    const routerCopy = [{ role: "user", content: "Kept" }, { role: "assistant", content: "Reply" }];
    const { context, state, opened, drawn, notices, promptInput } = editContext(moved, { shown, routerCopy });
    await context.editAndResend(stopped);
    assert.deepEqual(chat(state), [["user", "Kept", 0, false], ["assistant", "Reply", 1, false], ["user", "Stopped early", null, true]]);
    assert.equal(state.conversations.c1.messages[2].timestamp, 7);
    assert.deepEqual([opened, drawn, promptInput.value], [[], ["c1"], ""]);
    assert.equal(notices.length, 1);
    assert.match(notices[0][0], /not sent/);
    assert.doesNotMatch(notices[0][0], /once more/);
    assert.equal(notices[0][1], true, "it stays until it is dismissed");
});

test("DLQ-55: the same words earlier in the chat are not taken for a question the router never took", async () => {
    const stopped = { role: "user", content: "yes" };
    const shown = [{ role: "user", content: "yes", routerIndex: 0 }, { role: "assistant", content: "Reply", routerIndex: 1 }, stopped];
    const routerCopy = [{ role: "user", content: "yes" }, { role: "assistant", content: "Reply" }];
    const { context, state } = editContext(moved, { shown, routerCopy });
    await context.editAndResend(stopped);
    assert.deepEqual(chat(state), [["user", "yes", 0, false], ["assistant", "Reply", 1, false], ["user", "yes", null, true]]);
});

test("DLQ-55: a question of a chat that was cleared elsewhere keeps its words too", async () => {
    const question = { role: "user", content: "Second question", routerIndex: 2 };
    const shown = [{ role: "user", content: "First question", routerIndex: 0 }, { role: "assistant", content: "A", routerIndex: 1 }, question];
    const { context, state, notices } = editContext(moved, { shown, routerCopy: [] });
    await context.editAndResend(question);
    assert.deepEqual(chat(state), [["user", "Second question", null, true]]);
    assert.match(notices[0][0], /not sent/);
});

test("DLQ-55: a chat that cannot be loaded again stays as it is shown, and the notice says so", async () => {
    const stopped = { role: "user", content: "Stopped early" };
    const shown = [{ role: "user", content: "Kept", routerIndex: 0 }, stopped];
    const { context, state, drawn, notices } = editContext(moved, { shown, routerCopy: null });
    await context.editAndResend(stopped);
    assert.deepEqual(chat(state), [["user", "Kept", 0, false], ["user", "Stopped early", null, false]]);
    assert.deepEqual(drawn, []);
    assert.equal(notices.length, 1);
    assert.match(notices[0][0], /^Edit failed: .*could not be loaded again/);
    assert.equal(notices[0][1], true);
});

test("any other refusal is reported and changes nothing", async () => {
    const { context, reloads, opened, notices } = editContext(() => ({ ok: false, status: 500, text: async () => "" }));
    await context.editAndResend({ role: "user", content: "Third question", routerIndex: 3 });
    assert.deepEqual([reloads, opened], [[], []]);
    assert.deepEqual(notices, [["Edit failed: refused 500", true]]);
});

test("DLQ-55: messages loaded from the router carry their places", async () => {
    const state = { conversations: {} };
    const context = load(["loadConversationHistory", "withRouterPlaces"], {
        state,
        routerEndpoint: (path) => path,
        authHeaders: () => ({}),
        fetch: async () => ({ ok: true, json: async () => ({
            title: "Lights", messages: [{ role: "user", content: "a" }, { role: "assistant", content: "b" }, { role: "user", content: "c" }],
        }) }),
        console: { error() {} },
    });
    assert.equal(await context.loadConversationHistory("c1"), true);
    assert.deepEqual(state.conversations.c1.messages.map((m) => [m.content, m.routerIndex]), [["a", 0], ["b", 1], ["c", 2]]);
});

test("DLQ-55: the page reads the header the router sends", () => {
    const router = readFileSync(new URL("../app.py", import.meta.url), "utf8");
    const name = /^MESSAGE_INDEX_HEADER = "([^"]+)"$/m.exec(router)?.[1];
    assert.ok(name, "the router names the header in one constant");
    assert.ok(extract("sendPreparedMessage").includes(`res.headers.get("${name}")`), `the send reads ${name}`);
});
