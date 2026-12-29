"use strict";

// Presentation helpers share the existing renderer's state and API clients.
// They never own credentials, conversations, tool decisions, or persistence.
let consoleView = "chat";
let historyVisible = true;
let inspectorTab = "context";
let approvalExpiry = null;
let approvalBusy = false;
let approvalTimer = null;
const consoleModelInventory = new Map();
const PANEL_WIDTH_KEY = "dave_panel_widths";
let panelWidthPreferences = {};

// Keep a usable chat column even when saved desktop widths meet a smaller screen.
function consolePanelLayout(available, preferences = {}, visible = {}, wide = false) {
    const minimum = { history: 220, inspector: 280 };
    const limits = { history: 560, inspector: 960 };
    const defaults = { history: wide ? 360 : 272, inspector: wide ? 560 : 340 };
    const widths = {};
    const names = ["history", "inspector"];
    for (const name of names) {
        const requested = Number.isFinite(preferences[name]) ? preferences[name] : defaults[name];
        widths[name] = Math.round(Math.max(minimum[name], Math.min(limits[name], requested)));
    }
    const active = names.filter((name) => visible[name]);
    const room = Math.max(0, available - 480 - active.length * 12);
    const total = active.reduce((sum, name) => sum + widths[name], 0);
    const shrinkable = active.reduce((sum, name) => sum + widths[name] - minimum[name], 0);
    if (total > room && shrinkable > 0) {
        const fraction = Math.min(1, (total - room) / shrinkable);
        for (const name of active) widths[name] -= Math.ceil((widths[name] - minimum[name]) * fraction - 1e-9);
    }
    const maximum = {};
    for (const name of names) {
        const other = active.filter((item) => item !== name).reduce((sum, item) => sum + widths[item], 0);
        maximum[name] = Math.max(minimum[name], Math.min(limits[name], room - other));
    }
    return { widths, minimum, maximum };
}

function updateConsolePanelWidths() {
    const layout = document.getElementById("chatView");
    if (!layout || layout.hidden || window.innerWidth <= 1024) return;
    const inspector = !document.getElementById("inspectorPanel").hidden;
    const history = historyVisible && (!inspector || window.innerWidth > 1280);
    const result = consolePanelLayout(layout.clientWidth - 24, panelWidthPreferences,
        { history, inspector }, window.innerWidth >= 2200);
    for (const name of ["history", "inspector"]) {
        layout.style.setProperty(`--${name}-width`, `${result.widths[name]}px`);
        const handle = document.getElementById(`${name}Resize`);
        handle.setAttribute("aria-valuemin", result.minimum[name]);
        handle.setAttribute("aria-valuemax", result.maximum[name]);
        handle.setAttribute("aria-valuenow", result.widths[name]);
        handle.setAttribute("aria-valuetext", `${result.widths[name]} pixels`);
    }
}

function saveConsolePanelWidths() {
    try { localStorage.setItem(PANEL_WIDTH_KEY, JSON.stringify(panelWidthPreferences)); }
    catch (_) { /* Resizing remains available when browser storage is blocked. */ }
}

function initConsolePanelResizing() {
    try {
        const saved = JSON.parse(localStorage.getItem(PANEL_WIDTH_KEY) || "{}");
        for (const name of ["history", "inspector"]) {
            if (Number.isFinite(saved?.[name])) panelWidthPreferences[name] = saved[name];
        }
    } catch (_) { panelWidthPreferences = {}; }
    for (const name of ["history", "inspector"]) {
        const handle = document.getElementById(`${name}Resize`);
        const direction = name === "history" ? 1 : -1;
        let drag = null;
        const resize = (value) => {
            const minimum = Number(handle.getAttribute("aria-valuemin"));
            const maximum = Number(handle.getAttribute("aria-valuemax"));
            panelWidthPreferences[name] = Math.min(maximum, Math.max(minimum, value));
            updateConsolePanelWidths();
        };
        const reset = () => {
            delete panelWidthPreferences[name];
            updateConsolePanelWidths();
            saveConsolePanelWidths();
        };
        handle.addEventListener("dblclick", reset);
        handle.addEventListener("keydown", (event) => {
            if (event.key === "Enter") { event.preventDefault(); reset(); return; }
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            let value = Number(handle.getAttribute("aria-valuenow"));
            if (event.key === "Home") value = Number(handle.getAttribute("aria-valuemin"));
            else if (event.key === "End") value = Number(handle.getAttribute("aria-valuemax"));
            else value += (event.key === "ArrowRight" ? 1 : -1) * direction * (event.shiftKey ? 50 : 10);
            resize(value);
            saveConsolePanelWidths();
        });
        handle.addEventListener("pointerdown", (event) => {
            if (event.button !== 0) return;
            event.preventDefault();
            updateConsolePanelWidths();
            drag = { x: event.clientX, width: Number(handle.getAttribute("aria-valuenow")),
                preferences: { ...panelWidthPreferences } };
            handle.focus({ preventScroll: true });
            handle.setPointerCapture(event.pointerId);
        });
        handle.addEventListener("pointermove", (event) => {
            if (drag) resize(drag.width + direction * (event.clientX - drag.x));
        });
        handle.addEventListener("pointerup", () => { if (drag) { drag = null; saveConsolePanelWidths(); } });
        handle.addEventListener("pointercancel", () => {
            if (!drag) return;
            panelWidthPreferences = drag.preferences;
            drag = null;
            updateConsolePanelWidths();
        });
        handle.addEventListener("lostpointercapture", () => { drag = null; });
    }
    new ResizeObserver(updateConsolePanelWidths).observe(document.getElementById("chatView"));
    updateConsolePanelWidths();
}

function uiElement(tag, className = "", text = "") {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text) element.textContent = text;
    return element;
}

