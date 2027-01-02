import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import promptContract from "../static/prompt-contract.js";
import "../static/tool-routing.js";
import { appSource } from "./app_source.mjs";

// What the routes return for a run the node refused for missing tool support (held by tests/test_tool_capable_models.py).
const NOT_OFFERED = JSON.parse(readFileSync(new URL("./fixtures/davellm/tool_not_offered.json", import.meta.url), "utf8"));
const REFUSED = JSON.parse(readFileSync(new URL("./fixtures/davellm/node_refused_tools.json", import.meta.url), "utf8"));
// What the routes return for a run the router ended after its task failed (held by tests/test_agent_run_limits.py).
const TASK_FAILED = JSON.parse(readFileSync(new URL("./fixtures/davellm/run_task_failed.json", import.meta.url), "utf8"));
// What the routes send for a reply the node ended without its final line (held by tests/test_stream_persistence.py).
const EARLY_END = JSON.parse(readFileSync(new URL("./fixtures/davellm/stream_ended_early.json", import.meta.url), "utf8"));
// DLQ-58: what /chat/stream sends when a reply uses its whole output limit before any answer (held by
// tests/test_vision_thinking_budget.py), and the inventory entries of the models that answered.
const OUTPUT_LIMIT = JSON.parse(readFileSync(new URL("./fixtures/davellm/output_limit.json", import.meta.url), "utf8")).cases;
const INVENTORY = JSON.parse(readFileSync(new URL("./fixtures/davellm/model_inventory.json", import.meta.url), "utf8")).models;
const catalog = Object.fromEntries(["calc.eval", "file.read", "file.read_lines", "git.log",
    "git.diff", "git.show", "git.status", "system.info", "dmx.patch_check"].map(name =>
    [name, { permission: "read_files", approval_required: false }]));
catalog["file.write"] = { permission: "write_files", approval_required: true };
catalog["web.read"] = { permission: "public_network", approval_required: false };
const route = (prompt, overrides = {}) => globalThis.DaveToolRouting.choose({
    mode: "auto", prompt, selected: new Set(["file.write"]), catalog, ...overrides
});

test("Auto selects a narrow set for real project prompts", () => {
    assert.deepEqual(route("Review the last pull on DaveLLM"), ["git.log", "git.diff"]);
    assert.deepEqual(route("Read VERSION then show the latest commit"), ["git.log", "file.read"]);
    assert.deepEqual(route("Read lines 10-20 in app.py"), ["file.read_lines"]);
    assert.deepEqual(route("Calculate 37 * 48"), ["calc.eval"]);
    assert.deepEqual(route("Check the DMX patch"), ["dmx.patch_check"]);
    assert.deepEqual(route("Read https://example.org/doc"), ["web.read"]);
});

test("Chat, unsupported requests, attachments and ordinary conversation skip tools", () => {
    for (const prompt of ["Hi there", "How do I check git status?", "No tools, calculate 5 * 8",
        "What is Python 3?", "Plan a party for 2026-12-25", "file.write", "shell.exec"]) {
        assert.deepEqual(route(prompt), []);
    }
    for (const opts of [{ mode: "chat" }, { attached: true }, { catalog: {} },
        { catalog: { "calc.eval": { permission: "read", approval_required: true } } }]) {
        assert.deepEqual(route("Calculate 7 * 6", opts), []);
    }
});

test("Auto offers the web tools for the news and for a site's top story", () => {
    const web = { permission: "public_network", approval_required: false };
    const files = { ...catalog, "web.search": web, "web.fetch": web };
    const ask = (prompt, tools = files) => route(prompt, { catalog: tools });
    for (const prompt of ["whats the top story on drudge report today", "What's the main headline on cnn.com right now?",
        "Check the latest headlines on example.com", "latest news about the harbor bridge", "Latest news on the Harbor project files", "What is in the news?", "today's headlines"]) {
        assert.deepEqual(ask(prompt), ["web.search", "web.read"], prompt);
    }
    // Only installed tools are offered, and none when the draft asks for none.
    assert.deepEqual(ask("whats the top story on drudge report today", catalog), ["web.read"]);
    assert.deepEqual(ask("No tools: whats the top story today"), []);
    // A story to write, or one of Dave's own work, stays off the web.
    for (const prompt of ["Write a top story for the school paper", "What is the top story in the sprint backlog?",
        "Summarize the latest news from this project", "Tell me a story", "Give me a headline for this post"]) {
        assert.deepEqual(ask(prompt), [], prompt);
    }
});

// DLQ-133: everyday requests. The catalog is what the router offers with the extended tools on, read from its manifest.
const MANIFEST = JSON.parse(readFileSync(new URL("../docs/DAVEHARNESS_CAPABILITIES.json", import.meta.url), "utf8")).tools;
const withFlags = (...flags) => Object.fromEntries(Object.entries(MANIFEST)
    .filter(([, tool]) => tool.requires_flags.every((flag) => flags.includes(flag))));
const installedTools = withFlags("DAVE_ENABLE_TOOLS", "DAVE_ENABLE_EXTENDED_TOOLS");
const everyTool = withFlags(...new Set(Object.values(MANIFEST).flatMap((tool) => tool.requires_flags)));
const everyday = (prompt, catalog = installedTools) => route(prompt, { catalog });

test("DLQ-133: Auto picks a fitting tool for everyday requests", () => {
    for (const [prompt, tools] of [
        ["Which machines are up right now?", ["cluster.status"]],
        ["Are all the nodes online?", ["cluster.status"]],
        ["What is new in the latest Ollama release?", ["web.search", "web.read"]],
        ["What\u2019s the weather in Philadelphia tomorrow?", ["web.search", "web.read"]],
        ["How much does an RTX 3090 cost right now?", ["web.search", "web.read"]],
        ["Who won the game last night?", ["web.search", "web.read"]],
        ["Will it rain tomorrow?", ["web.search", "web.read"]],
        ["Which files mention the patch bay?", ["file.search"]],
        ["What is the latest driver for my capture card?", ["web.search", "web.read"]],
        ["Search the web for switcher firmware", ["web.search", "web.read"]],
        ["Are there any secrets written down in the docs folder?", ["file.search"]],
        ["Where is the approval preview built? Name the file and the function.", ["file.search", "file.read_lines"]],
        ["Where is the retry limit defined?", ["file.search", "file.read_lines"]],
        ["What does README.md say?", ["file.read"]],
        ["What's in config.yaml?", ["file.read"]],
        ["What does the readme say about setup?", ["file.search", "file.read"]],
        ["Which files have changes that are not committed yet?", ["git.status"]],
        ["What did we say about ComfyUI last week?", ["chat.search"]],
        ["What's on the project notepad?", ["project.notepad.read"]],
        ["Show the artifacts of this project", ["project.artifacts"]],
        ["Read the Install section of docs/setup.md", ["md.section", "file.read"]],
    ]) assert.deepEqual(everyday(prompt).sort(), [...tools].sort(), prompt);
    assert.deepEqual(everyday("Three things, please: the newest version in the release notes, which file has changes that are not "
        + "committed yet, and the names of the files in the src folder.").sort(), ["file.list", "file.read", "file.search", "git.status"]);
    // With Tools100 installed, sums, time zones and a scan for secrets have a tool of their own.
    assert.deepEqual(everyday("What is 18% of 2,340, plus 125?", everyTool), ["calc.eval"]);
    assert.deepEqual(everyday("If it is 3 pm in New York, what time is it in Tokyo?", everyTool), ["time.convert"]);
    assert.deepEqual(everyday("Are there any secrets written down in the docs folder?", everyTool), ["secret.scan", "file.search"]);
});

test("DLQ-133: Auto leaves ordinary talk, writing and a request for no tools alone", () => {
    for (const prompt of ["Hi there", "Thanks, that helps", "Write a poem about the weather", "What is Python 3?",
        "Explain how DNS works", "How do I find the files in a folder?", "How can I see my recent commits?",
        "Where was the Eiffel Tower built?", "What does recursion do?", "What does Node.js do?", "Write a function that adds two numbers",
        "Draft an email about the price of the new console", "What file format is best for a logo?", "Who wrote Hamlet?",
        "What is the latest version of my essay missing?", "Is the front door secret a good plot?", "The machine is running late",
        "Which section of the orchestra plays first?", "Don\u2019t use tools. Which machines are up?", "No tools: what is the weather?",
        "I paid too much right now I am broke", "Summarize the meeting in three lines", "Yes, do that",
        "I read the latest update and I hate it", "In a graph, which nodes are connected to the root?"]) {
        assert.deepEqual(everyday(prompt, everyTool), [], prompt);
    }
    // Dave's own work is looked up at home, never on the web.
    for (const prompt of ["What is the latest version of this project?", "What is new in the latest DaveLLM release?",
        "What is the newest version in the release notes?", "latest release of our app"]) {
        assert.ok(!everyday(prompt).some((name) => name.startsWith("web.")), prompt);
    }
});

test("DLQ-133: a long pasted draft is read fast enough for every key press", () => {
    // Each pattern reads on for a bounded number of characters, so the time grows with the length and no faster.
    for (const part of ["1,1.", "which file ", "where the ", "who is how much is ", "secrets ", "latest a "]) {
        const started = performance.now();
        everyday(part.repeat(Math.ceil(100_000 / part.length)), everyTool);
        assert.ok(performance.now() - started < 1500, part);
    }
});

test("DLQ-133: whatever the words, Auto never offers a tool that writes or asks", () => {
    const safe = (name, tools) => tools[name].approval_required === false && (["read", "read_files", "read_system"].includes(tools[name].permission)
        || ["web.search", "web.read"].includes(name));
    const names = Object.keys(everyTool).join(" ");
    for (const prompt of [names, "Change the title of the setup guide", "Delete the docs folder", "Edit README.md and push it",
        "Append a line to notes.md", ...Object.keys(everyTool).map((name) => `use ${name} now`)]) {
        const picked = everyday(prompt, everyTool);
        assert.ok(picked.length <= 4 && picked.every((name) => safe(name, everyTool)), `${prompt}: ${picked}`);
    }
});

test("Custom uses only available user selections and Auto caps its schemas", () => {
    assert.deepEqual(route("git.log", { mode: "custom", selected: ["missing", "file.write"] }), ["file.write"]);
    assert.deepEqual(route("git.log", { mode: "custom", selected: [] }), []);
    assert.equal(route("git.status git.log git.diff git.show calc.eval").length, 4);
});

// DLQ-61: a Markdown tool needs a path, so a draft that names none also gets the tools that find one.
const readTool = { permission: "read", approval_required: false };
const documentTools = { ...catalog, "md.outline": readTool, "md.section": readTool, "file.search": readTool, "file.list": readTool };
const documentRoute = (prompt, overrides = {}) => route(prompt, { catalog: documentTools, ...overrides });

