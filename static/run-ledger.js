// run-ledger.js: tool runs, approvals, the run ledger and the tool picker
// Classic script loaded after app.js (see index.html); it shares app.js globals and
// runs no code that app.js needs before init(). DLQ-18 split it out of app.js.

// ---------------------------------------------
// TOOL RUNS, RUN LEDGER AND TOOL PICKER
// ---------------------------------------------
const TERMINAL_TOOL_RUNS = new Set([
    "completed", "model_timeout", "model_error", "error_budget", "step_limit",
    "budget_exceeded", "cancelled", "cancellation_failed", "approval_rejected",
    "run_conflict", "run_expired"
]);

async function toolRunRequest(path, options = {}) {
    const response = await fetch(routerEndpoint(path), {
        ...options,
        headers: authHeaders({ "Content-Type": "application/json", ...(options.headers || {}) })
    });
    if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `Run request failed (${response.status})`);
    }
    return response.json();
}

function draftHasAttachments() {
    return Boolean(fileInput?.files?.length || imageInput?.files?.length || state.pendingImages.length || supportFlag?.checked);
}

// DLQ-32: the router refuses a tool run on a model that cannot call tools, so the composer does not
// offer one: every tool mode sends plain chat for that model and says why.
function selectedModelLacksTools() {
    return modelLacksTools(getSelectedModelMeta());
}

function draftTools() {
    return window.DaveToolRouting.choose({
        mode: toolMode.value, prompt: promptInput.value, catalog: availableTools,
        selected: selectedToolNames, attached: draftHasAttachments(), toolless: selectedModelLacksTools()
    });
}

function previewTools() {
    const tools = draftTools();
    let label = "";
    if (toolMode.value !== "chat" && draftHasAttachments()) label = "Attachments and Support use Chat only";
    else if (toolMode.value !== "chat" && selectedModelLacksTools()) label = "This model cannot use tools. Your message goes as plain chat.";
    else if (toolMode.value === "auto" && tools.length) label = "Auto · " + tools.join(" · ");
    else if (toolMode.value === "pack") label = tools.length ? `Tools on · read-only pack · ${tools.length} tools` : "Read-only pack: none of its tools are installed";
    else if (toolMode.value === "custom" && !selectedToolNames.size) label = "Choose tools or send as chat";
    if (toolMode.value !== "chat" && !draftHasAttachments() && !selectedModelLacksTools()) {
        const prompt = promptInput.value;
        const editing = toolMode.value === "auto"
            && /\b(edit|update|write|replace|append|save|change|modify|rewrite)\b/i.test(prompt)
            && /\b(file|document|folder|readme|changelog|(?:title|heading|text|section|line) (?:of|in) the .{0,40}(?:guide|page|notes))\b|\.[a-z0-9]{1,10}\b/i.test(prompt);
        if (editing || tools.some(name => name.startsWith("file."))) {
            const chat = currentConversation();
            const project = projects.find(p => p.project_id === (chat ? chat.project_id : selectedProjectId));
            const hints = [label];
            if (project && !project.output_directory) hints.push("Set an output folder in Project Home before using file tools.");
            if (editing) hints.push(Object.hasOwn(availableTools, "file.edit")
                ? "Auto cannot change files. Choose Custom and select file.edit. Each edit needs your approval."
                : "Auto cannot change files. This router does not offer file.edit.");
            label = hints.filter(Boolean).join(" ");
        }
        // DLQ-133: a draft that gets no tools says so, or it looks as if the model could look things up.
        if (!label && toolMode.value === "auto" && prompt.trim()) label = "Auto · no tools picked. Your message goes as plain chat.";
    }
    toolPreview.hidden = !label || toolMode.classList.contains("hidden");
    if (toolPreview.textContent !== label) toolPreview.textContent = label;
    return tools;
}

function renderToolPicker(filter = "") {
    const needle = filter.trim().toLowerCase();
    const entries = Object.entries(availableTools).filter(([name, metadata]) => {
        const haystack = `${name} ${metadata.description || ""}`.toLowerCase();
        return !needle || haystack.includes(needle);
    });
    toolPickerList.replaceChildren(...entries.map(([name, metadata]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "tool-picker-option";
        button.dataset.toolName = name;
        button.setAttribute("role", "option");
        button.setAttribute("aria-selected", selectedToolNames.has(name) ? "true" : "false");
        const text = document.createElement("span");
        const label = document.createElement("strong");
        label.textContent = name;
        const detail = document.createElement("small");
        detail.textContent = metadata.description || metadata.permission || "Available tool";
        button.title = `${name}: ${detail.textContent}`;
        text.append(label, detail);
        button.append(text);
        button.addEventListener("click", () => {
            toolMode.value = "custom";
            localStorage.setItem("davellm.toolMode", "custom");
            if (selectedToolNames.has(name)) selectedToolNames.delete(name);
            else {
                selectedToolNames.add(name);
                if (/^[/@][^\s]*$/.test(promptInput.value)) promptInput.value = "";
            }
            renderToolPicker(toolSearch.value);
            renderSelectedTools();
            Array.from(toolPickerList.children).find((option) => option.dataset.toolName === name)?.focus({ preventScroll: true });
        });
        return button;
    }));
}

function renderSelectedTools() {
    const custom = toolMode.value === "custom";
    selectedToolsBox.replaceChildren(...(custom ? [...selectedToolNames] : []).sort().map((name) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "selected-tool-chip";
        chip.textContent = `${name} ×`;
        chip.title = `Remove ${name}`;
        chip.addEventListener("click", () => {
            selectedToolNames.delete(name);
            renderSelectedTools();
            renderToolPicker(toolSearch.value);
        });
        return chip;
    }));
    toolPickerToggle.textContent = custom && selectedToolNames.size ? `Tools (${selectedToolNames.size})` : "Tools";
    const toolless = selectedModelLacksTools();
    toolPickerToggle.classList.toggle("hidden", toolMode.value === "chat" || !Object.keys(availableTools).length || toolless);
    if (toolless && !toolPicker.classList.contains("hidden")) setToolPickerOpen(false);
    previewTools();
}

