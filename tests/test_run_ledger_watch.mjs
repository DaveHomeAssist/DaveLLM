import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import "../static/tool-routing.js";
import { appSource } from "./app_source.mjs";

function ledgerHarness() {
    class Element {
        constructor() {
            this.textContent = "";
            this.children = [];
            this.dataset = {};
            this.classList = { add() {}, remove() {}, toggle() {} };
        }
        replaceChildren(...children) { this.children = children; }
        prepend(...children) { this.children.unshift(...children); }
        append(...children) { this.children.push(...children); }
        appendChild(child) { this.children.push(child); }
    }
    const source = appSource();
    const start = source.indexOf("function renderToolRun(run) {");
    const end = source.indexOf("\nasync function attachNotionContext", start);
    const context = {
        activeToolRunId: "run_t20", toolRunState: { events: [] },
        TERMINAL_TOOL_RUNS: new Set(["completed", "error_budget"]),
        toolRunConversations: new Map(), notifyInBackground: () => {}, state: { sessionId: null },  // DLQ-13
        document: { createElement: () => new Element() },
        ...Object.fromEntries(["runLedger", "runLedgerStatus", "runLedgerReason", "runLedgerEvents",
            "runLedgerTranscript", "runLedgerApproval", "runLedgerStop"].map((key) => [key, new Element()])),
    };
    context.setToolRunClosable = (closable) => { context.toolRunClosable = closable; };
    vm.createContext(context);
    vm.runInContext(source.slice(start, end), context);
    return context;
}

test("error-budget rendering shows the harness explanation and both literal errors without duplication", () => {
    const context = ledgerHarness();
    const errors = ["File not found", "Access denied: path is not allowed <script>not markup</script>"];
    const run = {
        run_id: "run_t20", status: "error_budget", reason_code: "error_budget",
        snapshot: { transcript: [], steps: 1, pending_call: null },
        terminal_explanation: {
            source: "harness", message: "Stopped at the error limit (2/2). No further model or tool calls were made.",
            tool_errors: errors.map((error, index) => ({ call_id: `call_${index}`, tool_name: "file.read_lines", error })),
        },
    };
    context.renderToolRun(run);
    const text = (element) => [element.textContent, ...element.children.map(text)].join("\n");
    const first = text(context.runLedgerTranscript);
    assert.match(first, /Harness report/);
    assert.ok(first.includes(run.terminal_explanation.message));
    for (const error of errors) assert.ok(first.includes(error));
    assert.equal(context.runLedgerStop.disabled, true);
    assert.equal(context.toolRunClosable, true);  // a terminal run's card can close
    context.renderToolRun(run);
    assert.equal(text(context.runLedgerTranscript), first);
    context.renderToolRun({ ...run, run_id: "run_old" });
    assert.equal(text(context.runLedgerTranscript), first);
    context.renderToolRun({ ...run, status: "completed", reason_code: "completed", terminal_explanation: null });
    assert.doesNotMatch(text(context.runLedgerTranscript), /Harness report|File not found/);
});

test("DLQ-32: a run the node refused for missing tool support says so, in the router's words", () => {
    const context = ledgerHarness();
    // What the run route returns for such a run; tests/test_tool_capable_models.py holds the route to this file.
    const refused = JSON.parse(readFileSync(new URL("./fixtures/davellm/node_refused_tools.json", import.meta.url), "utf8")).run;
    context.TERMINAL_TOOL_RUNS.add("model_error");
    const run = { run_id: "run_t20", snapshot: { transcript: [], steps: 0, pending_call: null }, ...refused };
    context.renderToolRun(run);
    assert.equal(context.runLedgerReason.textContent,
        "This model cannot use tools. Choose a model that lists tools, or send the message as plain chat.");
    // Any other model error keeps the plain reason line, and a report that is not the harness's is not trusted.
    context.renderToolRun({ ...run, terminal_explanation: null });
    assert.equal(context.runLedgerReason.textContent, "Finished: model error");
    context.renderToolRun({ ...run, terminal_explanation: { ...run.terminal_explanation, source: "model" } });
    assert.equal(context.runLedgerReason.textContent, "Finished: model error");
    context.renderToolRun({ ...run, terminal_explanation: { ...run.terminal_explanation, reason_code: "input_limit" } });
    assert.equal(context.runLedgerReason.textContent, "Finished: model error");
});

// DLQ-32: the composer's tool modes for a model that cannot call tools.
const PLAIN = { id: "plain", capabilities: ["completion"] };      // Ollama listed it without tools
const ABLE = { id: "able", capabilities: ["completion", "tools"] };
const UNDESCRIBED = { id: "undescribed", capabilities: null };   // the node gave no answer: unknown, not unable

