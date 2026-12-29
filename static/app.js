// ======================================================
// DaveLLM UI v4 — Backend-Synced Conversations + Streaming
// ======================================================

// ---------------------------------------------
// GLOBAL STATE
// ---------------------------------------------
const state = {
    nodes: [],
    selectedNode: null,
    sessionId: null,
    conversations: {},     // Synced from backend
    renaming: false,
    streaming: false,       // Track if currently streaming
    abortController: null,  // For stopping streams
    streamingConversationId: null, // Conversation whose reply is streaming
    pendingImages: [],      // Images attached to next message
    pendingFiles: [],
    attachmentRevision: 0,
    attachmentWarning: "",
    modelMeta: {},          // Map of modelId -> { vision: bool }
    nodeStatus: {},         // Map of nodeId -> online/offline/unknown
    autoScroll: true,       // Control autoscroll behavior
    lastSessionId: null,
    lastPredictionUndo: null,
    restoredSelection: false,
    selectionFallback: false
};

// ---------------------------------------------
// CONSTANTS
// ---------------------------------------------
const ROUTER_BASE = (typeof window !== "undefined" && window.__API_BASE__)
    || (typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8000");
// Conversation and feedback content live only on the router. These legacy
// browser keys once mirrored them and are purged so no prompt or response
// text remains in persistent browser storage.
const LEGACY_CONTENT_STORAGE_KEYS = ["dave_convos", "dave_feedback"];
// DLQ-37: what removed controls kept in this browser (the cost and quality inputs, Router Stats).
const RETIRED_STORAGE_KEYS = ["dave_route_max_cost", "dave_route_min_quality", "dave_routing_stats"];
const LAST_SESSION_KEY = "dave_last_session";
const API_KEY_SESSION_KEY = "dave_api_key_session";
const THEME_STORAGE_KEY = "dave_theme";
const ANTICIPATION_STORAGE_KEY = "davellm_anticipation_v1";
const DRAFT_SESSION_KEY = "davellm_draft_session";
const THEMES = ["light", "dark"];

// Browser credentials live only for the current tab session. Electron injects
// the header in the main process and never exposes the key to this renderer.
let apiKey = sessionStorage.getItem(API_KEY_SESSION_KEY) || "";
let speechRecognition = null;
let isDictating = false;
let mediaRecorder = null;
let mediaChunks = [];
let mediaStream = null;
let isRecordingFallback = false;
const TEMPLATES = {
    general: { title: "New Conversation", system_prompt: "" },
    code_review: { title: "Code Review Session", system_prompt: "" },
    brainstorm: { title: "Brainstorm", system_prompt: "" }
};
const TEMPLATE_LABELS = {
    general: "General",
    code_review: "Code Review",
    brainstorm: "Brainstorm"
};
let projects = [];
let selectedProjectId = localStorage.getItem("dave_project_id") || "";
let anticipationRecord = window.DaveAnticipation.createRecord();
let notepadSaveTimer = null;
let notepadLoadedProjectId = null;
let notepadLoading = false;
let notepadLoadSequence = 0;
let modelLoadSequence = 0;
let instructionPreviewMode = "layered";
let projectHomeData = null;
let projectHomeProjectId = null;
let projectHomeMotion = null;

function authHeaders(extra = {}) {
    const headers = { ...extra };
    if (apiKey) headers["X-API-Key"] = apiKey;
    return headers;
}

async function requestBrowserCredential() {
    if (window.__DAVE_DESKTOP__) return true;
    const dialog = document.getElementById("credentialDialog");
    const input = document.getElementById("credentialInput");
    const status = document.getElementById("credentialStatus");
    const form = dialog.querySelector("form");
    const connect = form.querySelector('[value="save"]');
    const lifetime = new AbortController();
    status.textContent = "";
    input.value = "";
    form.addEventListener("submit", async event => {
        if (event.submitter?.value === "cancel") return;
        event.preventDefault();
        const entered = input.value.trim();
        if (!entered || connect.disabled) return;
        connect.disabled = input.readOnly = true;
        status.textContent = "Checking key…";
        try {
            const res = await fetch(routerEndpoint("/projects"), {
                headers: { "X-API-Key": entered }, cache: "no-store", redirect: "error",
                signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(10000)])
            });
            if (!dialog.open || lifetime.signal.aborted) return;
            if (res.status === 401 || res.status === 403) {
                status.textContent = "That key was rejected. Check it and try again.";
                input.value = "";
                input.focus();
                return;
            }
            if (!res.ok || !Array.isArray((await res.json()).projects)) throw new Error("Router unavailable");
            if (!dialog.open || lifetime.signal.aborted) return;
            sessionStorage.setItem(API_KEY_SESSION_KEY, entered);
            apiKey = entered;
            dialog.close("save");
        } catch {
            if (dialog.open) status.textContent = "Could not check the key. Check your router connection and try again.";
        } finally {
            connect.disabled = input.readOnly = false;
        }
    }, { signal: lifetime.signal });
    try {
        return await chooseDialog(dialog) === "save";
    } finally {
        lifetime.abort();
        input.value = "";
        connect.disabled = input.readOnly = false;
    }
}

// Theme handling
function applyTheme(theme) {
    const safeTheme = THEMES.includes(theme) ? theme : "light";
    document.documentElement.setAttribute("data-theme", safeTheme);
    localStorage.setItem(THEME_STORAGE_KEY, safeTheme);
    if (themeToggle) {
        const titleMap = {
            dark: "Switch to light mode",
            light: "Switch to dark mode"
        };
        themeToggle.dataset.theme = safeTheme;
        themeToggle.title = titleMap[safeTheme] || "Toggle theme";
        themeToggle.setAttribute("aria-label", themeToggle.title);
    }
}

function initTheme() {
    const saved = localStorage.getItem(THEME_STORAGE_KEY) || "light";
    applyTheme(saved);
}

// Within this many pixels of the bottom the reader counts as caught up.
const FOLLOW_THRESHOLD_PX = 40;

function distanceFromBottom() {
    return responseBox.scrollHeight - responseBox.scrollTop - responseBox.clientHeight;
}

// Shows the jump button only; whether a streaming reply is followed is state.autoScroll,
// which only the reader's own scrolling, sending, switching chats or the button changes.
function updateScrollBottomButton() {
    if (!scrollBottomBtn || !responseBox) return;
    scrollBottomBtn.classList.toggle("visible", distanceFromBottom() > FOLLOW_THRESHOLD_PX);
}

// Keep the newest text in view while the reader is following the reply.
function followLatest() {
    if (state.autoScroll) responseBox.scrollTop = responseBox.scrollHeight;
    updateScrollBottomButton();
}

async function sendFeedback(score, content, modelId) {
    const fbModel = modelId || modelSelect.value || state.selectedNode || "unknown";
    try {
        const res = await fetch(routerEndpoint("/feedback"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({
                model_id: fbModel,
                score,
                response: content.slice(0, 500),
                complexity: complexityScoreClient(content || "")
            })
        });
        if (!res.ok) throw new Error("Feedback failed");
        notifyConsole("Feedback saved.");
    } catch {
        notifyConsole("Could not save feedback. Try again.", { failure: true });
    }
}

// ---------------------------------------------
// DOM REFERENCES
// ---------------------------------------------
const convoList = document.getElementById("convoList");
const newConvoBtn = document.getElementById("newConvoBtn");
const nodesContainer = document.getElementById("nodesContainer");
const refreshNodesBtn = document.getElementById("refreshNodes");
const responseBox = document.getElementById("responseBox");
const memoryBox = document.getElementById("memoryBox");
const promptInput = document.getElementById("promptInput");
const sendBtn = document.getElementById("sendBtn");
const toolPickerToggle = document.getElementById("toolPickerToggle");
const toolMode = document.getElementById("toolMode");
const toolPreview = document.getElementById("toolPreview");
const savedToolMode = localStorage.getItem("davellm.toolMode");
if (["chat", "auto", "pack", "custom"].includes(savedToolMode)) toolMode.value = savedToolMode;
const toolPicker = document.getElementById("toolPicker");
const toolSearch = document.getElementById("toolSearch");
const toolPickerList = document.getElementById("toolPickerList");
const selectedToolsBox = document.getElementById("selectedTools");
const clearToolsBtn = document.getElementById("clearToolsBtn");
let availableTools = {};
let selectedToolNames = new Set();
const runLedger = document.getElementById("runLedger");
// Never put raw tool results into saved messages or the next model prompt.
const inlineRuns = new Map();
let liveTurn = null;
const runLedgerStatus = document.getElementById("runLedgerStatus");
const runLedgerReason = document.getElementById("runLedgerReason");
const runLedgerApproval = document.getElementById("runLedgerApproval");
const runLedgerEvents = document.getElementById("runLedgerEvents");
const runLedgerTranscript = document.getElementById("runLedgerTranscript");
const runLedgerRetry = document.getElementById("runLedgerRetry");
const runLedgerStop = document.getElementById("runLedgerStop");
const runLedgerClose = document.getElementById("runLedgerClose");
const promptSizeHint = document.getElementById("promptSizeHint");
let activeToolRunId = null;
let toolRunClosable = true;  // the card closes only when no run is live (terminal, or a start that failed)
// DL-ROUTE-05 pre-send size check state (declared early: updateContextStrip can run during startup).
const PROMPT_SIZE_DEBOUNCE_MS = 600;
let promptSizeContextKey = "";
let promptSizeTimer = null;
let promptSizeAbort = null;
let promptSizeSeq = 0;
let toolRunState = { runId: null, cursor: 0, events: [] };
const toolRunConversations = new Map();  // run id → conversation awaiting the run's answer
let toolRunWatcher = null;
let toolRunStreamAbort = null;
const nodeSelect = document.getElementById("targetNodeSelect");
const modelSelect = document.getElementById("modelSelect");
const loadModelsBtn = document.getElementById("loadModelsBtn");
const warmModelBtn = document.getElementById("warmModelBtn");
const modelLoadState = document.getElementById("modelLoadState");
const modelCapabilities = document.getElementById("modelCapabilities");
const thinkingRow = document.getElementById("thinkingRow");
const thinkingSelect = document.getElementById("thinkingSelect");
const imageInput = document.getElementById("imageInput");
const imageStatus = document.getElementById("imageStatus");
const generateImageBtn = document.getElementById("generateImageBtn");
const themeToggle = document.getElementById("themeToggle");
const scrollBottomBtn = document.getElementById("scrollBottomBtn");
const convoSortSelect = document.getElementById("convoSort");
const templateSelect = document.getElementById("templateSelect");
const createFromTemplateBtn = document.getElementById("createFromTemplate");
const projectSelect = document.getElementById("projectSelect");
const resyncBtn = document.getElementById("resyncProject");
const editProjectBtn = document.getElementById("editProject");
const audioInput = document.getElementById("audioInput");
const transcribeBtn = document.getElementById("transcribeBtn");
const audioStatus = document.getElementById("audioStatus");
const fileInput = document.getElementById("fileInput");
const fileStatus = document.getElementById("fileStatus");
const supportFlag = document.getElementById("supportFlag");
const dictateBtn = document.getElementById("dictateBtn");
const dictateStatus = document.getElementById("dictateStatus");
const credentialBtn = document.getElementById("credentialBtn");
const suggestionChips = document.getElementById("suggestionChips");
const suggestedNext = document.getElementById("suggestedNext");
const resetSuggestionsBtn = document.getElementById("resetSuggestionsBtn");
const contextStatus = document.getElementById("contextStatus");
const contextProjectValue = document.getElementById("contextProjectValue");
const contextTemplateValue = document.getElementById("contextTemplateValue");
const contextNodeValue = document.getElementById("contextNodeValue");
const contextModelValue = document.getElementById("contextModelValue");
const contextModelMarker = document.getElementById("contextModelMarker");
const contextThinkingMarker = document.getElementById("contextThinkingMarker");
const contextNodeDot = document.getElementById("contextNodeDot");
const contextNodeState = document.getElementById("contextNodeState");
const undoPredictionBtn = document.getElementById("undoPredictionBtn");
const attachToolsToggle = document.getElementById("attachToolsToggle");
const attachmentTools = document.getElementById("attachmentTools");
const instructionsBtn = document.getElementById("instructionsBtn");
const instructionsDialog = document.getElementById("instructionsDialog");
const instructionsClose = document.getElementById("instructionsClose");
const globalInstructions = document.getElementById("globalInstructions");
const projectInstructions = document.getElementById("projectInstructions");
const sessionInstructions = document.getElementById("sessionInstructions");
const effectiveInstructions = document.getElementById("effectiveInstructions");
const globalInstructionsCount = document.getElementById("globalInstructionsCount");
const projectInstructionsCount = document.getElementById("projectInstructionsCount");
const sessionInstructionsCount = document.getElementById("sessionInstructionsCount");
const effectiveInstructionsCount = document.getElementById("effectiveInstructionsCount");
const instructionProjectName = document.getElementById("instructionProjectName");
const instructionsStatus = document.getElementById("instructionsStatus");
const saveInstructionsBtn = document.getElementById("saveInstructions");
const revertSessionInstructionsBtn = document.getElementById("revertSessionInstructions");
const resetGlobalInstructionsBtn = document.getElementById("resetGlobalInstructions");
const notepadToggle = document.getElementById("notepadToggle");
const notepadPanel = document.getElementById("notepadPanel");
const notepadClose = document.getElementById("notepadClose");
const notepadInput = document.getElementById("notepadInput");
const notepadStatus = document.getElementById("notepadStatus");
const notepadProjectName = document.getElementById("notepadProjectName");
const sendNotepadBtn = document.getElementById("sendNotepadBtn");
const projectHomeDialog = document.getElementById("projectHomeDialog");
const projectHomeClose = document.getElementById("projectHomeClose");
const projectHomeHeading = document.getElementById("projectHomeHeading");
const projectHomeDescription = document.getElementById("projectHomeDescription");
const projectAttachmentState = document.getElementById("projectAttachmentState");
const attachProjectChatBtn = document.getElementById("attachProjectChat");
const startProjectChatBtn = document.getElementById("startProjectChat");
const projectOutputDirectory = document.getElementById("projectOutputDirectory");
const chooseProjectFolderBtn = document.getElementById("chooseProjectFolder");
const clearProjectFolderBtn = document.getElementById("clearProjectFolder");
const projectFolderPicker = document.getElementById("projectFolderPicker");
const projectFolderPlace = document.getElementById("projectFolderPlace");
const projectFolderList = document.getElementById("projectFolderList");
const projectFolderUpBtn = document.getElementById("projectFolderUp");
const useProjectFolderBtn = document.getElementById("useProjectFolder");
const cancelProjectFolderBtn = document.getElementById("cancelProjectFolder");
const projectContextBudget = document.getElementById("projectContextBudget");
const projectBudgetTotal = document.getElementById("projectBudgetTotal");
const projectHomeInstructions = document.getElementById("projectHomeInstructions");
const projectHomeInstructionsCount = document.getElementById("projectHomeInstructionsCount");
const projectHomeName = document.getElementById("projectHomeName");
const deleteProjectBtn = document.getElementById("deleteProject");
const downloadBackupBtn = document.getElementById("downloadBackup");
const restoreBackupBtn = document.getElementById("restoreBackup");
const backupFile = document.getElementById("backupFile");
const backupStatus = document.getElementById("backupStatus");
const saveProjectInstructionsBtn = document.getElementById("saveProjectInstructions");
const projectFileForm = document.getElementById("projectFileForm");
const projectFileInput = document.getElementById("projectFileInput");
const projectFilesStatus = document.getElementById("projectFilesStatus");
const projectFilesList = document.getElementById("projectFilesList");
const projectArtifactsStatus = document.getElementById("projectArtifactsStatus");
const projectArtifactsList = document.getElementById("projectArtifactsList");
const projectArtifactPreview = document.getElementById("projectArtifactPreview");
const brainPinned = document.getElementById("brainPinned");
const brainActive = document.getElementById("brainActive");
const brainRecent = document.getElementById("brainRecent");
const brainThreshold = document.getElementById("brainThreshold");
const brainRevision = document.getElementById("brainRevision");
const brainRevisionSelect = document.getElementById("brainRevisionSelect");
const projectBrainStatus = document.getElementById("projectBrainStatus");
const saveProjectBrainBtn = document.getElementById("saveProjectBrain");
const compactProjectBrainBtn = document.getElementById("compactProjectBrain");
const restoreProjectBrainBtn = document.getElementById("restoreProjectBrain");
const deleteProjectBrainBtn = document.getElementById("deleteProjectBrain");
const previewProjectContextBtn = document.getElementById("previewProjectContext");
const projectContextPreviewStatus = document.getElementById("projectContextPreviewStatus");
const projectContextPreviewOutput = document.getElementById("projectContextPreviewOutput");
const projectHomeStatus = document.getElementById("projectHomeStatus");
const projectHomeUnsaved = document.getElementById("projectHomeUnsaved");
const projectHomeUnsavedText = document.getElementById("projectHomeUnsavedText");
const keepProjectTextBtn = document.getElementById("keepProjectText");
const discardProjectTextBtn = document.getElementById("discardProjectText");
const chooseProjectFileBtn = document.getElementById("chooseProjectFile");

// ---------------------------------------------
// UTIL
// ---------------------------------------------
function routerEndpoint(path) {
    return `${ROUTER_BASE}${path}`;
}

function setLucideIcon(button, iconId) {
    if (!button) return;
    let svg = button.querySelector("svg");
    let use = svg?.querySelector("use");
    if (!svg || !use) {
        svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("aria-hidden", "true");
        use = document.createElementNS("http://www.w3.org/2000/svg", "use");
        svg.appendChild(use);
        button.replaceChildren(svg);
    }
    use.setAttribute("href", `vendor/lucide/lucide.svg#${iconId}`);
}

function readAnticipationRecord() {
    try {
        const raw = localStorage.getItem(ANTICIPATION_STORAGE_KEY);
        return window.DaveAnticipation.normalizeRecord(raw ? JSON.parse(raw) : null);
    } catch (error) {
        console.warn("Failed to read suggestion preferences; using defaults", error);
        return window.DaveAnticipation.createRecord();
    }
}

function writeAnticipationRecord(record) {
    anticipationRecord = window.DaveAnticipation.normalizeRecord(record);
    localStorage.setItem(ANTICIPATION_STORAGE_KEY, JSON.stringify(anticipationRecord));
    return anticipationRecord;
}

function updateAnticipationPreferences() {
    anticipationRecord = window.DaveAnticipation.updatePreferences(anticipationRecord, {
        lastTemplate: templateSelect?.value || "general",
        lastProjectId: selectedProjectId || null,
        lastNodeId: state.selectedNode || null,
        lastModelId: modelSelect?.value || null
    });
    if (selectedProjectId) {
        const existingDefault = anticipationRecord.preferences.projectDefaults[selectedProjectId];
        anticipationRecord = window.DaveAnticipation.setProjectDefault(anticipationRecord, selectedProjectId, {
            template: templateSelect?.value || "general",
            nodeId: state.selectedNode || null,
            modelId: modelSelect?.value || null,
            supportMode: existingDefault?.supportMode === true
        });
    }
    writeAnticipationRecord(anticipationRecord);
}