test("Auto offers the search tools beside a Markdown tool when the draft names no path", () => {
    assert.deepEqual(documentRoute("Outline of the setup guide"), ["md.outline", "file.search", "file.list"]);
    assert.deepEqual(documentRoute("Which headings in the operations runbook cover a restart?"), ["md.outline", "file.search", "file.list"]);
    assert.deepEqual(documentRoute("Use md.section for the install part of the guide"), ["md.section", "file.search", "file.list"]);
    // A tool's own name is no file name, and neither are a slash between two words, a version or "e.g.".
    assert.deepEqual(documentRoute("md.outline and md.section for the setup guide"), ["md.outline", "md.section", "file.search", "file.list"]);
    assert.deepEqual(documentRoute("Outline of the client/server guide, e.g. for version 2.1"), ["md.outline", "file.search", "file.list"]);
    // A search tool the draft selects itself is not offered twice.
    assert.deepEqual(documentRoute("Find the setup guide in the repo and give me the outline of it"), ["file.search", "md.outline", "file.list"]);
});

test("Auto leaves a draft that names a path, or holds an address, as it was", () => {
    for (const prompt of ["Outline of docs/setup.md", "Headings in README.md", "Outline of ~/notes/plan",
        "Outline of /srv/notes/plan", "md.outline C:\\docs\\guide.md", "Outline of https://example.org/guide"]) {
        assert.deepEqual(documentRoute(prompt), ["md.outline"], prompt);
    }
    assert.deepEqual(documentRoute("Use md.section on ./notes/guide for the install part"), ["md.section"]);
    assert.deepEqual(documentRoute("Calculate 37 * 48"), ["calc.eval"]);
});

test("The search tools come only when installed and free of approval, and inside the cap of four", () => {
    const { "file.search": dropped, ...withoutSearch } = documentTools;
    assert.deepEqual(route("Outline of the setup guide", { catalog: withoutSearch }), ["md.outline", "file.list"]);
    const gated = { ...documentTools, "file.list": { permission: "read", approval_required: true } };
    assert.deepEqual(route("Outline of the setup guide", { catalog: gated }), ["md.outline", "file.search"]);
    const { "md.outline": none, ...withoutOutline } = documentTools;
    assert.deepEqual(route("Outline of the setup guide", { catalog: withoutOutline }), []);
    assert.deepEqual(documentRoute("git.status git.log git.diff md.outline for the setup guide"),
        ["git.status", "git.log", "git.diff", "md.outline"]);
    // The other modes send what they sent before.
    assert.deepEqual(documentRoute("Outline of the setup guide", { mode: "custom", selected: ["md.outline"] }), ["md.outline"]);
    assert.deepEqual(documentRoute("Outline of the setup guide", { mode: "chat" }), []);
});

const source = appSource().replaceAll("\r\n", "\n");

// One top-level function from app.js, so it runs against stubs without the DOM.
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

function classes(initial = []) {
    const set = new Set(initial);
    return {
        add: (name) => set.add(name),
        remove: (name) => set.delete(name),
        toggle: (name, on) => (on ? set.add(name) : set.delete(name)),
        contains: (name) => set.has(name),
    };
}

function element(initialClasses = []) {
    return {
        textContent: "", title: "", disabled: false, attributes: {}, dataset: {}, focused: false,
        classList: classes(initialClasses),
        setAttribute(name, value) { this.attributes[name] = value; },
        replaceChildren() { this.children = []; },
        scrollIntoView() {},
        focus() { this.focused = true; },
    };
}

test("the Send button says Stop while a reply streams and Send after", () => {
    const sendBtn = element();
    const responseBox = element();
    const context = load(["setStreamingUi"], { sendBtn, responseBox });
    context.setStreamingUi(true);
    assert.equal(sendBtn.textContent, "Stop");
    assert.equal(sendBtn.attributes["aria-label"], "Stop the reply");
    assert.ok(sendBtn.classList.contains("is-stop"));
    assert.equal(responseBox.attributes["aria-busy"], "true");
    context.setStreamingUi(false);
    assert.equal(sendBtn.textContent, "Send");
    assert.equal(sendBtn.attributes["aria-label"], "Send message");
    assert.equal(responseBox.attributes["aria-busy"], "false");
    assert.ok(!sendBtn.classList.contains("is-stop"));
});

test("Enter during a streaming reply keeps the draft instead of starting a second reply", async () => {
    const notices = [];
    const promptInput = { value: "next question" };
    const context = load(["sendMessage"], {
        approvalBusy: false,
        state: { streaming: true },
        promptInput,
        notifyConsole: (message) => notices.push(message),
    });
    await context.sendMessage();
    assert.equal(promptInput.value, "next question");
    assert.deepEqual(notices, ["A reply is still being written. Press Stop to end it, or wait for it to finish. Your draft is kept."]);
});

function ledgerContext(overrides = {}) {
    const runLedger = element(["hidden"]);
    const aborted = [];
    const context = {
        toolRunClosable: true,
        activeToolRunId: null,
        toolRunState: { runId: null, cursor: 0, events: [] },
        toolRunStreamAbort: { abort: () => aborted.push(true) },
        runLedger,
        responseBox: { appendChild(node) { node.isConnected = true; } },
        runLedgerClose: element(["hidden"]),
        runLedgerRetry: element(),
        runLedgerReason: element(),
        runLedgerEvents: element(),
        runLedgerTranscript: element(),
        runLedgerApproval: element(),
        runLedgerStatus: element(),
        runLedgerStop: element(),
        promptInput: element(),
        aborted,
        ...overrides,
    };
    return load(["setToolRunClosable", "closeToolRun", "showToolRunNotice"], context);
}

test("inline summaries stay scoped to the turn, collapse successes and expose failures", () => {
    const inlineRuns = new Map();
    const sourceList = {
        querySelector: () => null,
        cloneNode: () => ({ removeAttribute(name) { assert.equal(name, "id"); } }),
    };
    const context = load(["runCause", "liveRunCause", "addRunRecovery", "savedStepText", "savedActivity", "archiveToolActivity"], {
        inlineRuns, runLedgerEvents: sourceList, runLedgerTranscript: sourceList,
        runLedgerReason: { textContent: "Stopped" },
        document: { createElement: () => ({ children: [], addEventListener() {}, append(...children) { this.children.push(...children); } }) },
    });
    const run = { status: "completed", snapshot: { transcript: [{ role: "assistant" }, { role: "tool" }] } };
    context.archiveToolActivity(run, { conversationId: "a", index: 0, prompt: "same" });
    context.archiveToolActivity({ ...run, status: "cancelled" }, { conversationId: "b", index: 0, prompt: "same" });
    const success = inlineRuns.get('["a",0]').details;
    assert.equal(success.open, false);
    assert.equal(success.children[0].textContent, "1 tool call");
    assert.equal(success.children.length, 3);
    assert.equal(inlineRuns.get('["b",0]').details.open, true);
    context.archiveToolActivity({ status: "completed" }, { conversationId: "a", index: 2, prompt: "retry" });
    assert.equal(inlineRuns.get('["a",2]').details.children[0].textContent, "Model answered without tools");
    const restored = context.savedActivity({ status: "approval_rejected", calls: [{ name: "file.write", status: "not run" }] }, "test");
    assert.equal(restored.open, true);
    assert.equal(restored.children.at(-1).textContent, "Edit request");
    assert.match(restored.children[1].children[0].textContent, /file.write · not run/);
});

for (const [name, RUN] of [["DLQ-32: a run the node refused for missing tool support", REFUSED],
    ["L13: a run that called a tool that was not offered", NOT_OFFERED],
    ["DLQ-56: a run the router ended after its task failed", TASK_FAILED]]) {
test(`${name} keeps its cause when archived and after a reload`, () => {
    const inlineRuns = new Map();
    const sourceList = { querySelector: () => null, cloneNode: () => ({ removeAttribute() {} }) };
    const cause = RUN.saved_activity.message;
    const context = load(["runCause", "liveRunCause", "addRunRecovery", "savedActivity", "archiveToolActivity"], {
        inlineRuns, runLedgerEvents: sourceList, runLedgerTranscript: sourceList,
        runLedgerReason: { textContent: cause },  // what the run card shows for this run
        document: { createElement: () => ({ children: [], addEventListener() {}, append(...children) { this.children.push(...children); } }) },
    });
    context.archiveToolActivity({ run_id: "run_1", snapshot: { transcript: [] }, ...RUN.run },
        { conversationId: "a", index: 0, prompt: "list the files" });
    const archived = inlineRuns.get('["a",0]').details;
    const reloaded = context.savedActivity(RUN.saved_activity, "list the files");
    // What a run that ended with this status reads when no cause is named.
    const general = context.savedActivity({ status: RUN.run.status, calls: [] }, "list the files").children.at(-2).textContent;
    assert.notEqual(general, cause);
    for (const view of [archived, reloaded]) {
        const lines = view.children.map((child) => child.textContent);
        assert.equal(view.open, true);
        assert.equal(lines[0], `Tool activity · ${RUN.run.status.replaceAll("_", " ")}`);
        // The cause stands in for the general advice of that status, once.
        assert.equal(lines.filter((line) => line === cause).length, 1);
        assert.ok(!lines.includes(general));
        assert.equal(lines.at(-1), "Edit request");
    }
    // Any other model error keeps the general advice.
    const plain = context.savedActivity({ status: "model_error", calls: [] }, "list the files");
    assert.equal(plain.children.at(-2).textContent, "The model could not finish. Check the selected node and model.");
});
}

test("a finished run's card closes and clears; a live run's card stays", () => {
    const context = ledgerContext({ activeToolRunId: "run_1", toolRunState: { runId: "run_1", cursor: 5, events: [{}] } });
    context.runLedger.classList.remove("hidden");
    context.setToolRunClosable(false);  // running
    assert.ok(context.runLedgerClose.classList.contains("hidden"));
    context.closeToolRun();
    assert.ok(!context.runLedger.classList.contains("hidden"));
    assert.equal(context.activeToolRunId, "run_1");

    context.setToolRunClosable(true);  // cancelled, completed or another terminal status
    assert.ok(!context.runLedgerClose.classList.contains("hidden"));
    context.closeToolRun();
    assert.ok(context.runLedger.classList.contains("hidden"));
    assert.equal(context.activeToolRunId, null);
    assert.equal(JSON.stringify(context.toolRunState), JSON.stringify({ runId: null, cursor: 0, events: [] }));
    assert.equal(context.aborted.length, 1);
    assert.equal(context.runLedgerStatus.textContent, "Ready");
    assert.ok(context.promptInput.focused);  // main replaced Run tools with the composer tool picker
});

test("a start that fails shows a closable notice but never hides a live run", () => {
    const idle = ledgerContext();
    idle.showToolRunNotice("Enter a message and select a node and model first.");
    assert.ok(!idle.runLedger.classList.contains("hidden"));
    assert.equal(idle.toolRunClosable, true);
    assert.ok(!idle.runLedgerClose.classList.contains("hidden"));

    const live = ledgerContext({ activeToolRunId: "run_2", toolRunClosable: false });
    live.runLedger.classList.remove("hidden");
    live.showToolRunNotice("Run request failed (500)");
    assert.equal(live.toolRunClosable, false);
    assert.equal(live.runLedgerReason.textContent, "Run request failed (500)");
});

