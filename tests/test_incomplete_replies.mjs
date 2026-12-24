// Backlog: "Surface model stream failures instead of normal completion" (acceptance criteria).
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

function harness() {
    const context = {
        document: {
            createElement: (tag) => ({
                tag, className: "", textContent: "", attributes: {},
                setAttribute(name, value) { this.attributes[name] = value; },
            }),
        },
    };
    vm.createContext(context);
    vm.runInContext(`${extract("endReplyWithError")}\n${extract("incompleteNotice")}\n`
        + `const STREAM_STOPPED = "Stopped before the reply finished";\n${extract("endReplyStopped")}\n`
        + "globalThis.endReplyWithError = endReplyWithError; globalThis.incompleteNotice = incompleteNotice;"
        + "globalThis.endReplyStopped = endReplyStopped;"
        + `${extract("httpErrorMessage")}\nglobalThis.httpErrorMessage = httpErrorMessage;`, context);
    return context;
}

test("a stream that fails after partial text keeps the text and marks it incomplete", () => {
    const { endReplyWithError } = harness();
    const msg = { role: "assistant", content: "The first half of", isStreaming: true };
    endReplyWithError(msg, "Model stopped with an error: runner crashed");
    assert.equal(msg.role, "assistant");
    assert.equal(msg.content, "The first half of");
    assert.equal(msg.incomplete, true);
    assert.equal(msg.error, "Model stopped with an error: runner crashed");
});

test("a stream that fails before any text shows the error instead of a blank reply", () => {
    const { endReplyWithError } = harness();
    const msg = { role: "assistant", content: " \n", isStreaming: true };
    endReplyWithError(msg, "Cannot connect to node");
    assert.equal(msg.role, "error");
    assert.equal(msg.content, "❌ Error: Cannot connect to node");
    assert.equal(msg.incomplete, undefined);
});

test("an incomplete reply loaded from history says it is incomplete and why", () => {
    const { incompleteNotice } = harness();
    const notice = incompleteNotice({ role: "assistant", content: "partial", incomplete: true,
        error: "Model stopped with an error: runner crashed" });
    assert.equal(notice.className, "message-incomplete");
    assert.equal(notice.attributes.role, "note");
    assert.equal(notice.textContent, "Incomplete reply: Model stopped with an error: runner crashed");
});

test("DLQ-34: a reply the node ended early says so under it after a reload", () => {
    // The messages the real route returned for such a reply (held by tests/test_stream_persistence.py).
    const stored = JSON.parse(readFileSync(new URL("./fixtures/davellm/stream_ended_early.json", import.meta.url), "utf8"));
    const reply = stored.messages.at(-1);
    assert.equal(reply.incomplete, true);
    const { incompleteNotice } = harness();
    const notice = incompleteNotice(reply);
    assert.equal(notice.className, "message-incomplete");
    assert.equal(notice.textContent, "Incomplete reply: Node ended the reply before it finished");
    const router = readFileSync(new URL("../app.py", import.meta.url), "utf8");
    assert.ok(router.includes(`STREAM_ENDED_EARLY = "${reply.error}"`));
});

test("renderMessages shows the incomplete notice for finished replies", () => {
    const render = extract("renderMessages");
    assert.match(render, /if \(!m\.isStreaming && m\.incomplete\) \{[\s\S]*?incompleteNotice\(m\)/);
});

test("Stop keeps the partial reply marked the way the router saves it", () => {
    const { endReplyStopped } = harness();
    const msg = { role: "assistant", content: "Half an", isStreaming: true };
    endReplyStopped(msg);
    assert.equal(msg.content, "Half an");
    assert.equal(msg.incomplete, true);
    assert.equal(msg.error, "Stopped before the reply finished");
    const empty = { role: "assistant", content: "", isStreaming: true };
    endReplyStopped(empty);
    assert.equal(empty.incomplete, undefined);
});

test("DLQ-24: Stop tells its caller whether there is a reply to keep", () => {
    // The router saves no reply for a Stop before any visible text, so the app keeps none either.
    const { endReplyStopped } = harness();
    assert.equal(endReplyStopped({ role: "assistant", content: "Half an", isStreaming: true }), true);
    assert.equal(endReplyStopped({ role: "assistant", content: "", isStreaming: true }), false);
    assert.equal(endReplyStopped({ role: "assistant", content: " \n", isStreaming: true }), false);
});

test("the renderer and the router use the same stopped text", () => {
    const router = readFileSync(new URL("../app.py", import.meta.url), "utf8");
    const text = source.match(/const STREAM_STOPPED = "([^"]+)"/)[1];
    assert.ok(router.includes(`STREAM_STOPPED = "${text}"`));
});

test("a refused send shows a plain sentence, never a raw JSON body", () => {
    const { httpErrorMessage } = harness();
    assert.equal(httpErrorMessage(402, '{"detail":"Budget exceeded. Spent $1.0000 / $1.0000."}'),
        "Budget exceeded. Spent $1.0000 / $1.0000.");
    assert.equal(httpErrorMessage(409, '{"detail":"Model inventory for node \'n\' could not be refreshed"}'),
        "Model inventory for node 'n' could not be refreshed");
    assert.equal(httpErrorMessage(401, '{"detail":"Invalid API key"}'),
        "The API key was not accepted. Enter it again.");
    assert.match(httpErrorMessage(413, '{"detail":"x"}'), /too large/);
    assert.equal(httpErrorMessage(422, '{"detail":[{"loc":["body"],"msg":"field required"}]}'),
        "The request was not valid. Reload the app and try again.");
    assert.match(httpErrorMessage(429, ""), /Wait a moment/);
    assert.match(httpErrorMessage(502, "<html>bad gateway</html>"), /router hit an error \(502\)/);
    assert.equal(httpErrorMessage(500, "plain text"), "plain text");
    for (const status of [400, 402, 404, 409, 413, 422, 500]) {
        assert.ok(!httpErrorMessage(status, '{"detail":[1]}').includes("{"), status);
    }
});

// DLQ-74: the router sends one sentence with most of its 422 answers, and that sentence says what to
// change. These are answers of the real routes (held by tests/test_refusal_words.py).
const REFUSED = JSON.parse(readFileSync(new URL("./fixtures/davellm/refused_422.json", import.meta.url), "utf8")).answers;
const RELOAD = "The request was not valid. Reload the app and try again.";

for (const name of ["thinking_not_listed", "thinking_levels_unknown", "model_without_tools", "image_without_mask"]) {
    test(`DLQ-74: a 422 shows the router's own sentence (${name})`, () => {
        const { httpErrorMessage } = harness();
        const { status, body } = REFUSED[name];
        assert.equal(httpErrorMessage(status, JSON.stringify(body)), body.detail);
    });
}

test("DLQ-74: a list of field errors, long text and markup keep the fixed line", () => {
    const { httpErrorMessage } = harness();
    const field = REFUSED.field_list;
    assert.equal(httpErrorMessage(field.status, JSON.stringify(field.body)), RELOAD);
    for (const detail of ["x".repeat(201), "<b>No</b>", '{"loc":["body"]}', "[1]", "  "]) {
        assert.equal(httpErrorMessage(422, JSON.stringify({ detail })), RELOAD, detail.slice(0, 20));
    }
    assert.equal(httpErrorMessage(422, JSON.stringify({ detail: "x".repeat(200) })), "x".repeat(200));
    assert.equal(httpErrorMessage(422, "<html>no</html>"), RELOAD);
});