function currentConversation() {
    return state.sessionId ? state.conversations[state.sessionId] : null;
}

function conversationHasMessages() {
    const convo = currentConversation();
    return Boolean(convo && Array.isArray(convo.messages) && convo.messages.length);
}

function detectAttachmentKind() {
    if (state.pendingImages.length || (imageInput?.files && imageInput.files.length)) return "image";
    if (fileInput?.files && fileInput.files.length) {
        const file = fileInput.files[0];
        const codeExtension = /\.(?:js|jsx|ts|tsx|py|go|rs|java|c|cc|cpp|h|hpp|cs|rb|php|swift|kt|kts|sql|sh|html|css|json|ya?ml)$/i;
        const codeMime = /(?:javascript|typescript|json|xml|yaml|shell|python|source)/i;
        return codeExtension.test(file.name || "") || codeMime.test(file.type || "") ? "code" : "file";
    }
    if (audioInput?.files && audioInput.files.length) return "audio";
    return null;
}

function lastAssistantSignals() {
    const convo = currentConversation();
    if (!convo || !Array.isArray(convo.messages)) return null;
    const message = [...convo.messages].reverse().find((item) => item && (item.role === "assistant" || item.role === "error"));
    if (!message || message.isStreaming) return null;
    const content = typeof message.content === "string" ? message.content : "";
    return {
        hasCode: content.includes("```"),
        isError: message.role === "error" || /^\s*(?:error|❌)/i.test(content),
        isLong: content.length > 800,
        hasList: /(?:^|\n)\s*(?:[-*]|\d+[.)])\s+\S/.test(content)
    };
}

function buildPredictionContext(overrides = {}) {
    const lastConversation = state.lastSessionId && state.conversations[state.lastSessionId]
        ? {
            id: state.lastSessionId,
            title: state.conversations[state.lastSessionId].title
        }
        : null;
    const selectedMeta = getSelectedModelMeta();
    const visionModel = Object.values(state.modelMeta).find((meta) => meta.vision);
    const projectDefault = selectedProjectId
        ? anticipationRecord.preferences.projectDefaults[selectedProjectId]
        : null;
    return {
        activeConversationId: state.sessionId,
        lastConversation,
        composer: promptInput?.value || "",
        attachmentKind: detectAttachmentKind(),
        hasMessages: conversationHasMessages(),
        template: templateSelect?.value || "general",
        selectedModel: selectedMeta ? { id: selectedMeta.id, vision: Boolean(selectedMeta.vision) } : null,
        recommendedVisionModelId: visionModel?.id || null,
        lastAssistant: lastAssistantSignals(),
        projectId: selectedProjectId || null,
        projectSupportCount: selectedProjectId
            ? anticipationRecord.usage.supportCountsByProject[selectedProjectId] || 0
            : 0,
        projectSupportDefault: Boolean(projectDefault?.supportMode),
        dismissedPredictionIds: Object.keys(anticipationRecord.dismissals),
        ...overrides
    };
}

function captureControlSnapshot() {
    return {
        sessionId: state.sessionId,
        projectId: selectedProjectId || "",
        template: templateSelect?.value || "general",
        nodeId: state.selectedNode,
        modelId: modelSelect?.value || null,
        supportMode: Boolean(supportFlag?.checked),
        projectSupportDefault: selectedProjectId
            ? anticipationRecord.preferences.projectDefaults[selectedProjectId]?.supportMode === true
            : false,
        composer: promptInput?.value || ""
    };
}

function exposeUndo(snapshot, message) {
    state.lastPredictionUndo = snapshot;
    if (undoPredictionBtn) undoPredictionBtn.classList.remove("hidden");
    if (contextStatus) contextStatus.textContent = message;
}

function clearUndoState() {
    state.lastPredictionUndo = null;
    undoPredictionBtn?.classList.add("hidden");
}

function resizeComposer() {
    if (!promptInput) return;
    promptInput.style.height = "auto";
    const viewportHeight = window.visualViewport?.height || window.innerHeight;
    const maximum = Math.max(120, Math.round(viewportHeight * 0.35));
    promptInput.style.height = `${Math.min(promptInput.scrollHeight, maximum)}px`;
    promptInput.style.overflowY = promptInput.scrollHeight > maximum ? "auto" : "hidden";
}

function updateVisualViewportMetrics() {
    const viewport = window.visualViewport;
    const keyboardInset = viewport
        ? Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop)
        : 0;
    document.documentElement.style.setProperty("--visual-height", `${Math.round(viewport?.height || window.innerHeight)}px`);
    document.body.classList.toggle("keyboard-open", keyboardInset > 120);
    resizeComposer();
}

function initVisualViewport() {
    updateVisualViewportMetrics();
    if (!window.visualViewport) return;
    window.visualViewport.addEventListener("resize", updateVisualViewportMetrics);
    window.visualViewport.addEventListener("scroll", updateVisualViewportMetrics);
}

function persistSessionDraft() {
    if (!promptInput) return;
    if (promptInput.value) sessionStorage.setItem(DRAFT_SESSION_KEY, promptInput.value);
    else sessionStorage.removeItem(DRAFT_SESSION_KEY);
}

function selectComposerText() {
    promptInput.focus();
    promptInput.setSelectionRange(0, promptInput.value.length);
}

function updateContextStrip() {
    updateConsoleContext();
    const sizeKey = [state.sessionId, state.selectedNode, modelSelect?.value, currentConversation()?.project_id].join("|");
    if (sizeKey !== promptSizeContextKey) {
        promptSizeContextKey = sizeKey;
        schedulePromptSizeCheck();
    }
    const project = projects.find((item) => item.project_id === (currentConversation() ? currentConversation().project_id : selectedProjectId));
    const node = state.nodes.find((item) => item.id === state.selectedNode);
    const rawNodeStatus = node ? (state.nodeStatus[node.id]?.status || "unknown") : "unknown";
    const nodeStatus = ["online", "offline"].includes(rawNodeStatus) ? rawNodeStatus : "unknown";
    const statusLabel = nodeStatus === "online" ? "Online" : (nodeStatus === "offline" ? "Offline" : "Unknown");
    if (contextProjectValue) contextProjectValue.textContent = project?.name || "None";
    // DLQ-36: applying project instructions again needs an open chat that has a project.
    if (resyncBtn) resyncBtn.disabled = !currentConversation()?.project_id;
    if (contextTemplateValue) contextTemplateValue.textContent = TEMPLATE_LABELS[templateSelect?.value] || "General";
    if (contextNodeValue) contextNodeValue.textContent = node?.name || "None";
    if (contextModelValue) contextModelValue.textContent = modelSelect?.value || "None";
    // DLQ-36: the Node and Model chips are the one place that shows where a message goes, so the
    // node's state is on the Node chip, as a dot and as a word.
    if (contextNodeDot) {
        contextNodeDot.className = `status-dot status-${nodeStatus}`;
        contextNodeDot.hidden = !node;
    }
    if (contextNodeState) {
        contextNodeState.textContent = statusLabel;
        contextNodeState.hidden = !node;
    }
    if (contextModelMarker) {
        contextModelMarker.classList.toggle("hidden", !state.restoredSelection || state.selectionFallback);
    }
    if (contextThinkingMarker) {
        // DLQ-33: a thinking choice changes the next reply, so the chip says when one applies.
        const mark = thinkingMark(thinkField(getSelectedModelMeta()));
        contextThinkingMarker.textContent = mark;
        contextThinkingMarker.classList.toggle("hidden", !mark);
    }
    if (contextStatus && !state.lastPredictionUndo) {
        contextStatus.textContent = state.selectionFallback
            ? "Stored selection unavailable; using safe defaults"
            : (state.restoredSelection ? "Using last selection" : "Manual selection");
    }
}

function renderPredictions() {
    if (!suggestionChips || !suggestedNext) return;
    const predictions = window.DaveAnticipation.getPredictions(buildPredictionContext());
    suggestionChips.replaceChildren();

    if (predictions.length === 0) {
        suggestedNext.classList.add("hidden");
        return;
    }
    suggestedNext.classList.remove("hidden");

    predictions.forEach((prediction) => {
        const item = document.createElement("div");
        item.className = "suggestion-item";
        item.setAttribute("role", "listitem");

        const action = document.createElement("button");
        action.type = "button";
        action.className = "suggestion-chip";
        action.textContent = prediction.label;
        action.title = prediction.reason;
        action.addEventListener("click", () => applyPrediction(prediction));

        const dismiss = document.createElement("button");
        dismiss.type = "button";
        dismiss.className = "suggestion-dismiss";
        dismiss.textContent = "×";
        dismiss.title = `Dismiss ${prediction.label}`;
        dismiss.setAttribute("aria-label", dismiss.title);
        dismiss.addEventListener("click", () => {
            writeAnticipationRecord(window.DaveAnticipation.dismissPrediction(anticipationRecord, prediction.id));
            renderPredictions();
        });

        item.appendChild(action);
        item.appendChild(dismiss);
        suggestionChips.appendChild(item);
    });
}

async function applyPrediction(prediction, options = {}) {
    if (!prediction || !prediction.kind) return;
    const snapshot = captureControlSnapshot();
    const payload = prediction.payload || {};

    if (prediction.kind === "continue_conversation" && state.conversations[payload.conversationId]) {
        await switchConversation(payload.conversationId);
    } else if (prediction.kind === "prefill" && typeof payload.text === "string") {
        if (options.requireEmpty && promptInput.value.trim()) return;
        promptInput.value = payload.text;
        resizeComposer();
        persistSessionDraft();
        selectComposerText();
    } else if (prediction.kind === "select_template" && TEMPLATES[payload.template]) {
        if (conversationHasMessages()) return;
        templateSelect.value = payload.template;
        updateAnticipationPreferences();
    } else if (prediction.kind === "select_model" && state.modelMeta[payload.modelId]) {
        modelSelect.value = payload.modelId;
        updateImageSupportNotice();
        updateAnticipationPreferences();
    } else if (prediction.kind === "remember_support" && selectedProjectId === payload.projectId) {
        anticipationRecord = window.DaveAnticipation.setProjectDefault(anticipationRecord, selectedProjectId, {
            template: templateSelect.value,
            nodeId: state.selectedNode,
            modelId: modelSelect.value,
            supportMode: true
        });
        writeAnticipationRecord(anticipationRecord);
        supportFlag.checked = true;
    } else {
        return;
    }

    if (!options.automatic) {
        anticipationRecord = window.DaveAnticipation.incrementUsage(
            anticipationRecord,
            "nextActionCounts",
            prediction.id
        );
        writeAnticipationRecord(anticipationRecord);
    }
    exposeUndo(snapshot, options.automatic ? "Starter added · Undo available" : `${prediction.label} applied · Undo available`);
    updateContextStrip();
    renderPredictions();
}

async function undoLastPrediction() {
    const snapshot = state.lastPredictionUndo;
    if (!snapshot) return;
    state.lastPredictionUndo = null;
    undoPredictionBtn?.classList.add("hidden");

    selectedProjectId = projects.some((item) => item.project_id === snapshot.projectId) ? snapshot.projectId : "";
    localStorage.setItem("dave_project_id", selectedProjectId);

    if (snapshot.sessionId && state.conversations[snapshot.sessionId]) {
        if (state.sessionId !== snapshot.sessionId) await switchConversation(snapshot.sessionId);
        else {
            renderConversationList();
            renderMessages();
        }
    } else {
        state.sessionId = null;
        renderConversationList();
        renderMessages();
    }

    templateSelect.value = TEMPLATES[snapshot.template] ? snapshot.template : "general";
    const targetNode = state.nodes.some((item) => item.id === snapshot.nodeId)
        ? snapshot.nodeId
        : state.nodes[0]?.id;
    if (targetNode) {
        state.selectedNode = targetNode;
        nodeSelect.value = targetNode;
        await loadModelsFromNode(snapshot.modelId);
    }
    supportFlag.checked = snapshot.supportMode;
    if (selectedProjectId) {
        anticipationRecord = window.DaveAnticipation.setProjectDefault(anticipationRecord, selectedProjectId, {
            template: templateSelect.value,
            nodeId: state.selectedNode,
            modelId: modelSelect.value,
            supportMode: snapshot.projectSupportDefault === true
        });
    }
    updateAnticipationPreferences();
    promptInput.value = snapshot.composer;
    resizeComposer();
    persistSessionDraft();
    state.restoredSelection = false;
    state.selectionFallback = false;
    updateContextStrip();
    renderPredictions();
}

function maybePrefillForAttachment(kind) {
    if (!kind || promptInput.value.trim()) return;
    const prediction = window.DaveAnticipation.getPredictions(buildPredictionContext({
        attachmentKind: kind,
        composer: ""
    })).find((item) => item.kind === "prefill");
    if (prediction && !promptInput.value.trim()) {
        applyPrediction(prediction, { automatic: true, requireEmpty: true });
    }
}

function applyProjectSupportDefault() {
    const projectDefault = selectedProjectId
        ? anticipationRecord.preferences.projectDefaults[selectedProjectId]
        : null;
    if (!conversationHasMessages() && supportFlag) {
        supportFlag.checked = Boolean(projectDefault?.supportMode);
    }
}

function setMobileTab(tabName) {
    setConsoleView("chat");
    if (tabName === "history") showHistory(true);
    else if (tabName === "runtime") document.getElementById("runtimeDialog").showModal();
    else if (window.innerWidth <= 1024) showHistory(false);
}

function replaceSelectOptions(select, label, value = "") {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.replaceChildren(option);
}

// Mirrors detect_vision() in app.py: "mm" only as a whole token, so "gemma" is
// not treated as vision-capable, and "vl" with an optional version suffix so
// qwen2.5vl, internvl2 and deepseek-vl2 are.
function modelIdLooksVisionCapable(modelId) {
    const lowerId = String(modelId || "").toLowerCase();
    if (!lowerId) return false;
    if (lowerId.includes("vision") || lowerId.includes("multimodal")) return true;
    if (lowerId.split(/[^a-z0-9]+/).includes("mm")) return true;
    return /vl[0-9]*(?![a-z0-9])/.test(lowerId);
}

// DLQ-31: what the router read from Ollama for one model, or null for each part it could not
// read. Anything of the wrong kind is dropped here, so the picker, the Cluster view and the
// Thinking control need no second check. A name guess never carries a capability list.
function modelDetails(model) {
    const known = Boolean(model) && typeof model === "object" && model.capabilities_source === "ollama";
    const listed = known && Array.isArray(model.capabilities) && model.capabilities.every((item) => typeof item === "string");
    const values = known && model.thinking && Array.isArray(model.thinking.values) && model.thinking.values.length
        ? model.thinking.values : null;
    const kind = !values ? null
        : values.every((value) => typeof value === "boolean") ? "boolean"
            : values.every((value) => typeof value === "string" && value) ? "string" : null;
    return {
        capabilities: listed ? model.capabilities.slice() : null,
        thinking: kind
            ? { values: values.slice(), default: typeof model.thinking.default === kind ? model.thinking.default : null }
            : null,
        contextLength: known && Number.isInteger(model.context_length) && model.context_length > 0 ? model.context_length : null,
        quantization: known && typeof model.quantization === "string" && model.quantization ? model.quantization : null,
    };
}

function normalizeModelMeta(model) {
    if (!model) return null;

    const id = typeof model === "string" ? model : (model.id || model.model || model.name);
    if (!id) return null;

    // The router read the node's own capabilities list (Ollama /api/show), so it
    // decides both ways: a vision model with a plain name is vision-capable, and a
    // text-only model whose alias looks like vision stays text-only.
    if (typeof model === "object" && model.capabilities_source === "ollama") {
        return { id, vision: Boolean(model.vision), capabilitiesSource: "ollama", ...modelDetails(model) };
    }

    let vision = modelIdLooksVisionCapable(id);

    if (typeof model === "object") {
        const caps = model.capabilities || {};
        if (caps.vision || caps.multimodal) vision = true;

        const modalities = model.modalities || model.modality;
        if (typeof modalities === "string") {
            if (["vision", "image", "multimodal"].some((m) => modalities.toLowerCase().includes(m))) {
                vision = true;
            }
        } else if (Array.isArray(modalities)) {
            if (modalities.map((m) => String(m).toLowerCase()).some((m) => ["vision", "image", "multimodal"].includes(m))) {
                vision = true;
            }
        }

        if (model.vision || model.supports_vision) vision = true;
    }

    return { id, vision, capabilitiesSource: "name", ...modelDetails(null) };
}

// A model's largest context as Ollama reports it, in the usual round names (131072 reads 128K).
function contextSizeLabel(tokens) {
    if (!Number.isInteger(tokens) || tokens <= 0) return "";
    if (tokens >= 1048576) return `${Math.round(tokens / 104857.6) / 10}M`;
    if (tokens >= 1024) return `${Math.round(tokens / 1024)}K`;
    return String(tokens);
}

// The three abilities a person picks a model by, in one fixed order. null: the node did not say.
function modelAbilityMarks(meta) {
    if (!meta || !meta.capabilities) return null;
    return ["vision", "tools", "thinking"].filter((ability) => meta.capabilities.includes(ability));
}

// DLQ-31: the marks the picker and the Cluster view both show for a model. A model the node
// did not describe reads unknown, and a model known to have none of the three reads chat only.
function modelCapabilityMarks(meta) {
    if (!meta) return [];
    const abilities = modelAbilityMarks(meta);
    if (!abilities) {
        const vision = meta.capabilitiesSource === "ollama" ? "vision" : "vision (guessed from the name)";
        return [...(meta.vision ? [vision] : []), "tools and thinking unknown"];
    }
    const marks = abilities.length ? abilities : ["chat only"];
    const context = contextSizeLabel(meta.contextLength);
    if (context) marks.push(`up to ${context} context`);
    if (meta.quantization) marks.push(meta.quantization);
    return marks;
}

// One dropdown line: the last part of the model name and its abilities.
function modelOptionLabel(meta) {
    const name = meta.id.split("/").pop().slice(0, 40);
    const abilities = modelAbilityMarks(meta);
    if (!abilities) return `${name} · ${meta.vision ? "vision (guessed), " : ""}unknown`;
    return `${name} · ${abilities.length ? abilities.join(", ") : "chat only"}`;
}

// DLQ-32: true only when Ollama's own list for the model is known and has no tools entry.
// A model the node did not describe is unknown, which is not "cannot".
function modelLacksTools(meta) {
    return Array.isArray(meta?.capabilities) && !meta.capabilities.includes("tools");
}

function getSelectedModelMeta() {
    const id = modelSelect.value;
    return state.modelMeta[id] || null;
}

// DLQ-33: the Thinking control. The choice is kept per model id in this browser, and it holds
// true, false or a level name, never message text.
const THINKING_KEY = "dave_thinking_by_model";
let thinkingChoices = null;  // a Map of model id to choice, read from storage once and then kept here