test("the size check renders only the latest draft's answer", async () => {
    const rendered = [];
    const pending = [];
    const context = load(["schedulePromptSizeCheck", "runPromptSizeCheck", "composerPromptWarning"], {
        PROMPT_SIZE_DEBOUNCE_MS: 600,
        promptSizeTimer: null, promptSizeAbort: null, promptSizeSeq: 0,
        promptInput: { value: "draft" },
        supportFlag: { checked: false },
        state: { selectedNode: "duncan", modelMeta: { "gpt-oss:120b": {} }, sessionId: "c1" },
        modelSelect: { value: "gpt-oss:120b" },
        currentConversation: () => ({ project_id: "p1" }),
        attachedFilePromptText: async () => ({ text: "" }),
        window: { DavePrompt: { buildDisplayedPrompt: (prompt, file) => `${prompt}${file}` } },
        routerEndpoint: (path) => path,
        authHeaders: (headers) => headers,
        AbortController,
        clearTimeout,
        setTimeout: () => 0,
        renderPromptSize: (report) => rendered.push(report),
        fetch: (url, options) => new Promise((resolve) => pending.push({ url, body: JSON.parse(options.body), resolve })),
    });
    const first = context.runPromptSizeCheck();
    const second = context.runPromptSizeCheck();
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(pending.length, 2);
    assert.equal(pending[0].url, "/chat/size-check");
    assert.deepEqual(pending[1].body, {
        conversation_id: "c1", prompt: "draft", node_id: "duncan", model: "gpt-oss:120b", project_id: "p1", max_tokens: 2048,
    });
    pending[1].resolve({ ok: true, json: async () => ({ prompt_tokens: 13520 }) });
    pending[0].resolve({ ok: true, json: async () => ({ prompt_tokens: 1 }) });
    await Promise.all([first, second]);
    assert.deepEqual(rendered, [{ prompt_tokens: 13520 }]);

    context.promptInput.value = "   ";
    context.schedulePromptSizeCheck();
    assert.deepEqual(rendered.at(-1), null);  // an empty draft clears the line without a request
    assert.equal(pending.length, 2);
});


test("an old Word file and a document over 10 MB stop before reading, sending or uploading", async () => {
    for (const [name, type, size, wanted] of [
        ["old.Doc", "", 123, /\.doc.*\.docx/], ["renamed.txt", "application/msword", 123, /\.doc.*\.docx/],
        ["notes.PDF", "", 10 * 1024 * 1024 + 1, /10 MB/],
    ]) {
        let reads = 0;
        let requests = 0;
        const file = { name, type, size, arrayBuffer() { reads++; return new ArrayBuffer(0); } };
        const notices = [];
        const context = load(["attachedFilePromptText", "uploadProjectReference", "sendPreparedMessage",
            "runPromptSizeCheck", "previewProjectRequestContext", "documentWarning", "isDocument"], {
            fileInput: { files: [file] }, projectFileInput: { files: [file] },
            promptInput: { value: "Keep my question" }, projectHomeProjectId: "p1", supportFlag: null,
            templateSelect: null, selectedProjectId: null,
            projectFilesStatus: {}, projectContextPreviewStatus: {}, projectContextPreviewOutput: {},
            previewProjectContextBtn: {}, notifyConsole: text => notices.push(text),
            promptSizeSeq: 0, modelSelect: { value: "test" }, state: { selectedNode: "n", modelMeta: { test: {} }, pendingImages: [] },
            AbortController, renderPromptSize() {}, fetch() { requests++; throw new Error("unexpected request"); }
        });
        const warning = context.documentWarning(file);
        assert.match(warning, wanted);
        await context.sendPreparedMessage();
        assert.deepEqual(notices, [warning]);
        assert.equal(context.promptInput.value, "Keep my question");
        await context.uploadProjectReference({ preventDefault() {} });
        assert.equal(context.projectFilesStatus.textContent, warning);
        await context.previewProjectRequestContext();
        assert.ok(context.projectContextPreviewStatus.textContent.includes(warning));
        await context.runPromptSizeCheck();
        assert.equal(reads, 0);
        assert.equal(requests, 0);
    }
});

test("DLQ-97: the text of a document is read once and used by the size check, the preview and Send", async () => {
    const made = attachmentContext();
    const { context, promptInput, pick, requests, chatRequests, documents } = made;
    promptInput.value = "What is the code?";
    pick(context.fileInput, new File(["%PDF"], "rider.PDF", { type: "" }), note("b.txt", "two"));
    assert.equal(context.fileStatus.children.at(-1).textContent, "Reading the document...");
    await context.runPromptSizeCheck();
    await context.previewProjectRequestContext();
    await context.sendMessage();
    const expected = "What is the code?\n\n[Attached file: rider.PDF]\n[Page 1]\n4417\n\n[Attached file: b.txt]\ntwo";
    assert.deepEqual([requests[0]?.prompt, requests[1]?.query, chatRequests[0]?.prompt], Array(3).fill(expected));
    assert.deepEqual(documents, ["rider.PDF"]);
});

test("DLQ-97: a document without text is named when it is attached and never sent", async () => {
    const { context, pick, notices, chatRequests, documents } = attachmentContext(undefined, {
        ok: false, status: 422, text: async () => JSON.stringify({ detail: "This document holds no text." }) });
    pick(context.fileInput, new File(["%PDF"], "scan.pdf", { type: "application/pdf" }));
    await settled();
    assert.equal(context.fileStatus.children.at(-1).textContent, "scan.pdf: This document holds no text.");
    await context.sendMessage();
    assert.equal(notices.at(-1), "scan.pdf: This document holds no text.");
    assert.equal(chatRequests.length, 0);
    assert.equal(documents.length, 1);
    pick(context.fileInput, note("b.txt", "two"));
    context.fileStatus.children[0].listeners.click();
    await settled();
    assert.equal(context.fileStatus.children.length, 1, "the warning goes with the file");
});

test("DLQ-97: a router that did not answer is asked again", async () => {
    let answers = 0;
    const { context, pick, documents } = attachmentContext(undefined, () => {
        if (!answers++) throw new TypeError("Failed to fetch");
        return { ok: true, json: async () => ({ text: "late" }) };
    });
    pick(context.fileInput, new File(["%PDF"], "a.pdf", { type: "application/pdf" }));
    await settled();
    assert.match(context.fileStatus.children.at(-1).textContent, /router did not answer/);
    assert.equal((await context.attachedFilePromptText()).text, "\n\n[Attached file: a.pdf]\nlate");
    assert.equal(documents.length, 2);
});

test("a text file mentioning a document extension still attaches normally", async () => {
    const file = new File(["OK"], "notes.pdf.md", { type: "text/markdown" });
    const context = load(["documentWarning", "isDocument", "composerImageWarning", "composerPromptWarning", "attachedFilePromptText"], {
        fileInput: { files: [file] }, state: { pendingImages: [] }, TextDecoder,
    });
    assert.equal((await context.attachedFilePromptText()).text, "\n\n[Attached file: notes.pdf.md]\nOK");
});

test("a second Send cannot enter while the first reads its attachment", async () => {
    let release;
    let reads = 0;
    const reading = new Promise(resolve => { release = resolve; });
    const promptInput = { value: "Keep this draft" };
    const context = load(["sendMessage", "sendPreparedMessage", "endReplyWithError"], {
        approvalBusy: false, state: { streaming: false }, promptInput, modelSelect: {}, supportFlag: null,
        templateSelect: null, selectedProjectId: null,
        attachedFilePromptText: () => { reads += 1; return reading; },
        notifyConsole: () => {},
    });
    const first = context.sendMessage();
    const second = context.sendMessage();
    const concurrentReads = reads;
    release({ tooLarge: true });
    await Promise.all([first, second]);
    assert.equal(concurrentReads, 1, "only one send reaches asynchronous preparation");
    assert.equal(promptInput.value, "Keep this draft");
    await context.sendMessage();
    assert.equal(reads, 2, "a rejected attachment releases the send lock for retry");
});


test("an attachment read error releases preparation without losing the draft", async () => {
    let reads = 0;
    const promptInput = { value: "Retry this draft" };
    const context = load(["sendMessage", "sendPreparedMessage", "endReplyWithError"], {
        approvalBusy: false, state: { streaming: false }, promptInput, modelSelect: {}, supportFlag: null,
        templateSelect: null, selectedProjectId: null,
        attachedFilePromptText: async () => {
            reads += 1;
            if (reads === 1) throw new Error("Attachment read failed");
            return { tooLarge: true };
        },
        notifyConsole: () => {},
    });
    await assert.rejects(context.sendMessage(), /Attachment read failed/);
    assert.equal(context.state.preparingMessage, false);
    assert.equal(promptInput.value, "Retry this draft");
    await context.sendMessage();
    assert.equal(reads, 2);
    assert.equal(context.state.preparingMessage, false);
});


// TA-02: the happy path. The lock must hold through conversation creation, the
// budget request and the start of the stream, so a second Send (Enter plus the
// button) never posts a second chat request, and it must be released after.
// DLQ-33: `modelMeta` is the selected model's entry and `thinking` is what this browser stored for the
// Thinking control; the real helpers read both, so a send carries what the control would send.
const THINKING_STATE = ["THINKING_KEY", "thinkingChoices", "OUTPUT_LIMIT_REACHED"].map((name) => {
    const found = source.match(new RegExp(`^(const|let) ${name} = .*;.*$`, "m"));
    assert.ok(found, `${name} is declared`);
    return found[0];
}).join("\n");

function sendContext({ createConversation, streamFetch, titleReply, modelMeta = {}, thinking = null }) {
    const renders = [];
    const notices = [];
    const chatRequests = [];
    const titleRequests = [];
    const listTitles = [];  // the chat's title each time the sidebar is drawn
    const headerTitles = [];  // and each time the bar above the chat is
    const reloads = [];
    const warnings = [];
    const state = {
        streaming: false, sessionId: null, conversations: {}, pendingImages: [],
        nodes: [{ id: "node-a" }], selectedNode: "node-a", modelMeta: { "model-a": {} },
        autoScroll: false,
    };
    const promptInput = { value: "Hello there", style: {} };
    const context = {
        approvalBusy: false, state, promptInput,
        notifyConsole: (message) => notices.push(message),
        attachedFilePromptText: async () => ({ text: "" }),
        window: {
            DavePrompt: { buildDisplayedPrompt: (prompt) => prompt },
            DaveAnticipation: { incrementUsage: (record) => record },
        },
        supportFlag: null, templateSelect: { value: "general" }, selectedProjectId: null,
        currentConversation: () => state.conversations[state.sessionId],
        createNewConversation: () => createConversation(state),
        createConversationFromTemplate: async () => null,
        modelSelect: { value: "model-a" },
        getSelectedModelMeta: () => ({ id: "model-a", vision: false, ...modelMeta }),
        localStorage: { getItem: () => thinking, setItem: () => {} },
        imageStatus: { textContent: "" }, imageInput: { value: "" }, fileInput: null, fileStatus: null, audioStatus: null,
        routerEndpoint: (path) => `http://router.test${path}`,
        authHeaders: (extra = {}) => extra,
        fetch: async (url, init = {}) => {
            if (url.endsWith("/analytics/costs")) return { ok: true, json: async () => ({ total_cost: 0 }) };
            if (url.endsWith("/chat/stream")) {
                chatRequests.push(JSON.parse(init.body));
                const answer = await streamFetch(init);
                // A real answer always has headers. The fakes name them only when a test is about them.
                if (answer && !answer.headers) answer.headers = new Headers();
                return answer;
            }
            if (titleReply && url.includes("/conversations/")) {
                titleRequests.push(url);
                return titleReply();
            }
            throw new Error(`unexpected request ${url}`);
        },
        anticipationRecord: {}, writeAnticipationRecord: () => {}, updateAnticipationPreferences: () => {},
        schedulePromptSizeCheck: () => {}, sessionStorage: { removeItem: () => {} }, DRAFT_SESSION_KEY: "draft",
        undoPredictionBtn: null, renderMessages: () => { renders.push(state.streaming); }, showRelevantMemories: () => {}, setStreamingUi: () => {},
        renderConversationList: () => { listTitles.push(state.conversations[state.sessionId]?.title); },
        updateContextStrip: () => { headerTitles.push(state.conversations[state.sessionId]?.title); },
        renderLiveMessage: () => {}, renderPredictions: () => {},
        readerCanSee: () => true, markConversationUnread: () => {},
        loadConversationHistory: async (cid) => { reloads.push(cid); },
        streamStatusText: () => "", nodeAutoEnabled: () => false, confirm: () => true,
        setInterval: () => 0, clearInterval: () => {}, AbortController, TextDecoder, TextEncoder,
        console: { log: () => {}, warn: (...args) => warnings.push(args.map(String).join(" ")), error: () => {} },
        STREAM_STOPPED: "Stopped before the reply finished",
    };
    load(["sendMessage", "sendPreparedMessage", "composerImageWarning", "composerPromptWarning", "clearComposerAttachments",
        "routerFetch", "endReplyWithError", "endReplyStopped", "refreshConversationTitle", "refreshModelMemory",
        "thinkingValues", "thinkingLabel", "thinkingSetting", "savedThinkingChoices", "thinkField", "streamErrorText"], context);
    vm.runInContext(THINKING_STATE, context);
    return { context, notices, chatRequests, state, promptInput, renders, titleRequests, listTitles, headerTitles, reloads, warnings };
}