// DL-ROUTE-05: the composer's pre-send size line, from POST /chat/size-check. Advisory only:
// sending is never blocked, the request still goes to the node and model that are selected.
function promptSizeText(report, nodeName) {
    if (!report || !Number.isFinite(report.prompt_tokens)) return null;
    const size = (n) => Math.round(n).toLocaleString("en-US");
    const node = nodeName || "this node";
    if (report.reads_new_message_only) {
        return {
            text: `≈${size(report.prompt_tokens)} new tokens to read`,
            title: `${node} still holds the rest of this conversation, so it reads only the new message.`,
            over: Boolean(report.over_limit),
        };
    }
    if (report.over_limit && Number.isFinite(report.prompt_token_limit)) {
        return {
            text: `≈${size(report.prompt_tokens)} tokens · ${node} reads ~${size(report.prompt_token_limit)} quickly`,
            title: `This prompt is about ${size(report.prompt_tokens)} tokens and ${node} reads about `
                + `${size(report.prompt_token_limit)} in reasonable time, so the reply may take several minutes. `
                + "It counts instructions, project context, history and your draft.",
            over: true,
        };
    }
    return {
        text: `≈${size(report.prompt_tokens)} tokens`,
        title: "Estimated prompt size: instructions, project context, history and your draft.",
        over: false,
    };
}

// L16: a notice that only informs closes by itself after NOTICE_MS, counted again from the moment the
// pointer and the focus have left it. A failure (`{ failure: true }`) stays until it is dismissed.
const NOTICE_MS = 8000;
const noticeState = { timer: null, stays: false, pointer: false, focus: false };

function notifyConsole(message, { failure = false } = {}) {
    const notice = document.getElementById("consoleNotice");
    notice.querySelector("span").textContent = String(message);
    notice.hidden = false;
    noticeState.stays = failure;
    timeConsoleNotice();
}

function timeConsoleNotice() {
    clearTimeout(noticeState.timer);
    if (noticeState.stays || noticeState.pointer || noticeState.focus) return;
    noticeState.timer = setTimeout(closeConsoleNotice, NOTICE_MS);
}

function closeConsoleNotice() {
    clearTimeout(noticeState.timer);
    noticeState.pointer = noticeState.focus = false;  // a hidden notice reports neither leaving
    document.getElementById("consoleNotice").hidden = true;
}

function initConsoleNotice() {
    const notice = document.getElementById("consoleNotice");
    notice.querySelector("button").addEventListener("click", closeConsoleNotice);
    for (const [type, held, on] of [["pointerenter", "pointer", true], ["pointerleave", "pointer", false],
        ["focusin", "focus", true], ["focusout", "focus", false]]) {
        notice.addEventListener(type, () => { noticeState[held] = on; timeConsoleNotice(); });
    }
}

function chooseDialog(dialog) {
    return new Promise((resolve) => {
        dialog.returnValue = "";
        dialog.addEventListener("close", () => resolve(dialog.returnValue), { once: true });
        dialog.showModal();
    });
}

function focusConsoleView() {
    document.getElementById(`${consoleView}View`).focus({ preventScroll: true });
}

function skipToConsoleContent(event) {
    event.preventDefault();
    focusConsoleView();
}

function setConsoleView(view, { fromHistory = false } = {}) {
    const nextView = ["chat", "projects", "cluster", "live", "settings"].includes(view) ? view : "chat";
    const changed = nextView !== consoleView;
    consoleView = nextView;
    // DL-11: a view change the user made gets a history entry, so Back stays in the app.
    if (changed && !fromHistory && location.hash !== `#${consoleView}`) history.pushState({ view: consoleView }, "", `#${consoleView}`);
    document.body.dataset.view = consoleView;
    // DLQ-36: the tab or window title says which view is open.
    document.title = `${consoleView[0].toUpperCase()}${consoleView.slice(1)} · DaveLLM`;
    for (const name of ["chat", "projects", "cluster", "live", "settings"]) {
        document.getElementById(`${name}View`).hidden = name !== consoleView;
    }
    document.querySelectorAll("[data-view]").forEach((button) => {
        if (button.tagName !== "BUTTON") return;
        if (button.dataset.view === consoleView) button.setAttribute("aria-current", "page");
        else button.removeAttribute("aria-current");
    });
    document.querySelector(".skip-link").setAttribute("href", `#${consoleView}View`);
    if (consoleView === "projects") renderProjectCards();
    if (consoleView === "cluster") refreshCluster();
    if (consoleView === "live" && typeof refreshComputerUse === "function") refreshComputerUse();
    updateConsoleContext();
    if (changed) focusConsoleView();
}

function showHistory(show = !historyVisible, activate = true) {
    if (activate) setConsoleView("chat");
    historyVisible = show;
    const panel = document.getElementById("historyPanel");
    // DLQ-129: the list never hides while it holds the focus, or a keyboard is left nowhere.
    if (!show && panel.contains(document.activeElement)) {
        document.getElementById("historyToggle").focus();
        if (panel.contains(document.activeElement)) document.activeElement.blur();
    }
    panel.hidden = !show;
    panel.setAttribute("aria-hidden", String(!show));
    document.getElementById("historyToggle").setAttribute("aria-expanded", String(show));
    document.getElementById("chatView").classList.toggle("history-closed", !show);
    document.body.classList.toggle("history-open", show);
    if (show && window.innerWidth <= 1024) {
        document.getElementById("inspectorPanel").hidden = true;
        document.getElementById("chatView").classList.remove("inspector-open");
        document.getElementById("inspectorToggle").setAttribute("aria-expanded", "false");
    }
    updateConsolePanelWidths();
}

function showInspector(tab = inspectorTab, open = true, loadNote = true) {
    setConsoleView("chat");
    inspectorTab = tab;
    const panel = document.getElementById("inspectorPanel");
    panel.hidden = !open;
    document.getElementById("inspectorToggle").setAttribute("aria-expanded", String(open));
    document.getElementById("chatView").classList.toggle("inspector-open", open);
    for (const name of ["context", "run", "notepad"]) {
        document.getElementById(`inspector${name[0].toUpperCase()}${name.slice(1)}`).hidden = name !== tab;
        document.querySelector(`[data-inspector="${name}"]`).setAttribute("aria-pressed", String(name === tab));
    }
    if (open && window.innerWidth <= 1024) showHistory(false);
    if (open && tab === "notepad" && loadNote) openProjectNotepad();
    if (open) document.getElementById("inspectorClose").focus();
    updateConsolePanelWidths();
}