// The settings a model offers: exactly the values Ollama lists for it, or the plain switch for a
// model known to think whose values the node did not list. One value leaves nothing to choose.
function thinkingValues(meta) {
    const listed = meta?.thinking ? meta.thinking.values
        : (Array.isArray(meta?.capabilities) && meta.capabilities.includes("thinking") ? [true, false] : []);
    const values = [...new Set(listed)];
    return values.length > 1 ? values : [];
}

function thinkingLabel(value) {
    if (typeof value === "boolean") return value ? "On" : "Off";
    return value.charAt(0).toUpperCase() + value.slice(1);
}

// The control's options: Model default first, then each value. `value` is what a choice sends as `think`.
function thinkingOptions(meta) {
    const values = thinkingValues(meta);
    if (!values.length) return [];
    const usual = meta.thinking ? meta.thinking.default : null;
    return [
        { value: null, label: usual === null ? "Model default" : `Model default (${thinkingLabel(usual)})` },
        ...values.map((value) => ({ value, label: thinkingLabel(value) })),
    ];
}

// The setting to send for a model: the saved choice while the model still offers it, else null.
function thinkingSetting(meta, saved) {
    const choice = meta ? saved.get(meta.id) : undefined;
    return thinkingValues(meta).some((value) => value === choice) ? choice : null;
}

// The words the Model chip adds while a choice other than the model default applies.
function thinkingMark(setting) {
    return setting === null || setting === undefined ? "" : `Thinking ${thinkingLabel(setting).toLowerCase()}`;
}

function savedThinkingChoices() {
    if (thinkingChoices) return thinkingChoices;
    thinkingChoices = new Map();
    try {
        const saved = JSON.parse(localStorage.getItem(THINKING_KEY) || "{}");
        const entries = saved && typeof saved === "object" && !Array.isArray(saved) ? Object.entries(saved) : [];
        for (const [id, value] of entries) {
            if (typeof value === "boolean" || (typeof value === "string" && value)) thinkingChoices.set(id, value);
        }
    } catch (_) { /* storage blocked or unreadable: no choices yet */ }
    return thinkingChoices;
}

// `value` null is Model default, which forgets the choice.
function chooseThinking(modelId, value) {
    const choices = savedThinkingChoices();
    if (value === null) choices.delete(modelId);
    else choices.set(modelId, value);
    storeSetting(THINKING_KEY, JSON.stringify(Object.fromEntries(choices)));
}

// The `think` field of a chat request: the reader's choice for the model that answers, or nothing.
function thinkField(meta) {
    const setting = thinkingSetting(meta, savedThinkingChoices());
    return setting === null ? undefined : setting;
}

function modelSupportsVision(modelId) {
    if (!modelId) return false;
    const meta = state.modelMeta[modelId];
    if (meta) return !!meta.vision;
    return modelIdLooksVisionCapable(modelId);
}

function updateImageSupportNotice() {
    const supportsVision = modelSupportsVision(modelSelect.value);
    if (supportsVision && state.pendingImages.length === 0) {
        imageStatus.textContent = "Model supports images";
    } else if (!supportsVision && state.pendingImages.length === 0) {
        imageStatus.textContent = "This model cannot see images";
    }
}

function setDictationStatus(msg) {
    if (dictateStatus) {
        dictateStatus.textContent = msg || "";
    }
}

function initDictation() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
        setDictationStatus("Using mic record + server transcription (browser speech not available).");
        return;
    }

    speechRecognition = new SR();
    speechRecognition.continuous = true;
    speechRecognition.interimResults = true;
    speechRecognition.lang = "en-US";

    speechRecognition.onstart = () => {
        isDictating = true;
        setDictationStatus("Listening…");
        if (dictateBtn) {
            setLucideIcon(dictateBtn, "square");
            dictateBtn.setAttribute("aria-label", "Stop dictation");
        }
    };

    speechRecognition.onerror = (e) => {
        setDictationStatus(`Dictation error: ${e.error || "unknown"}`);
    };

    speechRecognition.onresult = (event) => {
        let finalText = "";
        let interimText = "";
        for (let i = 0; i < event.results.length; i++) {
            const res = event.results[i];
            if (res.isFinal) {
                finalText += res[0].transcript + " ";
            } else {
                interimText += res[0].transcript + " ";
            }
        }
        if (promptInput) {
            const base = promptInput.value || "";
            const combined = (base + " " + finalText).trim();
            promptInput.value = combined || base;
            if (interimText) {
                setDictationStatus(`Listening… ${interimText.trim()}`);
            } else {
                setDictationStatus("Listening…");
            }
            promptInput.focus();
        }
    };

    speechRecognition.onend = () => {
        isDictating = false;
        if (dictateBtn) {
            setLucideIcon(dictateBtn, "mic");
            dictateBtn.setAttribute("aria-label", "Dictate using microphone");
        }
        if (!dictateStatus || !dictateStatus.textContent.includes("error")) {
            setDictationStatus("");
        }
    };
}

async function loadProjects() {
    try {
        const res = await fetch(routerEndpoint("/projects"), { headers: authHeaders() });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        projects = data.projects || [];
        forgetMissingProjectRows();
        if (projectSelect) {
            // DLQ-36: the menu is the chat list's filter. It marks the filtered project, never the
            // project of the next chat, and it holds no action.
            if (convoProjectFilter && !projects.some((item) => item.project_id === convoProjectFilter)) {
                convoProjectFilter = "";
                storeSetting(CONVO_PROJECT_FILTER_KEY, "");
            }
            replaceSelectOptions(projectSelect, "All Projects");
            projects.forEach(p => {
                const opt = document.createElement("option");
                opt.value = p.project_id;
                opt.textContent = p.name;
                if (convoProjectFilter === p.project_id) {
                    opt.selected = true;
                }
                projectSelect.appendChild(opt);
            });
        }
    } catch (e) {
        console.error("Failed to load projects:", e);
    }
}

// DLQ-36: what the New project form holds, without the white space around each value.
function newProjectFields(fields) {
    const text = (key) => String(fields.get(key) || "").trim();
    return { name: text("name"), description: text("description"), instructions: text("instructions") };
}

// The dialog closes before the router answers, so a create that failed keeps its text for the next opening.
let keepNewProjectText = false;