function toolModeHarness({ mode = "auto", prompt = "Calculate 7 * 6", meta = PLAIN, pickerOpen = false } = {}) {
    const source = appSource();
    const slice = (from, to) => {
        const start = source.indexOf(from);
        const end = source.indexOf(to, start);
        assert.ok(start >= 0 && end > start, from);
        return source.slice(start, end);
    };
    const classes = (hidden) => {
        const set = new Set(hidden ? ["hidden"] : []);
        return { contains: (name) => set.has(name), toggle: (name, on) => { on ? set.add(name) : set.delete(name); } };
    };
    const catalog = { "calc.eval": { permission: "read", approval_required: false } };
    const context = {
        window: { DaveToolRouting: globalThis.DaveToolRouting },
        toolMode: { value: mode, classList: classes(false) },
        promptInput: { value: prompt },
        availableTools: catalog, selectedToolNames: new Set(["calc.eval"]),
        fileInput: null, imageInput: null, supportFlag: null, state: { pendingImages: [] },
        toolPreview: { hidden: true, textContent: "" },
        selectedToolsBox: { replaceChildren() {} },
        toolPickerToggle: { textContent: "", classList: classes(false), attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } },
        toolPicker: { classList: classes(!pickerOpen) },
        toolSearch: { value: "", focus() { context.searchFocused = true; } },
        renderToolPicker: () => {},
        document: { createElement: () => ({ addEventListener() {} }) },
        getSelectedModelMeta: () => meta,
    };
    vm.createContext(context);
    vm.runInContext([
        slice("function modelLacksTools(", "\n}\n") + "\n}",
        slice("function draftHasAttachments() {", "\nfunction renderToolPicker("),
        slice("function renderSelectedTools() {", "\n// A readable before/after view"),
    ].join("\n"), context);
    return context;
}

test("DLQ-32: every tool mode is off for a model that cannot call tools, with a plain reason", () => {
    const note = "This model cannot use tools. Your message goes as plain chat.";
    for (const mode of ["auto", "pack", "custom"]) {
        const context = toolModeHarness({ mode });
        assert.deepEqual([...context.previewTools()], [], mode);
        assert.equal(context.toolPreview.textContent, note, mode);
        assert.equal(context.toolPreview.hidden, false, mode);
        context.renderSelectedTools();
        assert.equal(context.toolPickerToggle.classList.contains("hidden"), true, `${mode}: no Tools button`);
    }
    // Chat mode never used tools, so it needs no reason.
    const chat = toolModeHarness({ mode: "chat" });
    chat.previewTools();
    assert.equal(chat.toolPreview.textContent, "");
    assert.equal(chat.toolPreview.hidden, true);
});

test("DLQ-32: a model that lists tools, or one the node did not describe, keeps its tool modes", () => {
    for (const meta of [ABLE, UNDESCRIBED, null]) {
        const context = toolModeHarness({ meta });
        assert.deepEqual([...context.previewTools()], ["calc.eval"], meta?.id ?? "no model selected");
        assert.equal(context.toolPreview.textContent, "Auto · calc.eval");
        context.renderSelectedTools();
        assert.equal(context.toolPickerToggle.classList.contains("hidden"), false);
    }
});

test("DLQ-32: the tool picker does not open, and closes, while the model cannot call tools", () => {
    const closed = toolModeHarness();
    closed.setToolPickerOpen(true, "calc");
    assert.equal(closed.toolPicker.classList.contains("hidden"), true);
    assert.equal(closed.toolPickerToggle.attributes["aria-expanded"], "false");
    assert.equal(closed.searchFocused, undefined, "focus stays in the composer");
    // The model changed to one without tools while the picker was open.
    const open = toolModeHarness({ pickerOpen: true });
    open.renderSelectedTools();
    assert.equal(open.toolPicker.classList.contains("hidden"), true);
    const able = toolModeHarness({ meta: ABLE });
    able.setToolPickerOpen(true, "calc");
    assert.equal(able.toolPicker.classList.contains("hidden"), false);
    assert.equal(able.searchFocused, true);
});