function setToolPickerOpen(open, filter = "") {
    open = open && !selectedModelLacksTools();  // DLQ-32: nothing to pick for a model that cannot call tools
    toolPicker.classList.toggle("hidden", !open);
    toolPickerToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) {
        toolSearch.value = filter;
        renderToolPicker(filter);
        toolSearch.focus();
    }
}

// A readable before/after view of a pending file.edit or Notion write, so an approval
// covers the exact change. Text nodes only: the model supplies every string shown here.
// DLQ-23: the file.edit calls waiting behind the pending one in this model step. They are shown
// for review only; each still pauses for its own exact-call approval when its turn comes.
// DLQ-49: while a run waits for approval the router keeps those calls on the pending call
// (`pending_call.remaining_calls`); `queued_calls` is empty for the whole pause.
function queuedEdits(snapshot) {
    const waiting = snapshot?.pending_call?.remaining_calls;
    const queued = Array.isArray(waiting) ? waiting : [];
    return queued.filter((call) => call && call.name === "file.edit" && call.arguments && typeof call.arguments === "object")
        .map((call) => ({ call_id: String(call.call_id || ""), tool_name: "file.edit", arguments: call.arguments }));
}

function queuedEditsView(upcoming) {
    const section = document.createElement("details");
    section.className = "queued-edits";
    section.open = true;
    const title = document.createElement("summary");
    title.textContent = `${upcoming.length} more ${upcoming.length === 1 ? "edit" : "edits"} next in this step`;
    const note = document.createElement("p");
    note.className = "edit-preview-note";
    note.textContent = "Shown so you can review them together. Each one still asks for its own approval when it comes up.";
    const list = document.createElement("ol");
    for (const call of upcoming) {
        const item = document.createElement("li");
        const view = approvalPreview(call);
        if (view) item.append(view);
        else {
            const raw = document.createElement("pre");
            raw.textContent = JSON.stringify(call.arguments, null, 2);
            item.append(raw);
        }
        list.append(item);
    }
    section.append(title, note, list);
    return section;
}

function approvalPreview(pending) {
    const args = pending.arguments || {};
    if (["file.write", "file.append"].includes(pending.tool_name)
        && typeof args.path === "string" && typeof args.content === "string") {
        const preview = document.createElement("div");
        preview.className = "edit-preview";
        const target = document.createElement("p");
        const append = pending.tool_name === "file.append";
        target.textContent = (append ? "Append to " : "Create or replace ") + args.path;
        const note = document.createElement("p");
        note.className = append ? "edit-preview-note" : "edit-preview-refused";
        note.textContent = append ? "Adds the following text at the end of the file."
            : "If the file exists, approval replaces all of its contents.";
        const content = document.createElement("pre");
        content.className = "edit-preview-after";
        content.textContent = args.content || "(empty file)";
        preview.append(target, note, content);
        return preview;
    }
    if (pending.tool_name === "notion.page.append") return notionAppendPreview(args);
    if (pending.tool_name === "notion.block.update") return notionUpdatePreview(args);
    if (pending.tool_name !== "file.edit"
        || typeof args.path !== "string"
        || typeof args.old_text !== "string"
        || typeof args.new_text !== "string") {
        return null;
    }
    const count = Number.isInteger(args.expected_count) ? args.expected_count : 1;
    const preview = document.createElement("div");
    preview.className = "edit-preview";
    const target = document.createElement("p");
    target.className = "edit-preview-target";
    target.textContent = `Edit ${args.path} · replaces ${count} ${count === 1 ? "occurrence" : "occurrences"}`;
    preview.appendChild(target);
    for (const [label, text, kind] of [["Before", args.old_text, "before"], ["After", args.new_text, "after"]]) {
        const heading = document.createElement("h5");
        heading.textContent = label;
        preview.appendChild(heading);
        if (text === "") {
            const note = document.createElement("p");
            note.className = "edit-preview-empty";
            note.textContent = "Nothing: the text above is deleted.";
            preview.appendChild(note);
            continue;
        }
        const block = document.createElement("pre");
        block.className = `edit-preview-${kind}`;
        block.textContent = text;
        preview.appendChild(block);
    }
    return preview;
}

const NOTION_BLOCK_LABELS = {
    paragraph: "Paragraph", heading_1: "Heading 1", heading_2: "Heading 2", heading_3: "Heading 3",
    bulleted_list_item: "Bulleted item", numbered_list_item: "Numbered item", to_do: "To-do", quote: "Quote",
};

// The router's own record of the block (whole text before and after), or the refusal the
// call will meet. It comes from the run ledger, never from the model. Text nodes only.
function notionContextPreview(context) {
    if (!context || typeof context !== "object") return null;
    const box = document.createElement("div");
    box.className = "edit-preview-context-box";
    if (typeof context.refused === "string") {
        const note = document.createElement("p");
        note.className = "edit-preview-refused";
        note.textContent = `This call will be refused, so approving it writes nothing: ${context.refused}`;
        box.appendChild(note);
        return box;
    }
    for (const [label, text] of [["Whole block now", context.before], ["Whole block after", context.after]]) {
        if (typeof text !== "string") continue;
        const heading = document.createElement("h5");
        heading.textContent = label;
        const block = document.createElement("pre");
        block.className = "edit-preview-context";
        block.textContent = text;
        box.append(heading, block);
    }
    if (context.formatted === true && typeof context.after === "string") {
        const note = document.createElement("p");
        note.className = "edit-preview-note";
        note.textContent = "Its formatting, links, and mentions are kept.";
        box.appendChild(note);
    }
    return box.children.length ? box : null;
}

function notionPreviewShell(targetText) {
    const preview = document.createElement("div");
    preview.className = "edit-preview";
    const target = document.createElement("p");
    target.className = "edit-preview-target";
    target.textContent = targetText;
    preview.appendChild(target);
    return preview;
}