async function createProjectFlow() {
    const dialog = document.getElementById("newProjectDialog");
    const form = dialog.querySelector("form");
    if (!keepNewProjectText) form.reset();
    keepNewProjectText = false;
    if (await chooseDialog(dialog) !== "create") return;
    const { name, description, instructions: systemPrompt } = newProjectFields(new FormData(form));
    if (!name) return;
    const preferredModel = modelSelect?.value || "";
    let created = false;
    try {
        const res = await fetch(routerEndpoint("/projects"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({
                name,
                system_prompt: systemPrompt,
                preferred_model: preferredModel || undefined,
                description
            })
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        created = true;
        const data = await res.json();
        selectedProjectId = data.project_id;
        localStorage.setItem("dave_project_id", selectedProjectId);
        await loadProjects();
        await loadConversationsFromBackend();
        state.sessionId = null;
        updateAnticipationPreferences();
        renderConversationList();
        renderMessages();
    } catch (e) {
        console.error("Failed to create project:", e);
        keepNewProjectText = !created;
        notifyConsole(created ? "The project was created, but the page could not load it. Reload to see it."
            : "Could not create the project. New project still holds your text.", { failure: true });
    }
}

function purgeLegacyContentStorage() {
    try {
        LEGACY_CONTENT_STORAGE_KEYS.forEach((key) => localStorage.removeItem(key));
    } catch (e) {}
}

function purgeRetiredSettings() {
    try {
        RETIRED_STORAGE_KEYS.forEach((key) => localStorage.removeItem(key));
    } catch (e) {}
}

function toggleDictation() {
    if (!speechRecognition) {
        initDictation();
    }

    // Fallback: record audio and send to /audio/transcribe
    if (!speechRecognition) {
        if (isRecordingFallback) {
            setDictationStatus("Stopping recording…");
            if (mediaRecorder && mediaRecorder.state !== "inactive") {
                mediaRecorder.stop();
            }
            return;
        }
        startFallbackRecording();
        return;
    }

    if (isDictating) {
        setDictationStatus("Stopping…");
        try {
            speechRecognition.stop();
        } catch (e) {
            setDictationStatus(`Dictation stop error: ${e.message}`);
        }
        return;
    }

    setDictationStatus("Listening…");
    try {
        speechRecognition.start();
    } catch (e) {
        setDictationStatus(`Dictation error: ${e.message}`);
    }
}

function startFallbackRecording() {
    if (typeof MediaRecorder === "undefined") {
        setDictationStatus("MediaRecorder not supported in this browser");
        return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setDictationStatus("Mic capture not supported in this browser");
        return;
    }

    navigator.mediaDevices.getUserMedia({ audio: true })
        .then((stream) => {
            mediaStream = stream;
            mediaChunks = [];
            try {
                mediaRecorder = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
            } catch (e) {
                // Fallback to default if codec hint fails
                mediaRecorder = new MediaRecorder(stream);
            }

            mediaRecorder.onstart = () => {
                isRecordingFallback = true;
                if (dictateBtn) {
                    setLucideIcon(dictateBtn, "square");
                    dictateBtn.setAttribute("aria-label", "Stop recording");
                }
                setDictationStatus("Recording… tap again to stop");
            };

            mediaRecorder.ondataavailable = (e) => {
                if (e.data && e.data.size > 0) {
                    mediaChunks.push(e.data);
                }
            };

            mediaRecorder.onerror = (e) => {
                setDictationStatus(`Record error: ${e.error?.message || e.message || "unknown"}`);
                stopFallbackStream();
            };

            mediaRecorder.onstop = () => {
                const blob = new Blob(mediaChunks, { type: "audio/webm" });
                stopFallbackStream();
                if (blob.size === 0) {
                    setDictationStatus("No audio captured");
                    return;
                }
                setDictationStatus("Transcribing (uploading)…");
                uploadDictationBlob(blob);
            };

            mediaRecorder.start();
        })
        .catch((err) => {
            setDictationStatus(`Mic permission denied: ${err.message}`);
        });
}

function stopFallbackStream() {
    isRecordingFallback = false;
    if (dictateBtn) {
        setLucideIcon(dictateBtn, "mic");
        dictateBtn.setAttribute("aria-label", "Dictate using microphone");
    }
    if (mediaStream) {
        mediaStream.getTracks().forEach((t) => t.stop());
        mediaStream = null;
    }
}

async function uploadDictationBlob(blob) {
    try {
        const audioBytes = new Uint8Array(await blob.arrayBuffer());
        const uploadBlob = new Blob([audioBytes], { type: blob.type || "audio/webm" });
        const form = new FormData();
        form.append("file", uploadBlob, "dictation.webm");
        const res = await fetch(routerEndpoint("/audio/transcribe"), {
            method: "POST",
            headers: authHeaders(),
            body: form
        });
        if (!res.ok) {
            throw new Error(await apiError(res));
        }
        const data = await res.json();
        const transcript = data.text || "";
        if (transcript && promptInput) {
            promptInput.value = promptInput.value
                ? `${promptInput.value}\n${transcript}`
                : transcript;
            promptInput.focus();
            setDictationStatus("Transcript added.");
        } else {
            setDictationStatus("No text returned from transcription.");
        }
    } catch (e) {
        setDictationStatus(transcriptionMessage(e.message));
    } finally {
        mediaChunks = [];
    }
}

// ---------------------------------------------
// BACKEND SYNC FUNCTIONS
// ---------------------------------------------

/**
 * Load all conversations from backend server.
 * The router is the only source of truth; a failure leaves the list empty
 * and visible as an error instead of restoring a browser copy.
 */
async function loadConversationsFromBackend() {
    try {
        const res = await fetch(routerEndpoint("/conversations"), {
            headers: authHeaders()
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        
        const convos = await res.json();
        
        state.conversations = {};
        convos.forEach(c => {
            state.conversations[c.conversation_id] = {
                title: c.title,
                messages: [],  // messages loaded on-demand
                last_message: c.last_message || "",
                created_at: c.created_at,
                updated_at: c.updated_at,
                project_id: c.project_id || null,
                system_prompt: c.system_prompt || ""
            };
        });
        
        console.log(`✅ Loaded ${convos.length} conversations from backend`);
        return true;
        
    } catch (err) {
        console.error("Failed to load conversations from backend:", err);
        state.conversations = {};
        return false;
    }
}

// DLQ-127: a chat another window deleted leaves this window's list when the reader comes back to it. The
// open chat stays, because its text is still on screen, and a list that cannot be read changes nothing.
let listCheck = null;
function dropDeletedConversations() {
    if (listCheck || document.hidden) return listCheck;
    const known = Object.keys(state.conversations);
    if (!known.length) return null;
    listCheck = (async () => {
        try {
            const res = await fetch(routerEndpoint("/conversations"), { headers: authHeaders() });
            if (!res.ok) return;
            const kept = new Set((await res.json()).map((c) => c.conversation_id));
            const gone = known.filter((cid) => !kept.has(cid) && cid !== state.sessionId && cid !== state.streamingConversationId);
            if (!gone.length) return;
            for (const cid of gone) delete state.conversations[cid];
            renderConversationList();
        } catch (err) {
            console.error("Failed to check the conversation list:", err);
        } finally {
            listCheck = null;
        }
    })();
    return listCheck;
}

// DLQ-55: the router names a message by its place in the chat it keeps, and the page shows bubbles the
// router does not keep (an attached image, an error line, a notice). So a message that comes from the
// router carries that place as `routerIndex`, and a place on the screen is never sent to the router.
function withRouterPlaces(messages) {
    return (messages || []).map((message, index) => ({ ...message, routerIndex: index }));
}

/**
 * Load full conversation history from backend by ID.
 */
async function loadConversationHistory(cid) {
    try {
        const res = await fetch(routerEndpoint(`/conversations/${cid}`), {
            headers: authHeaders()
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        
        const data = await res.json();
        
        state.conversations[cid] = {
            title: data.title,
            messages: withRouterPlaces(data.messages),
            toolActivity: data.tool_activity || {},
            memory: data.memory || null,
            created_at: data.created_at,
            updated_at: data.updated_at,
            project_id: data.project_id || null,
            system_prompt: data.system_prompt || "",
            session_override: data.session_override || ""
        };
        
        return true;
        
    } catch (err) {
        console.error(`Failed to load conversation ${cid}:`, err);
        return false;
    }
}

/**
 * Sync renamed conversation title to backend.
 */
async function syncRenameToBackend(cid, newTitle) {
    try {
        const res = await fetch(routerEndpoint(`/conversations/${cid}/rename`), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ title: newTitle })
        });
        
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        
        console.log(`✅ Renamed conversation ${cid} on backend`);
        return true;
        
    } catch (err) {
        console.error("Failed to sync rename to backend:", err);
        return false;
    }
}

/**
 * Delete conversation from backend.
 */
async function deleteConversationFromBackend(cid) {
    try {
        const res = await fetch(routerEndpoint(`/conversations/${cid}`), {
            method: "DELETE",
            headers: authHeaders()
        });
        if (res.status === 404) return true;  // another window deleted it already
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        
        console.log(`✅ Deleted conversation ${cid} from backend`);
        return true;
        
    } catch (err) {
        console.error("Failed to delete conversation from backend:", err);
        return false;
    }
}

/**
 * Clear conversation on backend.
 */
async function clearConversationOnBackend(cid) {
    try {
        const res = await fetch(routerEndpoint(`/conversations/${cid}/clear`), {
            method: "POST",
            headers: authHeaders()
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        console.log(`✅ Cleared on backend: ${cid}`);
        return true;
    } catch (err) {
        console.error("Failed to clear conversation on backend:", err);
        return false;
    }
}

// DLQ-100: the router makes the file and checks one that comes back. Nothing is kept in the browser.
async function downloadBackup() {
    downloadBackupBtn.disabled = true;
    backupStatus.textContent = "Making the backup...";
    try {
        const response = await fetch(routerEndpoint("/backup"), { headers: authHeaders() });
        if (!response.ok) throw new Error(await apiError(response));
        const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1] || "davellm-backup.zip";
        const url = URL.createObjectURL(await response.blob());
        const link = Object.assign(document.createElement("a"), { href: url, download: name });
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
        backupStatus.textContent = `${name} was handed to your downloads. Keep a copy on another disk.`;
    } catch (error) {
        backupStatus.textContent = `No backup was made: ${error instanceof TypeError ? "the router did not answer." : error.message}`;
    } finally {
        downloadBackupBtn.disabled = false;
    }
}

async function restoreBackup() {
    const file = backupFile.files?.[0];
    backupFile.value = "";
    if (!file) return;
    restoreBackupBtn.disabled = true;
    backupStatus.textContent = `Restoring ${file.name}...`;
    try {
        const form = new FormData();
        form.append("file", file);
        const response = await fetch(routerEndpoint("/backup/restore"), { method: "POST", headers: authHeaders(), body: form });
        if (!response.ok) throw new Error(await apiError(response));
        const done = await response.json();
        const count = (number, word) => `${number} ${word}${number === 1 ? "" : "s"}`;
        const notes = [`Restored ${count(done.chats, "chat")} and ${count(done.projects, "project")}.`];
        if (done.folders_left_out) notes.push(`Choose the output folder again for ${count(done.folders_left_out, "project")}, because it is not allowed here.`);
        if (done.instructions_kept) notes.push("The global instructions of this DaveLLM were kept.");
        const open = state.conversations[state.sessionId];
        await loadProjects();
        await loadConversationsFromBackend();
        if (open) state.conversations[state.sessionId] ??= open;  // an empty chat the router does not hold yet
        drawProjects();
        backupStatus.textContent = notes.join(" ");
    } catch (error) {
        backupStatus.textContent = `Not restored: ${error instanceof TypeError ? "the connection to the router ended. Look at the chat list before you try again." : error.message}`;
    } finally {
        restoreBackupBtn.disabled = false;
    }
}

async function exportConversation(cid, title) {
    try {
        const res = await fetch(
            routerEndpoint(`/conversations/${encodeURIComponent(cid)}/export?format=markdown`),
            { headers: authHeaders() },
        );
        if (!res.ok) {
            const detail = await res.text();
            throw new Error(detail || `HTTP ${res.status}`);
        }
        const blob = await res.blob();
        const objectUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        const safeTitle = (title || "conversation").replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "conversation";
        link.href = objectUrl;
        link.download = `${safeTitle}.md`;
        try {
            document.body.appendChild(link);
            link.click();
        } finally {
            link.remove();
            URL.revokeObjectURL(objectUrl);
        }
    } catch (error) {
        console.error("Conversation export failed:", error);
        notifyConsole(`Export failed: ${error.message}`, { failure: true });
    }
}

// ---------------------------------------------
// CONVERSATION LIST UI
// ---------------------------------------------
// Sort, density and unread marks are per-viewer conveniences in this browser. Unread holds
// conversation IDs only, never message content.
const CONVO_SORT_KEY = "dave_convo_sort";
const CONVO_DENSITY_KEY = "dave_convo_density";
const CONVO_PROJECT_FILTER_KEY = "dave_convo_project_filter";
const UNREAD_CONVOS_KEY = "dave_unread_conversations";
const CONVO_SORTS = {
    recent: { grouped: true },
    oldest: { grouped: true },
    created: { grouped: false },
    title: { grouped: false },
    unread: { grouped: false },
};

function readStoredSetting(key, fallback) {
    try { return localStorage.getItem(key) || fallback; } catch (_) { return fallback; }
}

function storeSetting(key, value) {
    try { localStorage.setItem(key, value); } catch (_) { /* storage blocked: keep the in-memory choice */ }
}

let convoSort = CONVO_SORTS[readStoredSetting(CONVO_SORT_KEY, "recent")] ? readStoredSetting(CONVO_SORT_KEY, "recent") : "recent";
let convoDensity = readStoredSetting(CONVO_DENSITY_KEY, "detailed") === "compact" ? "compact" : "detailed";
// DLQ-36: the menu above the chat list narrows the list to one project and does nothing else.
// The stored value is a project ID, or empty for every chat.
let convoProjectFilter = readStoredSetting(CONVO_PROJECT_FILTER_KEY, "");

function conversationsInFilter(conversations, projectId) {
    const entries = Object.entries(conversations);
    return projectId ? entries.filter(([, convo]) => convo.project_id === projectId) : entries;
}

function setConvoProjectFilter(projectId) {
    convoProjectFilter = projects.some((item) => item.project_id === projectId) ? projectId : "";
    storeSetting(CONVO_PROJECT_FILTER_KEY, convoProjectFilter);
    if (projectSelect) projectSelect.value = convoProjectFilter;
    renderConversationList();
}

// A chat that opens is in the list: the row of its project opens, and a filter that would hide it is
// cleared. The caller renders.
function revealConversation(cid) {
    const convo = state.conversations[cid];
    if (!convo) return;
    showProjectRowOf(cid);
    if (!convoProjectFilter || convo.project_id === convoProjectFilter) return;
    convoProjectFilter = "";
    storeSetting(CONVO_PROJECT_FILTER_KEY, "");
    if (projectSelect) projectSelect.value = convoProjectFilter;
}

// A list of IDs kept in this browser. Anything else found there is dropped.
function storedIds(key) {
    try {
        const saved = JSON.parse(localStorage.getItem(key) || "[]");
        return Array.isArray(saved) ? saved.filter((id) => typeof id === "string") : [];
    } catch (_) { return []; }
}

// DLQ-50: with every chat shown, each project is a row that opens to show its chats. Which rows are
// open is kept in this browser as project IDs and nothing else.
const OPEN_PROJECT_ROWS_KEY = "dave_open_project_rows";
const openProjectRows = new Set(storedIds(OPEN_PROJECT_ROWS_KEY));

function setProjectRowOpen(projectId, open) {
    if (openProjectRows.has(projectId) === open) return;
    if (open) openProjectRows.add(projectId);
    else openProjectRows.delete(projectId);
    storeSetting(OPEN_PROJECT_ROWS_KEY, JSON.stringify([...openProjectRows]));
}

// Opening or closing a row changes what the list shows and nothing else: no chat moves, the open
// chat stays open, and the list filter and the project of the next chat stay as they are.
function toggleProjectRow(projectId) {
    setProjectRowOpen(projectId, !openProjectRows.has(projectId));
    renderConversationList();
}

// The row of the project a chat is in opens, so the chat shows in the list. The caller renders.
function showProjectRowOf(cid) {
    const projectId = state.conversations[cid]?.project_id;
    if (projects.some((item) => item.project_id === projectId)) setProjectRowOpen(projectId, true);
}

// A project that is gone leaves no open row behind in this browser.
function forgetMissingProjectRows() {
    const missing = [...openProjectRows].filter((id) => !projects.some((item) => item.project_id === id));
    if (!missing.length) return;
    missing.forEach((id) => openProjectRows.delete(id));
    storeSetting(OPEN_PROJECT_ROWS_KEY, JSON.stringify([...openProjectRows]));
}

// What the chat list holds, in order. With the filter on one project it is that project's chats.
// With every chat shown, each project is a row that holds its chats, and the chats in no project
// follow by themselves. A chat whose project is not in the project list stays with those, so no chat
// can drop out of the list.
function conversationListLayout(sorted, projectFilter, projectList) {
    if (projectFilter) return { rows: [], loose: sorted };
    const held = new Map(projectList.map((project) => [project.project_id, []]));
    const loose = [];
    for (const entry of sorted) (held.get(entry[1].project_id) || loose).push(entry);
    return { rows: projectList.map((project) => ({ project, chats: held.get(project.project_id) })), loose };
}

const unreadConversations = new Set(storedIds(UNREAD_CONVOS_KEY));

function saveUnreadConversations() {
    storeSetting(UNREAD_CONVOS_KEY, JSON.stringify([...unreadConversations]));
}

function markConversationUnread(cid) {
    if (!cid || unreadConversations.has(cid)) return;
    unreadConversations.add(cid);
    saveUnreadConversations();
}

function markConversationRead(cid) {
    if (unreadConversations.delete(cid)) saveUnreadConversations();
}

// A reply counts as seen once its conversation is open in a focused, visible window.
function readerCanSee(cid) {
    return cid === state.sessionId && consoleView === "chat" && !document.hidden && document.hasFocus();
}

function conversationTime(convo, field = "updated_at") {
    const value = Date.parse(convo[field] || convo.created_at || "");
    return Number.isFinite(value) ? value : 0;
}

// One-line preview without the Markdown punctuation the reply renders as formatting.
function plainPreview(text) {
    return String(text)
        .replace(/```[^\s`]*/g, " ")
        .replace(/\*\*|__|~~|`/g, "")
        .replace(/^\s{0,3}(#{1,6}|>)\s?/gm, "")
        .replace(/\s+/g, " ")
        .trim()
        .slice(0, 100);
}

function getSortedConversations() {
    const items = conversationsInFilter(state.conversations, convoProjectFilter);
    const byRecent = (a, b) => conversationTime(b[1]) - conversationTime(a[1]);
    const compare = {
        recent: byRecent,
        oldest: (a, b) => conversationTime(a[1]) - conversationTime(b[1]),
        created: (a, b) => conversationTime(b[1], "created_at") - conversationTime(a[1], "created_at") || byRecent(a, b),
        title: (a, b) => (a[1].title || "").localeCompare(b[1].title || "", undefined, { sensitivity: "base", numeric: true }) || byRecent(a, b),
        unread: (a, b) => Number(unreadConversations.has(b[0])) - Number(unreadConversations.has(a[0])) || byRecent(a, b),
    }[convoSort] || byRecent;
    return items.sort(compare);
}

// One chat of the list: its title, age, preview and actions. A press opens the chat.
function conversationRow(cid, convo, age) {
    const unread = unreadConversations.has(cid);
    const writing = state.streaming && state.streamingConversationId === cid;
    const div = document.createElement("div");
    div.className = `convo-item age-${age.band}`;
    div.dataset.conversationId = cid;
    div.setAttribute("role", "button");
    div.tabIndex = 0;
    div.setAttribute("aria-label", `Open conversation ${convo.title}${unread ? " (unread reply)" : ""}${writing ? " (reply in progress)" : ""}`);
    if (cid === state.sessionId) div.classList.add("active-convo");
    if (unread) div.classList.add("unread");

    const titleContainer = document.createElement("div");
    titleContainer.className = "convo-title-container";
    titleContainer.style.display = "flex";
    titleContainer.style.alignItems = "center";
    titleContainer.style.flex = "1";
    titleContainer.style.minWidth = "0";

    const titleSpan = document.createElement("span");
    titleSpan.className = "convo-title";
    titleSpan.textContent = convo.title;
    titleSpan.style.flex = "1";
    titleSpan.style.overflow = "hidden";
    titleSpan.style.textOverflow = "ellipsis";
    titleSpan.style.whiteSpace = "nowrap";

    if (unread) {
        const dot = uiElement("span", "unread-dot");
        dot.setAttribute("aria-hidden", "true");
        titleContainer.appendChild(dot);
    }
    titleContainer.appendChild(titleSpan);
    if (writing) titleContainer.appendChild(uiElement("span", "convo-writing", "Writing…"));
    const time = uiElement("span", "convo-age", age.text);
    time.title = convo.updated_at || convo.created_at || "Date unavailable";
    titleContainer.appendChild(time);

    const actionsDiv = document.createElement("div");
    actionsDiv.className = "convo-actions";
    actionsDiv.style.gap = "4px";
    actionsDiv.style.alignItems = "center";
    actionsDiv.style.flexShrink = "0";

    const renameBtn = document.createElement("button");
    renameBtn.className = "action-icon";
    setLucideIcon(renameBtn, "pencil");
    renameBtn.title = "Rename conversation";
    renameBtn.dataset.action = "rename";
    renameBtn.setAttribute("aria-label", `Rename ${convo.title}`);
    renameBtn.onclick = (e) => {
        e.stopPropagation();
        if (state.renaming) return;
        renameConversation(cid, div);
    };
    actionsDiv.appendChild(renameBtn);

    const clearBtn = document.createElement("button");
    clearBtn.className = "action-icon";
    setLucideIcon(clearBtn, "eraser");
    clearBtn.title = "Clear messages";
    clearBtn.dataset.action = "clear";
    clearBtn.setAttribute("aria-label", `Clear messages in ${convo.title}`);
    clearBtn.onclick = (e) => {
        e.stopPropagation();
        clearConversation(cid);
    };
    actionsDiv.appendChild(clearBtn);

    const deleteBtn = document.createElement("button");
    deleteBtn.className = "action-icon";
    setLucideIcon(deleteBtn, "trash-2");
    deleteBtn.title = "Delete conversation";
    deleteBtn.dataset.action = "delete";
    deleteBtn.setAttribute("aria-label", `Delete ${convo.title}`);
    deleteBtn.onclick = (e) => {
        e.stopPropagation();
        deleteConversation(cid, div);
    };
    actionsDiv.appendChild(deleteBtn);

    const exportBtn = document.createElement("button");
    exportBtn.className = "action-icon";
    setLucideIcon(exportBtn, "download");
    exportBtn.title = "Export conversation (markdown)";
    exportBtn.dataset.action = "export";
    exportBtn.setAttribute("aria-label", `Export ${convo.title} as markdown`);
    exportBtn.onclick = async (e) => {
        e.stopPropagation();
        await exportConversation(cid, convo.title);
    };
    actionsDiv.appendChild(exportBtn);

    div.appendChild(titleContainer);
    const preview = (convo.messages || []).filter((message) => ["user", "assistant"].includes(message.role)).at(-1);
    const previewText = typeof preview?.content === "string" ? preview.content : convo.last_message;
    div.appendChild(uiElement("p", "convo-preview", previewText ? plainPreview(previewText) : "No messages yet"));
    div.appendChild(actionsDiv);

    div.addEventListener("click", async (e) => {
        if (state.renaming || e.target.classList.contains("action-icon")) {
            e.stopPropagation();
            return;
        }
        await switchConversation(cid);
    });

    div.addEventListener("dblclick", (e) => {
        e.stopPropagation();
        e.preventDefault();
        if (state.renaming) return;
        renameConversation(cid, div);
    });

    div.addEventListener("keydown", async (event) => {
        if (event.target !== div || !["Enter", " "].includes(event.key)) return;
        event.preventDefault();
        await switchConversation(cid);
    });

    return div;
}

// DLQ-50: one project of the list. The button opens and closes the project's chats and says which
// of the two it is. It shows how many chats the project holds, a mark for unread replies inside it
// and, while it is closed, that a reply is being written inside it.
function projectRow(project, chats) {
    const open = openProjectRows.has(project.project_id);
    const unread = chats.filter(([cid]) => unreadConversations.has(cid)).length;
    const writing = !open && chats.some(([cid]) => state.streaming && state.streamingConversationId === cid);
    const group = uiElement("div", "project-group");
    const toggle = uiElement("button", "project-toggle");
    toggle.type = "button";
    toggle.dataset.projectId = project.project_id;
    toggle.setAttribute("aria-expanded", String(open));
    const count = chats.length === 1 ? "1 chat" : `${chats.length || "no"} chats`;
    const unreadText = unread ? `, ${unread} unread ${unread === 1 ? "reply" : "replies"}` : "";
    toggle.setAttribute("aria-label", `${project.name}, ${count}${unreadText}${writing ? ", reply in progress" : ""}`);
    toggle.title = open ? "Hide the chats of this project" : "Show the chats of this project";
    const icon = uiElement("span", "project-toggle-icon");
    setLucideIcon(icon, "chevron-down");
    toggle.append(icon);
    if (unread) {
        toggle.classList.add("unread");
        const dot = uiElement("span", "unread-dot");
        dot.setAttribute("aria-hidden", "true");
        toggle.append(dot);
    }
    toggle.append(uiElement("span", "project-toggle-name", project.name));
    if (writing) toggle.append(uiElement("span", "convo-writing", "Writing…"));
    toggle.append(uiElement("span", "project-toggle-count", String(chats.length)));
    toggle.addEventListener("click", () => toggleProjectRow(project.project_id));
    group.append(toggle);
    if (open) {
        const list = uiElement("div", "project-chats");
        list.setAttribute("role", "group");
        list.setAttribute("aria-label", `Chats in ${project.name}`);
        if (!chats.length) list.append(uiElement("p", "project-empty", "No chats in this project yet."));
        chats.forEach(([cid, convo]) => list.append(conversationRow(cid, convo, conversationAge(convo))));
        group.append(list);
    }
    return group;
}

// The focus goes back to a row without scrolling the list to it: the reader may have scrolled on.
function focusProjectRow(projectId) {
    Array.from(convoList.querySelectorAll(".project-toggle")).find((toggle) => toggle.dataset.projectId === projectId)?.focus({ preventScroll: true });
}

// DLQ-57: the chat row that holds the focus, and the action inside it when the focus is on one.
// Anything else inside the row, such as the box of a rename, gives the focus back to the row.
function focusedChatRow(active) {
    const row = active?.closest?.(".convo-item");
    if (!row) return null;
    return { conversationId: row.dataset.conversationId, action: active === row ? null : active.dataset?.action || null };
}

// The focus goes back to the chat row, then to the action inside it, without scrolling the list. A
// row shows its actions only while it holds a focus the keyboard reached, so the row takes it first.
function focusChatRow({ conversationId, action }) {
    const row = Array.from(convoList.querySelectorAll(".convo-item")).find((item) => item.dataset.conversationId === conversationId);
    if (!row) return;
    row.focus({ preventScroll: true });
    if (!action) return;
    Array.from(row.querySelectorAll(".action-icon")).find((button) => button.dataset.action === action)?.focus({ preventScroll: true });
}

function renderConversationList() {
    if (state.renaming) {
        console.log("⏸️ Skipping render during rename");
        return;
    }

    // The list is built again each time, so what holds the focus in it is found again afterwards:
    // a project row (DLQ-50), or a chat row or an action inside one (DLQ-57). Without that a press
    // on a row, or a reply that ends, would drop the focus.
    const active = document.activeElement;
    const focusedRow = active?.classList?.contains("project-toggle") ? active.dataset.projectId : null;
    const focusedChat = focusedRow ? null : focusedChatRow(active);

    convoList.replaceChildren();
    convoList.classList.toggle("compact", convoDensity === "compact");

    const grouped = CONVO_SORTS[convoSort]?.grouped;
    const { rows, loose } = conversationListLayout(getSortedConversations(), convoProjectFilter, projects);

    // DLQ-50: the projects come first, each a row that opens to show its chats. The chats in no
    // project follow as before, under their age headings or, in a sort that draws none, a heading.
    if (rows.length) convoList.appendChild(uiElement("h3", "list-heading", "Projects"));
    rows.forEach(({ project, chats }) => convoList.appendChild(projectRow(project, chats)));
    if (rows.length && loose.length && !grouped) convoList.appendChild(uiElement("h3", "list-heading", "No project"));

    let previousBand = null;
    loose.forEach(([cid, convo]) => {
        const age = conversationAge(convo);
        if (grouped && age.band !== previousBand) {
            convoList.appendChild(uiElement("h3", `age-heading age-${age.band}`, age.label));
            previousBand = age.band;
        }
        convoList.appendChild(conversationRow(cid, convo, age));
    });
    if (focusedRow) focusProjectRow(focusedRow);
    else if (focusedChat) focusChatRow(focusedChat);
}

let switchSequence = 0;

async function switchConversation(cid) {
    if (state.renaming) return;
    clearUndoState();

    const convo = state.conversations[cid];
    if (!convo) {
        console.error(`Conversation ${cid} not found in state`);
        return;
    }

    // Rapid clicks: only the most recent one may finish switching.
    const sequence = ++switchSequence;
    await flushProjectNotepadSave();
    if (sequence !== switchSequence) return;

    state.sessionId = cid;
    revealConversation(cid);
    state.autoScroll = true;
    markConversationRead(cid);
    state.lastSessionId = cid;
    localStorage.setItem(LAST_SESSION_KEY, cid);

    // If we don't have messages yet, try loading from backend
    if (!convo.messages || convo.messages.length === 0) {
        console.log(`📥 Loading full history from backend for ${cid}`);
        await loadConversationHistory(cid);
        if (sequence !== switchSequence) return;
    } else {
        console.log(`✨ Using cached history for ${cid}`);
    }
    
    renderConversationList();
    renderMessages();
    applyProjectSupportDefault();
    if (!notepadPanel.hidden) {
        notepadLoadedProjectId = null;
        const projectId = activeNotepadProjectId();
        if (projectId) await loadProjectNotepad(projectId);
        else closeProjectNotepad();
    }
    setMobileTab("chat");
    updateContextStrip();
}

async function deleteConversation(cid, element) {
    if (!confirm(`Delete conversation "${state.conversations[cid].title}"? This cannot be undone.`)) {
        return;
    }

    console.log(`🗑️ Deleting conversation ${cid}`);

    element.style.opacity = "0";
    element.style.transition = "opacity 0.3s ease";
    element.style.transform = "translateX(-10px)";

    setTimeout(async () => {
        try {
            if (!await deleteConversationFromBackend(cid)) throw new Error("the router did not delete it");
            delete state.conversations[cid];

            if (state.sessionId === cid) {
                const remaining = getSortedConversations().map(([id]) => id);
                if (remaining.length > 0) {
                    await switchConversation(remaining[0]);
                } else {
                    await createNewConversation();
                }
            }

            renderConversationList();
        } catch (err) {
            console.error("Failed to delete conversation:", err);
            notifyConsole("Failed to delete conversation", { failure: true });
            element.style.opacity = "1";
            element.style.transform = "";
        }
    }, 300);
}

async function clearConversation(cid) {
    if (!confirm(`Clear all messages from "${state.conversations[cid].title}"? This cannot be undone.`)) {
        return;
    }

    console.log(`🧹 Clearing conversation ${cid}`);

    try {
        if (!await clearConversationOnBackend(cid)) throw new Error("the router did not clear it");
        const convo = state.conversations[cid];
        convo.messages = [];
        convo.toolActivity = {};
        convo.memory = null;
        for (const key of inlineRuns.keys()) if (JSON.parse(key)[0] === cid) inlineRuns.delete(key);
        renderMessages();
    } catch (err) {
        console.error("Failed to clear conversation:", err);
        notifyConsole("Failed to clear conversation", { failure: true });
    }
}

async function createNewConversation() {
    if (templateSelect) templateSelect.value = "general";
    return createConversationFromTemplate("general");
}

async function createConversationFromTemplate(name) {
    clearUndoState();
    try {
        const res = await fetch(routerEndpoint("/conversations/from_template"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ template_name: name, project_id: selectedProjectId || undefined })
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const id = data.conversation_id;
        state.conversations[id] = {
            title: TEMPLATES[name]?.title || data.template || "New Conversation",
            messages: [],
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            project_id: data.project_id || selectedProjectId || null,
            system_prompt: data.system_prompt || ""
        };
        state.sessionId = id;
        revealConversation(id);
        state.lastSessionId = id;
        localStorage.setItem(LAST_SESSION_KEY, id);
        if (templateSelect) templateSelect.value = name;
        renderConversationList();
        renderMessages();
        applyProjectSupportDefault();
        updateAnticipationPreferences();
        setMobileTab("chat");
        return id;
    } catch (e) {
        console.error("Failed to create from template:", e);
        return null;
    }
}

// DLQ-36: applies the instructions of the open chat's own project again. It never moves the chat
// to another project; Project, beside the message box, does that.
async function resyncConversationInstructions() {
    if (!state.sessionId) return;
    const cid = state.sessionId;
    const targetProject = state.conversations[cid]?.project_id;
    if (!targetProject) {
        notifyConsole("This chat has no project. Choose one with Project, beside the message box.");
        return;
    }
    try {
        const res = await fetch(routerEndpoint(`/conversations/${cid}/resync_project`), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ project_id: targetProject })
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        // Store system prompt on the conversation metadata for visibility
        if (state.conversations[cid]) {
            state.conversations[cid].system_prompt = data.system_prompt;
            state.conversations[cid].project_id = data.project_id;
        }
        renderConversationList();
        updateContextStrip();
        notifyConsole("Project instructions applied again to this chat.");
    } catch (e) {
        console.error("Failed to resync project instructions:", e);
        notifyConsole("Could not apply the project instructions again.", { failure: true });
    }
}

async function apiError(response) {
    const text = await response.text();
    try {
        const parsed = JSON.parse(text);
        return parsed.detail || text || `HTTP ${response.status}`;
    } catch (_error) {
        return text || `HTTP ${response.status}`;
    }
}

function projectBudgetQuotas(totalValue) {
    const total = Math.max(0, Number.parseInt(totalValue, 10) || 0);
    const instructions = Math.floor(total * 0.25);
    const brain = Math.floor(total * 0.25);
    const files = Math.round(total * 0.30);
    return {
        project_instructions: instructions,
        brain,
        file_context: files,
        artifact_history: total - instructions - brain - files
    };
}

function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function createProjectEmptyState(message) {
    const empty = document.createElement("div");
    empty.className = "project-empty-state";
    empty.textContent = message;
    return empty;
}

function createRecordButton(label, action, className = "text-btn") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = label;
    button.addEventListener("click", action);
    return button;
}

function resetProjectHomeMotion() {
    if (projectHomeMotion) {
        projectHomeMotion.revert();
        projectHomeMotion = null;
    }
}

function animateProjectHomepageIn() {
    if (!window.gsap || !projectHomeDialog?.open) return;
    resetProjectHomeMotion();
    projectHomeMotion = window.gsap.matchMedia();
    const targets = projectHomeDialog.querySelectorAll(".project-home-header, .project-home-body");
    projectHomeMotion.add("(prefers-reduced-motion: no-preference)", () => {
        // Opacity, never visibility: a field that is not visible cannot take the focus.
        const reveal = window.gsap.fromTo(targets, { opacity: 0, y: 10 },
            { opacity: 1, y: 0, duration: 0.28, stagger: 0.05, ease: "power3.out", clearProps: "transform,opacity" });
        return () => reveal.kill();
    });
}

function animateProjectContextPreview() {
    if (!window.gsap || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    window.gsap.fromTo(
        projectContextPreviewOutput,
        { autoAlpha: 0, y: 12 },
        {
            autoAlpha: 1,
            y: 0,
            duration: 0.3,
            ease: "power3.out",
            clearProps: "transform,opacity,visibility",
        },
    );
}

function renderProjectBudget() {
    if (!projectHomeData) return;
    const total = Number.parseInt(projectContextBudget.value, 10)
        || projectHomeData.context_budget.total;
    const quotas = projectBudgetQuotas(total);
    const usage = projectHomeData.context_budget.usage;
    const { tokens: instructionTokens } = renderInstructionBudget(
        projectHomeInstructions.value, quotas.project_instructions, projectHomeInstructionsCount, projectHomeInstructions);
    brainThreshold.max = quotas.brain + Math.max(0, quotas.project_instructions - instructionTokens);
    renderProjectRail({ ...usage, project_instructions: instructionTokens }, quotas);
    projectBudgetTotal.textContent = `${total.toLocaleString()} tokens for each request`;
}

// The menu of Project Home is its budget: each part with what it holds, its share and unsaved text.
const PROJECT_PART_BUDGETS = { instructions: "project_instructions", brain: "brain", files: "file_context", artifacts: "artifact_history" };

function renderProjectRail(usage, quotas) {
    const unsaved = unsavedProjectParts();
    projectHomeDialog.querySelectorAll("[data-open-part]").forEach((button) => {
        const part = button.dataset.openPart;
        button.querySelector(".unsaved-mark").hidden = !unsaved.includes(part);
        const key = PROJECT_PART_BUDGETS[part];
        if (!key) return;
        const over = usage[key] > quotas[key];
        // Files and artifacts may hold more than their share: a request takes the ones that fit.
        const picked = over && ["files", "artifacts"].includes(part);
        const used = button.querySelector(".project-rail-used");
        used.textContent = `${usage[key].toLocaleString()} / ${quotas[key].toLocaleString()}`;
        button.classList.toggle("over-budget", over && part === "instructions");
        button.title = `${usage[key].toLocaleString()} tokens, share ${quotas[key].toLocaleString()}${picked ? ". A request takes what fits" : ""}`;
        button.querySelector(".project-rail-meter span").style.width = `${quotas[key] ? Math.min(100, usage[key] / quotas[key] * 100) : 0}%`;
    });
    if (!unsaved.length) projectHomeUnsaved.hidden = true;
}

function showProjectPart(part) {
    projectHomeDialog.querySelectorAll("[data-project-part]").forEach((section) => { section.hidden = section.dataset.projectPart !== part; });
    projectHomeDialog.querySelectorAll("[data-open-part]").forEach((button) => {
        if (button.dataset.openPart === part) button.setAttribute("aria-current", "true");
        else button.removeAttribute("aria-current");
    });
}

// The fields a reader writes in, by the part that saves them, and the value the router holds for each.
// A field that differs is unsaved, and a refresh leaves every field of that part alone.
const PROJECT_FIELDS = {
    instructions: [projectHomeInstructions, projectOutputDirectory, projectContextBudget, projectHomeName],
    brain: [brainPinned, brainActive, brainRecent, brainThreshold],
};
const projectHomeSaved = new Map();
let projectBrainBase = null;  // the BRAIN revision that the text in the fields started from

function unsavedProjectParts() {
    return Object.keys(PROJECT_FIELDS).filter((part) => PROJECT_FIELDS[part]
        .some((field) => projectHomeSaved.has(field) && projectHomeSaved.get(field) !== field.value));
}

// Fills a part from the router unless it holds unsaved text. True when it was filled.
function fillProjectPart(part, values) {
    if (unsavedProjectParts().includes(part)) return false;
    PROJECT_FIELDS[part].forEach((field, index) => {
        if (field.value !== String(values[index])) field.value = values[index];
        projectHomeSaved.set(field, field.value);
    });
    return true;
}

function projectPartValues(part) {
    return PROJECT_FIELDS[part].map((field) => field.value);
}

// The router now holds these values. What was typed since they were read stays unsaved. A refresh that
// is still on its way may carry older text, so it is dropped.
function markProjectPartSaved(part, values) {
    PROJECT_FIELDS[part].forEach((field, index) => projectHomeSaved.set(field, values[index]));
    projectHomeRefresh += 1;
}

// Leaves Project Home, after a question when a part holds unsaved text.
let projectHomeLeaving = null;

function leaveProjectHome(discardLabel, leave) {
    const parts = unsavedProjectParts();
    if (!parts.length) return leave();
    const names = { instructions: "Instructions", brain: "BRAIN" };
    projectHomeLeaving = { leave, returnTo: document.activeElement };
    projectHomeUnsavedText.textContent = `Unsaved changes in ${parts.map((part) => names[part]).join(" and ")}.`;
    discardProjectTextBtn.textContent = discardLabel;
    projectHomeUnsaved.hidden = false;
    keepProjectTextBtn.focus();
}

function closeProjectHome() {
    if (!projectHomeUnsaved.hidden) return keepProjectText();
    return leaveProjectHome("Discard and close", () => projectHomeDialog.close());
}

function keepProjectText() {
    projectHomeUnsaved.hidden = true;
    projectHomeLeaving?.returnTo?.focus?.();
    projectHomeLeaving = null;
}

function discardProjectText() {
    const leaving = projectHomeLeaving;
    projectHomeUnsaved.hidden = true;
    projectHomeLeaving = null;
    return leaving?.leave();
}

// A list is built again after each action on it. The keyboard focus goes back to the same button of the
// same record, or to the menu when the record is gone.
function keepRecordFocus(list, draw) {
    const button = list.contains(document.activeElement) ? document.activeElement : null;
    const record = button?.closest(".project-record");
    const place = record ? [...record.querySelectorAll("button")].indexOf(button) : -1;
    draw();
    if (!record) return;
    const again = [...list.querySelectorAll(".project-record")].find((item) => item.dataset.recordId === record.dataset.recordId);
    (again?.querySelectorAll("button")[place] || projectHomeDialog.querySelector('[aria-current="true"]')).focus();
}

function renderProjectAttachmentState() {
    const conversation = currentConversation();
    if (!conversation) {
        projectAttachmentState.textContent = "No active chat. Start one here or attach an existing chat later.";
        attachProjectChatBtn.disabled = true;
        attachProjectChatBtn.textContent = "Attach active chat";
        return;
    }
    attachProjectChatBtn.disabled = false;
    if (conversation.project_id === projectHomeProjectId) {
        projectAttachmentState.textContent = `“${conversation.title || "Current chat"}” is attached. Project context applies to future messages.`;
        attachProjectChatBtn.textContent = "Detach active chat";
    } else {
        const attached = projects.find((item) => item.project_id === conversation.project_id);
        projectAttachmentState.textContent = conversation.project_id
            ? `“${conversation.title || "Current chat"}” is attached to ${attached?.name || "another project"}.`
            : `“${conversation.title || "Current chat"}” is a General chat with no project.`;
        attachProjectChatBtn.textContent = "Attach active chat";
    }
}

function renderProjectFiles(files) {
    projectFilesList.replaceChildren();
    if (!files.length) {
        projectFilesList.appendChild(createProjectEmptyState(
            "No references yet. Upload UTF-8 text or code to make it eligible for request context. Other files remain stored but unindexed."
        ));
        return;
    }
    files.forEach((file) => {
        const record = document.createElement("div");
        record.className = "project-record";
        record.dataset.recordId = file.file_id;
        const copy = document.createElement("div");
        const title = document.createElement("strong");
        title.textContent = file.display_name;
        const meta = document.createElement("small");
        meta.textContent = `${file.attached ? "attached" : "detached"} · ${file.status.replaceAll("_", " ")} · ${formatBytes(file.size_bytes)} · ${file.token_count.toLocaleString()} tokens`;
        copy.appendChild(title);
        copy.appendChild(meta);
        const actions = document.createElement("div");
        actions.className = "project-record-actions";
        actions.appendChild(createRecordButton("Reindex", () => reindexProjectReference(file)));
        actions.appendChild(createRecordButton(
            file.attached ? "Detach" : "Attach",
            () => setProjectReferenceAttached(file, !file.attached)
        ));
        actions.appendChild(createRecordButton("Delete", () => deleteProjectReference(file), "text-btn danger-text"));
        record.appendChild(copy);
        record.appendChild(actions);
        projectFilesList.appendChild(record);
    });
}

function renderProjectArtifacts(artifacts) {
    projectArtifactsList.replaceChildren();
    projectArtifactPreview.hidden = true;
    if (!artifacts.length) {
        projectArtifactsList.appendChild(createProjectEmptyState(
            "No outputs yet. Assistant responses from attached chats appear here automatically."
        ));
        return;
    }
    artifacts.forEach((artifact) => {
        const record = document.createElement("div");
        record.className = "project-record";
        record.dataset.recordId = artifact.artifact_id;
        const copy = document.createElement("div");
        const title = document.createElement("strong");
        title.textContent = `${artifact.pinned ? "Pinned · " : ""}${artifact.title}`;
        const meta = document.createElement("small");
        meta.textContent = `${artifact.kind.replaceAll("_", " ")} · ${artifact.token_count.toLocaleString()} tokens`;
        copy.appendChild(title);
        copy.appendChild(meta);
        const actions = document.createElement("div");
        actions.className = "project-record-actions";
        actions.appendChild(createRecordButton("Open", () => openProjectArtifact(artifact.artifact_id)));
        actions.appendChild(createRecordButton(
            artifact.pinned ? "Unpin" : "Pin",
            () => updateProjectArtifact(artifact.artifact_id, { pinned: !artifact.pinned })
        ));
        actions.appendChild(createRecordButton(
            "Archive",
            () => updateProjectArtifact(artifact.artifact_id, { archived: true })
        ));
        actions.appendChild(createRecordButton(
            "Delete",
            () => deleteProjectArtifact(artifact),
            "text-btn danger-text"
        ));
        record.appendChild(copy);
        record.appendChild(actions);
        projectArtifactsList.appendChild(record);
    });
}

async function loadBrainRevisions() {
    if (!projectHomeProjectId) return;
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain/revisions`),
            { headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        const data = await response.json();
        brainRevisionSelect.replaceChildren();
        data.revisions.forEach((revision) => {
            const option = document.createElement("option");
            option.value = revision.revision;
            option.textContent = `Revision ${revision.revision} · ${revision.reason} · ${revision.token_count} tokens`;
            brainRevisionSelect.appendChild(option);
        });
        const prior = data.revisions.find((item) => item.revision < projectHomeData.components.brain.revision);
        if (prior) brainRevisionSelect.value = prior.revision;
        restoreProjectBrainBtn.disabled = !prior;
    } catch (error) {
        projectBrainStatus.textContent = `Revision load failed: ${error.message}`;
    }
}

function populateProjectHomepage(data) {
    projectHomeData = data;
    projectHomeProjectId = data.project_id;
    projectHomeHeading.textContent = data.project.name;
    projectHomeDescription.textContent = data.project.description
        || "One source of truth for the context added to every attached chat.";
    fillProjectPart("instructions", [
        data.components.project_instructions.content || "",
        data.project.output_directory || "",
        data.context_budget.total,
        data.project.name,
    ]);
    const brain = data.components.brain;
    const brainDeleted = Boolean(brain.deleted_at);
    const brainFilled = fillProjectPart("brain", brainDeleted
        ? ["", "", "", brain.compact_threshold]
        : [brain.pinned_text || "", brain.active_text || "", brain.recent_text || "", brain.compact_threshold]);
    if (brainFilled) projectBrainBase = brain.revision;
    renderProjectBudget();
    renderProjectAttachmentState();
    keepRecordFocus(projectFilesList, () => renderProjectFiles(data.components.file_context_uploads || []));
    keepRecordFocus(projectArtifactsList, () => renderProjectArtifacts(data.components.artifact_history || []));
    PROJECT_FIELDS.brain.forEach((field) => { field.disabled = brainDeleted && brainFilled; });
    saveProjectBrainBtn.disabled = brainDeleted;
    compactProjectBrainBtn.disabled = brainDeleted;
    deleteProjectBrainBtn.disabled = brainDeleted;
    brainRevision.textContent = `Revision ${brain.revision}, ${brain.token_count.toLocaleString()} tokens`;
    if (!brainFilled && brain.revision !== projectBrainBase) {
        projectBrainStatus.textContent = "BRAIN changed somewhere else while you were writing. Copy your text, then close and open this page.";
    } else {
        projectBrainStatus.textContent = brainDeleted
            ? "Soft deleted. Restore a prior revision to reactivate it."
            : (brain.should_compact ? "Compaction threshold reached." : "Ready");
    }
    loadBrainRevisions();
}

// Only the newest refresh is shown, so a slow answer never puts back older text.
let projectHomeRefresh = 0;

async function refreshProjectHomepage(message = "") {
    if (!projectHomeProjectId) return;
    if (message) projectHomeStatus.textContent = message;
    const turn = ++projectHomeRefresh;
    const response = await fetch(
        routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/homepage`),
        { headers: authHeaders() }
    );
    if (!response.ok) throw new Error(await apiError(response));
    const data = await response.json();
    if (turn === projectHomeRefresh) populateProjectHomepage(data);
}

// DLQ-36: which project the sidebar's Project Home button opens: the one the list is filtered to,
// else the open chat's, else the one the next chat starts in.
function projectHomeTarget() {
    return convoProjectFilter || currentConversation()?.project_id || selectedProjectId || "";
}

async function openProjectHomepage() {
    return openProjectHome(projectHomeTarget());
}

// DLQ-75: a load writes over the dialog's fields, so until the project's data is shown they take no
// input. Close stays usable. Only the newest opening lets them go.
let projectHomeOpening = 0;

function holdProjectHome(held) {
    projectHomeDialog.querySelectorAll(".project-home-chat, .project-home-rail, .project-home-part")
        .forEach((part) => { part.inert = held; });
}

// A new opening starts at Instructions and holds nothing of the project that was open before.
function resetProjectHome() {
    projectHomeSaved.clear();
    projectHomeUnsaved.hidden = true;
    projectHomeLeaving = null;
    projectContextPreviewOutput.hidden = true;
    [projectFilesStatus, projectArtifactsStatus, projectContextPreviewStatus].forEach((status) => { status.textContent = ""; });
    closeProjectFolderPicker();
    showProjectPart("instructions");
}

// The output folder picker. The router lists only folders inside the tool roots, and Save still checks
// the choice. An empty path is the list of the roots. Only the newest request is drawn.
const NO_TOOL_FOLDERS = "No folders are allowed yet. Set DAVE_TOOL_ROOTS (on the Mac, tool-roots.json in the data folder), then start DaveLLM again.";
let projectFolderRequest = 0;
let projectFolderShown = { path: "", parent: null };

function closeProjectFolderPicker() {
    projectFolderRequest += 1;
    projectFolderPicker.hidden = true;
    chooseProjectFolderBtn.setAttribute("aria-expanded", "false");
}

function setProjectFolder(path) {
    projectOutputDirectory.value = path;
    projectOutputDirectory.dispatchEvent(new Event("input", { bubbles: true }));
    closeProjectFolderPicker();
    chooseProjectFolderBtn.focus();
}

async function fetchToolFolders(path) {
    const response = await fetch(routerEndpoint(`/tool-folders?path=${encodeURIComponent(path)}`), { headers: authHeaders() });
    if (!response.ok) throw new Error(await apiError(response));
    return response.json();
}

function drawProjectFolders(data) {
    projectFolderShown = data;
    let place = data.path || (data.folders.length ? "Allowed folders" : NO_TOOL_FOLDERS);
    if (data.path && !data.folders.length) place += " has no folders inside it.";
    if (data.truncated) place += " (not every folder is shown; type the path of one that is missing)";
    projectFolderPlace.textContent = place;
    projectFolderList.replaceChildren(...data.folders.map((folder) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = folder.name;
        button.addEventListener("click", () => showProjectFolders(folder.path));
        return button;
    }));
    projectFolderList.scrollTop = 0;
    projectFolderUpBtn.hidden = useProjectFolderBtn.hidden = !data.path;
    useProjectFolderBtn.disabled = false;
    (data.path ? useProjectFolderBtn : projectFolderList.querySelector("button") || cancelProjectFolderBtn).focus();
}

// With orRoots, a folder that cannot be opened gives way to the list of the roots.
async function showProjectFolders(path, orRoots = false) {
    const request = ++projectFolderRequest;
    projectFolderPlace.textContent = "Loading folders...";
    // Until the new list is drawn, this button would still take the folder shown before.
    useProjectFolderBtn.disabled = true;
    try {
        const data = await fetchToolFolders(path).catch((error) => {
            if (!path || !orRoots) throw error;
            return fetchToolFolders("");
        });
        if (request === projectFolderRequest) drawProjectFolders(data);
    } catch (error) {
        if (request === projectFolderRequest) projectFolderPlace.textContent = `Folders could not be listed: ${error.message}`;
    }
}

function toggleProjectFolderPicker() {
    if (!projectFolderPicker.hidden) return closeProjectFolderPicker();
    projectFolderShown = { path: "", parent: null };
    projectFolderList.replaceChildren();
    projectFolderUpBtn.hidden = useProjectFolderBtn.hidden = true;
    projectFolderPicker.hidden = false;
    chooseProjectFolderBtn.setAttribute("aria-expanded", "true");
    return showProjectFolders(projectOutputDirectory.value.trim(), true);
}

function cancelProjectFolderPicker() {
    closeProjectFolderPicker();
    chooseProjectFolderBtn.focus();
}

async function openProjectHome(projectId) {
    if (!projectId) {
        notifyConsole("Choose a project in the menu above the chat list first.");
        projectSelect?.focus();
        return;
    }
    projectHomeProjectId = projectId;
    projectHomeStatus.textContent = "Loading project context...";
    const opening = ++projectHomeOpening;
    resetProjectHome();
    holdProjectHome(true);
    if (!projectHomeDialog.open) projectHomeDialog.showModal();
    try {
        await refreshProjectHomepage();
        if (opening !== projectHomeOpening) return;
        holdProjectHome(false);
        projectHomeStatus.textContent = "All four project components are loaded.";
        animateProjectHomepageIn();
        requestAnimationFrame(() => projectHomeInstructions.focus());
    } catch (error) {
        if (opening !== projectHomeOpening) return;
        console.error("Failed to load Project Homepage:", error);
        projectHomeStatus.textContent = `Load failed: ${error.message}`;
    }
}

async function saveProjectInstructions() {
    if (!projectHomeProjectId) return;
    const opening = projectHomeOpening;
    const name = projectHomeName.value.trim();
    if (!name) {
        projectHomeStatus.textContent = "Give the project a name first.";
        projectHomeName.focus();
        return;
    }
    const values = projectPartValues("instructions");
    saveProjectInstructionsBtn.disabled = true;
    projectHomeStatus.textContent = "Saving project settings...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({
                    name,
                    output_directory: projectOutputDirectory.value.trim(),
                    system_prompt: projectHomeInstructions.value,
                    context_budget_tokens: Number.parseInt(projectContextBudget.value, 10)
                })
            }
        );
        if (!response.ok) throw new Error(await apiError(response));
        if (opening === projectHomeOpening) markProjectPartSaved("instructions", values);
        await loadProjects();
        drawProjects();
        await refreshProjectHomepage();
        projectHomeStatus.textContent = "Project settings saved. New tool runs use the saved output folder.";
        previewTools();
    } catch (error) {
        projectHomeStatus.textContent = `Save failed: ${error.message}`;
    } finally {
        saveProjectInstructionsBtn.disabled = false;
    }
}

// Every place outside Project Home that names a project.
function drawProjects() {
    renderConversationList();
    renderProjectCards();
    updateContextStrip();
    const inNotepad = projects.find((item) => item.project_id === notepadLoadedProjectId);
    if (inNotepad) notepadProjectName.textContent = inNotepad.name;
}

// DLQ-99: the router deletes what the project holds and keeps its chats, which then have no project.
async function deleteProject() {
    const projectId = projectHomeProjectId;
    if (!projectId) return;
    const count = Object.values(state.conversations).filter((chat) => chat.project_id === projectId).length;
    const chats = count === 0 ? "It has no chats." : `Its ${count === 1 ? "chat stays" : `${count} chats stay`} in the list, with no project.`;
    if (!confirm(`Delete the project "${projectHomeHeading.textContent}"? Its instructions, BRAIN, files, artifacts and notepad are deleted for good. ${chats}`)) return;
    const opening = projectHomeOpening;
    deleteProjectBtn.disabled = true;
    projectHomeStatus.textContent = "Deleting the project...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectId)}`),
            { method: "DELETE", headers: authHeaders() }
        );
        // 404: another window deleted it already.
        if (!response.ok && response.status !== 404) throw new Error(await apiError(response));
    } catch (error) {
        projectHomeStatus.textContent = `Delete failed: ${error.message}`;
        return;
    } finally {
        deleteProjectBtn.disabled = false;
    }
    await forgetProject(projectId);
    if (opening === projectHomeOpening) {
        resetProjectHome();
        projectHomeDialog.close();
        if (document.activeElement === document.body) (document.getElementById("projectsView").hidden ? projectSelect : document.getElementById("newProjectButton")).focus();
    }
    notifyConsole("Project deleted.");
}

async function forgetProject(projectId) {
    projects = projects.filter((item) => item.project_id !== projectId);
    Object.values(state.conversations).forEach((chat) => { if (chat.project_id === projectId) chat.project_id = null; });
    if (selectedProjectId === projectId) {
        selectedProjectId = "";
        localStorage.setItem("dave_project_id", "");
    }
    if (notepadLoadedProjectId === projectId) {
        // What was typed and not saved yet has no project to go to.
        clearTimeout(notepadSaveTimer);
        notepadSaveTimer = null;
        notepadLoadedProjectId = null;
        if (!notepadPanel.hidden) closeProjectNotepad();
    }
    await loadProjects();
    drawProjects();
}

async function uploadProjectReference(event) {
    event.preventDefault();
    const file = projectFileInput.files?.[0];
    if (!file || !projectHomeProjectId) {
        projectFilesStatus.textContent = "Choose a reference first.";
        return;
    }
    const warning = documentWarning(file);
    if (warning) {
        projectFilesStatus.textContent = warning;
        return;
    }
    projectFilesStatus.textContent = `Uploading and reading ${file.name}...`;
    const form = new FormData();
    form.append("file", file);
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/files`),
            { method: "POST", headers: authHeaders(), body: form }
        );
        if (!response.ok) throw new Error(await apiError(response));
        const uploaded = await response.json();
        projectFileInput.value = "";
        chooseProjectFileBtn.querySelector("span").textContent = "Choose a file";
        projectFilesStatus.textContent = uploaded.status === "indexed"
            ? `${uploaded.display_name} indexed for project context.`
            : `${uploaded.display_name} stored with status: ${uploaded.status.replaceAll("_", " ")}.`;
        await refreshProjectHomepage();
    } catch (error) {
        projectFilesStatus.textContent = `Upload failed: ${error.message}`;
    }
}

async function deleteProjectReference(file) {
    if (!confirm(`Delete project reference “${file.display_name}”?`)) return;
    projectFilesStatus.textContent = `Deleting ${file.display_name}...`;
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/files/${encodeURIComponent(file.file_id)}`),
            { method: "DELETE", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        await refreshProjectHomepage();
        projectFilesStatus.textContent = `${file.display_name} deleted.`;
    } catch (error) {
        projectFilesStatus.textContent = `Delete failed: ${error.message}`;
    }
}