function updateConsoleContext() {
    const title = document.getElementById("viewTitle");
    if (!title) return;
    title.textContent = consoleView === "chat"
        ? (currentConversation()?.title || "New conversation")
        : consoleView[0].toUpperCase() + consoleView.slice(1);
    title.title = title.textContent;
    const empty = !conversationHasMessages();
    document.getElementById("chatPanel").classList.toggle("is-empty", empty);
    const startModes = document.getElementById("startingModes");
    if (startModes) startModes.hidden = !empty;
    const selected = templateSelect.value || "general";
    document.querySelectorAll("[data-start-mode]").forEach((button) => {
        button.setAttribute("aria-pressed", String(button.dataset.startMode === selected));
    });
    const detail = document.getElementById("emptyRuntime");
    if (detail) {
        // DLQ-36: the chips beside the message box show the node, the model and the project. An
        // empty chat only says what is still missing.
        const node = state.nodes.find((item) => item.id === state.selectedNode);
        detail.textContent = node && modelSelect.value ? "" : "Choose a node and model to start a conversation.";
        detail.hidden = !detail.textContent;
    }
}

function conversationAge(conversation, now = Date.now()) {
    const timestamp = Date.parse(conversation.updated_at || conversation.created_at || "");
    if (!Number.isFinite(timestamp)) return { band: "unknown", label: "Date unavailable", text: "—" };
    const hours = Math.max(0, (now - timestamp) / 3600000);
    const band = hours < 24 ? "fresh" : hours < 72 ? "recent" : hours <= 168 ? "week" : "old";
    const labels = { fresh: "Updated under 24 hours", recent: "Updated 1 to 3 days", week: "Updated 3 to 7 days", old: "Updated over 7 days" };
    return { band, label: labels[band], text: hours < 1 ? `${Math.floor(hours * 60)}m` : hours < 24 ? `${Math.floor(hours)}h` : `${Math.floor(hours / 24)}d` };
}

function renderProjectCards() {
    const container = document.getElementById("projectCards");
    container.replaceChildren();
    if (!projects.length) container.append(uiElement("p", "empty-hint", "No projects yet. Create one to keep instructions and context together."));
    for (const project of projects) {
        const card = uiElement("article", "card");
        card.dataset.projectId = project.project_id;
        const open = uiElement("button", "primary", "Open project");
        open.addEventListener("click", async () => {
            selectedProjectId = project.project_id;
            await openProjectHome(project.project_id);
        });
        card.append(uiElement("h3", "", project.name), uiElement("p", "", project.description || "Project instructions, files, artifacts, and BRAIN."), open);
        container.append(card);
    }
}

// The one count for every instruction field: characters as the router counts them (an emoji is one), and
// its estimate of tokens, which is estimate_tokens in project_context.py. With a limit, the text says so
// in words when the field is over it. Pass the text that will be saved.
function instructionBudgetStatus(value, limit = null) {
    const characters = Array.from(String(value || "")).length;
    const tokens = Math.ceil(characters / 4);
    const over = limit !== null && tokens > limit;
    const say = (number) => number.toLocaleString("en-US");
    const size = `${say(characters)} ${characters === 1 ? "character" : "characters"}, about ${say(tokens)}`;
    const text = limit === null ? `${size} ${tokens === 1 ? "token" : "tokens"}` : `${size} of ${say(limit)} tokens`;
    return { characters, tokens, limit, over, text: over ? `${text}. Too long by about ${say(tokens - limit)}.` : text };
}

function renderInstructionBudget(value, limit, countElement, field, submitButton) {
    const status = instructionBudgetStatus(value, limit);
    countElement.textContent = status.text;
    countElement.classList.toggle("over-budget", status.over);
    field?.setAttribute("aria-invalid", String(status.over));
    if (submitButton) submitButton.disabled = status.over;
    return status;
}

// A new project starts with the router's default budget of 16,384 tokens, a quarter of it for instructions.
const NEW_PROJECT_INSTRUCTION_LIMIT = 4096;

function populateChatProjectPicker(selectedValue) {
    const picker = document.getElementById("chatProjectPicker");
    picker.replaceChildren();
    const none = uiElement("option", "", "No project");
    none.value = "";
    picker.append(none);
    for (const project of projects) {
        const option = uiElement("option", "", project.name);
        option.value = project.project_id;
        picker.append(option);
    }
    const add = uiElement("option", "", "+ Add project…");
    add.value = "+new";
    picker.append(add);
    picker.value = projects.some((project) => project.project_id === selectedValue) ? selectedValue : "";
}

function showInlineProjectForm(open, { focusField = true } = {}) {
    const form = document.getElementById("inlineProjectForm");
    const choose = document.getElementById("chatProjectChoose");
    const pickerActions = document.getElementById("chatProjectActions");
    const inlineActions = document.getElementById("inlineProjectActions");
    if (!form || !choose || !pickerActions || !inlineActions) return;
    if (open) form.reset();
    choose.hidden = open;
    pickerActions.hidden = open;
    form.hidden = !open;
    inlineActions.hidden = !open;
    document.getElementById("chatProjectStatus").textContent = "";
    if (!focusField) return;
    if (open) document.getElementById("inlineProjectName")?.focus({ preventScroll: true });
    else document.getElementById("chatProjectPicker")?.focus({ preventScroll: true });
}

// On a closed menu the arrow keys change the choice at once, so a reader who only moves through the list
// would land in the form. The form then waits for Apply; a choice from the open menu opens it as before.
let chatProjectPickerStepping = false;