function doneStream() {
    const chunks = [new TextEncoder().encode('data: {"token":"Hi"}\ndata: {"done":true}\n')];
    return {
        ok: true,
        body: { getReader: () => ({ read: async () => (chunks.length ? { done: false, value: chunks.shift() } : { done: true }) }) },
    };
}

// Use the real picker, paste and drop listeners with controllable FileReader completions.
function attachmentContext(streamFetch = doneStream, documentAnswer = { ok: true, json: async () => ({ text: "[Page 1]\n4417" }) }) {
    const made = sendContext({ streamFetch, modelMeta: { vision: true } });
    const { context, state, promptInput } = made;
    state.sessionId = "c1";
    state.conversations.c1 = { title: "Chat", messages: [], project_id: "p1" };
    const readers = [];
    const requests = [];
    const documents = [];
    const fetch = context.fetch;
    const control = () => ({
        ...element(), children: [], files: [], listeners: {},
        addEventListener(type, handler) { this.listeners[type] = handler; },
        append(...nodes) { this.children.push(...nodes); },
        replaceChildren(...nodes) { this.children = nodes; },
        set value(value) { if (!value) this.files = []; },
    });
    const area = control();
    const input = control();
    Object.assign(promptInput, { addEventListener: input.addEventListener.bind(input), closest: () => area, focus() {} });
    context.window.DavePrompt = promptContract;
    Object.assign(context, {
        document: { createElement: control },
        fileInput: control(), imageInput: control(), fileStatus: control(), imageStatus: control(), audioInput: null,
        supportFlag: { checked: false }, projectHomeProjectId: "p1", projectHomeOpening: 1,
        previewProjectContextBtn: {}, projectContextPreviewStatus: {}, projectContextPreviewOutput: {},
        renderInspectorBudget() {}, animateProjectContextPreview() {}, previewTools() {}, maybePrefillForAttachment() {},
        resizeComposer() {}, persistSessionDraft() {},
        modelSupportsVision: () => true, updateImageSupportNotice() {}, renderPromptSize() {},
        promptSizeSeq: 0, promptSizeAbort: null, promptSizeTimer: null, PROMPT_SIZE_DEBOUNCE_MS: 600,
        clearTimeout, setTimeout: () => 1,
        DataTransfer: class {
            files = [];
            items = { add: file => this.files.push(file) };
        },
        FileReader: class {
            readAsDataURL(file) {
                readers.push({ file, finish: (data) => { this.result = data; this.onload(); }, fail: () => this.onerror() });
            }
        },
        documentReads: new WeakMap(), FormData,
        async fetch(url, init) {
            if (url.endsWith("/documents/text")) {
                documents.push(init.body.get("file").name);
                return typeof documentAnswer === "function" ? documentAnswer() : documentAnswer;
            }
            if (url.endsWith("/context-preview") || url.endsWith("/chat/size-check")) {
                requests.push(JSON.parse(init.body));
                return { ok: true, json: async () => ({ messages: [] }) };
            }
            return fetch(url, init);
        },
    });
    load(["documentWarning", "isDocument", "documentRead", "readAttachedDocuments", "attachedFilePromptText", "draftHasAttachments", "detectAttachmentKind",
        "unsentTurn", "editUnsentQuestion", "httpErrorMessage", "readComposerImage", "renderComposerImageStatus",
        "renderComposerAttachments", "syncComposerFiles", "composerAttachmentsChanged", "addComposerAttachments",
        "receiveComposerFiles", "bindComposerAttachments", "schedulePromptSizeCheck", "runPromptSizeCheck",
        "previewProjectRequestContext"], context);
    context.bindComposerAttachments();
    function pick(target, ...files) {
        target.files = files;
        target.listeners.change({ target });
    }
    function transfer(type, data) {
        let prevented = false;
        const target = type === "paste" ? input : area;
        const property = type === "paste" ? "clipboardData" : "dataTransfer";
        target.listeners[type]({ [property]: data, preventDefault() { prevented = true; } });
        return prevented;
    }
    return { ...made, readers, requests, documents, pick, transfer };
}

const note = (name, text) => new File([text], name, { type: "text/plain" });
const photo = (name, size = 3) => ({ name, size, type: "image/png" });
const imageUrl = (data) => "data:image/png;base64," + data;
const settled = () => new Promise(resolve => setImmediate(resolve));

test("DLQ-98: file-only drafts use every file in the size check, project preview and send", async () => {
    const { context, promptInput, pick, requests, chatRequests } = attachmentContext();
    promptInput.value = "";
    pick(context.fileInput, note("a.txt", "one"), note("b.txt", "two"));
    assert.equal(context.draftHasAttachments(), true);
    context.schedulePromptSizeCheck();
    assert.ok(context.promptSizeTimer);
    await context.runPromptSizeCheck();
    await context.previewProjectRequestContext();
    await context.sendMessage();
    const expected = "\n\n[Attached file: a.txt]\none\n\n[Attached file: b.txt]\ntwo";
    assert.deepEqual([requests[0]?.prompt, requests[1]?.query, chatRequests[0]?.prompt], Array(3).fill(expected));
    assert.equal(context.draftHasAttachments(), false);
});

test("DLQ-98: mixed picker, drop and paste batches stay in order even when images finish backwards", async () => {
    const { context, readers, requests, chatRequests, pick, transfer } = attachmentContext();
    context.supportFlag.checked = true;
    assert.equal(transfer("paste", { files: [], items: [{ kind: "string" }] }), false);
    assert.equal(transfer("drop", { types: ["text/plain"] }), false);
    assert.equal(transfer("dragover", { types: ["Files"] }), true);
    assert.equal(transfer("drop", { files: [note("one.md", "A"), photo("first.png")] }), true);
    assert.equal(context.draftHasAttachments(), true);
    pick(context.imageInput, photo("second.png"));
    assert.equal(transfer("paste", { items: [note("two.txt", "B"), photo("last.png")].map(file =>
        ({ kind: "file", getAsFile: () => file })) }), true);
    pick(context.fileInput, note("three.txt", "C"));
    assert.deepEqual(readers.map(r => r.file.name), ["first.png", "second.png", "last.png"]);
    readers[2].finish(imageUrl("CCCC"));
    readers[1].finish(imageUrl("BBBB"));
    const preview = context.previewProjectRequestContext();
    const size = context.runPromptSizeCheck();
    const sending = context.sendMessage();
    await settled();
    assert.equal(requests.length + chatRequests.length, 0);
    readers[0].finish(imageUrl("AAAA"));
    await Promise.all([preview, size, sending]);
    const prompt = "[SUPPORT] Hello there\n\n[Attached file: one.md]\nA\n\n[Attached file: two.txt]\nB\n\n[Attached file: three.txt]\nC";
    assert.deepEqual(requests.map(r => r.query ?? r.prompt), [prompt, prompt]);
    // Inspect the whole serialized request. File objects and reader promises stay local.
    assert.deepEqual(chatRequests, [{
        conversation_id: "c1", prompt, max_tokens: 2048, temperature: 0.7, node_id: "node-a",
        model: "model-a", project_id: "p1", images: ["AAAA", "BBBB", "CCCC"].map(imageUrl),
    }]);
    context.supportFlag.checked = false;  // Support by itself also keeps the draft in Chat.
    assert.equal(context.draftHasAttachments(), false);
});

test("DLQ-98: UTF-8 text needs neither a known extension nor a registered text MIME type", async () => {
    const { context, pick, transfer, chatRequests, notices } = attachmentContext();
    pick(context.fileInput, new File(["all:\n\techo ok"], "Makefile"),
        new File(["MODE=demo"], ".env.example", { type: "application/octet-stream" }));
    transfer("paste", { files: [new File(["Café"], "notes.unusual", { type: "application/x-custom" })] });
    await context.sendMessage();
    assert.deepEqual(notices, []);
    assert.equal(chatRequests[0].prompt, "Hello there\n\n[Attached file: Makefile]\nall:\n\techo ok"
        + "\n\n[Attached file: .env.example]\nMODE=demo\n\n[Attached file: notes.unusual]\nCafé");
});

test("DLQ-92 and DLQ-98: reject a bad batch before any read and keep earlier files", async () => {
    const { context, notices, transfer, pick, readers, promptInput } = attachmentContext();
    const first = note("keep.txt", "OK");
    pick(context.fileInput, first);
    for (const [bad, warning] of [
        [{ name: "a.doc", type: "image/png" }, /\.doc/],
        [{ name: "a.txt", type: "application/msword" }, /\.doc/],
        [{ name: "sound.mp3", type: "audio/mpeg" }, /text.*image/i],
        [{ name: "archive.zip", type: "application/zip" }, /text.*image/i],
        [{ name: "big.txt", type: "text/plain", size: 1024 * 1024 + 1 }, /1\s*M/i],
    ]) {
        assert.equal(transfer("drop", { files: [photo("ignored.png"), bad] }), true);
        assert.match(notices.at(-1), warning);
    }
    pick(context.fileInput, note("discard.txt", "no"), { name: "a.doc", type: "" });
    assert.match(notices.at(-1), /\.doc/);
    assert.equal(readers.length, 0);
    assert.equal((await context.attachedFilePromptText()).text, "\n\n[Attached file: keep.txt]\nOK");
    assert.equal(promptInput.value, "Hello there");
});