async function reindexProjectReference(file) {
    projectFilesStatus.textContent = `Reindexing ${file.display_name}...`;
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/files/${encodeURIComponent(file.file_id)}/reindex`),
            { method: "POST", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        const updated = await response.json();
        await refreshProjectHomepage();
        projectFilesStatus.textContent = `${updated.display_name} reindexed with status: ${updated.status.replaceAll("_", " ")}.`;
    } catch (error) {
        projectFilesStatus.textContent = `Reindex failed: ${error.message}`;
    }
}

async function setProjectReferenceAttached(file, attached) {
    projectFilesStatus.textContent = `${attached ? "Attaching" : "Detaching"} ${file.display_name}...`;
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/files/${encodeURIComponent(file.file_id)}`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({ attached })
            }
        );
        if (!response.ok) throw new Error(await apiError(response));
        await refreshProjectHomepage();
        projectFilesStatus.textContent = `${file.display_name} ${attached ? "attached" : "detached"}.`;
    } catch (error) {
        projectFilesStatus.textContent = `Update failed: ${error.message}`;
    }
}

async function openProjectArtifact(artifactId) {
    projectArtifactsStatus.textContent = "Loading artifact...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/artifacts/${encodeURIComponent(artifactId)}`),
            { headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        const artifact = await response.json();
        projectArtifactPreview.textContent = artifact.body || "";
        projectArtifactPreview.hidden = false;
        projectArtifactPreview.scrollIntoView({ block: "nearest" });
        projectArtifactsStatus.textContent = `Viewing ${artifact.title}.`;
    } catch (error) {
        projectArtifactsStatus.textContent = `Open failed: ${error.message}`;
    }
}