function noteChatProjectPickerKey(event) {
    if (event.altKey || !["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "PageDown", "PageUp", "Home", "End"].includes(event.key)) return;
    chatProjectPickerStepping = true;
    setTimeout(() => { chatProjectPickerStepping = false; }, 0);
}

function handleChatProjectPickerChange() {
    if (!chatProjectPickerStepping) openInlineFormIfChosen();
}

function openInlineFormIfChosen() {
    const picker = document.getElementById("chatProjectPicker");
    if (picker.value !== "+new") return;
    const active = (currentConversation() ? currentConversation().project_id : selectedProjectId) || "";
    picker.value = projects.some((project) => project.project_id === active) ? active : "";
    showInlineProjectForm(true);
}

async function openChatProjectPicker() {
    const active = (currentConversation() ? currentConversation().project_id : selectedProjectId) || "";
    populateChatProjectPicker(active);
    showInlineProjectForm(false, { focusField: false });
    document.getElementById("chatProjectStatus").textContent = "";
    document.getElementById("projectPickerDialog").showModal();
}

async function createInlineChatProject(event) {
    if (event) event.preventDefault();
    const form = document.getElementById("inlineProjectForm");
    const status = document.getElementById("chatProjectStatus");
    const createBtn = document.getElementById("createInlineProject");
    const cancelBtn = document.getElementById("cancelInlineProject");
    const { name, description, instructions: systemPrompt } = newProjectFields(new FormData(form));
    if (!name) {
        status.textContent = "Enter a project name.";
        document.getElementById("inlineProjectName")?.focus({ preventScroll: true });
        return;
    }
    if (instructionBudgetStatus(systemPrompt, NEW_PROJECT_INSTRUCTION_LIMIT).over) {
        status.textContent = "The instructions are too long for a new project. Shorten them to create it.";
        document.getElementById("inlineProjectInstructions")?.focus({ preventScroll: true });
        return;
    }
    createBtn.disabled = true;
    cancelBtn.disabled = true;
    status.textContent = "";
    const preferredModel = typeof modelSelect !== "undefined" && modelSelect?.value ? modelSelect.value : "";
    try {
        const response = await fetch(routerEndpoint("/projects"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({
                name,
                system_prompt: systemPrompt,
                preferred_model: preferredModel || undefined,
                description
            })
        });
        if (!response.ok) throw new Error(await apiError(response));
        const created = await response.json();
        await loadProjects();
        // A list that could not be read again must not leave the picker on No project, which would
        // take the chat out of the project it is in.
        if (!projects.some((project) => project.project_id === created.project_id)) projects.push(created);
        renderProjectCards();
        renderConversationList();
        populateChatProjectPicker(created.project_id);
        showInlineProjectForm(false, { focusField: false });
        await applyChatProject();
    } catch (error) {
        status.textContent = `Could not create project: ${error.message}`;
    } finally {
        createBtn.disabled = false;
        cancelBtn.disabled = false;
    }
}

async function applyChatProject() {
    const next = document.getElementById("chatProjectPicker").value;
    if (next === "+new") { openInlineFormIfChosen(); return; }
    const status = document.getElementById("chatProjectStatus");
    const button = document.getElementById("applyChatProject");
    button.disabled = true;
    try {
        await flushProjectNotepadSave();
        if (state.sessionId) {
            const response = await fetch(routerEndpoint(`/conversations/${encodeURIComponent(state.sessionId)}/project`), {
                method: "PUT", headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({ project_id: next || null })
            });
            if (!response.ok) throw new Error(await apiError(response));
            const result = await response.json();
            Object.assign(currentConversation(), { project_id: result.project_id, system_prompt: result.system_prompt });
            selectedProjectId = next;
            notepadLoadedProjectId = null;
            closeProjectNotepad();
            updateAnticipationPreferences();
            showProjectRowOf(state.sessionId);
            renderConversationList();
        } else {
            // DLQ-36: with no chat open this is where the next chat's project is chosen.
            await setWorkingProject(next);
        }
        updateContextStrip();
        document.getElementById("projectPickerDialog").close();
    } catch (error) { status.textContent = `Project change failed: ${error.message}`; }
    finally { button.disabled = false; }
}

async function refreshCluster() {
    const checked = document.getElementById("clusterChecked");
    checked.textContent = "Checking cluster…";
    await fetchNodes();
    await Promise.allSettled(state.nodes.map(async (node) => {
        if (state.nodeStatus[node.id]?.status !== "online") { consoleModelInventory.delete(node.id); return; }
        try {
            const response = await fetch(routerEndpoint(`/nodes/${encodeURIComponent(node.id)}/models`), {
                headers: authHeaders(), signal: AbortSignal.timeout(15000)
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (data.error) throw new Error(data.error);
            consoleModelInventory.set(node.id, { models: (data.models || []).map(normalizeModelMeta).filter(Boolean) });
        } catch (_) { consoleModelInventory.set(node.id, { error: true }); }
    }));
    if (state.nodes.length) renderConsoleNodes(state.nodes);
    const results = await Promise.allSettled(["/monitoring/health", "/analytics/costs", "/monitoring/on-call", "/monitoring/models", "/monitoring/runs"].map(async (path) => {
        const response = await fetch(routerEndpoint(path), { headers: authHeaders(), signal: AbortSignal.timeout(15000) });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
    }));
    const healthBox = document.getElementById("clusterHealth");
    const errorBox = document.getElementById("clusterErrors");
    const costBox = document.getElementById("clusterCosts");
    const row = (container, label, value) => {
        const line = uiElement("div", "metric-row");
        line.append(uiElement("span", "", label), uiElement("strong", "", value));
        container.append(line);
    };
    healthBox.replaceChildren(); errorBox.replaceChildren(); costBox.replaceChildren();
    if (results[0].status === "fulfilled") {
        const data = results[0].value;
        for (const [model, health] of Object.entries(data.model_health || {})) {
            row(healthBox, model, `${health.failures} failures${health.last_error ? ` · ${health.last_error}` : ""}`);
        }
        if (!healthBox.childElementCount) healthBox.textContent = "No model health records. This is not proof of successful inference.";
        for (const error of (data.recent_errors || []).slice(-10).reverse()) {
            const item = uiElement("div", "error-record");
            item.append(uiElement("strong", "", String(error.detail || error.event)), uiElement("small", "", String(error.timestamp || "Time unavailable")));
            errorBox.append(item);
        }
        if (!errorBox.childElementCount) errorBox.textContent = "No recent errors recorded.";
    } else {
        healthBox.textContent = errorBox.textContent = `Unavailable: ${results[0].reason.message}`;
    }
    if (results[1].status === "fulfilled") {
        const data = results[1].value;
        if (Number.isFinite(data.total_cost) && data.total_cost > 0) {
            row(costBox, "Total recorded estimate", data.total_cost < 0.01 ? "Less than one cent" : `$${data.total_cost.toFixed(2)}`);
        }
        for (const [model, cost] of Object.entries(data.by_model || {})) {
            if (Number.isFinite(cost) && cost > 0) row(costBox, model, cost < 0.0001 ? "Less than 0.01 cents" : `$${cost.toFixed(4)}`);
        }
        if (!costBox.childElementCount) costBox.textContent = "No costs recorded.";
    } else costBox.textContent = `Unavailable: ${results[1].reason.message}`;
    renderOnCallStatus(results[2]);
    const scoreBox = document.getElementById("clusterScorecard");
    scoreBox.replaceChildren();
    if (results[3].status === "fulfilled") {
        for (const item of results[3].value.models || []) row(scoreBox, String(item.model), scorecardLine(item));
        if (!scoreBox.childElementCount) scoreBox.textContent = "No replies recorded in the last 7 days.";
    } else scoreBox.textContent = `Unavailable: ${results[3].reason.message}`;
    const runBox = document.getElementById("clusterRuns");
    runBox.replaceChildren();
    if (results[4].status === "fulfilled") {
        for (const item of (results[4].value.runs || []).slice(0, 10)) row(runBox, runJournalLabel(item), runJournalLine(item));
        if (!runBox.childElementCount) runBox.textContent = "No tool runs recorded yet.";
    } else runBox.textContent = `Unavailable: ${results[4].reason.message}`;
    const online = Object.values(state.nodeStatus).filter((node) => node.status === "online").length;
    checked.textContent = `${online} of ${state.nodes.length} nodes online · checked ${new Date().toLocaleTimeString()}${results.some((r) => r.status === "rejected") ? " · some metrics unavailable" : ""}`;
}

// DLQ-21: one scorecard line per model, from /monitoring/models. Missing timings say so rather than show 0.
function scorecardLine(row) {
    const percent = `${Math.round((Number(row.error_rate) || 0) * 100)}% failed`;
    const ttft = Number.isFinite(row.ttft_ms) ? `first token ${(row.ttft_ms / 1000).toFixed(1)} s` : "first token n/a";
    const speed = Number.isFinite(row.gen_tps) ? `${row.gen_tps.toFixed(1)} tok/s` : "speed n/a";
    const replies = `${row.replies} ${row.replies === 1 ? "reply" : "replies"}`;
    // DLQ-79: part of the failures, named because the cure is a setting and not the node.
    const limited = row.output_limit > 0 ? ` · ${row.output_limit} over the output limit` : "";
    return `${replies} · ${percent}${limited} · ${ttft} · ${speed}`;
}

// DLQ-16: one line per journaled run. The journal holds ids, counts and outcomes, never content.
function runJournalLabel(run) {
    const when = new Date(String(run.updated_at || ""));
    return Number.isNaN(when.getTime()) ? "Time unavailable" : when.toLocaleString();
}

// DLQ-25: a call the run asked for can end without running (rejected, refused or not allowed), so
// the line gives both numbers when they differ. A call that ran was asked for.
function runJournalLine(run) {
    const status = String(run.status || "ended").replaceAll("_", " ");
    const ran = Number(run.tool_calls) || 0;
    const requested = Math.max(ran, Number(run.tool_calls_requested) || 0);
    const calls = `${requested} tool call${requested === 1 ? "" : "s"}`;
    const approvals = Number(run.approvals) || 0;
    const parts = [status, requested === ran ? calls : `${calls} requested, ${ran || "none"} run`];
    // The count is of requests, granted or not: "1 approval" beside "approval rejected" read as granted.
    if (approvals) parts.push(`${approvals} approval request${approvals === 1 ? "" : "s"}`);
    if (run.reason_code && run.reason_code !== run.status) parts.push(String(run.reason_code).replaceAll("_", " "));
    return parts.join(" · ");
}

function renderOnCallStatus(result) {
    globalThis.DaveOnCall.render(result);
}

function renderConsoleNodes(nodes) {
    nodesContainer.replaceChildren();
    if (!nodes.length) { nodesContainer.append(uiElement("p", "", "No nodes registered.")); return; }
    for (const node of nodes) {
        const status = state.nodeStatus[node.id] || { status: "unknown", latency: null };
        const card = uiElement("article", `node-card ${node.id === state.selectedNode ? "active" : ""}`);
        card.dataset.nodeId = node.id;
        const header = uiElement("div", "node-header");
        header.append(uiElement("h3", "node-name", node.name), uiElement("span", `node-status-label node-status-${status.status}`, status.status.toUpperCase()));
        const metrics = uiElement("div", "node-metrics");
        const latency = uiElement("div");
        latency.append(uiElement("small", "", "API ROUND TRIP"), uiElement("strong", "node-latency", Number.isFinite(status.latency) ? `${status.latency} ms` : "—"));
        metrics.append(latency, uiElement("p", "", status.status === "online" ? "Online at last status check. Inference speed depends on the selected model." : status.status === "offline" ? "Not answering right now. Models return when the node is available." : "Status unavailable. Refresh to check again."));
        const details = uiElement("details");
        details.append(uiElement("summary", "", "Connection details"), uiElement("code", "node-url", node.url || "Address unavailable"));
        const use = uiElement("button", "secondary", node.id === state.selectedNode ? "Selected for chat" : "Use for chat");
        use.disabled = status.status !== "online";
        use.addEventListener("click", async () => {
            state.selectedNode = node.id; nodeSelect.value = node.id;
            await loadModelsFromNode(); updateContextStrip(); updateAnticipationPreferences();
            renderConsoleNodes(state.nodes); document.getElementById("runtimeDialog").showModal();
        });
        const inventory = consoleModelInventory.get(node.id);
        const models = uiElement("div", "node-models");
        if (inventory?.models) {
            models.append(uiElement("small", "", `${inventory.models.length} models`));
            // DLQ-31: the same marks the picker shows, beside each model.
            for (const model of inventory.models) {
                const row = uiElement("div", "model-row");
                row.append(uiElement("code", "model-tag", model.id), uiElement("small", "model-marks", modelCapabilityMarks(model).join(" · ")));
                models.append(row);
            }
        } else models.append(uiElement("small", "", status.status !== "online" ? "Model inventory unavailable while offline." : inventory?.error ? "Model inventory unavailable. Refresh to retry." : "Open Cluster to check model inventory."));
        card.append(header, metrics, models, details, use);
        nodesContainer.append(card);
    }
}

async function previewInspector() {
    const projectId = (currentConversation() ? currentConversation().project_id : selectedProjectId);
    const status = document.getElementById("inspectorBudgetStatus");
    if (!projectId) { status.textContent = "No project attached. Use Instructions to inspect the active instruction layers."; return; }
    projectHomeProjectId = projectId;
    await previewProjectRequestContext();
    status.textContent = projectContextPreviewStatus.textContent;
}

function renderInspectorBudget(data) {
    const container = document.getElementById("inspectorBudget");
    container.replaceChildren();
    const budget = data.budget || {};
    const table = uiElement("table");
    const head = uiElement("tr");
    for (const label of ["Category", "Used", "Limit", "Left"]) head.append(uiElement("th", "", label));
    const thead = uiElement("thead"); thead.append(head); table.append(thead);
    const body = uiElement("tbody");
    for (const [key, label] of [["project_instructions", "Instructions"], ["brain", "BRAIN"], ["file_context", "Files"], ["artifact_history", "Artifacts"]]) {
        const limit = budget.available_limits?.[key] || 0;
        const used = budget.usage?.[key] || 0;
        const row = uiElement("tr", used >= limit * .9 && limit > 0 ? "budget-warning" : "");
        for (const value of [label, used, limit, Math.max(0, limit - used)]) row.append(uiElement("td", "", String(value)));
        body.append(row);
    }
    table.append(body);
    container.append(table, uiElement("p", "", "Project context only. Unused capacity carries forward to BRAIN, files, then artifacts. Preview again after changing the draft or context."));
    const details = uiElement("details");
    details.append(uiElement("summary", "", "Exact assembled messages"), uiElement("pre", "", JSON.stringify(data.messages, null, 2)));
    container.append(details);
}

function updateApprovalPresentation(run) {
    const pending = run.snapshot?.pending_call;
    approvalBusy = !TERMINAL_TOOL_RUNS.has(run.status);
    approvalExpiry = pending?.expires_at || null;
    document.getElementById("chatPanel").classList.toggle("approval-pending", !!pending);
    runLedger.dataset.status = run.status;
    sendBtn.disabled = approvalBusy;
    toolPickerToggle.disabled = approvalBusy;
    if (pending) {
        let timer = document.getElementById("approvalCountdown");
        if (!timer) {
            timer = uiElement("p", "approval-countdown"); timer.id = "approvalCountdown";
            runLedgerApproval.prepend(timer);
            runLedgerApproval.append(uiElement("p", "approval-explanation", "Approve once applies to this exact call only. Reject stops the run. On expiry nothing is written. Your draft stays editable; sending is disabled until this run ends."));
        }
        if (consoleView !== "chat") setConsoleView("chat");
        tickApprovalClock();
    }
    const mirror = document.getElementById("inspectorRun");
    mirror.replaceChildren(uiElement("p", "", `${run.status.replaceAll("_", " ")} · ${run.reason_code || ""}`));
    for (const event of toolRunState.events) mirror.append(uiElement("p", "", `${event.sequence}. ${event.kind}${event.tool_name ? ` · ${event.tool_name}` : ""}`));
}

function tickApprovalClock() {
    const timer = document.getElementById("approvalCountdown");
    if (!timer || !approvalExpiry) return;
    const remaining = Math.max(0, Math.ceil((Date.parse(approvalExpiry) - Date.now()) / 1000));
    timer.textContent = remaining > 0 ? `Expires in ${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}` : "Approval expired. Waiting for router confirmation; nothing will be approved.";
    if (remaining === 0) runLedgerApproval.querySelectorAll("button").forEach((button) => { button.disabled = true; });
}

// Inline Markdown: escapes, code, bold, strikethrough, italics, links and bare URLs, tried in that order.
const MARKDOWN_INLINE = /\\([\\`*_~[\]()#>|!-])|`([^`\n]+)`|\*\*(?=\S)(.+?)(?<=\S)\*\*|(?<![\w])__(?=\S)(.+?)(?<=\S)__(?![\w])|~~(?=\S)(.+?)(?<=\S)~~|\*(?=[^\s*])(.+?)(?<=[^\s*])\*|(?<![\w])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w])|\[([^\]\n]+)\]\(\s*([^()\s]+(?:\([^()\s]*\)[^()\s]*)*)(?:\s+"[^"\n]*")?\s*\)|(https?:\/\/[^\s<>]*[^\s<>.,;:!?"'()[\]])/g;
const MARKDOWN_SAFE_HREF = /^(https?:\/\/|mailto:)/i;
const MARKDOWN_FENCE = /^\s{0,3}(`{3,}|~{3,})\s*([^`\s]*)[^`]*$/;
const MARKDOWN_HEADING = /^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/;
const MARKDOWN_RULE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const MARKDOWN_QUOTE = /^\s{0,3}>\s?/;
const MARKDOWN_LIST_ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const MARKDOWN_TABLE_DIVIDER = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;

function appendMarkdownInline(target, text, allowLinks = true) {
    let last = 0;
    for (const match of text.matchAll(MARKDOWN_INLINE)) {
        if (match.index > last) target.append(document.createTextNode(text.slice(last, match.index)));
        last = match.index + match[0].length;
        const [, escaped, code, bold, boldAlt, struck, italic, italicAlt, label, href, bareUrl] = match;
        if (escaped !== undefined) target.append(document.createTextNode(escaped));
        else if (code !== undefined) target.append(uiElement("code", "", code));
        else if (bold !== undefined || boldAlt !== undefined) {
            const strong = uiElement("strong"); appendMarkdownInline(strong, bold ?? boldAlt, allowLinks); target.append(strong);
        } else if (struck !== undefined) {
            const del = uiElement("del"); appendMarkdownInline(del, struck, allowLinks); target.append(del);
        } else if (italic !== undefined || italicAlt !== undefined) {
            const em = uiElement("em"); appendMarkdownInline(em, italic ?? italicAlt, allowLinks); target.append(em);
        } else if (label !== undefined) {
            if (allowLinks && MARKDOWN_SAFE_HREF.test(href)) {
                const link = markdownLink(href); appendMarkdownInline(link, label, false); target.append(link);
            } else appendMarkdownInline(target, label, allowLinks);
        } else target.append(allowLinks ? markdownLink(bareUrl, bareUrl) : document.createTextNode(bareUrl));
    }
    if (last < text.length) target.append(document.createTextNode(text.slice(last)));
}

function markdownLink(href, text = "") {
    // Only http(s) and mailto become links; Electron hands them to the default browser.
    const link = uiElement("a", "", text);
    link.setAttribute("href", href);
    link.setAttribute("target", "_blank");
    link.setAttribute("rel", "noopener noreferrer");
    return link;
}

function splitMarkdownRow(row) {
    let cells = row.trim();
    if (cells.startsWith("|")) cells = cells.slice(1);
    if (cells.endsWith("|") && !cells.endsWith("\\|")) cells = cells.slice(0, -1);
    return cells.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, "|"));
}

function isMarkdownTableStart(lines, index) {
    const header = lines[index];
    const divider = lines[index + 1];
    if (!header?.includes("|") || divider === undefined || !divider.includes("-") || !MARKDOWN_TABLE_DIVIDER.test(divider)) return false;
    return splitMarkdownRow(header).length === splitMarkdownRow(divider).length;
}

function startsMarkdownBlock(lines, index) {
    const line = lines[index];
    return MARKDOWN_FENCE.test(line) || MARKDOWN_HEADING.test(line) || MARKDOWN_RULE.test(line)
        || MARKDOWN_QUOTE.test(line) || MARKDOWN_LIST_ITEM.test(line) || isMarkdownTableStart(lines, index);
}

function appendMarkdownCode(container, language, text) {
    const block = uiElement("div", "code-block");
    const bar = uiElement("div", "code-toolbar");
    const copy = uiElement("button", "text-btn", "Copy");
    copy.addEventListener("click", async () => {
        try { await navigator.clipboard.writeText(text); copy.textContent = "Copied"; setTimeout(() => { copy.textContent = "Copy"; }, 2000); }
        catch (_) { notifyConsole("Copy failed. Select the code to copy it manually.", { failure: true }); }
    });
    bar.append(uiElement("span", "", language || "code"), copy);
    const pre = uiElement("pre"); pre.append(uiElement("code", "", text));
    block.append(bar, pre); container.append(block);
}

function appendMarkdownTable(container, lines, index) {
    const alignments = splitMarkdownRow(lines[index + 1]).map((cell) => (
        cell.startsWith(":") && cell.endsWith(":") ? "center" : cell.endsWith(":") ? "right" : cell.startsWith(":") ? "left" : ""
    ));
    const row = (cells, tag) => {
        const tr = uiElement("tr");
        alignments.forEach((align, column) => {
            const cell = uiElement(tag);
            if (align) cell.style.textAlign = align;
            appendMarkdownInline(cell, cells[column] || "");
            tr.append(cell);
        });
        return tr;
    };
    const thead = uiElement("thead"); thead.append(row(splitMarkdownRow(lines[index]), "th"));
    const tbody = uiElement("tbody");
    let next = index + 2;
    while (next < lines.length && lines[next].includes("|") && lines[next].trim()) {
        tbody.append(row(splitMarkdownRow(lines[next]), "td"));
        next += 1;
    }
    const table = uiElement("table"); table.append(thead, tbody);
    const wrap = uiElement("div", "table-wrap"); wrap.append(table);
    container.append(wrap);
    return next;
}

function buildMarkdownList(items, from) {
    // Items deeper than the first one nest inside the previous item; a shallower item or a
    // different list type at the same depth ends this list.
    const first = items[from];
    const list = uiElement(first.ordered ? "ol" : "ul");
    if (first.ordered && first.number !== 1) list.setAttribute("start", String(first.number));
    let index = from;
    while (index < items.length && items[index].indent >= first.indent) {
        const item = items[index];
        if (item.indent > first.indent) {
            let parent = list.lastElementChild;
            if (!parent) { parent = uiElement("li"); list.append(parent); }
            const [nested, next] = buildMarkdownList(items, index);
            parent.append(nested);
            index = next;
            continue;
        }
        if (item.ordered !== first.ordered) break;
        const li = uiElement("li");
        appendMarkdownInline(li, item.text);
        list.append(li);
        index += 1;
    }
    return [list, index];
}

function appendMarkdownList(container, lines, index) {
    const items = [];
    let next = index;
    while (next < lines.length) {
        const line = lines[next].replace(/\t/g, "    ");
        const marker = line.match(MARKDOWN_LIST_ITEM);
        if (marker) {
            const ordered = /\d/.test(marker[2]);
            items.push({ indent: marker[1].length, ordered, number: ordered ? parseInt(marker[2], 10) : 0, text: marker[3] });
            next += 1;
        } else if (line.trim() && items.length && !startsMarkdownBlock(lines, next)) {
            items[items.length - 1].text += `\n${line.trim()}`;
            next += 1;
        } else if (!line.trim() && items.length && /^(?:\s*([-*+]|\d{1,9}[.)])\s|\s{2,}\S)/.test(lines[next + 1] || "")) {
            next += 1;
        } else break;
    }
    let item = 0;
    while (item < items.length) {
        const [list, after] = buildMarkdownList(items, item);
        container.append(list);
        item = after;
    }
    return next;
}

function appendMarkdown(container, source) {
    // Safe Markdown subset built only from DOM nodes and text. Model HTML never becomes markup.
    const lines = String(source || "").replace(/\r\n?/g, "\n").split("\n");
    let index = 0;
    while (index < lines.length) {
        const line = lines[index];
        if (!line.trim()) { index += 1; continue; }
        const fence = line.match(MARKDOWN_FENCE);
        if (fence) {
            // An unclosed fence (a reply still streaming) runs to the end of the text.
            const body = [];
            index += 1;
            while (index < lines.length && !(lines[index].trim().startsWith(fence[1][0].repeat(fence[1].length)) && !lines[index].trim().replace(/[`~]/g, ""))) {
                body.push(lines[index]);
                index += 1;
            }
            index += 1;
            appendMarkdownCode(container, fence[2], body.join("\n"));
            continue;
        }
        const heading = line.match(MARKDOWN_HEADING);
        if (heading) {
            const title = uiElement(`h${Math.min(heading[1].length + 1, 6)}`);
            appendMarkdownInline(title, heading[2]);
            container.append(title);
            index += 1;
            continue;
        }
        if (MARKDOWN_RULE.test(line)) { container.append(uiElement("hr")); index += 1; continue; }
        if (MARKDOWN_QUOTE.test(line)) {
            const quoted = [];
            while (index < lines.length && MARKDOWN_QUOTE.test(lines[index])) {
                quoted.push(lines[index].replace(MARKDOWN_QUOTE, ""));
                index += 1;
            }
            const quote = uiElement("blockquote");
            appendMarkdown(quote, quoted.join("\n"));
            container.append(quote);
            continue;
        }
        if (isMarkdownTableStart(lines, index)) { index = appendMarkdownTable(container, lines, index); continue; }
        if (MARKDOWN_LIST_ITEM.test(line)) { index = appendMarkdownList(container, lines, index); continue; }
        const paragraph = [line];
        index += 1;
        while (index < lines.length && lines[index].trim() && !startsMarkdownBlock(lines, index)) {
            paragraph.push(lines[index]);
            index += 1;
        }
        const p = uiElement("p");
        appendMarkdownInline(p, paragraph.map((value) => value.trimStart()).join("\n"));
        container.append(p);
    }
}