// Every block that notion.page.append would add, in order, as plain text.
function notionAppendPreview(args) {
    const blocks = args.blocks;
    if (typeof args.page !== "string" || !Array.isArray(blocks) || blocks.length === 0
        || !blocks.every((block) => block && typeof block === "object"
            && Object.hasOwn(NOTION_BLOCK_LABELS, block.type) && typeof block.text === "string")) {
        return null;
    }
    const count = blocks.length;
    const preview = notionPreviewShell(
        `Append to Notion page ${args.page} · ${count} ${count === 1 ? "block" : "blocks"} at the end`
    );
    const list = document.createElement("ol");
    list.className = "edit-preview-blocks";
    for (const block of blocks) {
        const item = document.createElement("li");
        const box = block.type === "to_do" ? (block.checked === true ? " [x]" : " [ ]") : "";
        item.textContent = `${NOTION_BLOCK_LABELS[block.type]}${box}: ${block.text === "" ? "(empty)" : block.text}`;
        list.appendChild(item);
    }
    preview.appendChild(list);
    return preview;
}

// The block, the text before and after, and any to-do change notion.block.update would make.
function notionUpdatePreview(args) {
    const hasText = typeof args.old_text === "string" && typeof args.new_text === "string";
    const hasChecked = typeof args.checked === "boolean";
    if (typeof args.page !== "string" || typeof args.block !== "string" || (!hasText && !hasChecked)) {
        return null;
    }
    const preview = notionPreviewShell(`Edit Notion page ${args.page} · block ${args.block}`);
    if (hasText) {
        for (const [label, text, kind] of [["Before", args.old_text, "before"], ["After", args.new_text, "after"]]) {
            const heading = document.createElement("h5");
            heading.textContent = label;
            preview.appendChild(heading);
            const block = document.createElement(text === "" ? "p" : "pre");
            block.className = text === "" ? "edit-preview-empty" : `edit-preview-${kind}`;
            block.textContent = text === "" ? "Nothing: the text above is deleted." : text;
            preview.appendChild(block);
        }
    }
    if (hasChecked) {
        const named = typeof args.block_text === "string";
        const note = document.createElement("p");
        note.className = "edit-preview-checked";
        note.textContent = `Mark ${named ? "this" : "the"} to-do as ${args.checked ? "done" : "not done"}${named ? ":" : "."}`;
        preview.appendChild(note);
        if (named) {
            const todo = document.createElement("pre");
            todo.className = "edit-preview-todo";
            todo.textContent = args.block_text;
            preview.appendChild(todo);
        }
    }
    return preview;
}

// The Tool Run card closes once nothing is live: a finished run, or a start that never became one.
// A live run keeps the card (its approval card and Stop run live there); Stop run ends it first.
function setToolRunClosable(closable) {
    toolRunClosable = closable;
    runLedgerClose?.classList.toggle("hidden", !closable);
}

function closeToolRun() {
    if (!toolRunClosable || runLedger.classList.contains("hidden")) return;
    toolRunStreamAbort?.abort();
    activeToolRunId = null;
    toolRunState = { runId: null, cursor: 0, events: [] };
    runLedger.classList.add("hidden");
    runLedgerRetry.classList.add("hidden");
    runLedgerReason.textContent = "";
    runLedgerEvents.replaceChildren();
    runLedgerTranscript.replaceChildren();
    runLedgerApproval.replaceChildren();
    runLedgerApproval.classList.add("hidden");
    delete runLedgerApproval.dataset.callId;
    delete runLedgerApproval.dataset.runId;
    runLedgerStatus.textContent = "Ready";
    runLedgerStop.disabled = false;
    promptInput.focus();
}

function showToolRunNotice(message) {
    if (activeToolRunId && !toolRunClosable) {  // never hide or orphan a live run behind a notice
        runLedgerReason.textContent = message;
        return;
    }
    if (!runLedger.isConnected) {
        runLedgerEvents.replaceChildren();
        runLedgerTranscript.replaceChildren();
        responseBox.appendChild(runLedger);
    }
    runLedger.classList.remove("hidden");
    runLedgerStatus.textContent = "Attention needed";
    runLedgerStop.disabled = true;
    runLedgerReason.textContent = message;
    setToolRunClosable(true);
    runLedger.scrollIntoView({ block: "nearest" });
}