test("DLQ-101: count the prefix and padded base64 before reading, and verify the actual data URL", async () => {
    const { context, readers, notices, pick, chatRequests, promptInput } = attachmentContext();
    const max = 5 * 1024 * 1024;
    const bytes = Math.floor((max - imageUrl("").length) / 4) * 3;
    pick(context.imageInput, photo("large.png", bytes + 1));
    assert.equal(readers.length, 0);
    assert.match(notices.at(-1), /5\s*Mi?B/i);
    pick(context.imageInput, photo("ok.png", bytes));
    assert.equal(readers.length, 1);
    readers[0].finish(imageUrl("A".repeat(max)));
    await context.sendMessage();
    assert.match(notices.at(-1), /5\s*Mi?B/i);
    assert.equal(chatRequests.length, 0);
    assert.equal(promptInput.value, "Hello there");
});

test("DLQ-98: three images fit, a fourth is refused explicitly, cancellation preserves the selection", async () => {
    const { context, readers, pick, transfer, notices, chatRequests, requests, promptInput } = attachmentContext();
    promptInput.value = "";
    pick(context.imageInput, photo("1.png"), photo("2.png"), photo("3.png"));
    transfer("paste", { files: [photo("4.png")] });
    assert.match(notices.at(-1), /3 images/i);
    pick(context.imageInput);
    assert.equal(readers.length, 3);
    readers.forEach(r => r.finish(imageUrl("AAAA")));
    await context.previewProjectRequestContext();
    await context.runPromptSizeCheck();
    await context.sendMessage();
    assert.equal(requests[0].query, "[image]");
    assert.equal(requests[1].prompt, "");  // The router supplies the placeholder itself.
    assert.equal(chatRequests[0].prompt, "");
    assert.equal(chatRequests[0].images.length, 3);
});

test("DLQ-98: clear during an image read cancels a waiting send and cannot repopulate a newer draft", async () => {
    const { context, readers, pick, state, promptInput, chatRequests } = attachmentContext();
    pick(context.imageInput, photo("old.png"));
    const sending = context.sendMessage();
    context.clearComposerAttachments();
    promptInput.value = "new draft";
    pick(context.imageInput, photo("new.png"));
    readers[1].finish(imageUrl("BBBB"));
    readers[0].finish(imageUrl("AAAA"));
    await sending;
    await settled();
    assert.equal(chatRequests.length, 0);
    assert.equal(promptInput.value, "new draft");
    assert.deepEqual(Array.from(state.pendingImages, i => i.image_url), [imageUrl("BBBB")]);
});

test("DLQ-98: an unreadable image never sends just the text, and a failed read can be removed", async () => {
    const { context, readers, pick, chatRequests, promptInput, notices } = attachmentContext();
    pick(context.fileInput, note("keep.md", "OK"), photo("broken.png"));
    readers[0].fail();
    await context.sendMessage();
    assert.match(notices.at(-1), /broken.png/);
    assert.equal(chatRequests.length, 0);
    assert.equal(promptInput.value, "Hello there");
    const remove = context.fileStatus.children.find(b => b.className === "composer-attachment" && b.textContent.includes("broken.png"));
    remove.listeners.click();
    await context.sendMessage();
    assert.equal(chatRequests[0].prompt, "Hello there\n\n[Attached file: keep.md]\nOK");
});

test("DLQ-98: a draft changed during the budget check stays put and no old request is posted", async () => {
    const { context, promptInput, chatRequests, pick } = attachmentContext();
    const fetch = context.fetch;
    context.fetch = async (url, init) => {
        if (url.endsWith("/analytics/costs")) pick(context.fileInput, note("new.txt", "new"));
        return fetch(url, init);
    };
    await context.sendMessage();
    assert.equal(chatRequests.length, 0);
    assert.equal(promptInput.value, "Hello there");
    assert.equal(context.draftHasAttachments(), true);
});

test("DLQ-98: a project changed during preparation never receives attachments for the old project", async () => {
    const { context, pick, chatRequests, notices, state } = attachmentContext();
    pick(context.fileInput, note("here.txt", "one"));
    const fetch = context.fetch;
    context.fetch = async (url, init) => {
        if (url.endsWith("/analytics/costs")) state.conversations.c1.project_id = "p2";
        return fetch(url, init);
    };
    await context.sendMessage();
    assert.equal(chatRequests.length, 0);
    assert.match(notices.at(-1), /destination changed/);
    assert.equal(context.draftHasAttachments(), true);
});

test("DLQ-98: a draft edit or chat switch during a text read cancels the send", async () => {
    for (const change of ["prompt", "chat"]) {
        const { context, pick, state, chatRequests, promptInput } = attachmentContext();
        let finish;
        const reading = new Promise(resolve => { finish = resolve; });
        pick(context.fileInput, { name: "slow.md", type: "text/markdown", size: 1, arrayBuffer: () => reading });
        const sending = context.sendMessage();
        await settled();
        if (change === "prompt") promptInput.value += "\n";
        else {
            state.sessionId = "c2";
            state.conversations.c2 = { title: "Another chat", messages: [] };
        }
        finish(new Uint8Array([65]));
        await sending;
        assert.equal(chatRequests.length, 0);
        assert.ok(promptInput.value);
        assert.equal(context.draftHasAttachments(), true);
    }
});

test("DLQ-98: invalid UTF-8 and binary data block preview, sizing and send without losing the draft", async () => {
    for (const bytes of [[255], [0, 1], [65, 1, 2, 3]]) {
        const { context, requests, notices, pick, chatRequests, promptInput } = attachmentContext();
        pick(context.fileInput, note("first.txt", "one"), new File([new Uint8Array(bytes)], "bad.txt"));
        await context.previewProjectRequestContext();
        await context.runPromptSizeCheck();
        await context.sendMessage();
        assert.match(notices.at(-1), /bad.txt/);
        assert.match(context.projectContextPreviewStatus.textContent, /bad.txt/);
        assert.equal(requests.length + chatRequests.length, 0);
        assert.equal(promptInput.value, "Hello there");
        assert.equal(context.fileInput.files.length, 2);
    }
});

test("DLQ-98: count the Support prefix, file headings and Unicode characters like ChatRequest", async () => {
    const { context, pick, chatRequests, notices, requests, promptInput } = attachmentContext();
    const heading = "[SUPPORT] Hello there\n\n[Attached file: f.txt]\n";
    pick(context.fileInput, note("f.txt", "🙂".repeat(100_000 - heading.length)));
    context.supportFlag.checked = true;
    promptInput.value += "!";
    await context.runPromptSizeCheck();
    await context.sendMessage();
    assert.match(notices.at(-1), /100,000/);
    assert.equal(requests.length + chatRequests.length, 0);
    promptInput.value = "Hello there";
    await context.sendMessage();
    assert.equal(Array.from(chatRequests[0].prompt).length, 100_000);
});

test("DLQ-101: a photo at the encoded boundary survives a cancelled send to a text model", async () => {
    const { context, pick, chatRequests, readers, promptInput } = attachmentContext();
    const header = "data:image/x-png;base64,";
    const length = 5 * 1024 * 1024 - header.length;
    pick(context.imageInput, { name: "fits.png", type: "image/x-png", size: length * 3 / 4 });
    readers[0].finish(header + "A".repeat(length));
    context.getSelectedModelMeta = () => ({ vision: false });
    context.confirm = () => false;
    await context.sendMessage();
    assert.equal(chatRequests.length, 0);
    assert.equal(promptInput.value, "Hello there");
    assert.equal(context.draftHasAttachments(), true);
    context.confirm = () => true;
    await context.sendMessage();
    assert.equal(chatRequests[0].images[0].length, header.length + length);
});

test("DLQ-98: Edit on a failed send protects a file-only draft and restores removable images", async () => {
    const { context, pick, readers, promptInput, state, notices } = attachmentContext(async () => { throw new Error("offline"); });
    pick(context.fileInput, photo("photo.png"), note("old.txt", "one"));
    readers[0].finish(imageUrl("AAAA"));
    await context.sendMessage();
    pick(context.fileInput, note("new.txt", "two"));
    context.editUnsentQuestion(1);
    assert.match(notices.at(-1), /draft/);
    assert.equal(promptInput.value, "");
    assert.equal(context.fileInput.files[0].name, "new.txt");
    context.clearComposerAttachments();
    context.editUnsentQuestion(1);
    assert.equal(promptInput.value, "Hello there\n\n[Attached file: old.txt]\none");
    assert.equal(state.pendingImages[0].image_url, imageUrl("AAAA"));
    const remove = context.fileStatus.children.find(button => button.attributes["aria-label"] === "Remove Image 1");
    assert.ok(remove);
    remove.listeners.click();
    assert.equal(context.draftHasAttachments(), false);
});

test("a second Send during a successful send's preparation posts exactly one chat request", async () => {
    let releaseCreate;
    const creating = new Promise((resolve) => { releaseCreate = resolve; });
    const { context, notices, chatRequests, state } = sendContext({
        createConversation: async (s) => {
            await creating;
            s.sessionId = "c1";
            s.conversations.c1 = { title: "Chat", messages: [] };
        },
        streamFetch: doneStream,
    });

    const first = context.sendMessage();      // Enter key
    const second = context.sendMessage();     // the Send button, same moment
    assert.equal(state.preparingMessage, true, "the first send holds the lock while it prepares");
    releaseCreate();
    await Promise.all([first, second]);

    assert.equal(chatRequests.length, 1, "exactly one chat request");
    assert.equal(chatRequests[0].prompt, "Hello there");
    assert.equal(state.preparingMessage, false, "the lock is released after the send");
    assert.equal(state.streaming, false);
    assert.deepEqual(notices, ["A message is being prepared. Wait for it to send. Your draft is kept."]);
    const reply = state.conversations.c1.messages.at(-1);
    assert.equal(reply.role, "assistant");
    assert.equal(reply.content, "Hi");

    // The next message sends normally once the first has finished.
    context.promptInput.value = "Second message";
    await context.sendMessage();
    assert.equal(chatRequests.length, 2);
    assert.equal(state.preparingMessage, false);
});

test("DLQ-33: Send carries the Thinking choice saved for the selected model, and nothing without one", async () => {
    const createConversation = async (s) => {
        s.sessionId = "c1";
        s.conversations.c1 = { title: "Chat", messages: [] };
    };
    const levels = { capabilities: ["completion", "thinking"], thinking: { values: ["low", "medium", "high"], default: "medium" } };
    const send = async (options) => {
        const { context, chatRequests } = sendContext({ createConversation, streamFetch: doneStream, ...options });
        await context.sendMessage();
        assert.equal(chatRequests.length, 1);
        return chatRequests[0];
    };
    assert.equal((await send({ modelMeta: levels, thinking: JSON.stringify({ "model-a": "high" }) })).think, "high");
    // No choice, a choice for another model, or a choice this model does not list: the field is absent.
    assert.equal("think" in await send({ modelMeta: levels }), false);
    assert.equal("think" in await send({ modelMeta: levels, thinking: JSON.stringify({ "model-b": "high" }) }), false);
    assert.equal("think" in await send({ modelMeta: levels, thinking: JSON.stringify({ "model-a": "max" }) }), false);
    assert.equal("think" in await send({ thinking: JSON.stringify({ "model-a": true }) }), false);
    // Off is sent as false, so the model's own default does not apply.
    const switched = { capabilities: ["completion", "thinking"], thinking: { values: [true, false], default: true } };
    assert.equal((await send({ modelMeta: switched, thinking: JSON.stringify({ "model-a": false }) })).think, false);
});