async function updateProjectArtifact(artifactId, updates) {
    projectArtifactsStatus.textContent = "Updating artifact...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/artifacts/${encodeURIComponent(artifactId)}`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify(updates)
            }
        );
        if (!response.ok) throw new Error(await apiError(response));
        await refreshProjectHomepage();
        projectArtifactsStatus.textContent = "Artifact updated.";
    } catch (error) {
        projectArtifactsStatus.textContent = `Update failed: ${error.message}`;
    }
}

async function deleteProjectArtifact(artifact) {
    if (!confirm(`Delete artifact “${artifact.title}”?`)) return;
    projectArtifactsStatus.textContent = "Deleting artifact...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/artifacts/${encodeURIComponent(artifact.artifact_id)}`),
            { method: "DELETE", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        await refreshProjectHomepage();
        projectArtifactsStatus.textContent = "Artifact deleted.";
    } catch (error) {
        projectArtifactsStatus.textContent = `Delete failed: ${error.message}`;
    }
}

async function saveProjectBrain() {
    if (!projectHomeData || !projectHomeProjectId) return;
    const opening = projectHomeOpening;
    const values = projectPartValues("brain");
    saveProjectBrainBtn.disabled = true;
    projectBrainStatus.textContent = "Saving BRAIN...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({
                    pinned_text: brainPinned.value,
                    active_text: brainActive.value,
                    recent_text: brainRecent.value,
                    compact_threshold: Number.parseInt(brainThreshold.value, 10),
                    expected_revision: projectBrainBase
                })
            }
        );
        if (!response.ok) throw new Error(await apiError(response));
        const brain = await response.json();
        if (opening === projectHomeOpening) {
            markProjectPartSaved("brain", values);
            projectBrainBase = brain.revision;
        }
        await refreshProjectHomepage();
        projectBrainStatus.textContent = brain.compaction_queued
            ? "Saved. Threshold compaction queued in FastAPI."
            : "BRAIN saved.";
    } catch (error) {
        projectBrainStatus.textContent = `Save failed: ${error.message}`;
    } finally {
        saveProjectBrainBtn.disabled = false;
    }
}

// Compact, Restore and Delete work on the saved BRAIN and replace the text on the page.
function brainTextWarning() {
    return unsavedProjectParts().includes("brain") ? " Your unsaved BRAIN text will be lost." : "";
}

async function compactProjectBrain() {
    const opening = projectHomeOpening;
    const warning = brainTextWarning();
    if (warning && !confirm(`Compact the saved BRAIN?${warning}`)) return;
    compactProjectBrainBtn.disabled = true;
    projectBrainStatus.textContent = "Creating a recoverable compaction revision...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain/compact`),
            { method: "POST", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        if (opening === projectHomeOpening) markProjectPartSaved("brain", projectPartValues("brain"));
        await refreshProjectHomepage();
        projectBrainStatus.textContent = "Compacted. Pinned and active tiers were preserved verbatim.";
    } catch (error) {
        projectBrainStatus.textContent = `Compaction failed: ${error.message}`;
    } finally {
        compactProjectBrainBtn.disabled = false;
    }
}

async function restoreProjectBrain() {
    const revision = Number.parseInt(brainRevisionSelect.value, 10);
    if (!revision || !confirm(`Restore BRAIN revision ${revision}? The current revision remains recoverable.${brainTextWarning()}`)) return;
    const opening = projectHomeOpening;
    projectBrainStatus.textContent = `Restoring revision ${revision}...`;
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain/revisions/${revision}/restore`),
            { method: "POST", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        if (opening === projectHomeOpening) markProjectPartSaved("brain", projectPartValues("brain"));
        await refreshProjectHomepage();
        projectBrainStatus.textContent = `Revision ${revision} restored as a new revision.`;
    } catch (error) {
        projectBrainStatus.textContent = `Restore failed: ${error.message}`;
    }
}

async function deleteProjectBrain() {
    if (!confirm(`Soft delete active BRAIN content? Every revision remains available for restore.${brainTextWarning()}`)) return;
    const opening = projectHomeOpening;
    projectBrainStatus.textContent = "Soft deleting BRAIN...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain`),
            { method: "DELETE", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        if (opening === projectHomeOpening) markProjectPartSaved("brain", projectPartValues("brain"));
        await refreshProjectHomepage();
        projectBrainStatus.textContent = "BRAIN soft deleted. Restore a revision to reactivate it.";
    } catch (error) {
        projectBrainStatus.textContent = `Delete failed: ${error.message}`;
    }
}