function renderToolRun(run) {
    if (run.run_id !== activeToolRunId) return;
    // DLQ-42: the router answers a decision while the approved work goes on, so that answer can
    // reach the page after the watch has drawn a later state. A run's snapshots are numbered, and
    // the card never goes back to an older one.
    const version = run.snapshot?.optimistic_version;
    if (Number.isInteger(version)) {
        if (version < toolRunState.shownVersion) return;
        toolRunState.shownVersion = version;
    }
    runLedger.classList.remove("hidden");
    setToolRunClosable(TERMINAL_TOOL_RUNS.has(run.status));
    const snapshot = run.snapshot || {};
    runLedgerStatus.textContent = run.status.replaceAll("_", " ");
    // DLQ-13: one background notification per pending approval and per finished run.
    const runConversation = toolRunConversations.get(run.run_id) || state.sessionId;
    const pendingCall = run.snapshot?.pending_call;
    if (run.status === "approval_required" && pendingCall) notifyInBackground("approval", runConversation, `approval:${run.run_id}:${pendingCall.call_id}`);
    else if (TERMINAL_TOOL_RUNS.has(run.status)) notifyInBackground("run", runConversation, `run:${run.run_id}`);
    runLedgerReason.textContent = TERMINAL_TOOL_RUNS.has(run.status)
        ? liveRunCause(run) || `Finished: ${run.reason_code.replaceAll("_", " ")}`
        : "";
    // DL-TOOLUX-01 B3: steps in plain words; the raw transcript stays one click away.
    const expanded = new Set(Array.from(runLedgerEvents.querySelectorAll?.("details[open]") || [], el => el.dataset.call));
    runLedgerEvents.replaceChildren(...toolRunSteps(run).map((step) => {
        const item = document.createElement("li");
        item.className = `run-step run-step-${step.state}`;
        if (!step.call) item.textContent = step.text;
        else {
            const details = document.createElement("details");
            details.dataset.call = step.call.id;
            details.open = expanded.has(step.call.id);
            const label = document.createElement("summary");
            label.textContent = step.text;
            const info = document.createElement("pre");
            const elapsed = step.outcome.duration_ms;
            const value = step.outcome.error || step.outcome.result || step.outcome.status;
            const body = JSON.stringify(toolRunCallArguments(step.call), null, 2) + "\n\n" + value;
            info.textContent = [step.call.function?.name, Number.isFinite(elapsed) ? elapsed + " ms" : ""]
                .filter(Boolean).join(" · ") + "\n" + body.slice(0, 4000) + (body.length > 4000 ? "\n… Preview truncated" : "");
            details.append(label, info);
            item.append(details);
        }
        return item;
    }));
    const raw = toolRunRawDetails(snapshot);
    if (raw.length && runLedgerTranscript.querySelector?.("details[open]")) raw[0].open = true;
    runLedgerTranscript.replaceChildren(...raw);
    const explanation = run.status === "error_budget" ? run.terminal_explanation : null;
    if (explanation?.source === "harness") {
        const report = document.createElement("section");
        report.className = "info-banner";
        const heading = document.createElement("strong");
        heading.textContent = "Harness report";
        const message = document.createElement("p");
        message.textContent = explanation.message;
        const errors = document.createElement("ul");
        for (const outcome of explanation.tool_errors || []) {
            const item = document.createElement("li");
            item.textContent = `${outcome.tool_name} (${outcome.call_id}): ${outcome.error}`;
            errors.appendChild(item);
        }
        report.append(heading, message, errors);
        runLedgerTranscript.prepend(report);
    }
    const pending = snapshot.pending_call;
    runLedgerApproval.classList.toggle("hidden", !pending);
    if (!pending) {
        runLedgerApproval.replaceChildren();
        delete runLedgerApproval.dataset.callId;
        delete runLedgerApproval.dataset.runId;
    } else if (
        runLedgerApproval.dataset.callId !== pending.call_id
        || runLedgerApproval.dataset.runId !== run.run_id
    ) {
        runLedgerApproval.replaceChildren();
        runLedgerApproval.dataset.callId = pending.call_id;
        runLedgerApproval.dataset.runId = run.run_id;
        const heading = document.createElement("h4");
        heading.tabIndex = -1;
        heading.textContent = "Review this action";
        const summary = document.createElement("p");
        summary.textContent = `${pending.tool_name} · ${pending.permission.replaceAll("_", " ")}`;
        if (run.context?.output_directory) {
            summary.textContent += ` · Output folder: ${run.context.output_directory}`;
        }
        const argumentsBlock = document.createElement("pre");
        argumentsBlock.textContent = JSON.stringify(pending.arguments, null, 2);
        const actions = document.createElement("div");
        actions.className = "run-ledger-actions";
        for (const [label, decision] of [["Approve once", "approve"], ["Reject", "reject"]]) {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = label;
            button.className = decision === "approve" ? "primary" : "secondary";
            button.addEventListener("click", async () => {
                actions.querySelectorAll("button").forEach((item) => { item.disabled = true; });
                try {
                    const exact = Object.fromEntries([
                        "call_id", "digest", "definition_fingerprint", "permission", "nonce"
                    ].map((key) => [key, pending[key]]));
                    const decided = await toolRunRequest(
                        `/tools/agent/runs/${run.run_id}/decisions`,
                        { method: "POST", body: JSON.stringify({ ...exact, decision }) }
                    );
                    if (activeToolRunId !== run.run_id) return;
                    renderToolRun(decided);
                    // DLQ-42: the approved work goes on without this request, and the run's watch
                    // shows how it ends. A watch that had given up is started again.
                    if (!toolRunStreamAbort) followToolRun(run.run_id);
                } catch (error) {
                    if (activeToolRunId !== run.run_id) return;
                    runLedgerReason.textContent = error.message;
                    actions.querySelectorAll("button").forEach((item) => { item.disabled = false; });
                }
            });
            actions.appendChild(button);
        }
        const preview = approvalPreview(pending);
        if (pending.tool_name.startsWith("notion.")) attachNotionContext(run.run_id, pending, preview);
        if (preview) {
            const exactArguments = document.createElement("details");
            const exactSummary = document.createElement("summary");
            exactSummary.textContent = "Exact arguments";
            exactArguments.append(exactSummary, argumentsBlock);
            // DLQ-70: what the call does comes first, then the tool with its permission, right above the decision.
            runLedgerApproval.append(heading, preview, summary, actions, exactArguments);
        } else {
            runLedgerApproval.append(heading, summary, argumentsBlock, actions);
        }
        const upcoming = queuedEdits(snapshot);
        if (upcoming.length) runLedgerApproval.append(queuedEditsView(upcoming));
        heading.focus();
    }
    if (typeof updateApprovalPresentation === "function") updateApprovalPresentation(run);
    runLedgerStop.disabled = TERMINAL_TOOL_RUNS.has(run.status) || run.status === "approval_required";
    runLedgerStop.title = run.status === "approval_required"
        ? "Reject the pending call to stop this run" : "Stop the active run";
    if (runLedger.isConnected && state.autoScroll && !pending) {
        responseBox.scrollTop = responseBox.scrollHeight;
    }
}

// The router's fixed message for a run the node refused because the model cannot use tools (DLQ-32),
// that ended because the model called a tool that was not offered (L13), or that the router ended
// after an error of its own (DLQ-56). A run's harness report and the activity saved with the chat
// carry it in the same two fields.
function runCause(report) {
    return ["model_without_tools", "tool_not_offered", "run_task_failed"].includes(report?.reason_code) && typeof report.message === "string" ? report.message : "";
}