test("a stream request that fails releases the send lock and reports the error", async () => {
    let attempts = 0;
    const { context, chatRequests, state } = sendContext({
        createConversation: async (s) => {
            s.sessionId = "c1";
            s.conversations.c1 = { title: "Chat", messages: [] };
        },
        streamFetch: async () => {
            attempts += 1;
            if (attempts === 1) throw new TypeError("Failed to fetch");
            return doneStream();
        },
    });

    await context.sendMessage();
    assert.equal(chatRequests.length, 1);
    assert.equal(state.preparingMessage, false, "a failed stream does not leave the lock held");
    assert.equal(state.streaming, false);
    const messages = state.conversations.c1.messages;
    assert.equal(messages.at(-2).content, "Hello there", "the sent prompt stays in the conversation");
    assert.equal(messages.at(-1).role, "error");
    assert.match(messages.at(-1).content, /router cannot be reached/);

    context.promptInput.value = "Retry";
    await context.sendMessage();
    assert.equal(chatRequests.length, 2, "the user can send again after the failure");
});

test("DLQ-15: the read-only pack sends every installed read-only pack tool, and never a write or approval tool", () => {
    const pack = Object.fromEntries(globalThis.DaveToolRouting.READ_ONLY_PACK.map((name) =>
        [name, { permission: name.startsWith("web.") ? "public_network" : "read_files", approval_required: false }]));
    const full = { ...pack, "file.edit": { permission: "write_files", approval_required: true }, "calc.eval": catalog["calc.eval"] };
    assert.deepEqual(route("hello", { mode: "pack", catalog: full }), [...globalThis.DaveToolRouting.READ_ONLY_PACK]);
    assert.deepEqual(route("hello", { mode: "pack" }), ["file.read_lines", "git.status", "git.log", "git.diff", "git.show", "web.read"]);
    const tampered = { ...pack, "git.diff": { permission: "read_files", approval_required: true }, "web.search": { permission: "write_files", approval_required: false } };
    assert.ok(!route("hello", { mode: "pack", catalog: tampered }).some((name) => ["git.diff", "web.search"].includes(name)));
    assert.deepEqual(route("", { mode: "pack", catalog: full }), []);
    assert.deepEqual(route("hello", { mode: "pack", catalog: full, attached: true }), []);
});

test("DLQ-32: a model that cannot call tools gets no tools in any mode, so the draft goes as plain chat", () => {
    const pack = Object.fromEntries(globalThis.DaveToolRouting.READ_ONLY_PACK.map((name) =>
        [name, { permission: name.startsWith("web.") ? "public_network" : "read_files", approval_required: false }]));
    assert.deepEqual(route("Calculate 7 * 6", { toolless: true }), []);
    assert.deepEqual(route("hello", { mode: "pack", catalog: pack, toolless: true }), []);
    assert.deepEqual(route("git.log", { mode: "custom", selected: ["file.write"], toolless: true }), []);
    // A model that lists tools, or one the node did not describe, routes as before.
    assert.deepEqual(route("Calculate 7 * 6", { toolless: false }), ["calc.eval"]);
    assert.deepEqual(route("Calculate 7 * 6"), ["calc.eval"]);
    assert.equal(route("hello", { mode: "pack", catalog: pack, toolless: false }).length, Object.keys(pack).length);
});

test("the chat is drawn once more after a reply ends, so Edit and Regenerate appear", async () => {
    // Found live on 2026-12-21: the last render ran while streaming was still set, which hides them.
    const { context, state, renders } = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Chat", messages: [] }; },
        streamFetch: doneStream,
    });
    await context.sendMessage();
    assert.equal(state.streaming, false);
    assert.equal(renders.at(-1), false, "the final render sees the reply as finished");
});

// DLQ-24. Found live on 2026-12-22: Stop while the model was still thinking left an empty reply
// bubble, and Regenerate on it could only fail because the router had saved no reply.
function thinkingUntilStopped(init) {
    const chunks = [new TextEncoder().encode('data: {"status":"thinking","done":false}\n')];
    const stopped = () => Object.assign(new Error("stopped"), { name: "AbortError" });
    return {
        ok: true,
        body: { getReader: () => ({ read: () => {
            if (chunks.length) return Promise.resolve({ done: false, value: chunks.shift() });
            if (init.signal.aborted) return Promise.reject(stopped());
            return new Promise((_, reject) => init.signal.addEventListener("abort", () => reject(stopped())));
        } }) },
    };
}

test("Stop before the first visible word leaves the question and no empty reply", async () => {
    const { context, state, renders } = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Chat", messages: [] }; },
        streamFetch: thinkingUntilStopped,
    });
    context.streamStatusText = (data) => data.status;
    const sending = context.sendMessage();
    for (let i = 0; i < 200 && state.conversations.c1?.messages.at(-1)?.statusText !== "thinking"; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1));
    }
    assert.equal(state.conversations.c1.messages.at(-1).statusText, "thinking", "the reply bubble is waiting on the model");
    state.abortController.abort();  // the Stop button
    await sending;

    assert.deepEqual(state.conversations.c1.messages.map((m) => [m.role, m.content]), [["user", "Hello there"]]);
    assert.equal(state.streaming, false);
    assert.equal(renders.at(-1), false, "the chat is drawn again once the reply has ended");
});

test("a message the router refuses or never receives is marked unsent; an accepted one is not", async () => {
    const newChat = async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Chat", messages: [] }; };
    const question = (state) => state.conversations.c1.messages.find((m) => m.role === "user");

    const refused = sendContext({
        createConversation: newChat,
        streamFetch: async () => ({ ok: false, status: 409, text: async () => '{"detail":"Model inventory for node \'n\' could not be refreshed"}' }),
    });
    refused.context.httpErrorMessage = (status, body) => JSON.parse(body).detail;
    await refused.context.sendMessage();
    assert.equal(question(refused.state).unsent, true);
    assert.equal(refused.state.conversations.c1.messages.at(-1).role, "error");

    // DLQ-129: a request that reaches no router says so in the app's words, never in the browser's.
    const unreachable = sendContext({ createConversation: newChat, streamFetch: async () => { throw new TypeError("Failed to fetch"); } });
    await unreachable.context.sendMessage();
    assert.equal(question(unreachable.state).unsent, true);
    assert.equal(unreachable.state.conversations.c1.messages.at(-1).content,
        "❌ Error: The router cannot be reached. Check that it is running, then try again.");

    // Once the reply stream has started the router holds the question, however the reply ends.
    const failedLater = sendContext({
        createConversation: newChat,
        streamFetch: async () => {
            const chunks = [new TextEncoder().encode('data: {"error":"Node timed out","done":true}\n')];
            return { ok: true, body: { getReader: () => ({ read: async () => (chunks.length ? { done: false, value: chunks.shift() } : { done: true }) }) } };
        },
    });
    await failedLater.context.sendMessage();
    assert.equal(question(failedLater.state).unsent, undefined);
    assert.equal(failedLater.state.conversations.c1.messages.at(-1).content, "❌ Error: Node timed out");
});

// L17. Found live on 2026-12-22: a question the router refused before streaming left an empty composer
// and nothing to press, so the reader had to type it again.
const resendContext = (options) => {
    const made = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Chat", messages: [] }; },
        ...options,
    });
    made.context.httpErrorMessage = (status) => `refused ${status}`;
    load(["unsentTurn", "resendQuestion"], made.context);
    return made;
};
const refusedOnce = (failure) => {
    let calls = 0;
    return async () => {
        calls += 1;
        return calls === 1 ? failure() : doneStream();
    };
};
const shown = (state) => state.conversations.c1.messages.map((m) => [m.role, m.content]);

for (const [name, failure] of [
    ["refused with 429", () => ({ ok: false, status: 429, text: async () => "" })],
    ["that never reached the router", () => { throw new Error("Failed to fetch"); }],
]) {
    test(`L17: a question ${name} is sent again as it was, once, and a newer draft stays`, async () => {
        const { context, state, chatRequests } = resendContext({ streamFetch: refusedOnce(failure) });
        await context.sendMessage();
        assert.equal(shown(state).length, 2);  // the question and the error
        context.promptInput.value = "A draft typed meanwhile";
        await context.resendQuestion(0);
        assert.deepEqual(chatRequests.map((r) => r.prompt), ["Hello there", "Hello there"]);
        assert.deepEqual(shown(state), [["user", "Hello there"], ["assistant", "Hi"]]);
        assert.equal(state.conversations.c1.messages[0].unsent, undefined, "the router holds it now");
        assert.equal(context.promptInput.value, "A draft typed meanwhile");
    });
}

test("L17: attached images are sent again with their question, and newly attached ones stay", async () => {
    const { context, state, chatRequests } = resendContext({
        streamFetch: refusedOnce(() => ({ ok: false, status: 429, text: async () => "" })),
    });
    state.pendingImages = [{ image_url: "data:image/png;base64,AAAA" }];
    await context.sendMessage();
    assert.deepEqual([...state.pendingImages], [], "the images left the composer with the question");
    state.pendingImages = [{ image_url: "data:image/png;base64,BBBB" }];
    await context.resendQuestion(1);  // the action sits on the last bubble of the turn
    assert.deepEqual(chatRequests.map((r) => r.images), [["data:image/png;base64,AAAA"], ["data:image/png;base64,AAAA"]]);
    assert.deepEqual(shown(state), [["user", "Hello there"], ["user", "data:image/png;base64,AAAA"], ["assistant", "Hi"]]);
    assert.deepEqual(state.pendingImages.map((i) => i.image_url), ["data:image/png;base64,BBBB"]);
});

test("L17: a question refused again can be sent again, and one that cannot start is not lost", async () => {
    const { context, state, chatRequests, notices } = resendContext({
        streamFetch: async () => ({ ok: false, status: 413, text: async () => "" }),
    });
    await context.sendMessage();
    await context.resendQuestion(0);
    assert.equal(chatRequests.length, 2);
    assert.deepEqual(shown(state), [["user", "Hello there"], ["error", "❌ Error: refused 413"]]);
    assert.equal(state.conversations.c1.messages[0].unsent, true);

    state.selectedNode = null;  // nothing to send it to: the question and its error stay
    await context.resendQuestion(0);
    assert.equal(chatRequests.length, 2);
    assert.equal(shown(state).length, 2);
    assert.match(notices.at(-1), /Select a node/);
});