async function previewProjectRequestContext() {
    if (!projectHomeProjectId) return;
    previewProjectContextBtn.disabled = true;
    projectContextPreviewStatus.textContent = "Assembling exact request context...";
    projectContextPreviewOutput.hidden = true;
    try {
        const attached = await attachedFilePromptText();
        if (attached.warning) throw new Error(attached.warning);
        if (attached.tooLarge) throw new Error("Inline composer file exceeds the 1MB send limit");
        const displayedQuery = window.DavePrompt.buildDisplayedPrompt(
            promptInput.value.trim(),
            attached.text,
            Boolean(supportFlag?.checked),
        );
        const query = displayedQuery || (state.pendingImages.length ? "[image]" : "");
        const conversation = currentConversation();
        const conversationId = conversation?.project_id === projectHomeProjectId
            ? state.sessionId
            : null;
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/context-preview`),
            {
                method: "POST",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({
                    query,
                    conversation_id: conversationId,
                    model: modelSelect.value || null,
                    max_tokens: 2048,
                }),
            },
        );
        if (!response.ok) throw new Error(await apiError(response));
        const data = await response.json();
        const budget = data.budget || {};
        const limits = budget.available_limits || {};
        const usage = budget.usage || {};
        const budgetLines = [
            `Model context window: ${(budget.model_context_window || 0).toLocaleString()} tokens`,
            `Project request budget: ${(budget.request_total || 0).toLocaleString()} tokens`,
            `Sequential caps after prior unused capacity: instructions ${Number(limits.project_instructions || 0).toLocaleString()}, BRAIN ${Number(limits.brain || 0).toLocaleString()}, files ${Number(limits.file_context || 0).toLocaleString()}, artifacts ${Number(limits.artifact_history || 0).toLocaleString()}`,
            `Included usage: instructions ${Number(usage.project_instructions || 0).toLocaleString()}, BRAIN ${Number(usage.brain || 0).toLocaleString()}, files ${Number(usage.file_context || 0).toLocaleString()}, artifacts ${Number(usage.artifact_history || 0).toLocaleString()}`,
        ];
        const messageLines = data.messages.map((message, index) => {
            const content = typeof message.content === "string"
                ? message.content
                : JSON.stringify(message.content, null, 2);
            return `[${index + 1}] ${String(message.role || "unknown").toUpperCase()}\n${content}`;
        });
        projectContextPreviewOutput.textContent = `${budgetLines.join("\n")}\n\n${messageLines.join("\n\n")}`;
        projectContextPreviewOutput.hidden = false;
        renderInspectorBudget(data);
        animateProjectContextPreview();
        projectContextPreviewStatus.textContent = `Preview assembled ${data.messages.length} messages. No model request was sent.`;
    } catch (error) {
        projectContextPreviewStatus.textContent = `Preview failed: ${error.message}`;
    } finally {
        previewProjectContextBtn.disabled = false;
    }
}

async function toggleActiveChatProject() {
    const conversation = currentConversation();
    if (!conversation || !state.sessionId) return;
    const nextProjectId = conversation.project_id === projectHomeProjectId
        ? null
        : projectHomeProjectId;
    projectAttachmentState.textContent = nextProjectId ? "Attaching active chat..." : "Detaching active chat...";
    try {
        const response = await fetch(
            routerEndpoint(`/conversations/${encodeURIComponent(state.sessionId)}/project`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({ project_id: nextProjectId })
            }
        );
        if (!response.ok) throw new Error(await apiError(response));
        const data = await response.json();
        conversation.project_id = data.project_id;
        conversation.system_prompt = data.system_prompt;
        renderProjectAttachmentState();
        showProjectRowOf(state.sessionId);
        renderConversationList();
        updateContextStrip();
    } catch (error) {
        projectAttachmentState.textContent = `Attachment change failed: ${error.message}`;
    }
}

// DLQ-36: the project the next chat starts in. With no chat open it is also the project the
// notepad and the Project chip show. Choosing one restores that project's last template, node and
// model, with Undo, as the sidebar menu did before it became a filter.
async function setWorkingProject(projectId) {
    const snapshot = captureControlSnapshot();
    clearUndoState();
    await flushProjectNotepadSave();
    selectedProjectId = projects.some((item) => item.project_id === projectId) ? projectId : "";
    localStorage.setItem("dave_project_id", selectedProjectId);
    if (!notepadPanel.hidden && !currentConversation()) {
        notepadLoadedProjectId = null;
        if (selectedProjectId) await loadProjectNotepad(selectedProjectId);
        else closeProjectNotepad();
    }
    state.restoredSelection = false;
    state.selectionFallback = false;
    const storedDefault = selectedProjectId
        ? anticipationRecord.preferences.projectDefaults[selectedProjectId]
        : null;
    if (storedDefault) {
        const storedTemplate = TEMPLATES[storedDefault.template] ? storedDefault.template : "general";
        let appliedStoredDefault = storedTemplate !== templateSelect.value;
        templateSelect.value = storedTemplate;
        if (
            storedDefault.nodeId
            && state.nodes.some((item) => item.id === storedDefault.nodeId)
            && state.nodeStatus[storedDefault.nodeId]?.status === "online"
        ) {
            state.selectedNode = storedDefault.nodeId;
            nodeSelect.value = storedDefault.nodeId;
            await loadModelsFromNode(storedDefault.modelId);
            appliedStoredDefault = true;
        } else if (storedDefault.nodeId) {
            state.selectionFallback = true;
        }
        if (appliedStoredDefault) {
            state.restoredSelection = true;
            exposeUndo(
                snapshot,
                state.selectionFallback
                    ? "Stored selection unavailable; using safe fallback · Undo available"
                    : "Using last selection · Undo available"
            );
        }
    }
    applyProjectSupportDefault();
    updateAnticipationPreferences();
    updateContextStrip();
}

// DLQ-36: "Open project" in the command palette. It lands on a new chat in that project with the
// list showing that project's chats.
async function openProjectWorkspace(projectId) {
    await flushProjectNotepadSave();
    state.sessionId = null;
    await setWorkingProject(projectId);
    setConvoProjectFilter(projectId);
    renderMessages();
    updateContextStrip();
}

function startProjectChat() {
    return leaveProjectHome("Discard and start chat", createProjectChat);
}

async function createProjectChat() {
    selectedProjectId = projectHomeProjectId;
    localStorage.setItem("dave_project_id", selectedProjectId);
    const conversationId = await createConversationFromTemplate(templateSelect?.value || "general");
    if (conversationId) {
        projectHomeDialog.close();
        updateContextStrip();
    }
}

// What the attached project's own budget leaves for its instructions, or null with no project.
function attachedInstructionLimit() {
    const projectId = currentConversation()?.project_id;
    const project = projectId && projects.find((item) => item.project_id === projectId);
    return project?.context_budget_tokens ? projectBudgetQuotas(project.context_budget_tokens).project_instructions : null;
}

function composeInstructionPreview() {
    if (instructionPreviewMode === "replace" && sessionInstructions.value.trim()) {
        return sessionInstructions.value.trim();
    }
    const parts = [globalInstructions.value.trim()];
    if (!projectInstructions.disabled && projectInstructions.value.trim()) {
        parts.push(`PROJECT INSTRUCTIONS\n${projectInstructions.value.trim()}`);
    }
    if (sessionInstructions.value.trim()) {
        parts.push(`SESSION OVERRIDE\n${sessionInstructions.value.trim()}`);
    }
    return parts.filter(Boolean).join("\n\n");
}

function updateInstructionCounts() {
    globalInstructionsCount.textContent = instructionBudgetStatus(globalInstructions.value).text;
    renderInstructionBudget(projectInstructions.value, attachedInstructionLimit(), projectInstructionsCount, projectInstructions);
    sessionInstructionsCount.textContent = instructionBudgetStatus(sessionInstructions.value).text;
    effectiveInstructions.value = composeInstructionPreview();
    effectiveInstructionsCount.textContent = instructionBudgetStatus(effectiveInstructions.value).text;
}

function populateInstructionDialog(data) {
    const layers = data.layers || {};
    instructionPreviewMode = data.mode || "layered";
    globalInstructions.value = layers.global_default?.content || "";
    projectInstructions.value = layers.project_instructions?.content || "";
    projectInstructions.disabled = !layers.project_instructions?.editable;
    instructionProjectName.textContent = data.project_name || "No project attached";
    sessionInstructions.value = layers.session_override?.content || "";
    effectiveInstructions.value = data.effective || "";
    if (state.conversations[data.conversation_id]) {
        state.conversations[data.conversation_id].system_prompt = data.effective || "";
        state.conversations[data.conversation_id].session_override = sessionInstructions.value;
    }
    updateInstructionCounts();
}

async function ensureActiveConversation() {
    if (state.sessionId && state.conversations[state.sessionId]) return state.sessionId;
    return createNewConversation();
}

async function openInstructionsDialog() {
    const conversationId = await ensureActiveConversation();
    if (!conversationId) {
        notifyConsole("Could not create a conversation for instruction editing.", { failure: true });
        return;
    }
    instructionsStatus.textContent = "Loading current instructions...";
    try {
        const response = await fetch(
            routerEndpoint(`/conversations/${encodeURIComponent(conversationId)}/instructions`),
            { headers: authHeaders() },
        );
        if (!response.ok) throw new Error(await response.text() || `HTTP ${response.status}`);
        const data = await response.json();
        populateInstructionDialog(data);
        instructionsStatus.textContent = data.mode === "replace"
            ? "Legacy snapshot mode is active. Saving or reverting switches this session to visible layered precedence."
            : "Edits apply to the next message without restarting DaveLLM.";
        instructionsDialog.showModal();
        requestAnimationFrame(() => sessionInstructions.focus());
    } catch (error) {
        console.error("Failed to load instructions:", error);
        instructionsStatus.textContent = `Could not load instructions: ${error.message}`;
        notifyConsole("Could not load active instructions.", { failure: true });
    }
}

async function saveInstructionLayers() {
    if (!state.sessionId) return;
    saveInstructionsBtn.disabled = true;
    instructionsStatus.textContent = "Saving and applying...";
    const payload = {
        global_default: globalInstructions.value,
        session_override: sessionInstructions.value,
    };
    if (!projectInstructions.disabled) {
        payload.project_instructions = projectInstructions.value;
    }
    try {
        const response = await fetch(
            routerEndpoint(`/conversations/${encodeURIComponent(state.sessionId)}/instructions`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify(payload),
            },
        );
        if (!response.ok) throw new Error(await apiError(response));
        const data = await response.json();
        await loadProjects();
        populateInstructionDialog(data);
        instructionsStatus.textContent = "Saved. These exact instructions apply to the next message.";
    } catch (error) {
        console.error("Failed to save instructions:", error);
        instructionsStatus.textContent = `Save failed: ${error.message}`;
    } finally {
        saveInstructionsBtn.disabled = false;
    }
}

async function revertSessionInstructions() {
    if (!state.sessionId) return;
    instructionsStatus.textContent = "Reverting session override...";
    try {
        const response = await fetch(
            routerEndpoint(`/conversations/${encodeURIComponent(state.sessionId)}/instructions/session`),
            { method: "DELETE", headers: authHeaders() },
        );
        if (!response.ok) throw new Error(await response.text() || `HTTP ${response.status}`);
        populateInstructionDialog(await response.json());
        instructionsStatus.textContent = "Session override reverted to inherited defaults.";
    } catch (error) {
        instructionsStatus.textContent = `Revert failed: ${error.message}`;
    }
}

async function resetGlobalInstructions() {
    instructionsStatus.textContent = "Restoring source-controlled global default...";
    try {
        const response = await fetch(routerEndpoint("/instructions/global"), {
            method: "DELETE",
            headers: authHeaders(),
        });
        if (!response.ok) throw new Error(await response.text() || `HTTP ${response.status}`);
        const data = await response.json();
        globalInstructions.value = data.content || "";
        updateInstructionCounts();
        instructionsStatus.textContent = instructionPreviewMode === "replace"
            ? "Global default restored. This legacy session keeps its exact snapshot until you save or revert it."
            : "Global default restored. It applies to the next message.";
    } catch (error) {
        instructionsStatus.textContent = `Global reset failed: ${error.message}`;
    }
}

function activeNotepadProjectId() {
    return (currentConversation() ? currentConversation().project_id : selectedProjectId) || "";
}

async function loadProjectNotepad(projectId) {
    // Fast project switches can return answers out of order. Only the newest
    // load for the project that is still active may fill the notepad, or a late
    // answer for A would replace B's notes and make autosave write them to A.
    const sequence = ++notepadLoadSequence;
    const stale = () => sequence !== notepadLoadSequence || activeNotepadProjectId() !== projectId;
    notepadLoading = true;
    notepadStatus.textContent = "Loading...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectId)}/notepad`),
            { headers: authHeaders() },
        );
        if (!response.ok) throw new Error(await response.text() || `HTTP ${response.status}`);
        const data = await response.json();
        if (stale()) return;
        notepadInput.value = data.content || "";
        notepadLoadedProjectId = projectId;
        const project = projects.find((item) => item.project_id === projectId);
        notepadProjectName.textContent = project?.name || "Current project";
        notepadStatus.textContent = data.updated_at ? "Saved" : "Ready. Autosaves as you type.";
    } catch (error) {
        if (stale()) return;
        console.error("Failed to load notepad:", error);
        notepadStatus.textContent = `Load failed: ${error.message}`;
    } finally {
        if (sequence === notepadLoadSequence) notepadLoading = false;
    }
}

async function openProjectNotepad() {
    const projectId = activeNotepadProjectId();
    if (!projectId) {
        notifyConsole("Choose a project for this chat first, with Project beside the message box.");
        setMobileTab("chat");
        document.getElementById("contextProjectBtn")?.focus();
        return false;
    }
    if (document.getElementById("inspectorPanel").hidden || inspectorTab !== "notepad") showInspector("notepad", true, false);
    notepadPanel.hidden = false;
    notepadToggle.setAttribute("aria-expanded", "true");
    if (notepadLoadedProjectId !== projectId) await loadProjectNotepad(projectId);
    notepadInput.focus();
    return true;
}

function closeProjectNotepad() {
    notepadPanel.hidden = true;
    notepadToggle.setAttribute("aria-expanded", "false");
    notepadToggle.focus();
}

async function saveProjectNotepad() {
    const projectId = notepadLoadedProjectId;
    if (!projectId) return;
    notepadStatus.textContent = "Saving...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectId)}/notepad`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({ content: notepadInput.value }),
            },
        );
        if (!response.ok) throw new Error(await response.text() || `HTTP ${response.status}`);
        const data = await response.json();
        const project = projects.find((item) => item.project_id === projectId);
        if (project) project.notepad = data.content;
        notepadStatus.textContent = "Saved";
    } catch (error) {
        console.error("Failed to save notepad:", error);
        notepadStatus.textContent = `Save failed: ${error.message}`;
    }
}

async function flushProjectNotepadSave() {
    if (!notepadSaveTimer) return;
    clearTimeout(notepadSaveTimer);
    notepadSaveTimer = null;
    await saveProjectNotepad();
}

function scheduleProjectNotepadSave() {
    if (notepadLoading || !notepadLoadedProjectId) return;
    notepadStatus.textContent = "Unsaved changes";
    clearTimeout(notepadSaveTimer);
    notepadSaveTimer = setTimeout(() => {
        notepadSaveTimer = null;
        saveProjectNotepad();
    }, 500);
}

async function appendSelectionToNotepad(messageElement) {
    const selection = window.getSelection();
    const selectedText = selection?.toString().trim() || "";
    const range = selection && selection.rangeCount ? selection.getRangeAt(0) : null;
    if (!selectedText || !range || !messageElement.contains(range.commonAncestorContainer)) {
        notifyConsole("Select text inside this message, then choose Add to notepad.");
        return;
    }
    if (!await openProjectNotepad()) return;
    const separator = notepadInput.value && !notepadInput.value.endsWith("\n") ? "\n" : "";
    notepadInput.value += `${separator}${selectedText}\n`;
    scheduleProjectNotepadSave();
    notepadInput.focus();
    notepadInput.setSelectionRange(notepadInput.value.length, notepadInput.value.length);
}

async function sendNotepadToChat() {
    const text = notepadInput.value.trim();
    if (!text) {
        notifyConsole("The project notepad is empty.");
        return;
    }
    promptInput.value = text;
    resizeComposer();
    persistSessionDraft();
    await sendMessage();
}

function rawMessageText(message) {
    if (typeof message.content === "string") return message.content;
    if (!Array.isArray(message.content)) return String(message.content || "");
    return message.content.map((part) => {
        if (part?.type === "text") return part.text || "";
        if (part?.type === "image_url") return "[image]";
        return "";
    }).filter(Boolean).join("\n\n");
}

async function copyRawMessage(message, button, statusElement) {
    const text = rawMessageText(message);
    try {
        if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(text);
        } else {
            const fallback = document.createElement("textarea");
            fallback.value = text;
            fallback.setAttribute("readonly", "");
            fallback.style.position = "fixed";
            fallback.style.opacity = "0";
            document.body.appendChild(fallback);
            fallback.select();
            const copied = document.execCommand("copy");
            fallback.remove();
            if (!copied) throw new Error("Clipboard unavailable");
        }
        const label = button.querySelector(".message-action-label") || button;
        const original = label.textContent;
        label.textContent = "Copied";
        button.setAttribute("aria-label", `${message.role} message copied`);
        statusElement.textContent = `${message.role} message copied`;
        setTimeout(() => {
            label.textContent = original;
            button.setAttribute("aria-label", `Copy ${message.role} message raw markdown`);
            statusElement.textContent = "";
        }, 2000);
    } catch (error) {
        console.error("Copy failed:", error);
        statusElement.textContent = "Copy failed";
    }
}

function transcriptionMessage(message) {
    if (/whisper|transcription (is )?(disabled|unavailable)/i.test(message)) {
        return "Transcription is not set up on this router. Type your message instead.";
    }
    return `Transcription error: ${message}`;
}

async function transcribeAudio() {
    if (!audioInput || !audioInput.files || !audioInput.files.length) {
        notifyConsole("Select an audio file to transcribe.");
        return;
    }
    const file = audioInput.files[0];
    const form = new FormData();
    form.append("file", file);
    if (transcribeBtn) transcribeBtn.disabled = true;
    if (audioStatus) audioStatus.textContent = "Transcribing...";
    try {
        const res = await fetch(routerEndpoint("/audio/transcribe"), {
            method: "POST",
            headers: authHeaders(),
            body: form
        });
        if (!res.ok) {
            throw new Error(await apiError(res));
        }
        const data = await res.json();
        const transcript = data.text || "";
        if (transcript) {
            promptInput.value = promptInput.value ? `${promptInput.value}\n${transcript}` : transcript;
            promptInput.focus();
            resizeComposer();
            persistSessionDraft();
            renderPredictions();
            if (audioStatus) audioStatus.textContent = "Transcript added to input.";
        } else {
            if (audioStatus) audioStatus.textContent = "No text returned from transcription.";
        }
    } catch (e) {
        if (audioStatus) audioStatus.textContent = transcriptionMessage(e.message);
    } finally {
        if (transcribeBtn) transcribeBtn.disabled = false;
        if (audioInput) audioInput.value = "";
    }
}

// ---------------------------------------------
// RENAME LOGIC (with backend sync)
// ---------------------------------------------
async function renameConversation(cid, element) {
    console.log("🔄 Starting rename for conversation:", cid);
    state.renaming = true;

    const convo = state.conversations[cid];
    if (!convo) {
        console.error("❌ Conversation not found:", cid);
        state.renaming = false;
        return;
    }

    const oldTitle = convo.title;

    const input = document.createElement("input");
    input.type = "text";
    input.value = oldTitle;
    input.className = "rename-input";
    input.setAttribute("aria-label", "Rename conversation");

    element.replaceChildren();
    element.appendChild(input);

    requestAnimationFrame(() => {
        input.focus();
        try { input.select(); } catch (e) {}
    });

    // Enter and the blur that follows it (or Escape then blur) must settle the rename once.
    let settled = false;

    const finalize = async () => {
        if (settled) return;
        settled = true;
        try {
            const newTitle = (input.value || "").trim() || oldTitle;
            
            if (newTitle === oldTitle) {
                console.log("📝 No change in title, skipping sync");
                return;
            }
            
            console.log(`💾 Saving title: "${newTitle}"`);
            convo.title = newTitle;
            
            // The router creates every conversation up front, including ones whose messages
            // have not been loaded yet, so the title is always saved there. Opening the chat
            // reloads it from the router, so an unsaved title would quietly revert.
            const syncSuccess = await syncRenameToBackend(cid, newTitle);
            if (!syncSuccess) {
                convo.title = oldTitle;
                notifyConsole("Rename failed: the router did not save the new name.", { failure: true });
            }
        } catch (err) {
            console.error("❌ Error during finalize:", err);
        } finally {
            state.renaming = false;
            renderConversationList();
            renderMessages();
        }
    };

    const cancel = () => {
        if (settled) return;
        settled = true;
        console.log("❌ Rename cancelled");
        state.renaming = false;
        renderConversationList();
    };

    const handleKeydown = async (e) => {
        if (e.isComposing) return;
        if (e.key === "Enter") {
            e.preventDefault();
            console.log("✅ Enter pressed, finalizing rename");
            await finalize();
        } else if (e.key === "Escape") {
            e.preventDefault();
            console.log("🚫 Escape pressed, cancelling rename");
            cancel();
        }
    };

    const handleBlur = async () => {
        console.log("👁️ Blur detected, finalizing rename");
        await new Promise(resolve => setTimeout(resolve, 50));
        await finalize();
    };

    input.addEventListener("keydown", handleKeydown);
    input.addEventListener("blur", handleBlur);
}

refreshNodesBtn.onclick = () => fetchNodes();
newConvoBtn.onclick = createNewConversation;
loadModelsBtn.onclick = () => loadModelsFromNode();
warmModelBtn.onclick = () => warmSelectedModel();
thinkingSelect.addEventListener("change", () => chooseSelectedThinking());

nodeSelect.addEventListener("change", (e) => {
    clearUndoState();
    state.selectedNode = e.target.value;
    state.restoredSelection = false;
    state.selectionFallback = false;
    if (state.selectedNode) {
        loadModelsFromNode().then(() => {
            updateAnticipationPreferences();
            updateContextStrip();
        });
    }
});

modelSelect.addEventListener("change", () => {
    clearUndoState();
    modelLoadState.textContent = "";
    renderModelCapabilities();
    state.restoredSelection = false;
    state.selectionFallback = false;
    updateImageSupportNotice();
    updateAnticipationPreferences();
    updateContextStrip();
    renderPredictions();
});

promptInput.addEventListener("keydown", (e) => {
    // Enter also accepts a word an input method is composing; that press never sends.
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        startToolRun();
    }
});
promptInput.addEventListener("input", () => {
    const command = promptInput.value.match(/^[/@]([^\s]*)$/);
    if (command && toolMode.value !== "chat" && Object.keys(availableTools).length) setToolPickerOpen(true, command[1]);
    previewTools();
    resizeComposer();
    persistSessionDraft();
    renderPredictions();
    schedulePromptSizeCheck();
});
supportFlag?.addEventListener("change", () => previewTools());
supportFlag?.addEventListener("change", () => schedulePromptSizeCheck());