function initConsoleShell() {
    const narrow = window.matchMedia("(max-width: 1024px)");
    historyVisible = !narrow.matches;
    document.querySelector(".skip-link").addEventListener("click", skipToConsoleContent);
    document.querySelectorAll(".app-nav [data-view]").forEach((button) => button.addEventListener("click", () => setConsoleView(button.dataset.view)));
    document.querySelectorAll("[data-close-dialog]").forEach((button) => button.addEventListener("click", () => document.getElementById(button.dataset.closeDialog).close()));
    document.getElementById("historyToggle").addEventListener("click", () => showHistory());
    document.getElementById("inspectorToggle").addEventListener("click", () => showInspector(inspectorTab, document.getElementById("inspectorPanel").hidden));
    document.getElementById("inspectorClose").addEventListener("click", () => { showInspector(inspectorTab, false); document.getElementById("inspectorToggle").focus(); });
    document.querySelectorAll("[data-inspector]").forEach((button) => button.addEventListener("click", () => showInspector(button.dataset.inspector)));
    document.getElementById("inspectorNotepad").append(notepadPanel);
    document.getElementById("runtimeSelectors").append(document.querySelector(".model-selector-row"), modelSelect, modelCapabilities, thinkingRow);
    document.getElementById("templateControls").append(document.querySelector(".template-row"));
    document.getElementById("suggestionSettings").append(resetSuggestionsBtn);
    const modes = uiElement("section", "starting-modes"); modes.id = "startingModes";
    modes.append(uiElement("h3", "", "Choose a starting mode"), uiElement("p", "", "Sets instructions for this chat. Nothing is sent until you press Send."));
    const grid = uiElement("div", "mode-grid");
    for (const [mode, label, description] of [["general", "General", "Global instructions only."], ["code_review", "Code Review", "Review a diff or file you attach."], ["brainstorm", "Brainstorm", "Open-ended ideas, wider range."]]) {
        const button = uiElement("button", "mode-card"); button.dataset.startMode = mode;
        button.append(uiElement("strong", "", label), uiElement("span", "", description));
        button.addEventListener("click", () => { templateSelect.value = mode; updateAnticipationPreferences(); updateContextStrip(); }); grid.append(button);
    }
    modes.append(grid); document.querySelector(".chat-footer").append(modes);
    // Short windows retain every context control behind a native disclosure.
    const contextDisclosure = document.createElement("details");
    contextDisclosure.id = "contextDisclosure";
    contextDisclosure.append(uiElement("summary", "", "Context and mode"));
    const contextBody = uiElement("div", "compact-context-body");
    const contextStrip = document.getElementById("contextStrip");
    contextStrip.before(contextDisclosure);
    contextBody.append(document.getElementById("suggestedNext"), contextStrip);
    const closeContext = uiElement("button", "text-btn", "Done");
    closeContext.id = "closeCompactContext";
    closeContext.type = "button";
    closeContext.addEventListener("click", () => { contextDisclosure.open = false; contextDisclosure.querySelector("summary").focus(); });
    contextBody.append(closeContext);
    contextDisclosure.append(contextBody);
    const shortWindow = window.matchMedia("(max-height: 500px)");
    const fitContext = () => { contextDisclosure.open = !shortWindow.matches; };
    shortWindow.addEventListener("change", fitContext);
    fitContext();
    document.getElementById("inspectorInstructions").addEventListener("click", openInstructionsDialog);
    document.getElementById("inspectorPreview").addEventListener("click", previewInspector);
    document.getElementById("chatProjectPicker").addEventListener("change", handleChatProjectPickerChange);
    document.getElementById("chatProjectPicker").addEventListener("keydown", noteChatProjectPickerKey);
    document.getElementById("openInlineProject").addEventListener("click", () => showInlineProjectForm(true));
    document.getElementById("cancelInlineProject").addEventListener("click", () => showInlineProjectForm(false));
    document.getElementById("inlineProjectForm").addEventListener("submit", createInlineChatProject);
    document.getElementById("applyChatProject").addEventListener("click", applyChatProject);
    document.getElementById("newProjectButton").addEventListener("click", async () => { await createProjectFlow(); renderProjectCards(); });
    const wireInstructionBudget = (form, field, count, submit) => {
        // Both create forms save the text without the white space around it (newProjectFields).
        const update = (text) => renderInstructionBudget(text.trim(), NEW_PROJECT_INSTRUCTION_LIMIT, count, field, submit);
        field.addEventListener("input", () => update(field.value));
        form.addEventListener("reset", () => update(""));
        update(field.value);
    };
    wireInstructionBudget(
        document.getElementById("newProjectForm"),
        document.getElementById("newProjectInstructions"),
        document.getElementById("newProjectInstructionsCount"),
        document.getElementById("createNewProjectBtn"),
    );
    wireInstructionBudget(
        document.getElementById("inlineProjectForm"),
        document.getElementById("inlineProjectInstructions"),
        document.getElementById("inlineProjectInstructionsCount"),
        document.getElementById("createInlineProject"),
    );
    document.getElementById("settingsTheme").addEventListener("click", () => themeToggle.click());
    document.getElementById("settingsCredential").addEventListener("click", () => credentialBtn.click());
    document.getElementById("settingsCredential").hidden = Boolean(window.__DAVE_DESKTOP__);
    initConsoleNotice();
    refreshNodesBtn.onclick = refreshCluster;
    narrow.addEventListener("change", () => showHistory(!narrow.matches, false));
    document.addEventListener("keydown", (event) => {
        runShortcut(event);
        if (event.key === "Escape" && consoleView === "chat" && !document.querySelector("dialog[open]")) { showInspector(inspectorTab, false); if (narrow.matches) showHistory(false); }
    });
    approvalTimer = setInterval(tickApprovalClock, 1000);
    setInterval(() => { if (consoleView === "cluster" && !document.hidden && (apiKey || window.__DAVE_DESKTOP__)) refreshCluster(); }, 60000);
    showHistory(historyVisible);
    initConsolePanelResizing();
    initCommandPalette();
    renderShortcutReference();
    initContextMenu();
    const linkedView = viewFromHash(location.hash);
    if (linkedView) setConsoleView(linkedView, { fromHistory: true });
}