test("L17: Edit on a refused question moves it back into an empty composer, and never over a draft", async () => {
    const { context, state, chatRequests, notices } = attachmentContext(
        async () => ({ ok: false, status: 413, text: async () => "" }),
    );
    state.pendingImages = [{ image_url: "data:image/png;base64,AAAA" }];
    await context.sendMessage();

    context.promptInput.value = "Another draft";
    context.editUnsentQuestion(0);
    assert.equal(context.promptInput.value, "Another draft");
    assert.equal(shown(state).length, 3, "the question, its image and the error stay");
    assert.match(notices.at(-1), /draft/);

    context.promptInput.value = "";
    context.editUnsentQuestion(0);
    assert.equal(context.promptInput.value, "Hello there");
    assert.deepEqual(state.pendingImages.map((i) => i.image_url), ["data:image/png;base64,AAAA"]);
    assert.equal(context.imageStatus.textContent, "1 image attached");
    assert.deepEqual(shown(state), []);
    assert.equal(chatRequests.length, 1, "the router is not asked");
});

// DLQ-55: the router's answer says where it keeps the question. The page shows bubbles the router
// does not keep, so that place, and never the place on the screen, is what Edit sends.
const placed = (place, answer) => ({ ...answer, headers: new Headers({ "X-Dave-Message-Index": String(place) }) });

test("DLQ-55: a question takes the place the router's answer names, and an attached image takes none", async () => {
    const { context, state } = resendContext({ streamFetch: async () => placed(2, doneStream()) });
    state.pendingImages = [{ image_url: "data:image/png;base64,AAAA" }];
    await context.sendMessage();
    assert.deepEqual(state.conversations.c1.messages.map((m) => [m.role, m.type, m.routerIndex]),
        [["user", undefined, 2], ["user", "image", undefined], ["assistant", undefined, undefined]]);
});

test("DLQ-55: an answer that names no place, or no usable one, leaves the question without one", async () => {
    for (const answer of [() => doneStream(), () => ({ ...doneStream(), headers: new Headers({ "X-Dave-Message-Index": "soon" }) })]) {
        const { context, state } = resendContext({ streamFetch: async () => answer() });
        await context.sendMessage();
        assert.deepEqual(state.conversations.c1.messages.map((m) => [m.role, m.routerIndex]), [["user", undefined], ["assistant", undefined]]);
    }
});

test("DLQ-55: with an image bubble and an error line before it, Edit sends the router's place", async () => {
    // What the router keeps: the first question (0) and its reply (1), the second question (2), whose
    // reply failed before any text, and the third question (3) with its reply (4).
    const answers = [
        () => placed(0, doneStream()),
        () => placed(2, eventStream({ error: "Node timed out", done: true })),
        () => placed(3, doneStream()),
    ];
    const { context, state } = resendContext({ streamFetch: async () => answers.shift()() });
    load(["editAndResend", "withRouterPlaces", "canEditMessage"], context);
    const forks = [];
    const send = context.fetch;
    context.fetch = async (url, init) => {
        if (!url.endsWith("/fork")) return send(url, init);
        forks.push(JSON.parse(init.body));
        return { ok: false, status: 500, text: async () => "" };  // the request is what this test is about
    };
    state.pendingImages = [{ image_url: "data:image/png;base64,AAAA" }];
    await context.sendMessage();
    for (const text of ["Second question", "Third question"]) {
        context.promptInput.value = text;
        await context.sendMessage();
    }
    const bubbles = state.conversations.c1.messages;
    assert.deepEqual(bubbles.map((m) => [m.role, m.type]), [["user", undefined], ["user", "image"], ["assistant", undefined],
        ["user", undefined], ["error", undefined], ["user", undefined], ["assistant", undefined]]);
    const third = bubbles[5];  // sixth on the screen, fourth in the router's copy
    assert.equal(context.canEditMessage(third, false), true);
    await context.editAndResend(third);
    assert.deepEqual(forks, [{ message_index: 3, content: "Third question" }]);
    assert.equal(context.canEditMessage(bubbles[1], false), false, "the attached image offers no Edit");
});

test("Stop after some text still keeps it, marked stopped", async () => {
    const { context, state } = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Chat", messages: [] }; },
        streamFetch: (init) => {
            const chunks = [new TextEncoder().encode('data: {"token":"Half an","done":false}\n')];
            const stopped = () => Object.assign(new Error("stopped"), { name: "AbortError" });
            return { ok: true, body: { getReader: () => ({ read: () => (chunks.length
                ? Promise.resolve({ done: false, value: chunks.shift() })
                : new Promise((_, reject) => init.signal.addEventListener("abort", () => reject(stopped())))) }) } };
        },
    });
    const sending = context.sendMessage();
    for (let i = 0; i < 200 && state.conversations.c1?.messages.at(-1)?.content !== "Half an"; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1));
    }
    state.abortController.abort();
    await sending;
    const reply = state.conversations.c1.messages.at(-1);
    assert.deepEqual([reply.role, reply.content, reply.incomplete, reply.error],
        ["assistant", "Half an", true, "Stopped before the reply finished"]);
});

// DLQ-25. Found live on 2026-12-22: a chat whose first reply was stopped kept "New Conversation".
// The router now titles a chat when it saves the first message; only a complete reply reloads the
// history, so every other ending asks the router for the title alone.
const untitledChat = async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "New Conversation", messages: [] }; };
const routerTitle = (title) => async () => ({ ok: true, json: async () => ({ title, messages: [] }) });
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
const eventStream = (...events) => {
    const chunks = [new TextEncoder().encode(events.map((event) => `data: ${JSON.stringify(event)}\n`).join(""))];
    return { ok: true, body: { getReader: () => ({ read: async () => (chunks.length ? { done: false, value: chunks.shift() } : { done: true }) }) } };
};

test("a first message whose reply fails shows the title the router gave the chat", async () => {
    const { context, state, titleRequests, listTitles, headerTitles, reloads, warnings } = sendContext({
        createConversation: untitledChat,
        streamFetch: async () => eventStream({ error: "Node timed out", done: true }),
        titleReply: routerTitle("Hello there"),
    });
    await context.sendMessage();
    await settle();
    assert.deepEqual(titleRequests, ["http://router.test/conversations/c1"]);
    assert.equal(state.conversations.c1.title, "Hello there");
    assert.equal(listTitles.at(-1), "Hello there", "the sidebar is drawn again with the title");
    assert.equal(headerTitles.at(-1), "Hello there", "and so is the title above the chat");
    assert.deepEqual(warnings, []);
    // Only the title is taken: the error line is this window's own and a history reload would drop it.
    assert.deepEqual(reloads, []);
    assert.equal(state.conversations.c1.messages.at(-1).content, "❌ Error: Node timed out");
});

// DLQ-58: the app is given the events the real route sent for a reply that used its whole output limit.
// What the selected model lists comes from the inventory the router answers with, under the harness's model id.
const listedAs = (id) => {
    const { thinking, capabilities } = INVENTORY.find((entry) => entry.id === id);
    return { thinking, capabilities };
};
const limitSend = (name) => sendContext({
    createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Lights", messages: [] }; },
    streamFetch: async () => eventStream(...OUTPUT_LIMIT[name].events),
    titleReply: routerTitle("Lights"),
    modelMeta: listedAs(OUTPUT_LIMIT[name].model),
});

test("DLQ-58: a message whose reply used its whole limit for thinking ends with the step the app offers", async () => {
    const { context, state, warnings } = limitSend("switch");
    await context.sendMessage();
    await settle();
    const messages = state.conversations.c1.messages;
    assert.deepEqual(messages.map((m) => m.role), ["user", "error"], "the question stays and no empty reply is left");
    assert.equal(messages.at(-1).content, "❌ Error: The model used its whole reply length for thinking and gave no answer. "
        + "Press Model beside the message box, set Thinking to Off, then try again.");
    // The router took the question, so it is not marked as not sent, and Ask again is offered on it.
    assert.equal(Boolean(messages[0].unsent), false);
    load(["redoActions"], context);
    assert.deepEqual([...context.redoActions(messages, 0, state.streaming)], ["answer"]);
    assert.deepEqual(warnings, []);
});

test("DLQ-58: named levels are offered by name, and with nothing lower the reader gets the plain fact", async () => {
    const levels = limitSend("levels");
    await levels.context.sendMessage();
    await settle();
    assert.equal(levels.state.conversations.c1.messages.at(-1).content, "❌ Error: The model used its whole reply length for thinking and gave no answer. "
        + "Press Model beside the message box, set Thinking to Low or Medium, then try again.");
    for (const name of ["lowest", "no_thinking", "not_described"]) {
        const { context, state } = limitSend(name);
        await context.sendMessage();
        await settle();
        assert.equal(state.conversations.c1.messages.at(-1).content,
            "❌ Error: The reply reached its length limit before the model gave an answer.", name);
    }
});

test("DLQ-58: the model that answered is the one selected when the message left", async () => {
    // The reader picks another model while the reply is on its way: the control no longer shows the
    // model that answered, so it is not named.
    let release;
    const held = new Promise((resolve) => { release = resolve; });
    const { context, state } = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Lights", messages: [] }; },
        streamFetch: async () => { await held; return eventStream(...OUTPUT_LIMIT.switch.events); },
        titleReply: routerTitle("Lights"),
        modelMeta: listedAs(OUTPUT_LIMIT.switch.model),
    });
    // The other model has a switch of its own, which is not the one to change.
    const first = context.getSelectedModelMeta();
    const other = { id: "model-b", vision: false, ...listedAs(OUTPUT_LIMIT.switch.model) };
    context.getSelectedModelMeta = () => (context.modelSelect.value === "model-b" ? other : first);
    const sending = context.sendMessage();
    await settle();
    context.modelSelect.value = "model-b";
    release();
    await sending;
    await settle();
    assert.equal(state.conversations.c1.messages.at(-1).content,
        "❌ Error: The reply reached its length limit before the model gave an answer.");
});

// DLQ-34: the router marks a reply incomplete when the node closes the stream without its final line.
// The app is given the events the real route sent and must end up showing what the router saved.
test("DLQ-34: a reply the node ended early is shown the way the router saved it, and Continue is offered", async () => {
    const { context, state, reloads, warnings } = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Lights", messages: [] }; },
        streamFetch: async () => eventStream(...EARLY_END.events),
        titleReply: routerTitle("Lights"),
    });
    await context.sendMessage();
    await settle();
    const saved = EARLY_END.messages.at(-1);
    assert.equal(saved.incomplete, true, "the router saved the reply as incomplete");
    const messages = state.conversations.c1.messages;
    const shown = messages.at(-1);
    assert.deepEqual([shown.role, shown.content, shown.incomplete, shown.error],
        [saved.role, saved.content, saved.incomplete, saved.error]);
    assert.equal(Boolean(shown.isStreaming), false);
    assert.equal(messages.length, EARLY_END.messages.length, "one question and one reply, as the router holds them");
    load(["redoActions"], context);
    assert.deepEqual([...context.redoActions(messages, messages.length - 1, state.streaming)], ["regenerate", "continue"]);
    // Only a complete reply reloads the history; this one is already what the router holds.
    assert.deepEqual(reloads, []);
    assert.deepEqual(warnings, []);
});

test("a first message stopped before any reply shows its title", async () => {
    const { context, state, listTitles } = sendContext({
        createConversation: untitledChat, streamFetch: thinkingUntilStopped, titleReply: routerTitle("Hello there"),
    });
    context.streamStatusText = (data) => data.status;
    const sending = context.sendMessage();
    for (let i = 0; i < 200 && state.conversations.c1?.messages.at(-1)?.statusText !== "thinking"; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1));
    }
    state.abortController.abort();
    await sending;
    await settle();
    assert.equal(state.conversations.c1.title, "Hello there");
    assert.equal(listTitles.at(-1), "Hello there");
});