function liveRunCause(run) {
    return run.terminal_explanation?.source === "harness" ? runCause(run.terminal_explanation) : "";
}

function toolRunParse(text) {
    if (typeof text !== "string") return null;
    try { return JSON.parse(text); } catch { return null; }
}

function toolRunCallArguments(call) {
    const raw = call?.function?.arguments;
    return (typeof raw === "string" ? toolRunParse(raw) : raw) || {};
}

// A tool call a model wrote at the end of its text (qwen3-coder); it never ran. Mirrors
// looks_like_text_tool_call in davellm_run_context.py: code and prose mentions do not count.
function looksLikeTextToolCall(content) {
    if (typeof content !== "string") return false;
    const text = content.replace(/```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`/g, "").trimEnd();
    const xmlStart = text.lastIndexOf("<function=");
    if (xmlStart >= 0) {
        const tail = text.slice(xmlStart);
        const call = tail.replace(/(?:\s*<\/(?:function|tool_call)>)+\s*$/, "");
        const shaped = /^<function=[A-Za-z0-9_.\-]+>(?:\s*<parameter=[A-Za-z0-9_.\-]+>[\s\S]*?<\/parameter>)*\s*$/.test(call);
        if (shaped && (call.includes("<parameter=") || tail.includes("</function>"))) return true;
    }
    const jsonStart = text.lastIndexOf("<tool_call>");
    const match = jsonStart >= 0 && text.slice(jsonStart).match(/^<tool_call>\s*(\{[\s\S]*\})\s*(?:<\/tool_call>)?\s*$/);
    if (!match) return false;
    const payload = toolRunParse(match[1]);
    return Boolean(payload) && typeof payload === "object" && typeof payload.name === "string";
}

const TOOL_STEP_LABELS = {
    "file.search": (a) => `Searched files for “${a.query || ""}”`,
    "file.read_lines": (a) => `Read ${a.path || "a file"}`,
    "file.read": (a) => `Read ${a.path || "a file"}`,
    "file.list": (a) => `Listed ${a.path || "the tool root"}`,
    "file.edit": (a) => `Edit ${a.path || "a file"}`,
    "file.write": (a) => `Write ${a.path || "a file"}`,
    "file.append": (a) => `Append to ${a.path || "a file"}`,
    "md.outline": (a) => `Outlined ${a.path || "a document"}`,
    "md.section": (a) => `Read “${a.heading || "a section"}” in ${a.path || "a document"}`,
    "git.status": () => "Checked repository status",
    "git.log": () => "Read recent commits",
    "git.diff": () => "Read the diff",
    "git.show": (a) => `Read commit ${a.revision || ""}`.trim(),
    "web.search": (a) => `Searched the web for “${a.query || ""}”`,
    "web.read": (a) => `Read ${a.url || "a web page"}${a.part > 1 ? `, part ${a.part}` : ""}`,
    "web.fetch": (a) => `Fetched ${a.url || "a web page"}`,
    "cluster.status": () => "Checked which nodes are up",
    "ollama.ps": (a) => `Checked loaded models on ${a.node || "a node"}`,
    "calc.eval": (a) => `Calculated ${a.expression || ""}`.trim(),
    "time.convert": (a) => `Converted a time to ${a.zone || "another zone"}`,
    "secret.scan": (a) => (a.path ? `Scanned ${a.path} for secrets` : "Scanned text for secrets"),
    "code.symbols": (a) => `Listed functions in ${a.path || "a file"}`,
};

function toolStepOutcome(name, result) {
    if (!result || typeof result !== "object") return "done";
    const count = (items, one, many = `${one}s`) => `${items.length} ${items.length === 1 ? one : many}`;
    if (name === "file.search") {
        const names = (result.path_matches || []).length;
        return `${count(result.matches || [], "match", "matches")}${names ? `, ${count(result.path_matches, "file name")}` : ""}`;
    }
    if (name === "file.read_lines" && result.line_count) {
        return `lines ${result.start_line}–${result.start_line + result.line_count - 1} of ${result.total_lines}`;
    }
    if (name === "file.list" && Array.isArray(result.entries)) return count(result.entries, "entry", "entries");
    if (name === "git.log" && Array.isArray(result.commits)) return count(result.commits, "commit");
    if (name === "git.status" && result.counts) {
        const changed = Object.values(result.counts).reduce((sum, value) => sum + (Number(value) || 0), 0);
        return `${result.branch || "detached"}, ${changed ? count({ length: changed }, "change") : "clean"}`;
    }
    if (name === "cluster.status" && Array.isArray(result.nodes)) {
        return `${result.nodes.filter((node) => node.reachable).length} of ${result.nodes.length} up`;
    }
    if (name === "secret.scan" && Array.isArray(result.findings)) {
        return result.findings.length ? count(result.findings, "possible secret") : "nothing found";
    }
    if ("value" in result) return `= ${result.value}`;
    return "done";
}

function toolRunSteps(run) {
    const snapshot = run.snapshot || {};
    const transcript = snapshot.transcript || [];
    const results = new Map(transcript.filter((item) => item.role === "tool")
        .map((item) => [item.tool_call_id, toolRunParse(item.content) || {}]));
    const steps = [];
    for (const message of transcript) {
        for (const call of message.role === "assistant" ? message.tool_calls || [] : []) {
            const name = call?.function?.name || "a tool";
            const label = (TOOL_STEP_LABELS[name] || (() => `Used ${name}`))(toolRunCallArguments(call));
            const outcome = results.get(call.id);
            if (!outcome && TERMINAL_TOOL_RUNS.has(run.status)) {
                steps.push({ state: "failed", text: `– ${label} · no result recorded` });
            } else if (!outcome) {
                const waiting = snapshot.pending_call?.call_id === call.id ? "waiting for your approval" : "running";
                steps.push({ state: "active", text: `… ${label} · ${waiting}` });
            } else if (outcome.status === "success") {
                steps.push({ state: "done", call, outcome, text: `✓ ${label} · ${toolStepOutcome(name, toolRunParse(outcome.result))}` });
            } else {
                steps.push({ state: "failed", call, outcome, text: `✗ ${label} · ${outcome.error || outcome.status || "failed"}` });
            }
        }
    }
    if (snapshot.model_inflight) steps.push({ state: "active", text: "… Thinking" });
    else if (!steps.length && !TERMINAL_TOOL_RUNS.has(run.status)) steps.push({ state: "active", text: "… Starting" });
    else if (run.status === "completed" && looksLikeTextToolCall(snapshot.last_content)) {
        steps.push({ state: "failed", text: "✗ The model wrote a tool call as text, so it did not run" });
    } else if (!steps.length && run.status === "completed") steps.push({ state: "done", text: "✓ Answered without using a tool" });
    return steps;
}