if (themeToggle) {
    themeToggle.addEventListener("click", () => {
        const current = localStorage.getItem(THEME_STORAGE_KEY) || "light";
        const idx = THEMES.indexOf(current);
        const next = THEMES[(idx + 1) % THEMES.length] || "light";
        applyTheme(next);
    });
}

if (scrollBottomBtn && responseBox) {
    // Follow a streaming reply only while the reader stays at the bottom. Any upward scroll (wheel,
    // trackpad, touch, keys or scrollbar) stops following at once, before the next token can pull
    // the view back down; scrolling back to the bottom or the jump button resumes it.
    let lastResponseScrollTop = responseBox.scrollTop;
    let touchStartY = null;
    const stopFollowing = () => {
        state.autoScroll = false;
        updateScrollBottomButton();
    };
    scrollBottomBtn.addEventListener("click", () => {
        state.autoScroll = true;
        responseBox.scrollTo({ top: responseBox.scrollHeight, behavior: "smooth" });
    });
    responseBox.addEventListener("wheel", (event) => {
        if (event.deltaY < 0) stopFollowing();
    }, { passive: true });
    responseBox.addEventListener("touchstart", (event) => {
        touchStartY = event.touches[0]?.clientY ?? null;
    }, { passive: true });
    responseBox.addEventListener("touchmove", (event) => {
        const y = event.touches[0]?.clientY;
        if (touchStartY !== null && y > touchStartY) stopFollowing();
    }, { passive: true });
    responseBox.addEventListener("keydown", (event) => {
        if (["ArrowUp", "PageUp", "Home"].includes(event.key)) stopFollowing();
    });
    responseBox.addEventListener("scroll", () => {
        const top = responseBox.scrollTop;
        const distance = distanceFromBottom();
        if (top < lastResponseScrollTop && distance > FOLLOW_THRESHOLD_PX) state.autoScroll = false;
        else if (top > lastResponseScrollTop && distance <= FOLLOW_THRESHOLD_PX) state.autoScroll = true;
        lastResponseScrollTop = top;
        updateScrollBottomButton();
    });
}

// Opening the window on a chat whose reply finished unseen counts as reading it.
function markVisibleConversationRead() {
    if (!state.sessionId || !unreadConversations.has(state.sessionId) || !readerCanSee(state.sessionId)) return;
    markConversationRead(state.sessionId);
    renderConversationList();
}
window.addEventListener("focus", markVisibleConversationRead);
document.addEventListener("visibilitychange", markVisibleConversationRead);
window.addEventListener("focus", dropDeletedConversations);
document.addEventListener("visibilitychange", dropDeletedConversations);

if (convoSortSelect) {
    convoSortSelect.value = convoSort;
    convoSortSelect.addEventListener("change", () => {
        convoSort = CONVO_SORTS[convoSortSelect.value] ? convoSortSelect.value : "recent";
        storeSetting(CONVO_SORT_KEY, convoSort);
        renderConversationList();
    });
}

function applyConvoDensity(density) {
    convoDensity = density === "compact" ? "compact" : "detailed";
    storeSetting(CONVO_DENSITY_KEY, convoDensity);
    document.querySelectorAll("[data-convo-density]").forEach((button) => {
        button.setAttribute("aria-pressed", String(button.dataset.convoDensity === convoDensity));
    });
    renderConversationList();
}
document.querySelectorAll("[data-convo-density]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.convoDensity === convoDensity));
    button.addEventListener("click", () => applyConvoDensity(button.dataset.convoDensity));
});

if (createFromTemplateBtn) {
    createFromTemplateBtn.addEventListener("click", () => {
        const name = templateSelect ? templateSelect.value : "general";
        createConversationFromTemplate(name);
    });
}

if (templateSelect) {
    templateSelect.addEventListener("change", () => {
        clearUndoState();
        state.restoredSelection = false;
        state.selectionFallback = false;
        updateAnticipationPreferences();
        updateContextStrip();
        renderPredictions();
    });
}

if (projectSelect) {
    // DLQ-36: the menu above the chat list is a filter. It opens no chat, leaves the open one
    // alone and does not choose the project of the next chat.
    projectSelect.addEventListener("change", (event) => setConvoProjectFilter(event.target.value));
}

if (resyncBtn) {
    resyncBtn.addEventListener("click", resyncConversationInstructions);
}

if (editProjectBtn) {
    editProjectBtn.addEventListener("click", openProjectHomepage);
}

projectHomeClose.addEventListener("click", closeProjectHome);
keepProjectTextBtn.addEventListener("click", keepProjectText);
discardProjectTextBtn.addEventListener("click", discardProjectText);
chooseProjectFileBtn.addEventListener("click", () => projectFileInput.click());
chooseProjectFolderBtn.addEventListener("click", toggleProjectFolderPicker);
clearProjectFolderBtn.addEventListener("click", () => setProjectFolder(""));
projectFolderUpBtn.addEventListener("click", () => showProjectFolders(projectFolderShown.parent || ""));
useProjectFolderBtn.addEventListener("click", () => setProjectFolder(projectFolderShown.path));
cancelProjectFolderBtn.addEventListener("click", cancelProjectFolderPicker);
// Escape closes the picker first, and Project Home only on the next press.
projectFolderPicker.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.isComposing) return;
    event.preventDefault();
    cancelProjectFolderPicker();
});
projectHomeDialog.addEventListener("close", resetProjectHomeMotion);
projectHomeDialog.addEventListener("input", renderProjectBudget);
projectHomeDialog.querySelector(".project-home-rail").addEventListener("click", (event) => {
    const button = event.target.closest("[data-open-part]");
    if (button) showProjectPart(button.dataset.openPart);
});
// Escape is read as a key and not only as the dialog's cancel event: the browser closes a dialog on a
// second Escape without asking the page.
document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented || event.isComposing || !projectHomeDialog.open) return;
    event.preventDefault();
    closeProjectHome();
});
projectHomeDialog.addEventListener("cancel", (event) => {
    if (event.target !== projectHomeDialog) return;  // the file chooser sends one too
    event.preventDefault();
    closeProjectHome();
});

if (deleteProjectBtn) deleteProjectBtn.addEventListener("click", deleteProject);
downloadBackupBtn.addEventListener("click", downloadBackup);
restoreBackupBtn.addEventListener("click", () => backupFile.click());
backupFile.addEventListener("change", restoreBackup);
if (saveProjectInstructionsBtn) {
    saveProjectInstructionsBtn.addEventListener("click", saveProjectInstructions);
}

if (projectFileForm) {
    projectFileForm.addEventListener("submit", uploadProjectReference);
}

if (projectFileInput) {
    projectFileInput.addEventListener("change", () => {
        const file = projectFileInput.files?.[0];
        projectFilesStatus.textContent = documentWarning(file);
        chooseProjectFileBtn.querySelector("span").textContent = file?.name || "Choose a file";
    });
}

if (saveProjectBrainBtn) {
    saveProjectBrainBtn.addEventListener("click", saveProjectBrain);
}

if (compactProjectBrainBtn) {
    compactProjectBrainBtn.addEventListener("click", compactProjectBrain);
}

if (restoreProjectBrainBtn) {
    restoreProjectBrainBtn.addEventListener("click", restoreProjectBrain);
}

if (deleteProjectBrainBtn) {
    deleteProjectBrainBtn.addEventListener("click", deleteProjectBrain);
}

if (previewProjectContextBtn) {
    previewProjectContextBtn.addEventListener("click", previewProjectRequestContext);
}

if (attachProjectChatBtn) {
    attachProjectChatBtn.addEventListener("click", toggleActiveChatProject);
}

if (startProjectChatBtn) {
    startProjectChatBtn.addEventListener("click", startProjectChat);
}

if (instructionsBtn) {
    instructionsBtn.addEventListener("click", openInstructionsDialog);
}

if (instructionsClose) {
    instructionsClose.addEventListener("click", () => instructionsDialog.close());
}

[globalInstructions, projectInstructions, sessionInstructions].forEach((field) => {
    field?.addEventListener("input", () => {
        instructionPreviewMode = "layered";
        updateInstructionCounts();
    });
});

if (saveInstructionsBtn) {
    saveInstructionsBtn.addEventListener("click", saveInstructionLayers);
}

if (revertSessionInstructionsBtn) {
    revertSessionInstructionsBtn.addEventListener("click", revertSessionInstructions);
}

if (resetGlobalInstructionsBtn) {
    resetGlobalInstructionsBtn.addEventListener("click", resetGlobalInstructions);
}

if (notepadToggle) {
    notepadToggle.addEventListener("click", () => {
        if (notepadPanel.hidden) openProjectNotepad();
        else closeProjectNotepad();
    });
}

if (notepadClose) {
    notepadClose.addEventListener("click", closeProjectNotepad);
}

if (notepadInput) {
    notepadInput.addEventListener("input", scheduleProjectNotepadSave);
}

if (sendNotepadBtn) {
    sendNotepadBtn.addEventListener("click", sendNotepadToChat);
}

if (transcribeBtn) {
    transcribeBtn.addEventListener("click", transcribeAudio);
}

if (audioInput) {
    audioInput.addEventListener("change", () => {
        if (audioInput.files && audioInput.files.length) {
            audioStatus.textContent = "Audio selected for transcription.";
            maybePrefillForAttachment("audio");
        } else {
            audioStatus.textContent = "";
        }
        renderPredictions();
    });
}

if (supportFlag) {
    supportFlag.addEventListener("change", renderPredictions);
}

if (dictateBtn) {
    dictateBtn.addEventListener("click", toggleDictation);
}

if (credentialBtn) {
    credentialBtn.hidden = Boolean(window.__DAVE_DESKTOP__);
    credentialBtn.addEventListener("click", async () => {
        if (await requestBrowserCredential()) window.location.reload();
    });
}

if (resetSuggestionsBtn) {
    resetSuggestionsBtn.addEventListener("click", () => {
        localStorage.removeItem(ANTICIPATION_STORAGE_KEY);
        anticipationRecord = window.DaveAnticipation.createRecord();
        state.restoredSelection = false;
        state.selectionFallback = false;
        state.lastPredictionUndo = null;
        undoPredictionBtn?.classList.add("hidden");
        updateContextStrip();
        renderPredictions();
    });
}

if (undoPredictionBtn) {
    undoPredictionBtn.addEventListener("click", undoLastPrediction);
}

document.querySelectorAll("[data-context-target]").forEach((button) => {
    button.addEventListener("click", () => {
        const targetId = button.dataset.contextTarget;
        if (targetId === "projectSelect") openChatProjectPicker();
        else if (targetId === "templateSelect") document.getElementById("templateDialog").showModal();
        else document.getElementById("runtimeDialog").showModal();
    });
});

if (attachToolsToggle && attachmentTools) {
    attachToolsToggle.addEventListener("click", () => {
        const expanded = attachToolsToggle.getAttribute("aria-expanded") === "true";
        attachToolsToggle.setAttribute("aria-expanded", expanded ? "false" : "true");
        attachmentTools.classList.toggle("mobile-tools-open", !expanded);
    });
}

// Add search UI dynamically into convo panel
function renderSearchBox() {
    const panel = document.querySelector(".panel.conversations");
    if (!panel) return;
    const existing = document.getElementById("globalSearchBox");
    if (existing) return;
    const box = document.createElement("div");
    box.id = "globalSearchBox";
    box.style.display = "flex";
    box.style.gap = "6px";
    box.style.marginBottom = "8px";
    const input = document.createElement("input");
    input.type = "text";
    input.placeholder = "Search all conversations...";
    input.setAttribute("aria-label", "Search all conversations");
    input.style.flex = "1";
    const btn = document.createElement("button");
    btn.className = "icon-btn";
    setLucideIcon(btn, "search");
    btn.title = "Search";
    btn.setAttribute("aria-label", "Search conversations");
    const results = document.createElement("div");
    results.id = "searchResults";
    results.style.maxHeight = "200px";
    results.style.overflowY = "auto";
    results.style.fontSize = "12px";
    const runSearch = async () => {
        const q = input.value.trim();
        if (!q) return;
        results.textContent = "Searching...";
        try {
            // Search terms go in the body: URLs reach the router's access log.
            const res = await fetch(routerEndpoint("/search"), {
                method: "POST",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({ query: q })
            });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            results.replaceChildren();
            data.forEach(item => {
                const div = document.createElement("button");
                div.type = "button";
                div.className = "search-result";
                div.style.padding = "4px";
                div.style.borderBottom = "1px solid var(--border)";
                const title = document.createElement("strong");
                title.textContent = item.title || item.conversation_id;
                const lineBreak = document.createElement("br");
                const role = document.createElement("em");
                role.textContent = item.role;
                const preview = document.createTextNode(`: ${String(item.content || "").slice(0, 120)}...`);
                div.appendChild(title);
                div.appendChild(lineBreak);
                div.appendChild(role);
                div.appendChild(preview);
                div.addEventListener("click", async () => {
                    await switchConversation(item.conversation_id);
                });
                results.appendChild(div);
            });
            if (data.length === 0) {
                results.textContent = "No results";
            }
        } catch (e) {
            console.error("Search failed:", e);
            results.textContent = "Search failed";
        }
    };
    btn.onclick = runSearch;
    // DLQ-36: this box is the one place to search, so Enter runs it as the button does.
    input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.isComposing) return;
        event.preventDefault();
        runSearch();
    });
    box.appendChild(input);
    box.appendChild(btn);
    // Insert after header if present
    const header = panel.querySelector(".panel-header");
    if (header && header.nextSibling) {
        panel.insertBefore(box, header.nextSibling);
        panel.insertBefore(results, box.nextSibling);
    } else {
        panel.insertBefore(results, panel.firstChild);
        panel.insertBefore(box, panel.firstChild);
    }
}

// DLQ-36: search has one home, the box above the chat list. The command palette lands here.
function focusConversationSearch() {
    showHistory(true);
    renderSearchBox();
    document.querySelector("#globalSearchBox input")?.focus();
}

// ---------------------------------------------
// INITIALIZATION
// ---------------------------------------------
async function init() {
    console.log("🚀 Initializing DaveLLM UI...");
    initTheme();
    initConsoleShell();
    initNotifications();
    const nodeAutoToggle = document.getElementById("nodeAutoToggle");
    if (nodeAutoToggle) {
        nodeAutoToggle.checked = nodeAutoEnabled();
        nodeAutoToggle.addEventListener("change", () => setNodeAuto(nodeAutoToggle.checked));
    }
    renderMessages();
    initVisualViewport();
    anticipationRecord = readAnticipationRecord();
    if (!window.__DAVE_DESKTOP__ && !apiKey && !(await requestBrowserCredential())) {
        notifyConsole("A session API key is required to load DaveLLM.", { failure: true });
        return;
    }
    fetch(routerEndpoint("/tools"), { headers: authHeaders() })
        .then(async (response) => {
            if (!response.ok) throw new Error("Tools unavailable");
            availableTools = (await response.json()).tools || {};
            toolMode.classList.toggle("hidden", !Object.keys(availableTools).length);
            renderToolPicker();
            renderSelectedTools();
        })
        .catch(() => { toolPickerToggle.classList.add("hidden"); });
    initDictation();
    renderSearchBox();
    await loadProjects();

    let restoredAnything = false;
    const preferredProjectId = anticipationRecord.preferences.lastProjectId || selectedProjectId;
    if (preferredProjectId && projects.some((item) => item.project_id === preferredProjectId)) {
        selectedProjectId = preferredProjectId;
        restoredAnything = true;
    } else if (preferredProjectId) {
        selectedProjectId = "";
        state.selectionFallback = true;
    }

    const startupProjectDefault = selectedProjectId
        ? anticipationRecord.preferences.projectDefaults[selectedProjectId]
        : null;
    const preferredTemplate = startupProjectDefault?.template || anticipationRecord.preferences.lastTemplate;
    if (TEMPLATES[preferredTemplate]) {
        templateSelect.value = preferredTemplate;
        restoredAnything = restoredAnything || preferredTemplate !== "general";
    }

    purgeLegacyContentStorage();
    purgeRetiredSettings();
    await loadConversationsFromBackend();

    const lastSessionId = localStorage.getItem(LAST_SESSION_KEY);
    state.lastSessionId = lastSessionId && state.conversations[lastSessionId] ? lastSessionId : null;
    state.sessionId = null;

    const preferredNodeId = startupProjectDefault?.nodeId || anticipationRecord.preferences.lastNodeId;
    if (preferredNodeId) state.selectedNode = preferredNodeId;
    await fetchNodes();

    if (preferredNodeId) {
        const configured = state.nodes.some((item) => item.id === preferredNodeId);
        const healthy = state.nodeStatus[preferredNodeId]?.status === "online";
        if (!configured || !healthy) {
            const safeNode = state.nodes.find((item) => state.nodeStatus[item.id]?.status === "online") || state.nodes[0];
            state.selectedNode = safeNode?.id || null;
            nodeSelect.value = state.selectedNode || "";
            state.selectionFallback = true;
        } else {
            restoredAnything = true;
        }
    }

    if (state.selectedNode) {
        const preferredModelId = startupProjectDefault?.nodeId === state.selectedNode
            ? startupProjectDefault.modelId
            : (anticipationRecord.preferences.lastModelByNode[state.selectedNode] || null);
        await loadModelsFromNode(preferredModelId);
        restoredAnything = restoredAnything || Boolean(preferredModelId && state.modelMeta[preferredModelId]);
    }

    const draft = sessionStorage.getItem(DRAFT_SESSION_KEY);
    if (draft && !promptInput.value) {
        promptInput.value = draft;
        resizeComposer();
    }
    applyProjectSupportDefault();
    state.restoredSelection = restoredAnything;
    if (restoredAnything) {
        exposeUndo({
            sessionId: null,
            projectId: "",
            template: "general",
            nodeId: state.nodes[0]?.id || null,
            modelId: Object.keys(state.modelMeta)[0] || null,
            supportMode: false,
            composer: promptInput.value
        }, state.selectionFallback
            ? "Stored selection unavailable; using safe fallback · Undo available"
            : "Using last selection · Undo available");
    }
    renderConversationList();
    renderMessages();
    updateContextStrip();
    renderPredictions();
    updateConsoleContext();

    console.log("✅ DaveLLM UI ready");
}

// DLQ-18: the rest of the app loads in later classic scripts (runtime picker, composer, run ledger, image
// dialog), so start once the document and every script have been parsed.
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
else init();
function complexityScoreClient(text = "") {
    const t = text || "";
    let score = 0;
    if (t.includes("```") || (t.includes("{") && t.includes("}"))) score += 0.3;
    if ((t.match(/\?/g) || []).length >= 2) score += 0.2;
    if (t.length > 800) score += 0.2;
    return Math.min(1, score);
}