test("a first message answered with only a tool call shows its title and keeps the notice", async () => {
    const { context, state, reloads } = sendContext({
        createConversation: untitledChat,
        streamFetch: async () => eventStream({ notice: "The model tried to use a tool.", done: false }, { token: "", done: true }),
        titleReply: routerTitle("Hello there"),
    });
    await context.sendMessage();
    await settle();
    assert.equal(state.conversations.c1.title, "Hello there");
    assert.deepEqual(reloads, [], "the notice is not in the router's history, so the history is not reloaded");
    assert.deepEqual([state.conversations.c1.messages.at(-1).role, state.conversations.c1.messages.at(-1).content],
        ["system", "The model tried to use a tool."]);
});

test("a message the router refused asks for no title, and neither does a chat that has one", async () => {
    const refused = sendContext({
        createConversation: untitledChat,
        streamFetch: async () => ({ ok: false, status: 409, text: async () => '{"detail":"refused"}' }),
        titleReply: routerTitle("Hello there"),
    });
    refused.context.httpErrorMessage = (status, body) => JSON.parse(body).detail;
    await refused.context.sendMessage();
    await settle();
    assert.deepEqual(refused.titleRequests, []);
    assert.equal(refused.state.conversations.c1.title, "New Conversation");

    const named = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Lighting plot", messages: [] }; },
        streamFetch: async () => eventStream({ error: "Node timed out", done: true }),
        titleReply: routerTitle("Hello there"),
    });
    await named.context.sendMessage();
    await settle();
    assert.deepEqual(named.titleRequests, []);
    assert.equal(named.state.conversations.c1.title, "Lighting plot");
});

test("a title that cannot be fetched leaves the chat as it is and the composer free", async () => {
    for (const titleReply of [
        async () => { throw new TypeError("Failed to fetch"); },
        async () => ({ ok: false, status: 500, json: async () => ({}) }),
        async () => ({ ok: true, json: async () => ({ title: "" }) }),
    ]) {
        const { context, state, titleRequests, headerTitles } = sendContext({
            createConversation: untitledChat,
            streamFetch: async () => eventStream({ error: "Node timed out", done: true }),
            titleReply,
        });
        await context.sendMessage();
        await settle();
        assert.equal(titleRequests.length, 1);
        assert.equal(state.conversations.c1.title, "New Conversation");
        assert.equal(state.preparingMessage, false);
        assert.deepEqual(headerTitles.filter((title) => title !== "New Conversation"), []);
    }
});

test("Send is free again before the title arrives", async () => {
    let answer;
    const { context, state } = sendContext({
        createConversation: untitledChat,
        streamFetch: async () => eventStream({ error: "Node timed out", done: true }),
        titleReply: () => new Promise((resolve) => { answer = resolve; }),
    });
    await context.sendMessage();
    assert.equal(state.preparingMessage, false, "a slow or silent router never holds the composer");
    assert.equal(state.conversations.c1.title, "New Conversation");
    assert.equal(typeof answer, "function", "the router was asked for the title");
    answer({ ok: true, json: async () => ({ title: "Hello there" }) });
    await settle();
    assert.equal(state.conversations.c1.title, "Hello there");
});

// DLQ-73: the chat was cleared or deleted while the model wrote, so the router kept none of the reply.
const NOT_KEPT = JSON.parse(readFileSync(new URL("./fixtures/davellm/reply_not_kept.json", import.meta.url), "utf8"));
test("DLQ-73: a reply the router did not keep says so, and offers no redo", async () => {
    const { context, state } = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Lights", messages: [] }; },
        streamFetch: async () => eventStream(...NOT_KEPT.events),
        titleReply: routerTitle("Lights"),
    });
    await context.sendMessage();
    await settle();
    const said = NOT_KEPT.events.find((event) => event.error).error;
    const messages = state.conversations.c1.messages;
    const shown = messages.at(-1);
    assert.deepEqual([shown.role, shown.content, shown.notKept, shown.error, shown.incomplete],
        ["assistant", "Late answer", true, said, undefined]);
    load(["redoActions", "notKeptNotice"], context);
    assert.deepEqual([...context.redoActions(messages, messages.length - 1, state.streaming)], []);
    context.document = { createElement: () => ({ attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } }) };
    const notice = context.notKeptNotice(shown);
    assert.equal(notice.textContent, said);
    assert.equal(notice.attributes.role, "note");
    assert.match(extract("renderMessages"), /if \(!m\.isStreaming && m\.notKept\) \{[\s\S]*?notKeptNotice\(m\)/);
});

// DLQ-112: the model ended its reply without a word, so the router kept the question alone.
const EMPTY_REPLY = JSON.parse(readFileSync(new URL("./fixtures/davellm/reply_empty.json", import.meta.url), "utf8"));
test("DLQ-112: a reply without a word leaves one sentence and Ask again, not an empty bubble", async () => {
    const { context, state } = sendContext({
        createConversation: async (s) => { s.sessionId = "c1"; s.conversations.c1 = { title: "Lights", messages: [] }; },
        streamFetch: async () => eventStream(...EMPTY_REPLY.events),
        titleReply: routerTitle("Lights"),
    });
    await context.sendMessage();
    await settle();
    const messages = state.conversations.c1.messages;
    assert.deepEqual(messages.map((m) => m.role), ["user", "error"]);
    assert.equal(messages[1].content, `❌ Error: ${EMPTY_REPLY.events.find((event) => event.error).error}`);
    assert.equal(messages[0].unsent, undefined);
    load(["redoActions"], context);
    assert.deepEqual([...context.redoActions(messages, 0, state.streaming)], ["answer"]);
    assert.deepEqual(EMPTY_REPLY.messages.map((m) => m.role), ["user"], "and the router keeps the same");
});

// DLQ-76: the screen can hold bubbles the router does not keep (an unsent question, an error line), so
// the position a run's question had on screen is not the router's place for it. The save loads the
// router's copy, and the run's activity has to move with its question.
function savedRunHarness(readerIn) {
    const inlineRuns = new Map();
    const source = { querySelector: () => null, cloneNode: () => ({ removeAttribute() {} }) };
    const drawn = [];
    const local = [{ role: "user", content: "never sent", unsent: true }, { role: "error", content: "❌ Error" },
        { role: "user", content: "list the files" }];
    const state = { sessionId: readerIn, conversations: { a: { messages: local }, b: { messages: [] } } };
    const context = load(["runCause", "liveRunCause", "addRunRecovery", "savedActivity", "archiveToolActivity",
        "placeToolActivity", "recordToolRun", "toolRunView"], {
        inlineRuns, state, runLedgerEvents: source, runLedgerTranscript: source, runLedgerReason: { textContent: "" },
        document: { createElement: () => ({ children: [], addEventListener() {}, append(...children) { this.children.push(...children); } }) },
        toolRunConversations: new Map([["run_1", "a"]]), activeToolRunId: "run_1",
        liveTurn: { conversationId: "a", index: 2, prompt: "list the files" },
        runLedger: { classList: { add() {} }, remove() {} }, toolRunRequest: async () => ({}),
        loadConversationHistory: async (cid) => {
            state.conversations[cid] = { messages: [{ role: "user", content: "list the files", routerIndex: 0 },
                { role: "assistant", content: "two files", routerIndex: 1 }], toolActivity: {} };
            return true;
        },
        renderMessages: () => drawn.push(context.liveTurn), renderConversationList: () => {}, showToolRunNotice: () => {},
    });
    return { context, inlineRuns, state, drawn };
}

test("DLQ-76: a saved run's activity stays under its own question when the router's places differ from the screen", async () => {
    const { context, inlineRuns, state } = savedRunHarness("a");
    await context.recordToolRun({ run_id: "run_1", status: "completed", snapshot: { transcript: [] } });
    assert.deepEqual([...inlineRuns.keys()], ['["a",0]']);
    const convo = state.conversations.a;
    assert.equal(context.toolRunView(convo, 0, convo.messages[0]), inlineRuns.get('["a",0]').details);
    // A later plain question with the same words, at the position the run's question had before.
    convo.messages.push({ role: "user", content: "list the files", routerIndex: 2 });
    assert.equal(context.toolRunView(convo, 2, convo.messages[2]), null);
});

test("DLQ-76: a run saved while the reader is in another chat takes its return button away", async () => {
    const { context, drawn } = savedRunHarness("b");
    await context.recordToolRun({ run_id: "run_1", status: "completed", snapshot: { transcript: [] } });
    assert.deepEqual(drawn, [null], "the open chat is drawn again, with no active run left");
});

// ---------------------------------------------------------------------------
// DLQ-91: where the model's word for word memory of a long chat starts
// ---------------------------------------------------------------------------
test("the memory line goes above the message the router names, whatever else is on screen", () => {
    const longChat = JSON.parse(readFileSync(new URL("./fixtures/davellm/long_chat.json", import.meta.url), "utf8"));
    const context = load(["withRouterPlaces", "startsModelMemory", "memoryLineText"], {});
    const messages = context.withRouterPlaces(longChat.messages);
    messages.splice(2, 0, { role: "error", content: "Node timed out" });  // a bubble the router does not keep
    const marked = (memory) => messages.filter((message) => context.startsModelMemory({ memory }, message)).map((message) => message.content);
    assert.deepEqual(marked(longChat.memory), [longChat.messages[longChat.memory.from_index].content]);
    for (const none of [null, undefined, {}, { from_index: null }]) assert.deepEqual(marked(none), []);
    assert.match(context.memoryLineText({ failed: false }), /short summary/);
    assert.match(context.memoryLineText({ failed: true }), /could not be summarized/);
});

test("a finished send moves the line without dropping what only this window holds", async () => {
    const texts = Array.from({ length: 11 }, (_, i) => ({ role: i % 2 ? "assistant" : "user", content: `m${i}` }));
    const kept = [...texts, { role: "assistant", content: "New reply" }];
    let drawn = 0;
    const context = load(["withRouterPlaces", "startsModelMemory", "refreshModelMemory"], {
        state: { sessionId: "c", conversations: {} }, console, renderMessages: () => { drawn += 1; },
        routerEndpoint: (path) => path, authHeaders: () => ({}),
        fetch: async () => ({ ok: true, json: async () => ({ messages: kept, memory: { from_index: 11, failed: true } }) }),
    });
    const screen = context.withRouterPlaces(texts);
    screen.splice(4, 0, { role: "error", content: "Node timed out" });
    screen.push({ role: "assistant", content: "New reply", stats: { gen_tokens: 1 } });
    context.state.conversations.c = { messages: screen, memory: null };
    await context.refreshModelMemory("c");
    const convo = context.state.conversations.c;
    assert.equal(convo.messages, screen);
    assert.equal(drawn, 1);
    assert.equal(convo.memory.failed, true);
    assert.deepEqual(screen.filter((m) => context.startsModelMemory(convo, m)).map((m) => m.content), ["New reply"]);
    context.state.conversations.c = { messages: screen.slice(0, 5), memory: null };  // a short chat asks for nothing
    await context.refreshModelMemory("c");
    assert.equal(drawn, 1);
});