function toolRunRawDetails(snapshot) {
    const items = (snapshot.transcript || []).filter((item) => item.role === "assistant" || item.role === "tool");
    if (!items.length) return [];
    const details = document.createElement("details");
    details.className = "run-ledger-raw";
    const summary = document.createElement("summary");
    summary.textContent = "Raw tool output";
    details.append(summary, ...items.slice(-8).map((item) => {
        const block = document.createElement("p");
        const content = item.tool_calls?.length ? JSON.stringify(item.tool_calls, null, 2)
            : typeof item.content === "string" && item.content ? item.content : "[tool call]";
        block.textContent = `${item.role}: ${content.slice(0, 2000)}`;
        return block;
    }));
    return [details];
}

async function attachNotionContext(runId, pending, preview) {
    try {
        const context = await toolRunRequest(`/tools/agent/runs/${runId}/pending/notion-context`);
        if (activeToolRunId !== runId || runLedgerApproval.dataset.callId !== pending.call_id) return;
        const section = notionContextPreview(context);
        if (section) (preview || runLedgerApproval).appendChild(section);
    } catch {
        // The card still shows the exact arguments; the context is an aid, not the approval.
    }
}

async function refreshToolRun(runId) {
    if (activeToolRunId !== runId) return null;
    const run = await toolRunRequest(`/tools/agent/runs/${runId}`);
    if (activeToolRunId !== runId) return null;
    renderToolRun(run);
    if (TERMINAL_TOOL_RUNS.has(run.status)) await recordToolRun(run);
    return run;
}

function addRunRecovery(details, status, prompt, cause = "") {
    const hint = document.createElement("p");
    hint.className = "activity-hint";
    hint.textContent = cause || ({
        approval_rejected: "You rejected this action. It was not executed.",
        model_timeout: "The model timed out. Try a smaller request or switch models.",
        run_expired: "The run expired. Check completed steps before trying again.",
        model_error: "The model could not finish. Check the selected node and model.",
        error_budget: "The run stopped after repeated errors. Check the inputs before retrying.",
        cancelled: "Stopped. Earlier steps may already have completed.",
    })[status] || "Review the steps before trying again. Previous actions are not undone.";
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "secondary";
    edit.textContent = "Edit request";
    edit.addEventListener("click", () => {
        if (promptInput.value.trim() && promptInput.value !== prompt) {
            notifyConsole("Your draft is still in the composer. Save or clear it before editing this request.");
            return;
        }
        promptInput.value = prompt;
        promptInput.dispatchEvent(new Event("input", { bubbles: true }));
        promptInput.focus();
    });
    details.append(hint, edit);
}

// One line for a step the router saved. A step saved with its input reads as it did on the run's card;
// one without (saved by an older router, or dropped for size) shows its name and how it ended.
function savedStepText(call) {
    if (typeof call.input !== "string") return [call.name, call.status, call.summary].filter(Boolean).join(" · ");
    const label = (TOOL_STEP_LABELS[call.name] || (() => `Used ${call.name || "a tool"}`))(toolRunParse(call.input) || {});
    if (call.status === "success") {
        const result = toolRunParse(call.output);
        return `✓ ${label} · ${result ? toolStepOutcome(call.name, result) : call.summary || "done"}`;
    }
    return call.status === "not run" ? `– ${label} · not run` : `✗ ${label} · ${call.error || "failed"}`;
}

function savedStepBody(call) {
    const input = toolRunParse(call.input);
    return [call.name, input ? JSON.stringify(input, null, 2) : call.input, "", call.error, call.output]
        .filter((part) => part !== undefined).join("\n").trimEnd();
}

function savedActivity(activity, prompt) {
    const details = document.createElement("details");
    details.className = "tool-activity";
    const summary = document.createElement("summary");
    const calls = activity.calls || [];
    const failed = activity.status !== "completed" || calls.some(call => call.status !== "success");
    const label = calls.length ? `${calls.length} tool call${calls.length === 1 ? "" : "s"}`
        : failed ? "Tool activity" : "Model answered without tools";
    summary.textContent = label + (failed ? " · " + (activity.status === "completed" ? "Check steps" : activity.status.replaceAll("_", " ")) : "");
    details.open = failed;
    details.append(summary);
    for (const call of calls) {
        const row = document.createElement("details");
        row.className = `run-step${call.status === "failed" ? " run-step-failed" : ""}`;
        const title = document.createElement("summary");
        title.textContent = savedStepText(call);
        const timing = document.createElement("p");
        timing.textContent = Number.isFinite(call.duration_ms) ? `Duration: ${call.duration_ms} ms` : "No duration recorded";
        row.append(title, timing);
        if (typeof call.input === "string") {
            const body = document.createElement("pre");
            body.textContent = savedStepBody(call);
            row.append(body);
        }
        details.append(row);
    }
    if (calls.length) {
        const note = document.createElement("p");
        note.className = "activity-hint";
        note.textContent = calls.some((call) => call.dropped)
            ? "The inputs and outputs of some steps were not kept, because of the size limit for saved steps."
            : calls.some((call) => typeof call.input === "string")
                ? "Saved with the chat. Long text is shortened, and secrets the router recognized are hidden."
                : "Saved summary only. The inputs and outputs of this run were not kept.";
        details.append(note);
    }
    if (failed) addRunRecovery(details, activity.status, prompt, runCause(activity));
    return details;
}

