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

test("DLQ-56: a run the router ended after its task failed says so, in the router's words", () => {
    const context = ledgerHarness();
    // What the run route returns for such a run; tests/test_agent_run_limits.py holds the route to this file.
    const failed = JSON.parse(readFileSync(new URL("./fixtures/davellm/run_task_failed.json", import.meta.url), "utf8")).run;
    context.TERMINAL_TOOL_RUNS.add("cancellation_failed");
    const run = { run_id: "run_t20", snapshot: { transcript: [], steps: 1, pending_call: null }, ...failed };
    context.renderToolRun(run);
    assert.equal(context.runLedgerStatus.textContent, "cancellation failed");
    assert.equal(context.runLedgerReason.textContent, failed.terminal_explanation.message);
    assert.match(context.runLedgerReason.textContent, /^The router ended this run after an error of its own\./);
    // The same ending without that cause keeps the plain reason line.
    context.renderToolRun({ ...run, terminal_explanation: null });
    assert.equal(context.runLedgerReason.textContent, "Finished: cancellation failed");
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
        projects: [], selectedProjectId: "", currentConversation: () => null,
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

test("file hints explain the missing folder and preserve approval in Auto", () => {
    const ui = toolModeHarness({ meta: ABLE, prompt: "Edit notes.md and replace the heading" });
    ui.availableTools["file.edit"] = { approval_required: true, permission: "write" };
    ui.projects = [{ project_id: "p", output_directory: "" }];
    ui.currentConversation = () => ({ project_id: "p" });
    assert.ok(!ui.previewTools().includes("file.edit"));
    assert.match(ui.toolPreview.textContent, /output folder/i);
    ui.projects[0].output_directory = "/docs";
    assert.ok(!ui.previewTools().includes("file.edit"));
    assert.match(ui.toolPreview.textContent, /file\.edit.*approval/i);
    ui.toolMode.value = "custom";
    ui.projects[0].output_directory = "";
    ui.selectedToolNames.add("file.edit");
    ui.previewTools();
    assert.match(ui.toolPreview.textContent, /Project Home/);
});

test("DLQ-133: the page says so when Auto picks nothing, and only then", () => {
    const nothing = "Auto · no tools picked. Your message goes as plain chat.";
    const ui = toolModeHarness({ meta: ABLE, prompt: "Tell me a joke" });
    assert.deepEqual([...ui.previewTools()], []);
    assert.equal(ui.toolPreview.textContent, nothing);
    assert.equal(ui.toolPreview.hidden, false);
    // An empty box, a pick and the other modes say what they said before.
    for (const [mode, prompt, label] of [["auto", "  ", ""], ["auto", "Calculate 7 * 6", "Auto · calc.eval"],
        ["chat", "Tell me a joke", ""], ["custom", "Tell me a joke", ""]]) {
        ui.toolMode.value = mode;
        ui.promptInput.value = prompt;
        ui.previewTools();
        assert.equal(ui.toolPreview.textContent, label, `${mode}: ${prompt}`);
        assert.equal(ui.toolPreview.hidden, !label, `${mode}: ${prompt}`);
    }
    // A change to a document gets the reason Auto cannot make it, in place of the note.
    ui.toolMode.value = "auto";
    ui.availableTools["file.edit"] = { approval_required: true, permission: "write_files" };
    for (const prompt of ["Change the title of the tools setup guide", "Edit notes.md and replace the heading"]) {
        ui.promptInput.value = prompt;
        ui.previewTools();
        assert.match(ui.toolPreview.textContent, /^Auto cannot change files\. Choose Custom/, prompt);
    }
    // A router that offers no tools shows no tool mode, so there is nothing to explain.
    ui.promptInput.value = "Tell me a joke";
    ui.toolMode.classList.toggle("hidden", true);
    ui.previewTools();
    assert.equal(ui.toolPreview.hidden, true);
});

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

// DLQ-42: the router answers a decision at once and the approved work goes on without the request.
// The run card with an approval on it, in a page that keeps what a click would do.
function approvalHarness({ watching = true } = {}) {
    class Element {
        constructor(tag) {
            this.tag = tag;
            this.textContent = "";
            this.children = [];
            this.dataset = {};
            this.listeners = {};
            this.classList = { add() {}, remove() {}, toggle() {} };
        }
        replaceChildren(...children) { this.children = children; }
        prepend(...children) { this.children.unshift(...children); }
        append(...children) { this.children.push(...children); }
        appendChild(child) { this.children.push(child); }
        addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
        querySelectorAll(tag) { return this.children.filter((child) => child.tag === tag); }
        focus() {}
    }
    const source = appSource();
    const start = source.indexOf("function renderToolRun(run) {");
    const end = source.indexOf("\nasync function attachNotionContext", start);
    const context = {
        activeToolRunId: "run_t20", toolRunState: { runId: "run_t20", cursor: 0, events: [] },
        toolRunStreamAbort: watching ? { abort() {} } : null,
        TERMINAL_TOOL_RUNS: new Set(["completed", "approval_rejected"]),
        toolRunConversations: new Map(), notifyInBackground: () => {}, state: { sessionId: null },
        approvalPreview: () => null, queuedEdits: () => [],
        followed: [], answers: [],
        document: { createElement: (tag) => new Element(tag) },
        ...Object.fromEntries(["runLedger", "runLedgerStatus", "runLedgerReason", "runLedgerEvents",
            "runLedgerTranscript", "runLedgerApproval", "runLedgerStop"].map((key) => [key, new Element("div")])),
    };
    context.setToolRunClosable = () => {};
    context.followToolRun = (id) => { context.followed.push(id); };
    // The decision request stays open until the test answers it, as a request on the wire does.
    context.toolRunRequest = () => new Promise((resolve, reject) => { context.answers.push({ resolve, reject }); });
    vm.createContext(context);
    vm.runInContext(source.slice(start, end), context);
    context.press = (label) => {
        const actions = context.runLedgerApproval.children.find((child) => child.querySelectorAll("button").length);
        return actions.querySelectorAll("button").find((button) => button.textContent === label).listeners.click[0]();
    };
    return context;
}

const waitingFor = (callId, version) => ({
    run_id: "run_t20", status: "approval_required", reason_code: "approval_required", terminal_explanation: null,
    snapshot: { optimistic_version: version, transcript: [], steps: 1, model_inflight: false, pending_call: {
        call_id: callId, tool_name: "file.edit", permission: "write_files", arguments: { path: "notes.md" },
        digest: "d".repeat(64), definition_fingerprint: "f".repeat(64), nonce: "n", remaining_calls: [],
    } },
});
const working = (version) => ({
    run_id: "run_t20", status: "running", reason_code: "running", terminal_explanation: null,
    snapshot: { optimistic_version: version, transcript: [], steps: 1, model_inflight: true, pending_call: null },
});

test("DLQ-42: a decision's answer that is older than what the watch has drawn does not replace it", async () => {
    const context = approvalHarness();
    context.renderToolRun(waitingFor("call_first", 5));
    const pressed = context.press("Approve once");
    // The approved edit ran and the run paused at the next edit. The watch drew that pause before the
    // answer to the decision, which the router sent while the edit was still running, was handled.
    context.renderToolRun(waitingFor("call_second", 9));
    context.answers[0].resolve(working(6));
    await pressed;
    assert.equal(context.runLedgerApproval.dataset.callId, "call_second", "the next approval stays on the card");
    assert.equal(context.runLedgerStatus.textContent, "approval required");
    assert.deepEqual(context.followed, [], "the watch is running, so nothing more is started");
});

test("DLQ-42: an answer that is newer than what is drawn is drawn at once", async () => {
    const context = approvalHarness();
    context.renderToolRun(waitingFor("call_first", 5));
    const pressed = context.press("Approve once");
    context.answers[0].resolve(waitingFor("call_second", 9));
    await pressed;
    assert.equal(context.runLedgerApproval.dataset.callId, "call_second");
    // The same snapshot again, as Retry save draws it, is not held back.
    context.runLedgerStatus.textContent = "";
    context.renderToolRun(waitingFor("call_second", 9));
    assert.equal(context.runLedgerStatus.textContent, "approval required");
});

test("DLQ-42: after a decision the run is followed again when its watch had given up", async () => {
    const lost = approvalHarness({ watching: false });
    lost.renderToolRun(waitingFor("call_first", 5));
    const pressed = lost.press("Approve once");
    lost.answers[0].resolve(working(6));
    await pressed;
    assert.equal(lost.runLedgerStatus.textContent, "running");
    assert.deepEqual(lost.followed, ["run_t20"], "nothing else would show how the approved work ends");
    // A rejection ends the run in the answer; the saved result still has to be fetched once.
    const rejected = approvalHarness({ watching: false });
    rejected.renderToolRun(waitingFor("call_first", 5));
    const refused = rejected.press("Reject");
    rejected.answers[0].resolve({ ...working(6), status: "approval_rejected", reason_code: "approval_rejected" });
    await refused;
    assert.deepEqual(rejected.followed, ["run_t20"]);
    // A decision the router refused changes nothing: the buttons come back and no watch starts.
    const failed = approvalHarness({ watching: false });
    failed.renderToolRun(waitingFor("call_first", 5));
    const again = failed.press("Approve once");
    failed.answers[0].reject(new Error("Pending call changed"));
    await again;
    assert.equal(failed.runLedgerReason.textContent, "Pending call changed");
    assert.deepEqual(failed.followed, []);
    // The reader moved to another run while the request was out: its card is left alone.
    const moved = approvalHarness({ watching: false });
    moved.renderToolRun(waitingFor("call_first", 5));
    const late = moved.press("Approve once");
    moved.activeToolRunId = "run_other";
    moved.answers[0].resolve(working(6));
    await late;
    assert.deepEqual(moved.followed, []);
});

function followHarness(refreshToolRun) {
    const source = appSource();
    const slice = (from, to) => {
        const start = source.indexOf(from);
        const end = source.indexOf(to, start);
        assert.ok(start >= 0 && end > start, from);
        return source.slice(start, end);
    };
    const context = {
        activeToolRunId: "run_t20", toolRunWatcher: null, aborted: 0, watched: [], retry: [],
        TERMINAL_TOOL_RUNS: new Set(["completed"]),
        refreshToolRun,
    };
    context.toolRunStreamAbort = { abort() { context.aborted += 1; } };
    context.runLedgerRetry = {
        classList: { add: (name) => context.retry.push(`hide:${name}`), remove: (name) => context.retry.push(`show:${name}`) },
        addEventListener(type, listener) { context.reconnect = listener; },
    };
    context.watchToolRun = async (id) => { context.watched.push(id); };
    vm.createContext(context);
    vm.runInContext([
        slice("function followToolRun(id) {", "\n}\n") + "\n}",
        slice("runLedgerRetry.addEventListener(\"click\"", "\n});\n") + "\n});",
        "globalThis.watcher = () => toolRunWatcher;",
    ].join("\n"), context);
    return context;
}

test("DLQ-42: following a run again reads its state, then watches it unless it has ended", async () => {
    const live = followHarness(async () => ({ status: "running" }));
    live.followToolRun("run_t20");
    await live.watcher();
    assert.deepEqual([live.aborted, live.watched, live.retry], [1, ["run_t20"], ["hide:hidden"]]);
    const ended = followHarness(async () => ({ status: "completed" }));
    ended.followToolRun("run_t20");
    await ended.watcher();
    assert.deepEqual(ended.watched, [], "a run that has ended needs no watch");
    const unreachable = followHarness(async () => { throw new Error("offline"); });
    unreachable.followToolRun("run_t20");
    await unreachable.watcher();
    assert.deepEqual(unreachable.retry, ["hide:hidden", "show:hidden"], "Reconnect comes back when the router is out of reach");
    // The Reconnect button is the same step, for the run on the card.
    const button = followHarness(async () => ({ status: "running" }));
    button.reconnect();
    await button.watcher();
    assert.deepEqual(button.watched, ["run_t20"]);
    button.activeToolRunId = null;
    button.reconnect();
    assert.deepEqual(button.watched, ["run_t20"], "no run on the card, nothing to follow");
});

test("DLQ-42: a second watch on a run ends the first, so one decision and one Reconnect leave one watch", async () => {
    const source = appSource();
    const start = source.indexOf("async function watchToolRun(runId) {");
    const end = source.indexOf("\nasync function startToolRun()", start);
    const signals = [];
    const context = {
        activeToolRunId: "run_t20", toolRunState: { runId: "run_t20", cursor: 0, events: [] },
        toolRunStreamAbort: null,
        runLedgerRetry: { classList: { add() {}, remove() {} } }, runLedgerReason: { textContent: "" },
        routerEndpoint: (path) => path, authHeaders: (headers) => headers,
        refreshToolRun: async () => ({ status: "running" }),
        TERMINAL_TOOL_RUNS: new Set(["completed"]),
        AbortController, TextDecoder, setTimeout,
        // A stream that stays open until its request is aborted, as the router's does for a live run.
        fetch: async (_url, { signal }) => {
            signals.push(signal);
            return { ok: true, body: { getReader: () => ({
                read: () => new Promise((resolve) => signal.addEventListener("abort", () => resolve({ done: true }))),
            }) } };
        },
    };
    vm.createContext(context);
    vm.runInContext(`${source.slice(start, end)}\nglobalThis.watchToolRun = watchToolRun;`, context);
    const first = context.watchToolRun("run_t20");
    await new Promise((resolve) => setTimeout(resolve, 0));
    const second = context.watchToolRun("run_t20");
    await first;  // the first watch ends by itself; before, both kept reading the same run
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.deepEqual(signals.map((signal) => signal.aborted), [true, false]);
    context.toolRunStreamAbort.abort();
    await second;
});

test("the steps the router saved read as they did on the run's card, and older runs as before", () => {
    const context = ledgerHarness();
    const source = appSource();
    const start = source.indexOf("function savedStepText(call) {");
    vm.runInContext(source.slice(start, source.indexOf("\nfunction archiveToolActivity", start)), context);
    context.addRunRecovery = () => {};
    const calls = [
        { name: "file.read_lines", status: "success", duration_ms: 3, input: '{"path":"a.md"}',
            output: '{"start_line":1,"line_count":2,"total_lines":9,"text":"<b>one</b>"}' },
        { name: "md.outline", status: "failed", input: '{"path":"x.md"}', error: "File not found" },
        { name: "file.write", status: "not run", input: '{"path":"b.txt","content":"new"}' },
        { name: "file.list", status: "success", summary: "Entries: 80", input: "{}", output: '{"entries": [… [9 more characters not saved]' },
        { name: "git.log", status: "success", summary: "Commits returned: 2", dropped: true },
    ];
    const view = context.savedActivity({ status: "completed", calls }, "look");
    const rows = view.children.slice(1, 1 + calls.length);
    assert.deepEqual(rows.map((row) => row.children[0].textContent), [
        "✓ Read a.md · lines 1–2 of 9", "✗ Outlined x.md · File not found", "– Write b.txt · not run",
        "✓ Listed the tool root · Entries: 80", "git.log · success · Commits returned: 2",
    ]);
    assert.equal(rows[1].className, "run-step run-step-failed");
    assert.match(rows[0].children[2].textContent, /"path": "a.md"[\s\S]*<b>one<\/b>/);  // text, never markup
    assert.match(rows[1].children[2].textContent, /File not found$/);
    assert.equal(rows[4].children.length, 2, "a step without saved details has no block for them");
    assert.match(view.children.at(-1).textContent, /size limit/);
    const note = (steps) => context.savedActivity({ status: "completed", calls: steps }, "look").children.at(-1).textContent;
    assert.match(note(calls.slice(0, 1)), /^Saved with the chat/);
    assert.match(note([{ name: "file.read", status: "success" }]), /^Saved summary only/);
    assert.equal(note([]), "Model answered without tools");
});