test("a late frame from a prior run cannot advance the new run cursor", async () => {
    const source = appSource();
    const start = source.indexOf("async function watchToolRun(runId) {");
    const end = source.indexOf("\nasync function startToolRun()", start);
    assert.ok(start >= 0 && end > start);
    let releaseOld;
    let oldReaderStarted;
    const oldReading = new Promise((resolve) => { oldReaderStarted = resolve; });
    const oldFrame = new Promise((resolve) => { releaseOld = resolve; });
    const requested = [];
    const encode = (event) => new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`);
    const context = {
        activeToolRunId: "run_old",
        toolRunState: { runId: "run_old", cursor: 0, events: [] },
        toolRunStreamAbort: null,
        runLedgerRetry: { classList: { add() {}, remove() {} } },
        runLedgerReason: { textContent: "" },
        routerEndpoint: (path) => path,
        authHeaders: (headers) => headers,
        refreshToolRun: async (runId) => ({ status: runId === "run_new" ? "completed" : "running" }),
        TERMINAL_TOOL_RUNS: new Set(["completed"]),
        toolRunConversations: new Map(), notifyInBackground: () => {}, state: { sessionId: null },  // DLQ-13
        AbortController,
        TextDecoder,
        setTimeout,
        fetch: async (url) => {
            requested.push(url);
            if (url.includes("run_old")) {
                return { ok: true, body: { getReader: () => ({
                    read: async () => {
                        oldReaderStarted();
                        await oldFrame;
                        return { done: false, value: encode({ sequence: 99, kind: "terminal" }) };
                    }
                }) } };
            }
            let delivered = false;
            return { ok: true, body: { getReader: () => ({ read: async () => {
                if (delivered) return { done: true };
                delivered = true;
                return { done: false, value: encode({ sequence: 1, kind: "terminal" }) };
            } }) } };
        }
    };
    vm.createContext(context);
    vm.runInContext(`${source.slice(start, end)}\nglobalThis.watchToolRun = watchToolRun;`, context);
    const oldWatch = context.watchToolRun("run_old");
    await oldReading;
    context.toolRunStreamAbort.abort();
    context.activeToolRunId = "run_new";
    context.toolRunState = { runId: "run_new", cursor: 0, events: [] };
    const newWatch = context.watchToolRun("run_new");
    releaseOld();
    await Promise.all([oldWatch, newWatch]);
    assert.equal(context.toolRunState.cursor, 1);
    assert.deepEqual(context.toolRunState.events.map((event) => event.sequence), [1]);
    assert.ok(requested.some((url) => url.includes("run_new/events?stream=true&after=0")));
});

test("tool steps read as plain words, without doubled numbers, with raw output folded away", () => {
    const context = ledgerHarness();
    const call = (id, name, args) => ({ id, type: "function", function: { name, arguments: JSON.stringify(args) } });
    const result = (id, payload) => ({ role: "tool", tool_call_id: id, content: JSON.stringify(payload) });
    const run = {
        run_id: "run_t20", status: "completed", reason_code: "completed", terminal_explanation: null,
        snapshot: { steps: 2, pending_call: null, transcript: [
            { role: "user", content: "find it" },
            { role: "assistant", content: "", tool_calls: [
                call("a", "file.search", { query: "approvalPreview" }),
                call("b", "calc.eval", { expression: "2+2" }),
                call("c", "md.outline", { path: "x.md" }),
            ] },
            result("a", { status: "success", result: JSON.stringify({ matches: [{}, {}], path_matches: ["static/app.js"] }) }),
            result("b", { status: "success", result: JSON.stringify({ value: 4 }) }),
            result("c", { status: "error", result: "", error: "File not found; list or search the folder to check the path" }),
            { role: "assistant", content: "Found it." },
        ] },
    };
    context.renderToolRun(run);
    const steps = context.runLedgerEvents.children.map((item) => item.children[0].children[0].textContent);
    assert.match(context.runLedgerEvents.children[1].children[0].children[1].textContent, /2\+2/);
    assert.deepEqual(steps, [
        "✓ Searched files for “approvalPreview” · 2 matches, 1 file name",
        "✓ Calculated 2+2 · = 4",
        "✗ Outlined x.md · File not found; list or search the folder to check the path",
    ]);
    assert.ok(steps.every((line) => !/^\d+\./.test(line)));
    const [raw] = context.runLedgerTranscript.children;
    assert.equal(raw.children[0].textContent, "Raw tool output");
    assert.ok(raw.children.some((block) => block.textContent === "assistant: Found it."));
});

test("a call awaiting approval and a thinking model show as active steps", () => {
    const context = ledgerHarness();
    const steps = context.toolRunSteps({ status: "approval_required", snapshot: {
        pending_call: { call_id: "e" }, model_inflight: false,
        transcript: [{ role: "assistant", content: "", tool_calls: [
            { id: "e", function: { name: "file.edit", arguments: { path: "a.md" } } },
        ] }],
    } });
    assert.deepEqual(JSON.parse(JSON.stringify(steps)), [{ state: "active", text: "… Edit a.md · waiting for your approval" }]);
    const thinking = context.toolRunSteps({ status: "running", snapshot: { transcript: [], model_inflight: true } });
    assert.equal(thinking[0].text, "… Thinking");
    const direct = context.toolRunSteps({ status: "completed", snapshot: { transcript: [], model_inflight: false } });
    assert.equal(direct[0].text, "✓ Answered without using a tool");
    const textCall = context.toolRunSteps({ status: "completed", snapshot: {
        transcript: [], model_inflight: false, last_content: "Let me look. <function=file.search> <parameter=query>x</parameter>",
    } });
    assert.deepEqual(JSON.parse(JSON.stringify(textCall)), [{ state: "failed", text: "✗ The model wrote a tool call as text, so it did not run" }]);
    const syntaxAnswer = context.toolRunSteps({ status: "completed", snapshot: {
        transcript: [], model_inflight: false,
        last_content: "Calls look like `<function=file.search>`:\n```\n<function=file.search>\n<parameter=query>x</parameter>\n</function>\n```",
    } });
    assert.equal(syntaxAnswer[0].text, "✓ Answered without using a tool");
    assert.equal(context.looksLikeTextToolCall('<tool_call>{"name": "file.list"}</tool_call>'), true);
    assert.equal(context.looksLikeTextToolCall("The <function=x> tag opens a call. That is all."), false);
});