function archiveToolActivity(run, turn) {
    const details = document.createElement("details");
    details.className = "tool-activity";
    const summary = document.createElement("summary");
    const calls = (run.snapshot?.transcript || []).filter(item => item.role === "tool").length;
    const failed = !!runLedgerEvents.querySelector(".run-step-failed");
    const label = calls ? `${calls} tool call${calls === 1 ? "" : "s"}`
        : run.status === "completed" && !failed ? "Model answered without tools" : "Tool activity";
    const ok = run.status === "completed" && !failed;
    // A named cause goes in the advice below, so the summary keeps to the status, as a reloaded chat shows it.
    const cause = liveRunCause(run);
    const ending = cause ? run.status.replaceAll("_", " ") : runLedgerReason.textContent;
    summary.textContent = label + (ok ? "" : " · " + (failed ? "Check steps" : ending));
    details.open = !ok;
    details.append(summary);
    for (const source of [runLedgerEvents, runLedgerTranscript]) {
        const copy = source.cloneNode(true);
        copy.removeAttribute("id");
        details.append(copy);
    }
    if (!ok) addRunRecovery(details, run.status, turn.prompt, cause);
    inlineRuns.set(JSON.stringify([turn.conversationId, turn.index]), { prompt: turn.prompt, details });
    if (inlineRuns.size > 50) inlineRuns.delete(inlineRuns.keys().next().value);
}

// DLQ-76: the save loads the router's copy of the chat, where bubbles only this window held (an
// unsent message, an error line) are gone. The record this tab made of the run moves from the
// position its question had on screen to the place the router keeps it at.
function placeToolActivity(turn) {
    const old = JSON.stringify([turn.conversationId, turn.index]);
    const kept = inlineRuns.get(old);
    if (!kept) return;
    inlineRuns.delete(old);
    const messages = state.conversations[turn.conversationId]?.messages || [];
    const place = messages.findLastIndex((m) => m.role === "user" && m.content === kept.prompt);
    if (place >= 0) inlineRuns.set(JSON.stringify([turn.conversationId, place]), kept);
}

async function recordToolRun(run) {
    const conversationId = toolRunConversations.get(run.run_id);
    if (!conversationId) return;
    toolRunConversations.delete(run.run_id);
    const turn = liveTurn;
    const archived = Boolean(turn) && activeToolRunId === run.run_id;
    if (archived) archiveToolActivity(run, turn);
    try {
        await toolRunRequest(`/tools/agent/runs/${run.run_id}/record`, { method: "POST" });
        if (await loadConversationHistory(conversationId)) {
            if (liveTurn === turn) {
                liveTurn = null;
                runLedger.classList.add("hidden");
                runLedger.remove();
            }
            if (archived) placeToolActivity(turn);
            // Whatever chat is open: the button back to an active run goes with the run.
            renderMessages();
            renderConversationList();
        } else if (activeToolRunId === run.run_id) {
            showToolRunNotice("Run saved. Reload this conversation to see the answer.");
        }
    } catch (error) {
        const answer = run.snapshot?.last_content;
        if (activeToolRunId !== run.run_id) return;
        if (turn) inlineRuns.delete(JSON.stringify([conversationId, turn.index]));
        showToolRunNotice(`The answer could not be saved to the conversation: ${error.message}`);
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "secondary";
        retry.textContent = "Retry save";
        retry.title = "Save this result again without running any tools";
        retry.addEventListener("click", () => {
            if (activeToolRunId !== run.run_id || retry.disabled) return;
            retry.disabled = true;
            toolRunConversations.set(run.run_id, conversationId);
            renderToolRun(run);
            recordToolRun(run);
        });
        runLedgerTranscript.append(retry);
        if (run.status === "completed" && typeof answer === "string" && answer.trim()) {
            const block = document.createElement("p");
            block.textContent = answer;
            runLedgerTranscript.prepend(block);
        }
    }
}

// Read the run's state once, which also saves a run that has ended, then watch it until it ends.
// The Reconnect button and a decision whose watch had given up (DLQ-42) both come here.
function followToolRun(id) {
    toolRunStreamAbort?.abort();
    runLedgerRetry.classList.add("hidden");
    toolRunWatcher = refreshToolRun(id).then(run => {
        if (run && !TERMINAL_TOOL_RUNS.has(run.status)) return watchToolRun(id);
    }).catch(() => {
        if (id === activeToolRunId) runLedgerRetry.classList.remove("hidden");
    });
}

async function watchToolRun(runId) {
    const runState = toolRunState;
    const abort = new AbortController();
    toolRunStreamAbort?.abort();  // one watch at a time, whoever started the last one
    toolRunStreamAbort = abort;
    let failures = 0;
    runLedgerRetry.classList.add("hidden");
    try {
        while (activeToolRunId === runId && toolRunState === runState && !abort.signal.aborted) {
            try {
                const response = await fetch(
                    routerEndpoint(`/tools/agent/runs/${runId}/events?stream=true&after=${runState.cursor}`),
                    { headers: authHeaders({ "Accept": "text/event-stream" }), signal: abort.signal }
                );
                if (activeToolRunId !== runId || toolRunState !== runState || abort.signal.aborted) return;
                if (!response.ok || !response.body) throw new Error("Event stream unavailable");
                const reader = response.body.getReader();
                const decoder = new TextDecoder();
                let buffer = "";
                while (activeToolRunId === runId && toolRunState === runState && !abort.signal.aborted) {
                    const { done, value } = await reader.read();
                    if (activeToolRunId !== runId || toolRunState !== runState || abort.signal.aborted) return;
                    if (done) break;
                    buffer += decoder.decode(value, { stream: true });
                    let boundary;
                    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
                        const frame = buffer.slice(0, boundary);
                        buffer = buffer.slice(boundary + 2);
                        const data = frame.split("\n").find((line) => line.startsWith("data: "));
                        if (!data) continue;
                        const event = JSON.parse(data.slice(6));
                        if (event.sequence <= runState.cursor) continue;
                        runState.cursor = event.sequence;
                        runState.events.push(event);
                        const refreshed = await refreshToolRun(runId);
                        failures = 0;
                        if (activeToolRunId !== runId || toolRunState !== runState) return;
                        if (event.kind === "terminal" || TERMINAL_TOOL_RUNS.has(refreshed?.status)) return;
                    }
                }
                const current = await refreshToolRun(runId);
                if (!current || TERMINAL_TOOL_RUNS.has(current.status)) return;
            } catch (error) {
                if (activeToolRunId !== runId || toolRunState !== runState || abort.signal.aborted) return;
                failures += 1;
                if (failures >= 3) {
                    runLedgerReason.textContent = "Event connection lost. Reconnect to continue this run.";
                    runLedgerRetry.classList.remove("hidden");
                    return;
                }
                await new Promise((resolve) => setTimeout(resolve, 1000));
            }
        }
    } finally {
        if (toolRunStreamAbort === abort) toolRunStreamAbort = null;
    }
}

async function startToolRun() {
    if (approvalBusy || state.streaming || state.preparingMessage) return;
    const selection = previewTools();
    // An empty selection must never reach the harness (it can mean the full catalog).
    if (!selection.length) {
        try { return await sendMessage(); }
        finally { previewTools(); }
    }
    const prompt = promptInput.value.trim();
    if (!prompt || !state.selectedNode || !modelSelect.value) {
        showToolRunNotice("Enter a message and select a node and model first.");
        return;
    }
    state.preparingMessage = true;
    sendBtn.disabled = true;
    toolMode.disabled = true;
    setToolPickerOpen(false);
    try {
        // DL-TOOLUX-01 B1: a run belongs to a conversation, so its answer can be saved there.
        if (!state.sessionId || !state.conversations[state.sessionId]) await createNewConversation();
        const conversationId = state.sessionId;
        const conversation = state.conversations[conversationId];
        if (!conversation) throw new Error("Could not open a conversation for this run.");
        const history = (conversation.messages || [])
            .filter((item) => ["user", "assistant"].includes(item.role) && typeof item.content === "string")
            .slice(-24).map((item) => ({ role: item.role, content: item.content }));
        const run = await toolRunRequest("/tools/agent/runs", {
            method: "POST",
            body: JSON.stringify({
                messages: [...history, { role: "user", content: prompt }],
                node_id: state.selectedNode, model: modelSelect.value,
                project_id: conversation.project_id || null,
                conversation_id: conversationId,
                selected_tools: selection
            })
        });
        // B2: the message leaves the box once the run exists; a refused run keeps the draft.
        if (promptInput.value.trim() === prompt) {
            promptInput.value = "";
            promptInput.style.height = "auto";
            schedulePromptSizeCheck();
            sessionStorage.removeItem(DRAFT_SESSION_KEY);
        }
        previewTools();
        conversation.messages = [...(conversation.messages || []), { role: "user", content: prompt }];
        toolRunConversations.set(run.run_id, conversationId);
        liveTurn = { conversationId, index: conversation.messages.length - 1, prompt };
        state.autoScroll = true;
        if (state.sessionId === conversationId) renderMessages();
        toolRunStreamAbort?.abort();
        activeToolRunId = run.run_id;
        toolRunState = { runId: run.run_id, cursor: 0, events: [] };
        runLedgerRetry.classList.add("hidden");
        renderToolRun(run);
        runLedger.scrollIntoView({ block: "nearest", behavior: "instant" });
        toolRunWatcher = watchToolRun(run.run_id);
    } catch (error) {
        showToolRunNotice(error.message);
    } finally {
        state.preparingMessage = false;
        toolMode.disabled = false;
        sendBtn.disabled = approvalBusy;
    }
}

runLedgerClose?.addEventListener("click", closeToolRun);
runLedger.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && toolRunClosable) {
        event.preventDefault();
        closeToolRun();
    }
});
toolMode.addEventListener("change", () => {
    localStorage.setItem("davellm.toolMode", toolMode.value);
    renderSelectedTools();
    setToolPickerOpen(toolMode.value === "custom" && !selectedToolNames.size);
});
toolPickerToggle.addEventListener("click", () => setToolPickerOpen(toolPicker.classList.contains("hidden")));
document.getElementById("closeToolsBtn").addEventListener("click", () => {
    setToolPickerOpen(false);
    toolPickerToggle.focus();
});
toolPicker.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
        event.stopPropagation();
        setToolPickerOpen(false);
        toolPickerToggle.focus();
        return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key) || !toolPickerList.contains(event.target)) return;
    const options = Array.from(toolPickerList.children);
    const current = options.indexOf(document.activeElement);
    let next = current + (event.key === "ArrowDown" ? 1 : -1);
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = options.length - 1;
    event.preventDefault();
    options[Math.max(0, Math.min(options.length - 1, next))]?.focus();
});
toolSearch.addEventListener("input", () => renderToolPicker(toolSearch.value));
clearToolsBtn.addEventListener("click", () => {
    selectedToolNames.clear();
    renderSelectedTools();
    renderToolPicker(toolSearch.value);
});
runLedgerRetry.addEventListener("click", () => {
    if (activeToolRunId) followToolRun(activeToolRunId);
});
runLedgerStop.addEventListener("click", async () => {
    if (!activeToolRunId) return;
    runLedgerStop.disabled = true;
    try {
        renderToolRun(await toolRunRequest(
            `/tools/agent/runs/${activeToolRunId}/cancel`, { method: "POST" }
        ));
    } catch (error) {
        runLedgerReason.textContent = error.message;
        runLedgerStop.disabled = false;
    }
});

sendBtn.onclick = () => {
    if (state.streaming && state.abortController) {
        state.abortController.abort();
    } else {
        startToolRun();
    }
};

// Local image generation (PLAN | DaveLLM | Image Harness Design Questions).
