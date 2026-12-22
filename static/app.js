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
    modelMeta: {},          // Map of modelId -> { vision: bool }
    nodeStatus: {},         // Map of nodeId -> online/offline/unknown
    autoScroll: true,       // Control autoscroll behavior
    lastSessionId: null,
    lastPredictionUndo: null,
    restoredSelection: false,
    selectionFallback: false,
    stats: {
        decisions: [],
        totalTokens: 0,
        totalMessages: 0
    }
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
const LAST_SESSION_KEY = "dave_last_session";
const API_KEY_SESSION_KEY = "dave_api_key_session";
const THEME_STORAGE_KEY = "dave_theme";
const ANTICIPATION_STORAGE_KEY = "davellm_anticipation_v1";
const DRAFT_SESSION_KEY = "davellm_draft_session";
const THEMES = ["light", "dark"];

// Browser credentials live only for the current tab session. Electron injects
// the header in the main process and never exposes the key to this renderer.
let apiKey = sessionStorage.getItem(API_KEY_SESSION_KEY) || "";
let routingPrefs = {
    max_cost: parseFloat(localStorage.getItem("dave_route_max_cost") || "0.01"),
    min_quality: parseFloat(localStorage.getItem("dave_route_min_quality") || "0.85")
};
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
    input.value = "";
    const decision = await chooseDialog(dialog);
    const entered = input.value.trim();
    input.value = "";
    if (decision !== "save" || !entered) return false;
    apiKey = entered;
    sessionStorage.setItem(API_KEY_SESSION_KEY, apiKey);
    return true;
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

function initRoutingControls() {
    if (routeCostInput) {
        routeCostInput.value = routingPrefs.max_cost;
        routeCostInput.addEventListener("input", (e) => {
            routingPrefs.max_cost = parseFloat(e.target.value) || 0.01;
            localStorage.setItem("dave_route_max_cost", routingPrefs.max_cost);
        });
    }
    if (routeQualityInput) {
        routeQualityInput.value = routingPrefs.min_quality;
        routeQualityInput.addEventListener("input", (e) => {
            routingPrefs.min_quality = parseFloat(e.target.value) || 0.85;
            localStorage.setItem("dave_route_min_quality", routingPrefs.min_quality);
        });
    }
}

function loadStats() {
    const savedStats = localStorage.getItem("dave_routing_stats");
    if (savedStats) {
        try {
            state.stats = JSON.parse(savedStats);
        } catch (e) {
            console.warn("Failed to parse saved stats", e);
        }
    }
}

function persistStats() {
    try {
        localStorage.setItem("dave_routing_stats", JSON.stringify(state.stats));
    } catch (e) {
        console.warn("Failed to persist stats", e);
    }
}

function updateStatsDisplay() {
    if (!statDecisions) return;
    const dCount = state.stats.decisions.length;
    const avgTokens = state.stats.totalMessages ? (state.stats.totalTokens / state.stats.totalMessages) : 0;
    const avgConf = dCount
        ? (state.stats.decisions.reduce((sum, d) => sum + (d.confidence || 0), 0) / dCount)
        : null;

    statDecisions.textContent = dCount;
    statTokens.textContent = Math.round(state.stats.totalTokens);
    statTokensPerMsg.textContent = avgTokens.toFixed(1);
    statConfidence.textContent = avgConf !== null ? `${Math.round(avgConf * 100)}%` : "–";
    const last = state.stats.decisions[dCount - 1];
    statLastRoute.textContent = last ? `${last.model_id} (${Math.round((last.confidence || 0) * 100)}%)` : "–";
    persistStats();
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

function sendFeedback(score, content, modelId) {
    const fbModel = modelId || modelSelect.value || state.selectedNode || "unknown";
    try {
        fetch(routerEndpoint("/feedback"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({
                model_id: fbModel,
                score,
                response: content.slice(0, 500),
                complexity: complexityScoreClient(content || "")
            })
        }).catch(() => {});
    } catch (e) {}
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
if (["chat", "auto", "custom"].includes(savedToolMode)) toolMode.value = savedToolMode;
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
const imageInput = document.getElementById("imageInput");
const imageStatus = document.getElementById("imageStatus");
const generateImageBtn = document.getElementById("generateImageBtn");
const themeToggle = document.getElementById("themeToggle");
const routeCostInput = document.getElementById("routeCost");
const routeQualityInput = document.getElementById("routeQuality");
const routeStatus = document.getElementById("routeStatus");
const statDecisions = document.getElementById("statDecisions");
const statTokens = document.getElementById("statTokens");
const statTokensPerMsg = document.getElementById("statTokensPerMsg");
const statConfidence = document.getElementById("statConfidence");
const statLastRoute = document.getElementById("statLastRoute");
const scrollBottomBtn = document.getElementById("scrollBottomBtn");
const convoSortSelect = document.getElementById("convoSort");
const monitorBadge = document.getElementById("monitorBadge");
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
const hfUrlInput = document.getElementById("hfUrlInput");
const hfDestInput = document.getElementById("hfDestInput");
const hfDownloadBtn = document.getElementById("hfDownloadBtn");
const hfStatus = document.getElementById("hfStatus");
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
const topbarStatusDot = document.getElementById("topbarStatusDot");
const topbarNodeValue = document.getElementById("topbarNodeValue");
const topbarStatusValue = document.getElementById("topbarStatusValue");
const topbarModelValue = document.getElementById("topbarModelValue");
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
const projectContextBudget = document.getElementById("projectContextBudget");
const contextBudgetMeter = document.getElementById("contextBudgetMeter");
const projectHomeInstructions = document.getElementById("projectHomeInstructions");
const projectHomeInstructionsCount = document.getElementById("projectHomeInstructionsCount");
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
    if (contextTemplateValue) contextTemplateValue.textContent = TEMPLATE_LABELS[templateSelect?.value] || "General";
    if (contextNodeValue) contextNodeValue.textContent = node?.name || "None";
    if (contextModelValue) contextModelValue.textContent = modelSelect?.value || "None";
    if (topbarNodeValue) topbarNodeValue.textContent = node?.name || "No node";
    if (topbarStatusValue) topbarStatusValue.textContent = statusLabel;
    if (topbarModelValue) topbarModelValue.textContent = modelSelect?.value || "No model";
    if (topbarStatusDot) {
        topbarStatusDot.className = `topbar-status-dot status-${nodeStatus}`;
    }
    if (contextModelMarker) {
        contextModelMarker.classList.toggle("hidden", !state.restoredSelection || state.selectionFallback);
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

    const previousProjectId = selectedProjectId;
    selectedProjectId = projects.some((item) => item.project_id === snapshot.projectId) ? snapshot.projectId : "";
    if (projectSelect) projectSelect.value = selectedProjectId;
    localStorage.setItem("dave_project_id", selectedProjectId);
    if (previousProjectId !== selectedProjectId) await loadConversationsFromBackend();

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

function normalizeModelMeta(model) {
    if (!model) return null;

    const id = typeof model === "string" ? model : (model.id || model.model || model.name);
    if (!id) return null;

    // The router read the node's own capabilities list (Ollama /api/show), so it
    // decides both ways: a vision model with a plain name is vision-capable, and a
    // text-only model whose alias looks like vision stays text-only.
    if (typeof model === "object" && model.capabilities_source === "ollama") {
        return { id, vision: Boolean(model.vision), capabilitiesSource: "ollama" };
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

    return { id, vision, capabilitiesSource: "name" };
}

function getSelectedModelMeta() {
    const id = modelSelect.value;
    return state.modelMeta[id] || null;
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
        imageStatus.textContent = "Model is text-only";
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
        if (projectSelect) {
            replaceSelectOptions(projectSelect, "All Projects");
            projects.forEach(p => {
                const opt = document.createElement("option");
                opt.value = p.project_id;
                opt.textContent = p.name;
                if (selectedProjectId && selectedProjectId === p.project_id) {
                    opt.selected = true;
                }
                projectSelect.appendChild(opt);
            });
            const newOpt = document.createElement("option");
            newOpt.value = "__create__";
            newOpt.textContent = "New project…";
            projectSelect.appendChild(newOpt);
        }
    } catch (e) {
        console.error("Failed to load projects:", e);
    }
}

async function createProjectFlow() {
    const dialog = document.getElementById("newProjectDialog");
    const form = dialog.querySelector("form");
    form.reset();
    if (await chooseDialog(dialog) !== "create") return;
    const fields = new FormData(form);
    const name = String(fields.get("name") || "").trim();
    if (!name) return;
    const systemPrompt = String(fields.get("instructions") || "");
    const description = String(fields.get("description") || "");
    const preferredModel = modelSelect?.value || "";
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
        notifyConsole("Could not create project");
    }
}

function purgeLegacyContentStorage() {
    try {
        LEGACY_CONTENT_STORAGE_KEYS.forEach((key) => localStorage.removeItem(key));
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
        setDictationStatus(`Transcription error: ${e.message}`);
    } finally {
        mediaChunks = [];
    }
}

async function downloadModelFromHF() {
    if (!hfUrlInput || !hfStatus) return;
    const url = (hfUrlInput.value || "").trim();
    if (!url) {
        hfStatus.textContent = "Enter a Hugging Face URL.";
        return;
    }
    let dest = hfDestInput ? (hfDestInput.value || "").trim() : "";
    if (!dest) {
        try {
            const file = url.split("/").pop();
            if (file) {
                dest = `models/${file}`;
                if (hfDestInput) hfDestInput.value = dest;
            }
        } catch (e) {
            dest = "";
        }
    }
    hfStatus.textContent = "Starting download…";
    if (hfDownloadBtn) hfDownloadBtn.disabled = true;
    try {
        const res = await fetch(routerEndpoint("/models/download"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ url, dest_path: dest || undefined })
        });
        if (!res.ok) {
            const msg = await res.text();
            throw new Error(msg || `HTTP ${res.status}`);
        }
        const data = await res.json();
        hfStatus.textContent = `Saved to ${data.saved_to} (${Math.round(data.size_bytes / 1024 / 1024)} MB)`;
    } catch (e) {
        hfStatus.textContent = `Download failed: ${e.message}`;
    } finally {
        if (hfDownloadBtn) hfDownloadBtn.disabled = false;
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
            if (selectedProjectId && c.project_id !== selectedProjectId) return;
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
            messages: data.messages || [],
            toolActivity: data.tool_activity || {},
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
        notifyConsole(`Export failed: ${error.message}`);
    }
}

// ---------------------------------------------
// CONVERSATION LIST UI
// ---------------------------------------------
// Sort, density and unread marks are per-viewer conveniences in this browser. Unread holds
// conversation IDs only, never message content.
const CONVO_SORT_KEY = "dave_convo_sort";
const CONVO_DENSITY_KEY = "dave_convo_density";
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
const unreadConversations = new Set((() => {
    try {
        const saved = JSON.parse(localStorage.getItem(UNREAD_CONVOS_KEY) || "[]");
        return Array.isArray(saved) ? saved.filter((id) => typeof id === "string") : [];
    } catch (_) { return []; }
})());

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
    const items = Object.entries(state.conversations);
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

function renderConversationList() {
    if (state.renaming) {
        console.log("⏸️ Skipping render during rename");
        return;
    }

    convoList.replaceChildren();
    convoList.classList.toggle("compact", convoDensity === "compact");

    const sorted = getSortedConversations();
    const grouped = CONVO_SORTS[convoSort]?.grouped;

    let previousBand = null;
    sorted.forEach(([cid, convo]) => {
        const age = conversationAge(convo);
        const unread = unreadConversations.has(cid);
        const writing = state.streaming && state.streamingConversationId === cid;
        if (grouped && age.band !== previousBand) {
            const heading = uiElement("h3", `age-heading age-${age.band}`, age.label);
            convoList.appendChild(heading);
            previousBand = age.band;
        }
        const div = document.createElement("div");
        div.className = `convo-item age-${age.band}`;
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
        renameBtn.setAttribute("aria-label", `Rename ${convo.title}`);
        renameBtn.onclick = (e) => {
            e.stopPropagation();
            if (state.renaming) return;
            renameConversation(cid, div);
        };
        actionsDiv.appendChild(renameBtn);

        const clearBtn = document.createElement("button");
        clearBtn.className = "action-icon";
        setLucideIcon(clearBtn, "trash-2");
        clearBtn.title = "Clear messages";
        clearBtn.setAttribute("aria-label", `Clear messages in ${convo.title}`);
        clearBtn.onclick = (e) => {
            e.stopPropagation();
            clearConversation(cid);
        };
        actionsDiv.appendChild(clearBtn);

        const deleteBtn = document.createElement("button");
        deleteBtn.className = "action-icon";
        setLucideIcon(deleteBtn, "x");
        deleteBtn.title = "Delete conversation";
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

        convoList.appendChild(div);
    });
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
            await deleteConversationFromBackend(cid);
            delete state.conversations[cid];

            if (state.sessionId === cid) {
                const remaining = Object.keys(state.conversations);
                if (remaining.length > 0) {
                    await switchConversation(remaining[0]);
                } else {
                    await createNewConversation();
                }
            }

            renderConversationList();
        } catch (err) {
            console.error("Failed to delete conversation:", err);
            notifyConsole("Failed to delete conversation");
            element.style.opacity = "1";
        }
    }, 300);
}

async function clearConversation(cid) {
    if (!confirm(`Clear all messages from "${state.conversations[cid].title}"? This cannot be undone.`)) {
        return;
    }

    console.log(`🧹 Clearing conversation ${cid}`);

    try {
        await clearConversationOnBackend(cid);
        const convo = state.conversations[cid];
        convo.messages = [];
        convo.toolActivity = {};
        for (const key of inlineRuns.keys()) if (JSON.parse(key)[0] === cid) inlineRuns.delete(key);
        renderMessages();
    } catch (err) {
        console.error("Failed to clear conversation:", err);
        notifyConsole("Failed to clear conversation");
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

async function resyncConversationInstructions() {
    if (!state.sessionId) return;
    const cid = state.sessionId;
    const targetProject = selectedProjectId || (state.conversations[cid]?.project_id);
    if (!targetProject) {
        notifyConsole("Select a project before resyncing instructions.");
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
        notifyConsole("Project instructions resynced for this conversation.");
    } catch (e) {
        console.error("Failed to resync project instructions:", e);
        notifyConsole("Failed to resync project instructions");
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
    const targets = projectHomeDialog.querySelectorAll(
        ".project-home-header, .project-home-toolbar, .context-budget-panel, .project-component, .project-context-preview, .project-home-ambient span",
    );
    projectHomeMotion.add("(prefers-reduced-motion: no-preference)", () => {
        const timeline = window.gsap.timeline({
            defaults: { ease: "power3.out" },
        });
        timeline
            .fromTo(
                projectHomeDialog.querySelectorAll(".project-home-ambient span"),
                { autoAlpha: 0, scale: 0.72 },
                { autoAlpha: 0.28, scale: 1, duration: 0.9, stagger: 0.1 },
                0,
            )
            .fromTo(
                projectHomeDialog.querySelector(".project-home-header"),
                { autoAlpha: 0, y: -14 },
                { autoAlpha: 1, y: 0, duration: 0.34 },
                0.03,
            )
            .fromTo(
                projectHomeDialog.querySelectorAll(".project-home-toolbar, .context-budget-panel"),
                { autoAlpha: 0, y: 12 },
                { autoAlpha: 1, y: 0, duration: 0.38, stagger: 0.06 },
                0.12,
            )
            .fromTo(
                projectHomeDialog.querySelectorAll(".project-component"),
                { autoAlpha: 0, y: 22, scale: 0.985 },
                {
                    autoAlpha: 1,
                    y: 0,
                    scale: 1,
                    duration: 0.46,
                    stagger: 0.065,
                    clearProps: "transform,opacity,visibility",
                },
                0.2,
            )
            .fromTo(
                projectHomeDialog.querySelectorAll(".component-number"),
                { autoAlpha: 0, scale: 0.65, rotation: -16 },
                {
                    autoAlpha: 1,
                    scale: 1,
                    rotation: 0,
                    duration: 0.3,
                    stagger: 0.055,
                    ease: "back.out(1.45)",
                    clearProps: "transform,opacity,visibility",
                },
                0.28,
            )
            .fromTo(
                projectHomeDialog.querySelectorAll(".budget-segment"),
                { autoAlpha: 0, scaleX: 0.15, transformOrigin: "left center" },
                {
                    autoAlpha: 1,
                    scaleX: 1,
                    duration: 0.34,
                    stagger: 0.045,
                    clearProps: "transform,opacity,visibility",
                },
                0.3,
            )
            .fromTo(
                projectHomeDialog.querySelector(".project-context-preview"),
                { autoAlpha: 0, y: 10 },
                {
                    autoAlpha: 1,
                    y: 0,
                    duration: 0.3,
                    clearProps: "transform,opacity,visibility",
                },
                0.46,
            );
        return () => timeline.kill();
    });
    projectHomeMotion.add("(prefers-reduced-motion: reduce)", () => {
        window.gsap.set(targets, { clearProps: "all" });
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
    const segments = [
        ["Instructions", "project_instructions", 25],
        ["BRAIN", "brain", 25],
        ["Files", "file_context", 30],
        ["Artifacts", "artifact_history", 20]
    ];
    contextBudgetMeter.replaceChildren();
    segments.forEach(([label, key, percentage]) => {
        const segment = document.createElement("div");
        segment.className = "budget-segment";
        segment.style.flexBasis = `${percentage}%`;
        segment.textContent = `${label} ${percentage}%\n${usage[key].toLocaleString()} / ${quotas[key].toLocaleString()}`;
        segment.title = `${label}: ${usage[key].toLocaleString()} used of ${quotas[key].toLocaleString()} tokens`;
        contextBudgetMeter.appendChild(segment);
    });
    const instructionTokens = estimateInstructionTokens(projectHomeInstructions.value);
    projectHomeInstructionsCount.textContent = `${instructionTokens.toLocaleString()} of ${quotas.project_instructions.toLocaleString()} tokens`;
    projectHomeInstructionsCount.classList.toggle("over-budget", instructionTokens > quotas.project_instructions);
    brainThreshold.max = quotas.brain + Math.max(0, quotas.project_instructions - instructionTokens);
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
    projectContextBudget.value = data.context_budget.total;
    projectOutputDirectory.value = data.project.output_directory || "";
    projectHomeInstructions.value = data.components.project_instructions.content || "";
    renderProjectBudget();
    renderProjectAttachmentState();
    renderProjectFiles(data.components.file_context_uploads || []);
    renderProjectArtifacts(data.components.artifact_history || []);
    const brain = data.components.brain;
    const brainDeleted = Boolean(brain.deleted_at);
    brainPinned.value = brainDeleted ? "" : (brain.pinned_text || "");
    brainActive.value = brainDeleted ? "" : (brain.active_text || "");
    brainRecent.value = brainDeleted ? "" : (brain.recent_text || "");
    brainThreshold.value = brain.compact_threshold;
    [brainPinned, brainActive, brainRecent, brainThreshold].forEach((field) => {
        field.disabled = brainDeleted;
    });
    saveProjectBrainBtn.disabled = brainDeleted;
    compactProjectBrainBtn.disabled = brainDeleted;
    deleteProjectBrainBtn.disabled = brainDeleted;
    brainRevision.textContent = `Revision ${brain.revision} · ${brain.token_count.toLocaleString()} tokens`;
    projectBrainStatus.textContent = brainDeleted
        ? "Soft deleted. Restore a prior revision to reactivate it."
        : (brain.should_compact ? "Compaction threshold reached." : "Ready");
    loadBrainRevisions();
}

async function refreshProjectHomepage(message = "") {
    if (!projectHomeProjectId) return;
    if (message) projectHomeStatus.textContent = message;
    const response = await fetch(
        routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/homepage`),
        { headers: authHeaders() }
    );
    if (!response.ok) throw new Error(await apiError(response));
    populateProjectHomepage(await response.json());
}

async function openProjectHomepage() {
    if (!selectedProjectId) {
        notifyConsole("Select a project before opening its homepage.");
        projectSelect?.focus();
        return;
    }
    projectHomeProjectId = selectedProjectId;
    projectHomeStatus.textContent = "Loading project context...";
    if (!projectHomeDialog.open) projectHomeDialog.showModal();
    try {
        await refreshProjectHomepage();
        projectHomeStatus.textContent = "All four project components are loaded.";
        animateProjectHomepageIn();
        requestAnimationFrame(() => projectHomeInstructions.focus());
    } catch (error) {
        console.error("Failed to load Project Homepage:", error);
        projectHomeStatus.textContent = `Load failed: ${error.message}`;
    }
}

async function saveProjectInstructions() {
    if (!projectHomeProjectId) return;
    saveProjectInstructionsBtn.disabled = true;
    projectHomeStatus.textContent = "Saving project settings...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}`),
            {
                method: "PUT",
                headers: authHeaders({ "Content-Type": "application/json" }),
                body: JSON.stringify({
                    output_directory: projectOutputDirectory.value.trim(),
                    system_prompt: projectHomeInstructions.value,
                    context_budget_tokens: Number.parseInt(projectContextBudget.value, 10)
                })
            }
        );
        if (!response.ok) throw new Error(await apiError(response));
        await loadProjects();
        await refreshProjectHomepage();
        projectHomeStatus.textContent = "Project settings saved. New tool runs use the saved output folder.";
    } catch (error) {
        projectHomeStatus.textContent = `Save failed: ${error.message}`;
    } finally {
        saveProjectInstructionsBtn.disabled = false;
    }
}

async function uploadProjectReference(event) {
    event.preventDefault();
    const file = projectFileInput.files?.[0];
    if (!file || !projectHomeProjectId) {
        projectFilesStatus.textContent = "Choose a reference first.";
        return;
    }
    projectFilesStatus.textContent = `Uploading ${file.name}...`;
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
        const label = projectFileForm.querySelector(".project-file-drop span");
        if (label) label.textContent = "Choose a local reference";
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
                    expected_revision: projectHomeData.components.brain.revision
                })
            }
        );
        if (!response.ok) throw new Error(await apiError(response));
        const brain = await response.json();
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

async function compactProjectBrain() {
    compactProjectBrainBtn.disabled = true;
    projectBrainStatus.textContent = "Creating a recoverable compaction revision...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain/compact`),
            { method: "POST", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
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
    if (!revision || !confirm(`Restore BRAIN revision ${revision}? The current revision remains recoverable.`)) return;
    projectBrainStatus.textContent = `Restoring revision ${revision}...`;
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain/revisions/${revision}/restore`),
            { method: "POST", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
        await refreshProjectHomepage();
        projectBrainStatus.textContent = `Revision ${revision} restored as a new revision.`;
    } catch (error) {
        projectBrainStatus.textContent = `Restore failed: ${error.message}`;
    }
}

async function deleteProjectBrain() {
    if (!confirm("Soft delete active BRAIN content? Every revision remains available for restore.")) return;
    projectBrainStatus.textContent = "Soft deleting BRAIN...";
    try {
        const response = await fetch(
            routerEndpoint(`/projects/${encodeURIComponent(projectHomeProjectId)}/brain`),
            { method: "DELETE", headers: authHeaders() }
        );
        if (!response.ok) throw new Error(await apiError(response));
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
        let attachedFileText = "";
        const inlineFile = fileInput?.files?.[0];
        if (inlineFile) {
            if (inlineFile.size > 1024 * 1024) {
                throw new Error("Inline composer file exceeds the 1MB send limit");
            }
            attachedFileText = `\n\n[Attached file: ${inlineFile.name}]\n${await inlineFile.text()}`;
        }
        const displayedQuery = window.DavePrompt.buildDisplayedPrompt(
            promptInput.value.trim(),
            attachedFileText,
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
        renderConversationList();
        updateContextStrip();
    } catch (error) {
        projectAttachmentState.textContent = `Attachment change failed: ${error.message}`;
    }
}

async function startProjectChat() {
    selectedProjectId = projectHomeProjectId;
    projectSelect.value = selectedProjectId;
    localStorage.setItem("dave_project_id", selectedProjectId);
    const conversationId = await createConversationFromTemplate(templateSelect?.value || "general");
    if (conversationId) {
        projectHomeDialog.close();
        updateContextStrip();
    }
}

function estimateInstructionTokens(value) {
    return Math.max(0, Math.ceil(String(value || "").length / 4));
}

function formatInstructionCount(value) {
    const text = String(value || "");
    return `${text.length.toLocaleString()} characters, about ${estimateInstructionTokens(text).toLocaleString()} tokens`;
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
    globalInstructionsCount.textContent = formatInstructionCount(globalInstructions.value);
    projectInstructionsCount.textContent = formatInstructionCount(projectInstructions.value);
    sessionInstructionsCount.textContent = formatInstructionCount(sessionInstructions.value);
    effectiveInstructions.value = composeInstructionPreview();
    effectiveInstructionsCount.textContent = formatInstructionCount(effectiveInstructions.value);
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
        notifyConsole("Could not create a conversation for instruction editing.");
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
        notifyConsole("Could not load active instructions.");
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
        if (!response.ok) throw new Error(await response.text() || `HTTP ${response.status}`);
        const data = await response.json();
        populateInstructionDialog(data);
        await loadProjects();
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
        notifyConsole("Select a project before opening the project notepad.");
        setMobileTab("history");
        projectSelect?.focus();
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
        console.error("Transcription failed:", e);
        if (audioStatus) audioStatus.textContent = `Transcription error: ${e.message}`;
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
                notifyConsole("Rename failed: the router did not save the new name.");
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

// ---------------------------------------------
// NODE HANDLING
// ---------------------------------------------
async function fetchNodes() {
    try {
        const res = await fetch(routerEndpoint("/nodes"), {
            headers: authHeaders()
        });
        
        if (!res.ok) {
            throw new Error(`HTTP ${res.status}: ${res.statusText}`);
        }
        
        const nodes = await res.json();

        state.nodes = nodes;
        renderNodeSelect(nodes);
        await renderNodes(nodes);
        updateContextStrip();
        renderPredictions();

    } catch (err) {
        console.error("Failed to fetch nodes:", err);
        state.nodes = [];
        state.selectedNode = null;
        state.modelMeta = {};
        state.nodeStatus = {};

        const error = document.createElement("div");
        error.className = "error-message";
        error.style.color = "var(--danger)";
        error.style.padding = "10px";
        error.style.border = "1px solid var(--danger)";
        error.style.borderRadius = "4px";
        error.textContent = "Router unreachable. Check the connection and credentials, then Refresh.";
        nodesContainer.replaceChildren(error);
        replaceSelectOptions(nodeSelect, "No nodes available");
        replaceSelectOptions(modelSelect, "No models available");
    }
}

async function renderNodes(nodes) {
    nodesContainer.replaceChildren();
    
    if (nodes.length === 0) {
        state.nodeStatus = {};
        const info = document.createElement("div");
        info.className = "info-message";
        info.textContent = "No nodes registered yet.";
        nodesContainer.appendChild(info);
        return;
    }
    
    await fetchNodeStatus(nodes);
}

async function fetchNodeStatus(nodes) {
    try {
        const res = await fetch(routerEndpoint("/nodes/status"), {
            headers: authHeaders()
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        
        const statuses = await res.json();
        
        const statusMap = {};
        statuses.forEach(s => {
            statusMap[s.node_id] = s;
        });
        state.nodeStatus = statusMap;
        
        renderConsoleNodes(nodes);
        updateContextStrip();

    } catch (err) {
        console.error("Failed to fetch node status:", err);
        state.nodeStatus = Object.fromEntries(nodes.map((node) => [node.id, { status: "unknown", latency: null }]));
        renderConsoleNodes(nodes);
        updateContextStrip();
    }
}

function renderNodeSelect(nodes) {
    nodeSelect.replaceChildren();

    if (nodes.length === 0) {
        state.selectedNode = null;
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "No nodes available";
        nodeSelect.appendChild(opt);
        return;
    }

    nodes.forEach((n) => {
        const opt = document.createElement("option");
        opt.value = n.id;
        // DL-ROUTE-01: a CPU-only node says so in the picker.
        opt.textContent = n.profile?.compute === "cpu" ? `${n.name} (CPU, slower)` : n.name;
        nodeSelect.appendChild(opt);
    });

    if (!nodes.some((node) => node.id === state.selectedNode)) {
        state.selectedNode = nodes[0].id;
    }
    nodeSelect.value = state.selectedNode;
}

// DLQ-22: one line for the model's residency. `loaded` is true, false, or null when the node did not say.
function modelLoadLabel(result) {
    if (!result) return "";
    if (result.error) return result.error;
    if (result.loaded === true) return result.warmed ? "Loaded and ready" : "Already loaded";
    if (result.loaded === false) return "Not loaded yet";
    return result.warmed ? "Load requested" : "";
}

async function warmSelectedModel() {
    const nodeId = state.selectedNode;
    const model = modelSelect.value;
    if (!nodeId || !state.modelMeta[model]) {
        modelLoadState.textContent = "Choose a node and model first.";
        return;
    }
    warmModelBtn.disabled = true;
    modelLoadState.textContent = "Checking...";
    const stale = () => state.selectedNode !== nodeId || modelSelect.value !== model;
    try {
        const ps = await fetch(routerEndpoint(`/nodes/${encodeURIComponent(nodeId)}/loaded`), { headers: authHeaders() });
        const resident = ps.ok ? (await ps.json()).loaded : null;
        const bare = (name) => (name.includes(":") ? name : `${name}:latest`);
        if (Array.isArray(resident) && resident.map(bare).includes(bare(model))) {
            if (!stale()) modelLoadState.textContent = modelLoadLabel({ loaded: true });
            return;
        }
        if (!stale()) modelLoadState.textContent = "Loading the model...";
        const res = await fetch(routerEndpoint(`/nodes/${encodeURIComponent(nodeId)}/models/warm`), {
            method: "POST",
            headers: { ...authHeaders(), "Content-Type": "application/json" },
            body: JSON.stringify({ model }),
        });
        const result = res.ok ? await res.json() : { error: httpErrorMessage(res.status, await res.text()) };
        if (!stale()) modelLoadState.textContent = modelLoadLabel(result);
    } catch {
        if (!stale()) modelLoadState.textContent = "The router could not be reached.";
    } finally {
        warmModelBtn.disabled = false;
    }
}

async function loadModelsFromNode(preferredModelId = null) {
    if (!state.selectedNode || !state.nodes.some((node) => node.id === state.selectedNode)) {
        notifyConsole("Please select a node first");
        return;
    }

    const previousModel = preferredModelId || modelSelect.value;
    // Node changes can return inventories out of order. Only the newest request
    // for the node that is still selected may fill the model list, so node B
    // never shows node A's models and metadata.
    const nodeId = state.selectedNode;
    const sequence = ++modelLoadSequence;
    const stale = () => sequence !== modelLoadSequence || state.selectedNode !== nodeId;
    replaceSelectOptions(modelSelect, "Loading models...");
    modelSelect.disabled = true;

    try {
        const res = await fetch(routerEndpoint(`/nodes/${nodeId}/models`), {
            headers: authHeaders()
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);

        const data = await res.json();
        if (stale()) return null;
        const models = data.models || [];
        const nodeError = data.error || null;
        const normalizedModels = models
            .map((m) => normalizeModelMeta(m))
            .filter(Boolean);

        modelSelect.replaceChildren();
        state.modelMeta = {};

        if (normalizedModels.length === 0) {
            const opt = document.createElement("option");
            opt.value = "";
            // An unreachable node and a node with nothing pulled both yield an
            // empty list; say which one happened.
            opt.textContent = nodeError ? "Node unreachable" : "No models pulled on node";
            opt.title = nodeError || "";
            modelSelect.appendChild(opt);
            if (nodeError) console.error(`Node ${nodeId}: ${nodeError}`);
        } else {
            normalizedModels.forEach((meta) => {
                state.modelMeta[meta.id] = meta;
                const opt = document.createElement("option");
                opt.value = meta.id;
                const label = meta.id.split("/").pop().slice(0, 40) + (meta.vision ? " 👁️" : "");
                opt.textContent = label;
                opt.dataset.vision = meta.vision ? "true" : "false";
                modelSelect.appendChild(opt);
            });

            modelSelect.value = state.modelMeta[previousModel]
                ? previousModel
                : normalizedModels[0].id;
            if (preferredModelId && !state.modelMeta[preferredModelId]) {
                state.selectionFallback = true;
            }
        }

        console.log(`✅ Loaded ${normalizedModels.length} models from ${nodeId}`);
        modelSelect.disabled = false;
        updateImageSupportNotice();
        updateContextStrip();
        renderPredictions();
        return modelSelect.value;
    } catch (err) {
        if (stale()) return null;
        console.error("Failed to load models:", err);
        state.modelMeta = {};
        replaceSelectOptions(modelSelect, "Error loading models");
        modelSelect.disabled = false;
        updateContextStrip();
        renderPredictions();
        return null;
    }
}

// ---------------------------------------------
// MEMORY BOX
// ---------------------------------------------
async function showRelevantMemories(query) {
    if (!state.sessionId) return;
    const convo = state.conversations[state.sessionId];
    // Skip memory fetch for brand-new or empty conversations not yet persisted
    if (!convo || (convo.messages || []).length === 0) return;

    try {
        // The query is message text, so it goes in the body: URLs reach the router's access log.
        const res = await fetch(routerEndpoint(`/conversations/${encodeURIComponent(state.sessionId)}/memories`), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ query })
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);

        const data = await res.json();
        const memories = data.memories || [];

        if (memories.length === 0) {
            memoryBox.classList.add("hidden");
            return;
        }

        memoryBox.classList.remove("hidden");
        const header = document.createElement("div");
        header.className = "memory-header";
        header.textContent = "Retrieved memories";
        memoryBox.replaceChildren(header);

        memories.forEach((m) => {
            const item = document.createElement("div");
            item.className = "memory-item";
            
            const role = m.role === "user" ? "You" : "Assistant";
            const preview = m.content.slice(0, 60) + (m.content.length > 60 ? "..." : "");
            const similarity = (m.similarity * 100).toFixed(0);
            
            const roleLabel = document.createElement("strong");
            roleLabel.textContent = role;
            const match = document.createTextNode(` (${similarity}% retrieval similarity)`);
            const lineBreak = document.createElement("br");
            const previewLabel = document.createElement("span");
            previewLabel.style.color = "var(--muted)";
            previewLabel.textContent = `"${preview}"`;
            item.appendChild(roleLabel);
            item.appendChild(match);
            item.appendChild(lineBreak);
            item.appendChild(previewLabel);
            memoryBox.appendChild(item);
        });

    } catch (err) {
        console.error("Failed to fetch memories:", err);
    }
}

// ---------------------------------------------
// MESSAGE FLOW
// ---------------------------------------------
// The text an attached file adds to the prompt; shared by sending and the pre-send size check.
async function attachedFilePromptText() {
    const file = fileInput?.files?.[0];
    if (!file) return { text: "" };
    if (file.size > 1024 * 1024) return { text: "", tooLarge: true };
    return { text: `\n\n[Attached file: ${file.name}]\n${await file.text()}` };
}

async function sendMessage() {
    if (approvalBusy) { notifyConsole("Finish or stop the active tool run before sending. Your draft is preserved."); return; }
    // One reply at a time: a second stream would interleave with the first and lose its Stop button.
    if (state.streaming) { notifyConsole("A reply is still being written. Press Stop to end it, or wait for it to finish. Your draft is kept."); return; }
    if (state.preparingMessage) { notifyConsole("A message is being prepared. Wait for it to send. Your draft is kept."); return; }
    // Claim the send before attachment reads, conversation creation or budget requests yield.
    state.preparingMessage = true;
    try {
        await sendPreparedMessage();
    } finally {
        state.preparingMessage = false;
    }
}

async function sendPreparedMessage() {
    const prompt = promptInput.value.trim();
    const attached = await attachedFilePromptText();
    if (attached.tooLarge) {
        notifyConsole("Attached file is too large (max 1MB for inline include).");
        return;
    }
    const attachedFileText = attached.text;
    const basePrompt = `${prompt}${attachedFileText}`;
    if (!basePrompt.trim() && state.pendingImages.length === 0) return;
    const effectivePrompt = window.DavePrompt.buildDisplayedPrompt(
        prompt,
        attachedFileText,
        Boolean(supportFlag && supportFlag.checked),
    );

    const pendingConversation = currentConversation();
    const selectedTemplate = templateSelect?.value || "general";
    if (
        selectedTemplate !== "general"
        && (!pendingConversation || (pendingConversation.messages || []).length === 0)
        && !pendingConversation?.system_prompt
    ) {
        const replaceableId = state.sessionId;
        const createdId = await createConversationFromTemplate(selectedTemplate);
        if (
            createdId
            && replaceableId
            && replaceableId !== createdId
            && state.conversations[replaceableId]
            && (state.conversations[replaceableId].messages || []).length === 0
        ) {
            delete state.conversations[replaceableId];
            renderConversationList();
        }
    } else if (!state.sessionId || !state.conversations[state.sessionId]) {
        console.log("No active conversation, creating a new General conversation");
        await createNewConversation();
    }

    const cid = state.sessionId;
    const convo = state.conversations[cid];
    if (!convo) {
        console.error("Failed to get conversation, aborting send");
        return;
    }

    const selectedNodeExists = state.nodes.some((node) => node.id === state.selectedNode);
    const selectedModelExists = Boolean(state.modelMeta[modelSelect.value]);
    if (!selectedNodeExists || !selectedModelExists) {
        const message = "Select a node and one of that node's loaded models before sending.";
        if (routeStatus) routeStatus.textContent = message;
        notifyConsole(message);
        return;
    }

    const selectedMeta = getSelectedModelMeta();
    if (state.pendingImages.length > 0 && selectedMeta && !selectedMeta.vision) {
        const proceed = confirm("Selected model is marked text-only. Send anyway (images may be ignored)?");
        if (!proceed) {
            state.pendingImages = [];
            imageStatus.textContent = "Images cleared (text-only model selected)";
            imageInput.value = "";
            return;
        }
    }

    if (routeStatus) routeStatus.textContent = `Using manual selection: ${modelSelect.value}`;

    // Optional budget check
    try {
        const costRes = await fetch(routerEndpoint("/analytics/costs"), { headers: authHeaders() });
        if (costRes.ok) {
            const costData = await costRes.json();
            if (typeof costData.total_cost === "number" && costData.total_cost > 10) {
                const proceed = confirm(`⚠️ Total cost is $${costData.total_cost.toFixed(2)}. Continue?`);
                if (!proceed) return;
            }
        } else {
            console.warn("Cost analytics unavailable:", costRes.status);
        }
    } catch (e) {
        console.warn("Failed to fetch cost analytics:", e);
    }
    updateStatsDisplay();

    anticipationRecord = window.DaveAnticipation.incrementUsage(
        anticipationRecord,
        "templateCounts",
        templateSelect?.value || "general"
    );
    if (supportFlag?.checked && selectedProjectId) {
        anticipationRecord = window.DaveAnticipation.incrementUsage(
            anticipationRecord,
            "supportCountsByProject",
            selectedProjectId
        );
    }
    writeAnticipationRecord(anticipationRecord);
    updateAnticipationPreferences();

    promptInput.value = "";
    promptInput.style.height = "auto";
    schedulePromptSizeCheck();  // the draft is gone; clears the size line
    sessionStorage.removeItem(DRAFT_SESSION_KEY);
    state.lastPredictionUndo = null;
    undoPredictionBtn?.classList.add("hidden");
    
    const now = Date.now();

    if (effectivePrompt) {
        convo.messages.push({
            role: "user",
            content: effectivePrompt,
            timestamp: now
        });
        state.stats.totalMessages += 1;
        state.stats.totalTokens += Math.max(1, effectivePrompt.length / 4);
    }
    
    state.pendingImages.forEach(img => {
        convo.messages.push({
            role: "user",
            type: "image",
            content: img.image_url,
            timestamp: now
        });
    });

    state.autoScroll = true;
    renderMessages();
    
    if (effectivePrompt) showRelevantMemories(effectivePrompt);

    const streamingMsg = { role: "assistant", content: "", isStreaming: true, startedAt: Date.now() };
    convo.messages.push(streamingMsg);

    state.streaming = true;
    state.streamingConversationId = cid;
    state.abortController = new AbortController();
    setStreamingUi(true);
    renderConversationList();
    renderMessages();
    const workingTimer = setInterval(() => renderLiveMessage(streamingMsg, false), 1000);

    try {
        const res = await fetch(routerEndpoint("/chat/stream"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            signal: state.abortController.signal,
            body: JSON.stringify({
                conversation_id: cid,
                prompt: effectivePrompt,
                max_tokens: 2048,
                temperature: 0.7,
                model: modelSelect.value || undefined,
                node_id: state.selectedNode || undefined,
                project_id: convo.project_id ?? undefined,
                images: state.pendingImages.map(i => i.image_url)
            })
        });

        // Clear pending images (UI + state)
        state.pendingImages = [];
        imageStatus.textContent = "";
        imageInput.value = "";
        if (fileInput) {
            fileInput.value = "";
            if (fileStatus) fileStatus.textContent = "";
        }
        if (audioStatus) audioStatus.textContent = "";
        // Remove image-only placeholder messages from convo (optional)
        convo.messages = convo.messages.filter(m => m.type !== "image" || m.role !== "user" || m.content);

        if (!res.ok) {
            throw new Error(httpErrorMessage(res.status, await res.text()));
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let sawNotice = false;
        
        streamLoop: while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            
            buffer += decoder.decode(value, { stream: true });

            let newlineIndex;
            while ((newlineIndex = buffer.indexOf("\n")) !== -1) {
                const line = buffer.slice(0, newlineIndex).trimEnd();
                buffer = buffer.slice(newlineIndex + 1);

                if (!line.startsWith("data: ")) continue;

                let data;
                try {
                    data = JSON.parse(line.slice(6));
                } catch (error) {
                    console.warn("Ignoring malformed SSE event:", error);
                    continue;
                }
                if (data.error) throw new Error(data.error);

                if (data.status) {
                    streamingMsg.statusText = streamStatusText(data);
                    renderLiveMessage(streamingMsg);
                    continue;
                }

                if (data.stats) {
                    streamingMsg.stats = data.stats;
                    continue;
                }

                if (data.sources) {
                    streamingMsg.sources = data.sources;
                    continue;
                }

                if (data.notice) {
                    // The model replied with only a tool call and the router saved no reply:
                    // show the router's notice (plain text) instead of a blank assistant bubble.
                    streamingMsg.role = "system";
                    streamingMsg.content = String(data.notice);
                    streamingMsg.isStreaming = false;
                    sawNotice = true;
                    renderMessages();
                    continue;
                }

                if (data.token && !data.done) {
                    streamingMsg.content += data.token;
                    renderLiveMessage(streamingMsg);
                }

                if (data.done) {
                    streamingMsg.isStreaming = false;
                    // A reload would replace the local notice with server history, which has no reply to show.
                    if (!sawNotice && convo.title === "New Conversation") {
                        // The reader may have opened another chat meanwhile: reload the one that replied.
                        await loadConversationHistory(cid);
                        // Server history has no client-only stats: carry them over to the reloaded reply.
                        const reloaded = state.conversations[cid]?.messages || [];
                        const reply = reloaded[reloaded.length - 1];
                        if (streamingMsg.stats && reply && reply.role === "assistant") {
                            reply.stats = streamingMsg.stats;
                        }
                    }
                    if (!readerCanSee(cid)) markConversationUnread(cid);
                    renderMessages();
                    break streamLoop;
                }
            }
        }
    } catch (err) {
        if (err.name === "AbortError") {
            console.log("🛑 Streaming stopped by user");
            endReplyStopped(streamingMsg);
        } else {
            console.error("Chat error:", err);
            endReplyWithError(streamingMsg, err.message);
        }
        streamingMsg.isStreaming = false;
        renderMessages();
    } finally {
        clearInterval(workingTimer);
        state.streaming = false;
        state.streamingConversationId = null;
        state.abortController = null;
        setStreamingUi(false);
        renderConversationList();
        renderPredictions();
        schedulePromptSizeCheck();  // a draft typed meanwhile now follows a longer history
    }
}

// DLQ-07: which redo actions the message at `index` offers. Only the last chat turn, when it is a
// finished reply, can be regenerated; Continue also needs it to be incomplete.
function redoActions(messages, index, streaming) {
    if (streaming) return [];
    const isTurn = (m) => (m.role === "user" || m.role === "assistant") && m.type !== "image_ref";
    let last = -1;
    messages.forEach((m, i) => { if (isTurn(m)) last = i; });
    const m = messages[index];
    if (index !== last || !m || m.role !== "assistant" || m.isStreaming) return [];
    return m.incomplete ? ["regenerate", "continue"] : ["regenerate"];
}

// DLQ-19: any of your own past messages can be edited; images and messages still being written cannot.
function canEditMessage(m, streaming) {
    return !streaming && Boolean(m) && m.role === "user" && m.type !== "image_ref" && !m.isStreaming
        && typeof m.content === "string" && m.content.trim() !== "";
}

// DLQ-19: Edit forks a copy of the chat up to that message, opens it, and puts the message in the
// composer to change and send. The original chat is never changed.
async function editAndResend(index) {
    const cid = state.sessionId;
    if (!cid || state.streaming || state.preparingMessage) return;
    try {
        const res = await fetch(routerEndpoint(`/conversations/${encodeURIComponent(cid)}/fork`), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ message_index: index }),
        });
        if (!res.ok) throw new Error(httpErrorMessage(res.status, await res.text()));
        const data = await res.json();
        const now = new Date().toISOString();
        state.conversations[data.conversation_id] = {
            title: data.title, messages: data.messages || [], created_at: now, updated_at: now,
            project_id: data.project_id || null, system_prompt: data.system_prompt || "",
        };
        await switchConversation(data.conversation_id);
        promptInput.value = data.draft || "";
        resizeComposer();
        persistSessionDraft();
        promptInput.focus();
        notifyConsole("Editing in a copy of this chat. The original is unchanged.");
    } catch (err) {
        notifyConsole(`Edit failed: ${err.message}`);
    }
}

// DLQ-07: stream a new version of the last reply from /chat/redo. The saved reply stays until the
// router replaces it, so the draft is shown below it and the router's copy is reloaded at the end.
async function redoReply(mode) {
    const cid = state.sessionId;
    const convo = currentConversation();
    if (!convo || state.streaming) return;
    const previous = convo.messages.filter(m => m.role === "assistant" && m.type !== "image_ref").pop();
    const draft = {
        role: "assistant", isStreaming: true, startedAt: Date.now(),
        content: mode === "continue" ? String(previous?.content || "") : "",
    };
    convo.messages.push(draft);
    state.streaming = true;
    state.streamingConversationId = cid;
    state.abortController = new AbortController();
    setStreamingUi(true);
    state.autoScroll = true;
    renderMessages();
    let failure = null;
    let replaced = false;
    try {
        const res = await fetch(routerEndpoint("/chat/redo"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            signal: state.abortController.signal,
            body: JSON.stringify({
                conversation_id: cid, mode,
                node_id: state.selectedNode || undefined,
                model: modelSelect.value || undefined,
            }),
        });
        if (!res.ok) throw new Error(httpErrorMessage(res.status, await res.text()));
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        read: while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const blocks = buffer.split("\n\n");
            buffer = blocks.pop();
            for (const block of blocks) {
                if (!block.startsWith("data: ")) continue;
                let data;
                try { data = JSON.parse(block.slice(6)); } catch { continue; }
                if (data.status) { draft.statusText = streamStatusText(data); renderLiveMessage(draft); continue; }
                if (data.error) { failure = String(data.error); continue; }
                if (data.notice) { failure = String(data.notice); continue; }
                if (data.token) { draft.content += data.token; renderLiveMessage(draft); }
                if (data.done) { replaced = !failure; break read; }
            }
        }
    } catch (err) {
        failure = err.name === "AbortError" ? "Stopped. The earlier reply was kept." : err.message;
    } finally {
        state.streaming = false;
        state.streamingConversationId = null;
        state.abortController = null;
        setStreamingUi(false);
    }
    if (replaced) {
        await loadConversationHistory(cid);
    } else {
        const index = convo.messages.indexOf(draft);
        if (index >= 0) convo.messages.splice(index, 1);
        const verb = mode === "continue" ? "Continue" : "Regenerate";
        convo.messages.push({ role: "system", content: `${verb} did not finish: ${failure || "no reply"}` });
    }
    renderMessages();
}

// DLQ-05: a refused send shows a plain sentence, never a raw JSON body.
function httpErrorMessage(status, bodyText) {
    let detail = "";
    try {
        const parsed = JSON.parse(bodyText);
        if (typeof parsed?.detail === "string") detail = parsed.detail;
    } catch {
        detail = String(bodyText || "").trim();
        if (detail.startsWith("<") || detail.length > 200) detail = "";
    }
    if (status === 401) return "The API key was not accepted. Enter it again.";
    if (status === 413) return "This message is too large for the model's context window. Shorten it or start a new chat.";
    if (status === 422) return "The request was not valid. Reload the app and try again.";
    if (status === 429) return "Too many messages in a short time. Wait a moment, then send again.";
    if (detail) return detail;
    if (status >= 500) return `The router hit an error (${status}). Try again; if it repeats, check the router log.`;
    return `The router refused the message (${status}).`;
}

// A reply the model stopped mid-way keeps its text, marked incomplete, as the router saves it;
// a failure before any text replaces the bubble with the error.
function endReplyWithError(msg, errorText) {
    if (String(msg.content || "").trim()) {
        msg.incomplete = true;
        msg.error = errorText;
    } else {
        msg.content = `❌ Error: ${errorText}`;
        msg.role = "error";
    }
}

// DLQ-01: Stop keeps the text shown so far, marked the way the router saves it, so a reload
// shows the same reply.
const STREAM_STOPPED = "Stopped before the reply finished";
function endReplyStopped(msg) {
    msg.role = "assistant";
    if (String(msg.content || "").trim()) {
        msg.incomplete = true;
        msg.error = STREAM_STOPPED;
    }
}

function incompleteNotice(m) {
    const notice = document.createElement("div");
    notice.className = "message-incomplete";
    notice.setAttribute("role", "note");
    notice.textContent = `Incomplete reply: ${m.error || "the model stopped before finishing."}`;
    return notice;
}

// The composer's Send button stops the reply while one streams; say so.
function setStreamingUi(streaming) {
    sendBtn.textContent = streaming ? "Stop" : "Send";
    sendBtn.classList.toggle("is-stop", streaming);
    sendBtn.setAttribute("aria-label", streaming ? "Stop the reply" : "Send message");
    responseBox.setAttribute("aria-busy", String(streaming));
}

function renderEmptyChatState() {
    const empty = uiElement("section", "empty-chat");
    const logo = uiElement("div", "empty-logo");
    const mark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    mark.setAttribute("aria-hidden", "true");
    const markUse = document.createElementNS("http://www.w3.org/2000/svg", "use");
    markUse.setAttribute("href", "brand.svg#davellm-mark");
    mark.append(markUse); logo.append(mark);
    const detail = uiElement("p"); detail.id = "emptyRuntime";
    empty.append(logo, uiElement("h3", "", "What would you like to do?"), detail);
    responseBox.appendChild(empty);
}

// DL-UX-01: the router's stream status events, shown in the reply bubble until the first token.
const STREAM_STATUS_TEXT = {
    waiting: "Waiting for the model (loading it and reading your message)…",
    thinking: "Thinking…",
};

// The waiting status can carry routing hints: whether the model is already in memory (DL-ROUTE-03),
// whether the node is busy with other replies (DL-ROUTE-04), and a prompt over the node's limit (DL-ROUTE-02).
function streamStatusText(data) {
    let text = STREAM_STATUS_TEXT[data.status] || "";
    if (data.status !== "waiting") return text;
    if (data.model_loaded === false) text = "Loading the model into memory, then reading your message…";
    else if (data.model_loaded === true) text = "Reading your message…";
    if (Number.isInteger(data.others_in_flight) && data.others_in_flight > 0) {
        const others = data.others_in_flight === 1 ? "1 other reply" : `${data.others_in_flight} other replies`;
        text = `This node is also busy with ${others}, so yours may wait. ${text}`;
    }
    if (Number.isFinite(data.prompt_tokens) && Number.isFinite(data.prompt_token_limit)) {
        const size = (n) => Math.round(n).toLocaleString("en-US");
        text += ` This prompt is about ${size(data.prompt_tokens)} tokens and this node reads about `
            + `${size(data.prompt_token_limit)} in reasonable time, so the reply may take several minutes.`;
    }
    return text;
}

// DL-ROUTE-05: size the draft before it is sent, with the same assembly the stream uses.
function renderPromptSize(report) {
    if (!promptSizeHint) return;
    const node = state.nodes.find((item) => item.id === report?.node_id);
    const view = promptSizeText(report, node?.name);
    promptSizeHint.classList.toggle("hidden", !view);
    promptSizeHint.classList.toggle("is-over", Boolean(view?.over));
    promptSizeHint.textContent = view ? view.text : "";
    promptSizeHint.title = view ? view.title : "";
}

function schedulePromptSizeCheck() {
    clearTimeout(promptSizeTimer);
    promptSizeAbort?.abort();
    promptSizeSeq += 1;
    if (!promptInput.value.trim()) { renderPromptSize(null); return; }
    promptSizeTimer = setTimeout(runPromptSizeCheck, PROMPT_SIZE_DEBOUNCE_MS);
}

async function runPromptSizeCheck() {
    const seq = ++promptSizeSeq;
    const prompt = promptInput.value.trim();
    if (!prompt || !state.selectedNode || !modelSelect.value || !state.modelMeta[modelSelect.value]) {
        renderPromptSize(null);
        return;
    }
    const abort = new AbortController();
    promptSizeAbort = abort;
    try {
        const attached = await attachedFilePromptText();
        const draft = window.DavePrompt.buildDisplayedPrompt(prompt, attached.text, Boolean(supportFlag?.checked));
        const response = await fetch(routerEndpoint("/chat/size-check"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            signal: abort.signal,
            body: JSON.stringify({
                conversation_id: state.sessionId || null,
                prompt: draft,
                node_id: state.selectedNode,
                model: modelSelect.value,
                project_id: currentConversation()?.project_id ?? null,
                max_tokens: 2048,
            }),
        });
        const report = response.ok ? await response.json() : null;
        if (seq === promptSizeSeq) renderPromptSize(report);
    } catch (error) {
        if (error.name !== "AbortError" && seq === promptSizeSeq) renderPromptSize(null);
    } finally {
        if (promptSizeAbort === abort) promptSizeAbort = null;
    }
}

// DLQ-11: the project context a reply used, by name only, folded away by default.
function replySourcesView(sources) {
    if (!sources) return null;
    const lines = [];
    if (sources.brain_revision) lines.push(`BRAIN revision ${sources.brain_revision}`);
    for (const name of sources.files || []) lines.push(`File: ${name}`);
    for (const title of sources.artifacts || []) lines.push(`Artifact: ${title}`);
    if (!lines.length) return null;
    const details = document.createElement("details");
    details.className = "message-sources";
    const summary = document.createElement("summary");
    summary.textContent = `Sources (${lines.length})`;
    const list = document.createElement("ul");
    for (const text of lines) {
        const item = document.createElement("li");
        item.textContent = text;
        list.appendChild(item);
    }
    details.append(summary, list);
    return details;
}

function formatReplyStats(stats) {
    const parts = [];
    if (Number.isFinite(stats.gen_tps)) parts.push(`${stats.gen_tps.toFixed(1)} tok/s`);
    if (Number.isFinite(stats.ttft_s)) parts.push(`first token ${stats.ttft_s.toFixed(1)} s`);
    if (Number.isFinite(stats.gen_tokens)) parts.push(`${stats.gen_tokens} tokens`);
    if (Number.isFinite(stats.load_s) && stats.load_s >= 1) parts.push(`model load ${stats.load_s.toFixed(1)} s`);
    return parts.join(" · ");
}

// A streaming reply redraws only its own bubble (renderLiveMessage), so the rest of the chat keeps
// its text selection and the reader's scroll position between tokens.
const liveMessageViews = new WeakMap();
// DLQ-10: one object URL per library image for the life of the page.
const chatImageUrls = new Map();

function fillMessageContent(contentSpan, m) {
    contentSpan.replaceChildren();

    const renderImage = (src) => {
        const img = document.createElement("img");
        img.src = src;
        img.alt = "uploaded image";
        img.style.maxWidth = "220px";
        img.style.maxHeight = "220px";
        img.style.display = "block";
        img.style.marginTop = "6px";
        img.style.borderRadius = "6px";
        contentSpan.appendChild(img);
    };

    const imageRef = window.DaveImageTools?.chatImageRef(m);
    if (imageRef) {
        // DLQ-10: fetch with the API key, then show it from a local object URL.
        const missing = () => {
            const note = document.createElement("span");
            note.className = "message-status";
            note.textContent = imageRef.missingText;
            contentSpan.replaceChildren(note);
        };
        if (!imageRef.path) {
            missing();
        } else {
            if (!chatImageUrls.has(imageRef.path)) {
                chatImageUrls.set(imageRef.path, fetch(routerEndpoint(imageRef.path), { headers: authHeaders() })
                    .then(res => (res.ok ? res.blob() : Promise.reject(new Error("missing"))))
                    .then(blob => URL.createObjectURL(blob))
                    .catch(error => { chatImageUrls.delete(imageRef.path); throw error; }));
            }
            chatImageUrls.get(imageRef.path)
                .then(url => { contentSpan.replaceChildren(); renderImage(url); })
                .catch(missing);
        }
    } else if (m.type === "image") {
        renderImage(m.content);
    } else if (Array.isArray(m.content)) {
        m.content.forEach((part) => {
            if (part.type === "text") {
                contentSpan.appendChild(document.createTextNode(part.text || ""));
            } else if (part.type === "image_url" && part.image_url && part.image_url.url) {
                renderImage(part.image_url.url);
            }
        });
    } else if (typeof m.content === "string" && m.content.startsWith("data:image")) {
        renderImage(m.content);
    } else {
        appendMarkdown(contentSpan, m.content);
    }

    if (m.isStreaming && !m.content && m.statusText) {
        // DL-UX-01: say what the node is doing until the first token arrives.
        const status = document.createElement("span");
        status.className = "message-status";
        status.setAttribute("role", "status");
        status.textContent = m.statusText;
        contentSpan.appendChild(status);
    }

    if (m.isStreaming) {
        // The cursor sits at the end of the last line of text, not on a line of its own.
        let tail = contentSpan.lastElementChild;
        while (tail && ["UL", "OL", "LI", "BLOCKQUOTE"].includes(tail.tagName) && tail.lastElementChild) tail = tail.lastElementChild;
        const target = tail && ["P", "LI", "H2", "H3", "H4", "H5", "H6"].includes(tail.tagName) ? tail : contentSpan;
        const indicator = uiElement("span", "stream-cursor", "▌");
        indicator.setAttribute("aria-hidden", "true");
        target.appendChild(indicator);
    }
}

function updateWorkingLabel(label, m) {
    const seconds = Math.max(0, Math.floor((Date.now() - (m.startedAt || Date.now())) / 1000));
    label.textContent = `${m.content ? "Writing" : "Working"} · ${seconds} s`;
}

// Animated dots and elapsed time under a reply that is still streaming.
function workingLine(m) {
    const line = uiElement("div", "message-working");
    line.setAttribute("aria-hidden", "true");
    const dots = uiElement("span", "working-dots");
    dots.append(uiElement("span"), uiElement("span"), uiElement("span"));
    const label = uiElement("span", "working-label");
    updateWorkingLabel(label, m);
    line.append(dots, label);
    return line;
}

function renderLiveMessage(message, redrawContent = true) {
    const view = liveMessageViews.get(message);
    if (!view || !view.content.isConnected) return; // its conversation is not on screen
    if (redrawContent) fillMessageContent(view.content, message);
    updateWorkingLabel(view.label, message);
    if (redrawContent) followLatest();
}

function renderMessages() {
    const convo = state.conversations[state.sessionId];

    const keptScrollTop = responseBox.scrollTop;
    responseBox.replaceChildren();
    if (liveTurn && liveTurn.conversationId !== state.sessionId && !toolRunClosable) {
        const back = document.createElement("button");
        back.type = "button";
        back.className = "secondary";
        back.textContent = "Return to active tool run";
        const owner = liveTurn.conversationId;
        back.addEventListener("click", () => switchConversation(owner));
        responseBox.appendChild(back);
    }

    if (!convo || !Array.isArray(convo.messages) || convo.messages.length === 0) {
        renderEmptyChatState();
        updateContextStrip();
        if (!state.streaming) renderPredictions();
        updateScrollBottomButton();
        return;
    }

    // Context hygiene: nudge to start fresh on long threads
    if (convo.messages.length > 12) {
        const banner = document.createElement("div");
        banner.className = "info-banner";
        banner.textContent = "Conversation getting long. Consider starting fresh for best context.";
        responseBox.appendChild(banner);
    }

    convo.messages.forEach((m, index) => {
        if (!m || !m.role) return;

        const msgDiv = document.createElement("div");
        msgDiv.className = `message message-${m.role}`;

        const header = document.createElement("div");
        header.className = "message-header";

        const roleLabel = document.createElement("strong");
        roleLabel.textContent = m.role.toUpperCase() + ": ";
        header.appendChild(roleLabel);

        const messageActions = document.createElement("div");
        messageActions.className = "message-actions";
        const actionStatus = document.createElement("span");
        actionStatus.className = "visually-hidden";
        actionStatus.setAttribute("role", "status");
        actionStatus.setAttribute("aria-live", "polite");

        if (["user", "assistant"].includes(m.role) && !m.isStreaming) {
            const copyButton = document.createElement("button");
            copyButton.type = "button";
            copyButton.className = "message-action";
            setLucideIcon(copyButton, "copy");
            copyButton.append(uiElement("span", "message-action-label", "Copy"));
            copyButton.setAttribute("aria-label", `Copy ${m.role} message raw markdown`);
            copyButton.addEventListener("click", () => copyRawMessage(m, copyButton, actionStatus));
            messageActions.appendChild(copyButton);

            const noteButton = document.createElement("button");
            noteButton.type = "button";
            noteButton.className = "message-action";
            noteButton.textContent = "Add to notepad";
            noteButton.setAttribute("aria-label", `Append selected text from ${m.role} message to project notepad`);
            noteButton.addEventListener("click", () => appendSelectionToNotepad(msgDiv));
            messageActions.appendChild(noteButton);
        }

        if (canEditMessage(m, state.streaming)) {
            const edit = document.createElement("button");
            edit.type = "button";
            edit.className = "message-action";
            setLucideIcon(edit, "pencil");
            edit.append(uiElement("span", "message-action-label", "Edit"));
            edit.setAttribute("aria-label", "Edit this message and send it again in a copy of this chat");
            edit.addEventListener("click", () => editAndResend(index));
            messageActions.appendChild(edit);
        }

        for (const mode of redoActions(convo.messages, index, state.streaming)) {
            const redo = document.createElement("button");
            redo.type = "button";
            redo.className = "message-action";
            redo.textContent = mode === "continue" ? "Continue" : "Regenerate";
            redo.setAttribute("aria-label", mode === "continue"
                ? "Continue this incomplete reply" : "Regenerate this reply with the selected node and model");
            redo.addEventListener("click", () => redoReply(mode));
            messageActions.appendChild(redo);
        }

        if (m.role === "assistant" && !m.isStreaming) {
            const fb = document.createElement("div");
            fb.className = "message-feedback";
            const up = document.createElement("button");
            up.className = "action-icon";
            setLucideIcon(up, "thumbs-up");
            up.title = "Good answer";
            up.setAttribute("aria-label", "Mark answer as good");
            up.onclick = () => sendFeedback(1, m.content || "", m.model);
            const down = document.createElement("button");
            down.className = "action-icon";
            setLucideIcon(down, "thumbs-down");
            down.title = "Bad answer";
            down.setAttribute("aria-label", "Mark answer as bad");
            down.onclick = () => sendFeedback(-1, m.content || "", m.model);
            fb.appendChild(up);
            fb.appendChild(down);
            messageActions.appendChild(fb);
        }

        if (messageActions.childElementCount) {
            messageActions.appendChild(actionStatus);
            header.appendChild(messageActions);
        }

        const contentSpan = document.createElement("div");
        contentSpan.className = "message-content";
        msgDiv.appendChild(contentSpan);
        fillMessageContent(contentSpan, m);

        if (m.isStreaming) {
            const working = workingLine(m);
            msgDiv.appendChild(working);
            liveMessageViews.set(m, { content: contentSpan, label: working.querySelector(".working-label") });
        }

        if (!m.isStreaming && m.incomplete) {
            msgDiv.classList.add("message-is-incomplete");
            msgDiv.appendChild(incompleteNotice(m));
        }

        const sourcesView = m.isStreaming ? null : replySourcesView(m.sources);
        if (sourcesView) msgDiv.appendChild(sourcesView);

        if (!m.isStreaming && m.stats) {
            const stats = document.createElement("div");
            stats.className = "message-stats";
            stats.textContent = formatReplyStats(m.stats);
            msgDiv.appendChild(stats);
        }
        
        msgDiv.appendChild(header);
        responseBox.appendChild(msgDiv);
        if (m.role === "user") {
            const turn = inlineRuns.get(JSON.stringify([state.sessionId, index]));
            if (liveTurn?.conversationId === state.sessionId && liveTurn.index === index
                && liveTurn.prompt === m.content) responseBox.appendChild(runLedger);
            else if (turn && turn.prompt === m.content && convo.toolActivity?.[index]) responseBox.appendChild(turn.details);
            else if (convo.toolActivity?.[index]) responseBox.appendChild(savedActivity(convo.toolActivity[index], m.content));
        }
    });

    // Rebuilding the list must not move a reader who has scrolled up.
    responseBox.scrollTop = state.autoScroll ? responseBox.scrollHeight : keptScrollTop;
    updateScrollBottomButton();
    updateContextStrip();
    if (!state.streaming) renderPredictions();
}

// ---------------------------------------------
// IMAGE HANDLING
// ---------------------------------------------
imageInput.addEventListener("change", (e) => {
    const files = Array.from(e.target.files || []);
    if (files.length === 0) {
        state.pendingImages = [];
        imageStatus.textContent = "";
        updateImageSupportNotice();
        renderPredictions();
        return;
    }

    // Simple: support up to 3 images, base64 data URLs
    const maxImages = 3;
    const selected = files.slice(0, maxImages);
    state.pendingImages = [];
    imageStatus.textContent = "Loading image(s)...";

    let loaded = 0;
    const finishImageLoad = () => {
        if (loaded !== selected.length) return;
        if (state.pendingImages.length === 0) {
            imageStatus.textContent = "Images could not be read";
        } else {
            const base = `${state.pendingImages.length} image${state.pendingImages.length > 1 ? "s" : ""} attached`;
            const visionNote = modelSupportsVision(modelSelect.value) ? " (vision-enabled)" : " (model may ignore images)";
            imageStatus.textContent = base + visionNote;
            maybePrefillForAttachment("image");
        }
        renderPredictions();
    };

    selected.forEach(file => {
        const reader = new FileReader();
        reader.onload = () => {
            state.pendingImages.push({ image_url: reader.result });
            loaded += 1;
            finishImageLoad();
        };
        reader.onerror = () => {
            console.error("Failed to read image file");
            loaded += 1;
            finishImageLoad();
        };
        reader.readAsDataURL(file);
    });
});

// ---------------------------------------------
// EVENT BINDINGS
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

function draftTools() {
    return window.DaveToolRouting.choose({
        mode: toolMode.value, prompt: promptInput.value, catalog: availableTools,
        selected: selectedToolNames, attached: draftHasAttachments()
    });
}

function previewTools() {
    const tools = draftTools();
    let label = "";
    if (toolMode.value !== "chat" && draftHasAttachments()) label = "Attachments and Support use Chat only";
    else if (toolMode.value === "auto" && tools.length) label = "Auto · " + tools.join(" · ");
    else if (toolMode.value === "custom" && !selectedToolNames.size) label = "Choose tools or send as chat";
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
    toolPickerToggle.classList.toggle("hidden", toolMode.value === "chat" || !Object.keys(availableTools).length);
    previewTools();
}

function setToolPickerOpen(open, filter = "") {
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
    runLedger.classList.remove("hidden");
    setToolRunClosable(TERMINAL_TOOL_RUNS.has(run.status));
    const snapshot = run.snapshot || {};
    runLedgerStatus.textContent = run.status.replaceAll("_", " ");
    runLedgerReason.textContent = TERMINAL_TOOL_RUNS.has(run.status)
        ? `Finished: ${run.reason_code.replaceAll("_", " ")}`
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
                    if (activeToolRunId === run.run_id) renderToolRun(decided);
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
            runLedgerApproval.append(heading, summary, preview, actions, exactArguments);
        } else {
            runLedgerApproval.append(heading, summary, argumentsBlock, actions);
        }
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
    "web.read": (a) => `Read ${a.url || "a web page"}`,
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

function addRunRecovery(details, status, prompt) {
    const hint = document.createElement("p");
    hint.className = "activity-hint";
    hint.textContent = ({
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
        row.className = "run-step";
        const title = document.createElement("summary");
        title.textContent = [call.name, call.status, call.summary].filter(Boolean).join(" · ");
        const timing = document.createElement("p");
        timing.textContent = Number.isFinite(call.duration_ms) ? `Duration: ${call.duration_ms} ms` : "No duration recorded";
        row.append(title, timing);
        details.append(row);
    }
    const note = document.createElement("p");
    note.className = "activity-hint";
    note.textContent = "Saved summary only. Raw inputs and outputs stay in the original tab.";
    details.append(note);
    if (failed) addRunRecovery(details, activity.status, prompt);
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
    summary.textContent = label + (ok ? "" : " · " + (failed ? "Check steps" : runLedgerReason.textContent));
    details.open = !ok;
    details.append(summary);
    for (const source of [runLedgerEvents, runLedgerTranscript]) {
        const copy = source.cloneNode(true);
        copy.removeAttribute("id");
        details.append(copy);
    }
    if (!ok) addRunRecovery(details, run.status, turn.prompt);
    inlineRuns.set(JSON.stringify([turn.conversationId, turn.index]), { prompt: turn.prompt, details });
    if (inlineRuns.size > 50) inlineRuns.delete(inlineRuns.keys().next().value);
}

async function recordToolRun(run) {
    const conversationId = toolRunConversations.get(run.run_id);
    if (!conversationId) return;
    toolRunConversations.delete(run.run_id);
    const turn = liveTurn;
    if (turn && activeToolRunId === run.run_id) archiveToolActivity(run, turn);
    try {
        await toolRunRequest(`/tools/agent/runs/${run.run_id}/record`, { method: "POST" });
        if (await loadConversationHistory(conversationId)) {
            if (liveTurn === turn) {
                liveTurn = null;
                runLedger.classList.add("hidden");
                runLedger.remove();
            }
            if (state.sessionId === conversationId) renderMessages();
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

async function watchToolRun(runId) {
    const runState = toolRunState;
    const abort = new AbortController();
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
    if (activeToolRunId) {
        toolRunStreamAbort?.abort();
        const id = activeToolRunId;
        runLedgerRetry.classList.add("hidden");
        toolRunWatcher = refreshToolRun(id).then(run => {
            if (run && !TERMINAL_TOOL_RUNS.has(run.status)) return watchToolRun(id);
        }).catch(() => {
            if (id === activeToolRunId) runLedgerRetry.classList.remove("hidden");
        });
    }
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
const imageTools = globalThis.DaveImageTools;
const imageEl = (id) => document.getElementById(id);
const imageUi = {
    dialog: imageEl("imageDialog"),
    prompt: imageEl("imagePrompt"),
    negative: imageEl("imageNegative"),
    negativeChips: imageEl("imageNegativeChips"),
    size: imageEl("imageSize"),
    seed: imageEl("imageSeed"),
    steps: imageEl("imageSteps"),
    cfg: imageEl("imageCfg"),
    sampler: imageEl("imageSampler"),
    scheduler: imageEl("imageScheduler"),
    behavior: imageEl("imageBehavior"),
    approval: imageEl("imageApproval"),
    save: imageEl("imageSave"),
    mode: imageEl("imageMode"),
    style: imageEl("imageStyle"),
    sourceBlock: imageEl("imageSourceBlock"),
    sourceFile: imageEl("imageSourceFile"),
    sourceMeta: imageEl("imageSourceMeta"),
    useCurrent: imageEl("imageUseCurrent"),
    strength: imageEl("imageStrength"),
    strengthValue: imageEl("imageStrengthValue"),
    maskWrap: imageEl("imageMaskWrap"),
    maskTools: imageEl("imageMaskTools"),
    sourcePreview: imageEl("imageSourcePreview"),
    maskCanvas: imageEl("imageMaskCanvas"),
    brush: imageEl("imageBrush"),
    maskClear: imageEl("imageMaskClear"),
    presetKind: imageEl("imagePresetKind"),
    presetPick: imageEl("imagePresetPick"),
    presetName: imageEl("imagePresetName"),
    presetText: imageEl("imagePresetText"),
    presetSave: imageEl("imagePresetSave"),
    presetDelete: imageEl("imagePresetDelete"),
    presetReset: imageEl("imagePresetReset"),
    review: imageEl("imageReview"),
    reviewTitle: imageEl("imageReviewTitle"),
    reviewText: imageEl("imageReviewText"),
    structured: imageEl("imageStructured"),
    approve: imageEl("imageApprove"),
    keepOriginal: imageEl("imageKeepOriginal"),
    hardware: imageEl("imageHardware"),
    hardwareText: imageEl("imageHardwareText"),
    hardwareAccept: imageEl("imageHardwareAccept"),
    hardwareCancel: imageEl("imageHardwareCancel"),
    enhance: imageEl("imageEnhanceBtn"),
    variations: imageEl("imageVariationsBtn"),
    generate: imageEl("imageGenerateBtn"),
    status: imageEl("imageDialogStatus"),
    queue: imageEl("imageQueue"),
    queueMeta: imageEl("imageQueueMeta"),
    frame: imageEl("imageResultFrame"),
    variationGrid: imageEl("imageVariationGrid"),
    meta: imageEl("imageResultMeta"),
    quality: imageEl("imageQualityBtn"),
    remix: imageEl("imageRemixBtn"),
    favorite: imageEl("imageFavoriteBtn"),
    toChat: imageEl("imageToChatBtn"),
    remove: imageEl("imageDeleteBtn"),
    exportBtn: imageEl("imageExportBtn"),
    exportStrip: imageEl("imageExportStrip"),
    collections: imageEl("imageCollections"),
    collectionsSave: imageEl("imageCollectionsSave"),
    library: imageEl("imageLibrary"),
    libraryMeta: imageEl("imageLibraryMeta"),
    exportZip: imageEl("imageExportZip"),
    purge: imageEl("imagePurgeBtn"),
    search: imageEl("imageSearch"),
    since: imageEl("imageSince"),
    until: imageEl("imageUntil"),
    modelFilter: imageEl("imageModelFilter"),
    seedFilter: imageEl("imageSeedFilter"),
    collectionFilter: imageEl("imageCollectionFilter"),
    favFilter: imageEl("imageFavFilter"),
    detail: imageEl("imageDetail"),
    detailImg: imageEl("imageDetailImg"),
    detailMeta: imageEl("imageDetailMeta"),
    detailClose: imageEl("imageDetailClose"),
    detailOpen: imageEl("imageDetailOpen"),
    detailRemix: imageEl("imageDetailRemix"),
    detailSource: imageEl("imageDetailSource"),
    detailFavorite: imageEl("imageDetailFavorite"),
    detailExport: imageEl("imageDetailExport"),
    detailDelete: imageEl("imageDetailDelete"),
};
const IMAGE_MODE_KEY = "dave_image_modes";
const imageState = {
    structured: null, enhanced: false, current: null, pending: null, objectUrls: [],
    presets: { aspects: [], styles: [], negatives: [] },
    source: null, // { id } for a library image or { dataUrl } for an upload
    maskDirty: false,
    watched: new Map(), // job id -> { onDone }
    pollTimer: null,
    jobs: [],
    selected: new Set(),
    detail: null,
    variationSlots: [],
};

function imageSetStatus(text) { if (imageUi.status) imageUi.status.textContent = text || ""; }

function imageLoadModes() {
    try {
        const saved = JSON.parse(localStorage.getItem(IMAGE_MODE_KEY) || "{}");
        if (["suggest", "review", "auto"].includes(saved.behavior)) imageUi.behavior.value = saved.behavior;
        if (["always", "material", "none"].includes(saved.approval)) imageUi.approval.value = saved.approval;
    } catch (_error) { /* defaults stay */ }
}

function imageSaveModes() {
    localStorage.setItem(IMAGE_MODE_KEY, JSON.stringify({ behavior: imageUi.behavior.value, approval: imageUi.approval.value }));
}

function imageRequestBody(extra = {}) {
    const [width, height] = imageUi.size.value.split("x").map(Number);
    const body = {
        prompt: imageUi.prompt.value.trim(),
        negative_prompt: imageUi.negative.value.trim(),
        width, height,
        steps: Number(imageUi.steps.value) || 4,
        cfg: Number(imageUi.cfg.value),
        sampler: imageUi.sampler.value,
        scheduler: imageUi.scheduler.value,
        prompt_behavior: imageUi.behavior.value,
        approval_mode: imageUi.approval.value,
        save: imageUi.save.checked,
        enhanced: imageState.enhanced,
        mode: imageUi.mode.value,
    };
    if (imageUi.style.value) body.style_preset = imageUi.style.value;
    if (imageUi.seed.value !== "") body.seed = Number(imageUi.seed.value);
    if (imageState.structured !== null) body.structured_prompt = imageState.structured;
    if (body.mode !== "txt2img") {
        body.strength = Number(imageUi.strength.value);
        if (imageState.source && imageState.source.id) body.source_image_id = imageState.source.id;
        else if (imageState.source && imageState.source.dataUrl) body.source_image = imageState.source.dataUrl;
        if (body.mode === "inpaint") body.mask = imageMaskDataUrl();
    }
    return { ...body, ...extra };
}

function imageHidePanels() {
    imageUi.review.hidden = true;
    imageUi.hardware.hidden = true;
}

function imageShowReview(title, message, structured) {
    imageUi.reviewTitle.textContent = title;
    imageUi.reviewText.textContent = message;
    imageUi.structured.value = structured;
    imageUi.review.hidden = false;
    imageUi.approve.hidden = imageUi.behavior.value === "suggest";
}

function imageDescribe(result) {
    const m = result.manifest || {};
    const mode = (m.settings && m.settings.mode) || "txt2img";
    const kind = result.stage === "quality" ? "Quality pass" : ({ img2img: "Image to image", inpaint: "Inpaint" }[mode] || "Draft");
    const parts = [`${kind} ${result.width}×${result.height}`, `seed ${result.seed}`];
    if (result.duration_ms) parts.push(`${(result.duration_ms / 1000).toFixed(1)} s`);
    if (m.style_preset) parts.push(`style ${m.style_preset.name}`);
    if (m.reduced_from) parts.push("reduced settings (approved)");
    parts.push(result.saved ? "saved locally" : "not saved");
    return parts.join(" · ");
}

function imageLibraryState(result) {
    return (result && result.manifest && result.manifest.library) || { favorite: false, collections: [] };
}

function imageShowResult(result) {
    imageState.current = result;
    imageUi.frame.replaceChildren();
    const img = document.createElement("img");
    img.src = result.image;
    img.alt = `Generated image: ${(result.manifest && result.manifest.original_prompt) || "local image"}`;
    imageUi.frame.appendChild(img);
    imageUi.meta.textContent = imageDescribe(result);
    const saved = Boolean(result.saved && result.id);
    imageUi.quality.disabled = !saved || result.stage === "quality";
    imageUi.toChat.disabled = false;
    imageUi.remove.disabled = !saved;
    imageUi.remix.disabled = !result.manifest;
    imageUi.favorite.disabled = !saved;
    imageUi.exportBtn.disabled = !saved;
    imageUi.collections.disabled = imageUi.collectionsSave.disabled = !saved;
    imageUi.useCurrent.disabled = !saved;
    const lib = imageLibraryState(result);
    imageSetFavoriteButton(imageUi.favorite, lib.favorite);
    imageUi.collections.value = (lib.collections || []).join(", ");
    for (const slot of imageState.variationSlots) slot.figure.classList.toggle("is-current", slot.id && slot.id === result.id);
}

function imageSetFavoriteButton(button, on) {
    if (!button) return;
    button.textContent = on ? "★ Favorited" : "☆ Favorite";
    button.setAttribute("aria-pressed", on ? "true" : "false");
}

async function imageCall(path, options = {}) {
    const response = await fetch(routerEndpoint(path), {
        ...options,
        headers: authHeaders({ "Content-Type": "application/json", ...(options.headers || {}) }),
    });
    let payload = null;
    try { payload = await response.json(); } catch (_error) { payload = null; }
    return { response, payload };
}

function imageErrorText(detail, fallback) {
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => d.msg || "").filter(Boolean).join("; ") || fallback;
    return (detail && detail.message) || fallback;
}

function imageHandleBlocked(detail, retry) {
    if (detail && detail.code === "hardware_limit") {
        const p = detail.proposed || {};
        const reduced = [`${p.width}×${p.height}`, `${p.steps} steps`];
        if (p.quality_scale) reduced.push(`quality scale ${p.quality_scale}×`);
        imageUi.hardwareText.textContent = `${detail.message} Proposed: ${reduced.join(", ")}.`;
        imageUi.hardware.hidden = false;
        imageState.pending = retry;
        imageSetStatus("Waiting for your approval. Nothing was generated.");
        return true;
    }
    if (detail && (detail.code === "review_required" || detail.code === "suggest_only")) {
        imageShowReview(
            detail.code === "suggest_only" ? "Suggestion only" : "Review before generating",
            detail.message,
            detail.prompt_for_model || imageState.structured || imageUi.prompt.value,
        );
        imageState.pending = retry;
        imageSetStatus("Waiting for your review. Nothing was generated.");
        return true;
    }
    return false;
}

// -- queue ---------------------------------------------------------------------------

function imageRenderQueue() {
    if (!imageUi.queue) return;
    const jobs = imageState.jobs.slice(0, 12);
    imageUi.queue.replaceChildren();
    const active = jobs.filter((j) => j.status === "queued" || j.status === "running").length;
    imageUi.queueMeta.textContent = active ? `${active} active · one GPU job at a time` : "One GPU job at a time";
    for (const job of jobs) {
        const li = document.createElement("li");
        li.dataset.jobId = job.id;
        li.dataset.status = job.status;
        const label = document.createElement("span");
        label.className = "image-queue-label";
        label.textContent = job.label;
        label.title = job.label;
        const right = document.createElement("span");
        const status = document.createElement("span");
        status.className = "image-queue-status";
        status.textContent = imageTools.jobStatusText(job);
        right.appendChild(status);
        if (job.status === "queued" || job.status === "running") {
            const cancel = document.createElement("button");
            cancel.type = "button";
            cancel.textContent = "Cancel";
            cancel.setAttribute("aria-label", `Cancel ${job.label}`);
            cancel.addEventListener("click", () => imageCancelJob(job.id));
            right.append(" ", cancel);
        }
        const bar = document.createElement("progress");
        bar.max = 1;
        bar.value = imageTools.jobFraction(job);
        li.append(label, right, bar);
        imageUi.queue.appendChild(li);
    }
}

async function imagePollJobs() {
    imageState.pollTimer = null;
    try {
        const { response, payload } = await imageCall("/image/jobs");
        if (!response.ok) throw new Error("Queue unavailable");
        imageState.jobs = payload.jobs || [];
        imageRenderQueue();
        for (const job of imageState.jobs) {
            const watch = imageState.watched.get(job.id);
            if (watch && !["queued", "running"].includes(job.status)) {
                imageState.watched.delete(job.id);
                await watch.onDone(job);
            }
        }
        const active = imageState.jobs.some((j) => j.status === "queued" || j.status === "running");
        if (active || imageState.watched.size) imageSchedulePoll();
    } catch (error) {
        imageSetStatus(error.message);
        if (imageState.watched.size) imageSchedulePoll(1500);
    }
}

function imageSchedulePoll(delay = 400) {
    if (!imageState.pollTimer) imageState.pollTimer = setTimeout(imagePollJobs, delay);
}

async function imageCancelJob(id) {
    await imageCall(`/image/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" });
    imageSchedulePoll(50);
}

async function imageJobResult(job) {
    const { response, payload } = await imageCall(`/image/jobs/${encodeURIComponent(job.id)}`);
    if (!response.ok) throw new Error("Job result unavailable");
    const result = payload.result;
    if (!result.image && result.id) result.image = await imageFetchBlobUrl(result.id, "file");
    return result;
}

function imageWatch(job, onDone) {
    imageState.watched.set(job.id, { onDone });
    imageSchedulePoll(100);
}

async function imageSubmit(path, body, retry) {
    const { response, payload } = await imageCall(path, { method: "POST", body: JSON.stringify(body) });
    const detail = payload && payload.detail;
    if (!response.ok) {
        if (imageHandleBlocked(detail, retry)) return null;
        throw new Error(imageErrorText(detail, "Image generation failed"));
    }
    return payload.jobs || [];
}

function imageFinishSingle(job) {
    return async () => {
        const latest = imageState.jobs.find((j) => j.id === job.id) || job;
        if (latest.status === "done") {
            const result = await imageJobResult(latest);
            imageShowResult(result);
            imageSetStatus("");
            imageRefreshLibrary();
        } else {
            imageSetStatus(latest.status === "cancelled" ? "Cancelled. Nothing was saved." : (latest.error || "Image generation failed"));
        }
    };
}

async function imageGenerate(extra = {}) {
    const body = imageRequestBody(extra);
    if (!body.prompt) { imageSetStatus("Enter an image prompt first"); imageUi.prompt.focus(); return; }
    if (body.mode !== "txt2img" && !body.source_image_id && !body.source_image) { imageSetStatus("Choose a source image first"); return; }
    if (body.mode === "inpaint" && !body.mask) { imageSetStatus("Paint the area to repaint on the source image first"); return; }
    imageHidePanels();
    imageUi.variationGrid.hidden = true;
    imageState.variationSlots = [];
    imageUi.generate.disabled = true;
    try {
        const jobs = await imageSubmit("/image/jobs", body, (more) => imageGenerate({ ...extra, ...more }));
        if (!jobs) return;
        imageSetStatus(jobs[0].position > 1 ? `Queued · #${jobs[0].position} in line` : "Generating locally…");
        imageWatch(jobs[0], imageFinishSingle(jobs[0]));
    } catch (error) {
        imageSetStatus(error.message);
    } finally {
        imageUi.generate.disabled = false;
    }
}

async function imageVariations(extra = {}) {
    const body = imageRequestBody({ count: 4, ...extra });
    if (!body.prompt) { imageSetStatus("Enter an image prompt first"); imageUi.prompt.focus(); return; }
    if (body.mode !== "txt2img" && !body.source_image_id && !body.source_image) { imageSetStatus("Choose a source image first"); return; }
    if (body.mode === "inpaint" && !body.mask) { imageSetStatus("Paint the area to repaint on the source image first"); return; }
    imageHidePanels();
    imageUi.variations.disabled = true;
    try {
        const jobs = await imageSubmit("/image/jobs", body, (more) => imageVariations({ ...extra, ...more }));
        if (!jobs) return;
        imageUi.variationGrid.replaceChildren();
        imageUi.variationGrid.hidden = false;
        imageState.variationSlots = jobs.map((job) => {
            const figure = document.createElement("figure");
            figure.textContent = `Seed ${job.meta.seed} · waiting`;
            imageUi.variationGrid.appendChild(figure);
            const slot = { job, figure, id: null, result: null };
            figure.addEventListener("click", () => { if (slot.result) imageShowResult(slot.result); });
            return slot;
        });
        imageSetStatus(`Queued 4 variations (seeds ${jobs[0].meta.seed}–${jobs[3].meta.seed}), one after another.`);
        for (const slot of imageState.variationSlots) {
            imageWatch(slot.job, async () => {
                const latest = imageState.jobs.find((j) => j.id === slot.job.id) || slot.job;
                if (latest.status !== "done") { slot.figure.textContent = `Seed ${slot.job.meta.seed} · ${latest.status}`; return; }
                slot.result = await imageJobResult(latest);
                slot.id = slot.result.id;
                const img = document.createElement("img");
                img.src = slot.result.image;
                img.alt = `Variation, seed ${slot.result.seed}`;
                slot.figure.replaceChildren(img);
                if (!imageState.current || imageState.variationSlots.every((s) => s.id !== imageState.current.id)) imageShowResult(slot.result);
                if (imageState.variationSlots.every((s) => s.result || s.figure.textContent.includes("cancelled") || s.figure.textContent.includes("failed"))) {
                    imageSetStatus("Variations finished.");
                    imageRefreshLibrary();
                }
            });
        }
    } catch (error) {
        imageSetStatus(error.message);
    } finally {
        imageUi.variations.disabled = false;
    }
}

async function imageQualityPass(extra = {}) {
    const current = imageState.current;
    if (!current || !current.id) return;
    imageHidePanels();
    imageUi.quality.disabled = true;
    try {
        const body = { prompt_behavior: imageUi.behavior.value, approval_mode: imageUi.approval.value, save: imageUi.save.checked, background: true, ...extra };
        const jobs = await imageSubmit(`/image/${encodeURIComponent(current.id)}/quality`, body, (more) => imageQualityPass({ ...extra, ...more }));
        if (!jobs) return;
        imageSetStatus("Quality pass queued on the same seed…");
        imageWatch(jobs[0], imageFinishSingle(jobs[0]));
    } catch (error) {
        imageSetStatus(error.message);
        imageUi.quality.disabled = false;
    }
}

async function imageEnhance() {
    const prompt = imageUi.prompt.value.trim();
    if (!prompt) { imageSetStatus("Enter an image prompt first"); return; }
    imageUi.enhance.disabled = true;
    imageSetStatus("Asking a local model for a clearer prompt…");
    try {
        const { response, payload } = await imageCall("/image/enhance", {
            method: "POST", body: JSON.stringify({ prompt, prompt_behavior: imageUi.behavior.value }),
        });
        if (!response.ok) throw new Error((payload && payload.detail) || "Prompt enhancement failed");
        imageState.enhanced = true;
        if (!payload.usable_for_generation) {
            imageShowReview("Suggestion", "Prompt behavior is 'Suggest only'. Copy anything you like into your prompt; the model receives only your wording.", payload.proposed);
            imageSetStatus("");
            return;
        }
        imageState.structured = payload.proposed;
        if (imageUi.behavior.value === "auto" && imageUi.approval.value === "none") {
            imageSetStatus("Rewrite applied automatically. Generate when ready.");
            return;
        }
        imageShowReview(payload.material_change ? "Review the rewrite" : "Formatting only",
            payload.material_change ? "This rewrite changes the wording. Edit it if needed, then approve." : "Only formatting changed.",
            payload.proposed);
        imageSetStatus("");
    } catch (error) {
        imageSetStatus(error.message);
    } finally {
        imageUi.enhance.disabled = false;
    }
}

// -- sources and the mask editor -----------------------------------------------------

function imageUpdateModeUi() {
    const mode = imageUi.mode.value;
    imageUi.sourceBlock.hidden = mode === "txt2img";
    const showMask = mode === "inpaint" && Boolean(imageState.source);
    imageUi.maskTools.hidden = mode !== "inpaint";
    imageUi.maskWrap.hidden = !imageState.source;
    imageUi.maskCanvas.hidden = !showMask;
    if (mode === "inpaint" && Number(imageUi.strength.value) < 0.8) imageUi.strength.value = "0.9";
    imageUi.strengthValue.textContent = Number(imageUi.strength.value).toFixed(2);
}

function imageLoadImage(src) {
    return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve(img);
        img.onerror = () => reject(new Error("Could not read that image"));
        img.src = src;
    });
}

async function imageSetSource(source, previewUrl, label) {
    imageState.source = source;
    const img = await imageLoadImage(previewUrl);
    imageUi.sourcePreview.src = previewUrl;
    imageUi.maskCanvas.width = img.naturalWidth;
    imageUi.maskCanvas.height = img.naturalHeight;
    imageMaskClear();
    imageUi.sourceMeta.textContent = `${label} · ${img.naturalWidth}×${img.naturalHeight}`;
    // Match the output size to the source's shape when a preset fits it.
    const ratio = img.naturalWidth / img.naturalHeight;
    let best = null;
    for (const option of imageUi.size.options) {
        const [w, h] = option.value.split("x").map(Number);
        const score = Math.abs(w / h - ratio);
        if (!best || score < best.score - 1e-6 || (Math.abs(score - best.score) < 1e-6 && w * h > best.area && w * h <= 768 * 768 * 1.2)) best = { option, score, area: w * h };
    }
    if (best) imageUi.size.value = best.option.value;
    imageUpdateModeUi();
}

async function imageSourceFromFile(file) {
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) { imageSetStatus("Source images must be under 8 MB"); return; }
    const raw = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error("Could not read that file"));
        reader.readAsDataURL(file);
    });
    // Re-encode through a canvas: every upload becomes a plain PNG with no embedded metadata.
    const img = await imageLoadImage(raw);
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    canvas.getContext("2d").drawImage(img, 0, 0);
    const dataUrl = canvas.toDataURL("image/png");
    await imageSetSource({ dataUrl }, dataUrl, `Upload: ${file.name}`);
}

async function imageSourceFromLibrary(id, url) {
    await imageSetSource({ id }, url || await imageFetchBlobUrl(id, "file"), `Library image ${id.slice(-8)}`);
}

function imageMaskClear() {
    const ctx = imageUi.maskCanvas.getContext("2d");
    ctx.clearRect(0, 0, imageUi.maskCanvas.width, imageUi.maskCanvas.height);
    imageState.maskDirty = false;
}

function imageMaskDataUrl() {
    const canvas = imageUi.maskCanvas;
    if (!canvas.width || !canvas.height) return undefined;
    const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
    if (!imageTools.hasMaskPixels(data.data)) return undefined;
    const out = document.createElement("canvas");
    out.width = canvas.width;
    out.height = canvas.height;
    out.getContext("2d").putImageData(new ImageData(imageTools.maskFromAlpha(data.data), canvas.width, canvas.height), 0, 0);
    return out.toDataURL("image/png");
}

function imageMaskPaint(event) {
    const canvas = imageUi.maskCanvas;
    const rect = canvas.getBoundingClientRect();
    const scale = canvas.width / rect.width;
    const x = (event.clientX - rect.left) * scale;
    const y = (event.clientY - rect.top) * scale;
    const ctx = canvas.getContext("2d");
    const radius = (Number(imageUi.brush.value) / 2) * scale;
    ctx.fillStyle = "rgba(255, 40, 40, 1)";
    ctx.beginPath();
    if (imageState.lastPaint) {
        ctx.lineWidth = radius * 2;
        ctx.lineCap = "round";
        ctx.strokeStyle = ctx.fillStyle;
        ctx.moveTo(imageState.lastPaint.x, imageState.lastPaint.y);
        ctx.lineTo(x, y);
        ctx.stroke();
        ctx.beginPath();
    }
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fill();
    imageState.lastPaint = { x, y };
    imageState.maskDirty = true;
}

// -- presets -------------------------------------------------------------------------

async function imageLoadPresets() {
    try {
        const { response, payload } = await imageCall("/image/presets");
        if (!response.ok) return;
        imageApplyPresets(payload);
    } catch (_error) { /* the built-in sizes stay */ }
}

function imageApplyPresets(payload) {
    imageState.presets = { aspects: payload.aspects || imageState.presets.aspects, styles: payload.styles || [], negatives: payload.negatives || [] };
    const current = imageUi.size.value;
    imageUi.size.replaceChildren();
    for (const option of imageTools.sizeOptions(imageState.presets.aspects, current)) {
        imageUi.size.appendChild(new Option(option.label, option.value, false, option.value === current));
    }
    const style = imageUi.style.value;
    imageUi.style.replaceChildren(new Option("No style", ""));
    for (const preset of imageState.presets.styles) imageUi.style.appendChild(new Option(preset.name, preset.id, false, preset.id === style));
    imageUi.negativeChips.replaceChildren();
    for (const preset of imageState.presets.negatives) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.textContent = `+ ${preset.name}`;
        chip.title = preset.text;
        chip.addEventListener("click", () => { imageUi.negative.value = imageTools.appendNegative(imageUi.negative.value, preset.text); });
        imageUi.negativeChips.appendChild(chip);
    }
    imageRenderPresetEditor();
}

function imageRenderPresetEditor() {
    const list = imageState.presets[imageUi.presetKind.value] || [];
    const keep = imageUi.presetPick.value;
    imageUi.presetPick.replaceChildren(new Option("New preset…", ""));
    for (const preset of list) imageUi.presetPick.appendChild(new Option(preset.name, preset.id, false, preset.id === keep));
    const chosen = list.find((p) => p.id === imageUi.presetPick.value);
    imageUi.presetName.value = chosen ? chosen.name : "";
    imageUi.presetText.value = chosen ? chosen.text : "";
    imageUi.presetDelete.disabled = !chosen;
}

async function imageSavePresets(kind, list) {
    const { response, payload } = await imageCall("/image/presets", { method: "PUT", body: JSON.stringify({ [kind]: list }) });
    if (!response.ok) throw new Error(imageErrorText(payload && payload.detail, "Could not save presets"));
    imageApplyPresets(payload);
}

async function imagePresetSave() {
    const kind = imageUi.presetKind.value;
    const name = imageUi.presetName.value.trim();
    const text = imageUi.presetText.value.trim();
    if (!name || !text) { imageSetStatus("A preset needs a name and text"); return; }
    const list = (imageState.presets[kind] || []).map((p) => ({ ...p }));
    const id = imageUi.presetPick.value;
    const existing = list.find((p) => p.id === id);
    if (existing) Object.assign(existing, { name, text });
    else list.push({ name, text });
    try {
        await imageSavePresets(kind, list);
        imageSetStatus(`Saved preset "${name}" on this machine.`);
    } catch (error) { imageSetStatus(error.message); }
}

async function imagePresetDelete() {
    const kind = imageUi.presetKind.value;
    const id = imageUi.presetPick.value;
    if (!id) return;
    try {
        await imageSavePresets(kind, (imageState.presets[kind] || []).filter((p) => p.id !== id));
        imageUi.presetPick.value = "";
        imageRenderPresetEditor();
        imageSetStatus("Preset deleted.");
    } catch (error) { imageSetStatus(error.message); }
}

async function imagePresetReset() {
    if (!window.confirm("Replace your style and negative presets with the defaults?")) return;
    const { response, payload } = await imageCall("/image/presets/reset", { method: "POST" });
    if (response.ok) { imageApplyPresets(payload); imageSetStatus("Presets restored to the defaults."); }
}

// -- remix, favorites, collections, export -------------------------------------------

async function imageRemix(manifest) {
    const f = imageTools.remixFields(manifest);
    imageUi.prompt.value = f.prompt;
    imageUi.negative.value = f.negative;
    imageUi.seed.value = f.seed === null ? "" : String(f.seed);
    const size = `${f.width}x${f.height}`;
    if (![...imageUi.size.options].some((o) => o.value === size)) imageUi.size.prepend(new Option(`Custom · ${f.width} × ${f.height}`, size));
    imageUi.size.value = size;
    imageUi.steps.value = String(f.steps);
    imageUi.cfg.value = String(f.cfg);
    imageUi.sampler.value = f.sampler;
    imageUi.scheduler.value = f.scheduler;
    imageUi.style.value = [...imageUi.style.options].some((o) => o.value === f.stylePreset) ? f.stylePreset : "";
    imageUi.mode.value = f.mode;
    imageUi.strength.value = String(f.strength);
    imageState.structured = null;
    imageState.enhanced = false;
    imageState.source = null;
    let note = "Remix loaded: prompt, seed, size and settings.";
    if (f.sourceImageId) {
        try { await imageSourceFromLibrary(f.sourceImageId); } catch (_error) { note += " Its source image is no longer in the library; choose one."; }
    } else if (f.needsNewSource) {
        note += " The original upload is not kept; choose the source again.";
    }
    if (f.needsNewMask) note += " Paint the mask again.";
    imageUpdateModeUi();
    imageSetStatus(note);
    imageUi.prompt.focus();
}

async function imageToggleFavorite(id, on) {
    const { response, payload } = await imageCall(`/image/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ favorite: on }) });
    if (!response.ok) { imageSetStatus("Could not update favorite"); return null; }
    if (imageState.current && imageState.current.id === id) {
        imageState.current.manifest = payload;
        imageSetFavoriteButton(imageUi.favorite, payload.library.favorite);
    }
    if (imageState.detail && imageState.detail.id === id) {
        imageState.detail = payload;
        imageSetFavoriteButton(imageUi.detailFavorite, payload.library.favorite);
    }
    imageSetStatus(on ? "Favorited: kept past the retention window." : "Removed from favorites.");
    imageRefreshLibrary();
    return payload;
}

async function imageSaveCollections() {
    const current = imageState.current;
    if (!current || !current.id) return;
    const collections = imageTools.parseCollections(imageUi.collections.value);
    const { response, payload } = await imageCall(`/image/${encodeURIComponent(current.id)}`, { method: "PATCH", body: JSON.stringify({ collections }) });
    if (!response.ok) { imageSetStatus(imageErrorText(payload && payload.detail, "Could not save collections")); return; }
    current.manifest = payload;
    imageUi.collections.value = payload.library.collections.join(", ");
    imageSetStatus(collections.length ? `In ${collections.length} collection${collections.length === 1 ? "" : "s"}.` : "Removed from all collections.");
    imageRefreshLibrary();
}

async function imageDownload(path, options, fallbackName) {
    const response = await fetch(routerEndpoint(path), { ...options, headers: authHeaders({ "Content-Type": "application/json", ...((options && options.headers) || {}) }) });
    if (!response.ok) throw new Error("Export failed");
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    const url = URL.createObjectURL(await response.blob());
    const link = Object.assign(document.createElement("a"), { href: url, download: match ? match[1] : fallbackName });
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    return match ? match[1] : fallbackName;
}

async function imageExportOne(id) {
    const metadata = imageUi.exportStrip.checked ? "strip" : "embed";
    try {
        const name = await imageDownload(`/image/${encodeURIComponent(id)}/export?metadata=${metadata}`, {}, `${id}.png`);
        imageSetStatus(metadata === "strip" ? `Exported ${name} with no metadata.` : `Exported ${name} with its generation record embedded.`);
    } catch (error) { imageSetStatus(error.message); }
}

async function imageExportZip() {
    const ids = [...imageState.selected];
    if (!ids.length) return;
    const metadata = imageUi.exportStrip.checked ? "strip" : "embed";
    try {
        const name = await imageDownload("/image/export", { method: "POST", body: JSON.stringify({ ids, metadata }) }, "davellm-images.zip");
        imageSetStatus(`Exported ${ids.length} image${ids.length === 1 ? "" : "s"} as ${name}.`);
    } catch (error) { imageSetStatus(error.message); }
}

// -- gallery and detail view ---------------------------------------------------------

async function imageFetchBlobUrl(id, kind = "file") {
    const response = await fetch(routerEndpoint(`/image/${encodeURIComponent(id)}/${kind}`), { headers: authHeaders() });
    if (!response.ok) throw new Error("Image unavailable");
    const url = URL.createObjectURL(await response.blob());
    imageState.objectUrls.push(url);
    return url;
}

function imageGalleryFilters() {
    return {
        q: imageUi.search.value, since: imageUi.since.value, until: imageUi.until.value,
        model: imageUi.modelFilter.value, seed: imageUi.seedFilter.value,
        favorite: imageUi.favFilter.checked, collection: imageUi.collectionFilter.value,
    };
}

function imageFillSelect(select, values, allLabel) {
    const keep = select.value;
    select.replaceChildren(new Option(allLabel, ""));
    for (const value of values) select.appendChild(new Option(value.label || value, value.value || value, false, (value.value || value) === keep));
}

async function imageRefreshLibrary() {
    if (!imageUi.library) return;
    const keepUrls = new Set([imageState.current && imageState.current.image, imageUi.sourcePreview && imageUi.sourcePreview.src,
        ...imageState.variationSlots.map((s) => s.result && s.result.image)]);
    imageState.objectUrls = imageState.objectUrls.filter((url) => { if (keepUrls.has(url)) return true; URL.revokeObjectURL(url); return false; });
    try {
        const { response, payload } = await imageCall(`/image/library${imageTools.libraryQuery(imageGalleryFilters())}`);
        if (!response.ok) throw new Error(imageErrorText(payload && payload.detail, "Library unavailable"));
        const images = payload.images || [];
        const storage = payload.storage || {};
        const facets = payload.facets || {};
        imageFillSelect(imageUi.modelFilter, facets.models || [], "All models");
        imageFillSelect(imageUi.collectionFilter, (facets.collections || []).map((c) => ({ value: c.name, label: `${c.name} (${c.count})` })), "All collections");
        const shown = payload.total === storage.count ? `${storage.count} saved` : `${payload.total} of ${storage.count} shown`;
        imageUi.libraryMeta.textContent = `${shown} · ${storage.favorites || 0} favorites · kept ${storage.retention_days ? `${storage.retention_days} days` : "until deleted"} · local disk`;
        imageUi.purge.disabled = !storage.count;
        const ids = new Set(images.map((i) => i.id));
        for (const id of [...imageState.selected]) if (!ids.has(id)) imageState.selected.delete(id);
        imageUi.exportZip.disabled = imageState.selected.size === 0;
        imageUi.exportZip.textContent = imageState.selected.size ? `Export ${imageState.selected.size} selected (.zip)` : "Export selected (.zip)";
        imageUi.library.replaceChildren();
        for (const item of images) {
            const li = document.createElement("li");
            li.dataset.imageId = item.id;
            li.classList.toggle("is-selected", imageState.selected.has(item.id));
            const pick = document.createElement("input");
            pick.type = "checkbox";
            pick.className = "image-pick";
            pick.checked = imageState.selected.has(item.id);
            pick.setAttribute("aria-label", `Select image ${item.id}`);
            pick.addEventListener("change", () => {
                if (pick.checked) imageState.selected.add(item.id); else imageState.selected.delete(item.id);
                li.classList.toggle("is-selected", pick.checked);
                imageUi.exportZip.disabled = imageState.selected.size === 0;
                imageUi.exportZip.textContent = imageState.selected.size ? `Export ${imageState.selected.size} selected (.zip)` : "Export selected (.zip)";
            });
            const img = document.createElement("img");
            img.alt = item.original_prompt || "Saved image";
            img.title = item.original_prompt || "";
            img.loading = "lazy";
            img.addEventListener("click", () => imageOpenDetail(item));
            imageFetchBlobUrl(item.id, "thumb").then((url) => { img.src = url; }).catch(() => { img.alt = "Unavailable"; });
            const row = document.createElement("div");
            row.className = "image-library-row";
            const label = document.createElement("span");
            const mode = (item.settings && item.settings.mode) || "txt2img";
            label.textContent = `${item.stage === "quality" ? "Q" : ({ img2img: "I2I", inpaint: "Inp" }[mode] || "D")} · ${item.seed}`;
            const del = document.createElement("button");
            del.type = "button";
            del.textContent = "Delete";
            del.setAttribute("aria-label", `Delete image ${item.id}`);
            del.addEventListener("click", () => imageDelete(item.id));
            row.append(label, del);
            li.append(pick, img, row);
            if (item.library && item.library.favorite) li.appendChild(Object.assign(document.createElement("span"), { className: "image-fav", textContent: "★", title: "Favorite" }));
            imageUi.library.appendChild(li);
        }
        if (!images.length) imageUi.library.appendChild(Object.assign(document.createElement("li"), { className: "image-empty", textContent: storage.count ? "No images match these filters." : "No saved images yet." }));
    } catch (error) {
        imageUi.libraryMeta.textContent = error.message;
    }
}

async function imageOpenDetail(item) {
    imageState.detail = item;
    imageUi.detail.hidden = false;
    imageUi.detailImg.alt = item.original_prompt || "Saved image";
    imageUi.detailImg.src = await imageFetchBlobUrl(item.id, "file");
    const s = item.settings || {};
    const rows = [
        ["Prompt", item.original_prompt],
        ["Sent to model", item.structured_prompt !== item.original_prompt ? item.structured_prompt : "(same as prompt)"],
        ["Negative", item.negative_prompt || "none"],
        ["Seed", item.seed],
        ["Size", `${item.output && item.output.width} × ${item.output && item.output.height}`],
        ["Mode", `${s.mode || "txt2img"}${s.strength !== undefined ? ` · strength ${s.strength}` : ""}`],
        ["Steps · CFG", `${s.steps} · ${s.cfg}`],
        ["Sampler", `${s.sampler} / ${s.scheduler}`],
        ["Style", item.style_preset ? item.style_preset.name : "none"],
        ["Model", `${(item.model || {}).checkpoint} · ${(item.model || {}).workflow_version}`],
        ["Source", item.source ? (item.source.kind === "library" ? `library ${item.source.id}` : "upload (not kept)") : "none"],
        ["Created (UTC)", item.created_utc],
        ["Collections", ((item.library || {}).collections || []).join(", ") || "none"],
        ["Time", item.duration_ms ? `${(item.duration_ms / 1000).toFixed(1)} s` : ""],
    ];
    imageUi.detailMeta.replaceChildren();
    for (const [key, value] of rows) {
        imageUi.detailMeta.append(Object.assign(document.createElement("dt"), { textContent: key }),
            Object.assign(document.createElement("dd"), { textContent: value === undefined || value === null ? "" : String(value) }));
    }
    imageSetFavoriteButton(imageUi.detailFavorite, (item.library || {}).favorite);
    imageUi.detail.scrollIntoView({ block: "nearest" });
}

function imageDetailAsResult(item) {
    return {
        id: item.id, saved: true, image: imageUi.detailImg.src, seed: item.seed, stage: item.stage,
        width: item.output && item.output.width, height: item.output && item.output.height,
        duration_ms: item.duration_ms || 0, manifest: item,
    };
}

async function imageDelete(id) {
    const { response } = await imageCall(`/image/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (!response.ok) { imageSetStatus("Delete failed"); return; }
    if (imageState.current && imageState.current.id === id) {
        imageState.current = null;
        imageUi.frame.replaceChildren(Object.assign(document.createElement("span"), { textContent: "Deleted" }));
        imageUi.meta.textContent = "";
        for (const button of [imageUi.quality, imageUi.remove, imageUi.toChat, imageUi.remix, imageUi.favorite, imageUi.exportBtn, imageUi.collectionsSave, imageUi.collections]) button.disabled = true;
    }
    if (imageState.detail && imageState.detail.id === id) { imageState.detail = null; imageUi.detail.hidden = true; }
    imageState.selected.delete(id);
    imageSetStatus("Image and its record deleted from disk.");
    imageRefreshLibrary();
}

async function imagePurge() {
    if (!window.confirm("Delete every saved image and its prompt record from this machine, favorites included? This cannot be undone.")) return;
    const { response, payload } = await imageCall("/image/purge", { method: "POST", body: JSON.stringify({ confirm: "DELETE ALL IMAGES" }) });
    imageSetStatus(response.ok ? `Deleted ${payload.deleted} images.` : "Purge failed");
    imageState.selected.clear();
    imageUi.detail.hidden = true;
    imageRefreshLibrary();
}

async function imageAddToChat() {
    const current = imageState.current;
    if (!current) return;
    let convo = currentConversation();
    if (!convo) {
        await createNewConversation();
        convo = currentConversation();
    }
    // DLQ-10: the router stores a reference to the library image, so it survives a reload.
    const res = await fetch(routerEndpoint(`/conversations/${encodeURIComponent(state.sessionId)}/images`), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ image_id: current.id }),
    });
    if (!res.ok) {
        imageSetStatus(httpErrorMessage(res.status, await res.text()));
        return;
    }
    convo.messages.push((await res.json()).message);
    state.autoScroll = true;
    renderMessages();
    if (imageStatus) imageStatus.textContent = `Generated locally · seed ${current.seed}`;
}

function openImageDialog() {
    if (!imageUi.dialog) return;
    const composerText = promptInput.value.trim();
    if (composerText && !imageUi.prompt.value.trim()) imageUi.prompt.value = composerText;
    imageLoadModes();
    imageHidePanels();
    imageUpdateModeUi();
    if (!imageUi.dialog.open) imageUi.dialog.showModal();
    imageLoadPresets();
    imageRefreshLibrary();
    imageSchedulePoll(50);
    imageUi.prompt.focus();
}

let imageSearchTimer = null;
function imageRefreshSoon() {
    clearTimeout(imageSearchTimer);
    imageSearchTimer = setTimeout(imageRefreshLibrary, 250);
}

generateImageBtn?.addEventListener("click", openImageDialog);
imageUi.generate?.addEventListener("click", () => imageGenerate());
imageUi.variations?.addEventListener("click", () => imageVariations());
imageUi.enhance?.addEventListener("click", imageEnhance);
imageUi.quality?.addEventListener("click", () => imageQualityPass());
imageUi.toChat?.addEventListener("click", imageAddToChat);
imageUi.remove?.addEventListener("click", () => imageState.current && imageDelete(imageState.current.id));
imageUi.remix?.addEventListener("click", () => imageState.current && imageRemix(imageState.current.manifest));
imageUi.favorite?.addEventListener("click", () => imageState.current && imageState.current.id
    && imageToggleFavorite(imageState.current.id, !imageLibraryState(imageState.current).favorite));
imageUi.exportBtn?.addEventListener("click", () => imageState.current && imageState.current.id && imageExportOne(imageState.current.id));
imageUi.collectionsSave?.addEventListener("click", imageSaveCollections);
imageUi.exportZip?.addEventListener("click", imageExportZip);
imageUi.purge?.addEventListener("click", imagePurge);
imageUi.behavior?.addEventListener("change", imageSaveModes);
imageUi.approval?.addEventListener("change", imageSaveModes);
imageUi.mode?.addEventListener("change", imageUpdateModeUi);
imageUi.strength?.addEventListener("input", () => { imageUi.strengthValue.textContent = Number(imageUi.strength.value).toFixed(2); });
imageUi.sourceFile?.addEventListener("change", () => imageSourceFromFile(imageUi.sourceFile.files[0]).catch((error) => imageSetStatus(error.message)));
imageUi.useCurrent?.addEventListener("click", () => imageState.current && imageState.current.id
    && imageSourceFromLibrary(imageState.current.id, imageState.current.image).catch((error) => imageSetStatus(error.message)));
imageUi.maskClear?.addEventListener("click", imageMaskClear);
imageUi.maskCanvas?.addEventListener("pointerdown", (event) => {
    imageUi.maskCanvas.setPointerCapture(event.pointerId);
    imageState.painting = true;
    imageState.lastPaint = null;
    imageMaskPaint(event);
});
imageUi.maskCanvas?.addEventListener("pointermove", (event) => { if (imageState.painting) imageMaskPaint(event); });
for (const type of ["pointerup", "pointercancel", "pointerleave"]) {
    imageUi.maskCanvas?.addEventListener(type, () => { imageState.painting = false; imageState.lastPaint = null; });
}
imageUi.presetKind?.addEventListener("change", () => { imageUi.presetPick.value = ""; imageRenderPresetEditor(); });
imageUi.presetPick?.addEventListener("change", imageRenderPresetEditor);
imageUi.presetSave?.addEventListener("click", imagePresetSave);
imageUi.presetDelete?.addEventListener("click", imagePresetDelete);
imageUi.presetReset?.addEventListener("click", imagePresetReset);
for (const input of [imageUi.search, imageUi.seedFilter]) input?.addEventListener("input", imageRefreshSoon);
for (const input of [imageUi.since, imageUi.until, imageUi.modelFilter, imageUi.collectionFilter, imageUi.favFilter]) input?.addEventListener("change", imageRefreshLibrary);
imageUi.detailClose?.addEventListener("click", () => { imageUi.detail.hidden = true; imageState.detail = null; });
imageUi.detailOpen?.addEventListener("click", () => imageState.detail && imageShowResult(imageDetailAsResult(imageState.detail)));
imageUi.detailRemix?.addEventListener("click", () => imageState.detail && imageRemix(imageState.detail));
imageUi.detailSource?.addEventListener("click", () => {
    if (!imageState.detail) return;
    if (imageUi.mode.value === "txt2img") imageUi.mode.value = "img2img";
    imageSourceFromLibrary(imageState.detail.id, imageUi.detailImg.src).then(() => imageSetStatus("Source set from the gallery.")).catch((error) => imageSetStatus(error.message));
});
imageUi.detailFavorite?.addEventListener("click", () => imageState.detail && imageToggleFavorite(imageState.detail.id, !(imageState.detail.library || {}).favorite));
imageUi.detailExport?.addEventListener("click", () => imageState.detail && imageExportOne(imageState.detail.id));
imageUi.detailDelete?.addEventListener("click", () => imageState.detail && imageDelete(imageState.detail.id));
imageUi.prompt?.addEventListener("input", () => { imageState.structured = null; imageState.enhanced = false; });
imageUi.approve?.addEventListener("click", () => {
    imageState.structured = imageUi.structured.value.trim() || null;
    const retry = imageState.pending;
    imageState.pending = null;
    imageUi.review.hidden = true;
    if (retry) retry({ approved: true, structured_prompt: imageState.structured || undefined });
    else imageGenerate({ approved: true });
});
imageUi.keepOriginal?.addEventListener("click", () => {
    imageState.structured = null;
    imageState.pending = null;
    imageUi.review.hidden = true;
    imageSetStatus("Using your original wording.");
});
imageUi.hardwareAccept?.addEventListener("click", () => {
    const retry = imageState.pending;
    imageState.pending = null;
    imageUi.hardware.hidden = true;
    if (retry) retry({ accept_reduction: true });
});
imageUi.hardwareCancel?.addEventListener("click", () => {
    imageState.pending = null;
    imageUi.hardware.hidden = true;
    imageSetStatus("Cancelled. Nothing was generated.");
});

refreshNodesBtn.onclick = fetchNodes;
newConvoBtn.onclick = createNewConversation;
loadModelsBtn.onclick = () => loadModelsFromNode();
warmModelBtn.onclick = () => warmSelectedModel();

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
    state.restoredSelection = false;
    state.selectionFallback = false;
    updateImageSupportNotice();
    updateAnticipationPreferences();
    updateContextStrip();
    renderPredictions();
});

promptInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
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
fileInput?.addEventListener("change", schedulePromptSizeCheck);
for (const control of [fileInput, imageInput, supportFlag]) control?.addEventListener("change", previewTools);
supportFlag?.addEventListener("change", schedulePromptSizeCheck);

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
    projectSelect.addEventListener("change", async (e) => {
        const snapshot = captureControlSnapshot();
        clearUndoState();
        await flushProjectNotepadSave();
        const chosen = e.target.value;
        if (chosen === "__create__") {
            await createProjectFlow();
            return;
        }
        selectedProjectId = chosen;
        localStorage.setItem("dave_project_id", selectedProjectId);
        if (!notepadPanel.hidden) {
            notepadLoadedProjectId = null;
            if (selectedProjectId) await loadProjectNotepad(selectedProjectId);
            else closeProjectNotepad();
        }
        await loadConversationsFromBackend();
        state.sessionId = null;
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
        renderConversationList();
        renderMessages();
        updateContextStrip();
    });
}

if (resyncBtn) {
    resyncBtn.addEventListener("click", resyncConversationInstructions);
}

if (editProjectBtn) {
    editProjectBtn.addEventListener("click", openProjectHomepage);
}

if (projectHomeClose) {
    projectHomeClose.addEventListener("click", () => {
        resetProjectHomeMotion();
        projectHomeDialog.close();
    });
}

if (projectHomeDialog) {
    projectHomeDialog.addEventListener("close", resetProjectHomeMotion);
}

if (projectHomeInstructions) {
    projectHomeInstructions.addEventListener("input", renderProjectBudget);
}

if (projectContextBudget) {
    projectContextBudget.addEventListener("input", renderProjectBudget);
}

if (saveProjectInstructionsBtn) {
    saveProjectInstructionsBtn.addEventListener("click", saveProjectInstructions);
}

if (projectFileForm) {
    projectFileForm.addEventListener("submit", uploadProjectReference);
}

if (projectFileInput) {
    projectFileInput.addEventListener("change", () => {
        const name = projectFileInput.files?.[0]?.name;
        const label = projectFileForm.querySelector(".project-file-drop span");
        if (label) label.textContent = name || "Choose a local reference";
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

if (fileInput) {
    fileInput.addEventListener("change", () => {
        if (fileInput.files && fileInput.files.length) {
            const file = fileInput.files[0];
            if (fileStatus) fileStatus.textContent = `Attached: ${file.name}`;
            maybePrefillForAttachment(detectAttachmentKind());
        } else if (fileStatus) {
            fileStatus.textContent = "";
        }
        renderPredictions();
    });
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

if (hfDownloadBtn) {
    hfDownloadBtn.addEventListener("click", downloadModelFromHF);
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
    btn.onclick = async () => {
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

async function pollMonitoringBadge() {
    if (!monitorBadge) return;
    try {
        const data = await fetch(routerEndpoint("/monitoring/health"), { headers: authHeaders() }).then(r => r.json());
        const hasFailures = Object.keys(data.model_health || {}).some(
            (k) => (data.model_health[k].failures || 0) > 0
        );
        if (hasFailures || (data.recent_errors && data.recent_errors.length)) {
            monitorBadge.classList.remove("hidden");
        } else {
            monitorBadge.classList.add("hidden");
        }
    } catch (e) {
        monitorBadge.classList.remove("hidden");
    }
}

// ---------------------------------------------
// INITIALIZATION
// ---------------------------------------------
async function init() {
    console.log("🚀 Initializing DaveLLM UI...");
    initTheme();
    initConsoleShell();
    renderMessages();
    initVisualViewport();
    anticipationRecord = readAnticipationRecord();
    if (!window.__DAVE_DESKTOP__ && !apiKey && !(await requestBrowserCredential())) {
        if (routeStatus) routeStatus.textContent = "A session API key is required to load DaveLLM.";
        return;
    }
    initRoutingControls();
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
    loadStats();
    updateStatsDisplay();
    renderSearchBox();
    await loadProjects();

    let restoredAnything = false;
    const preferredProjectId = anticipationRecord.preferences.lastProjectId || selectedProjectId;
    if (preferredProjectId && projects.some((item) => item.project_id === preferredProjectId)) {
        selectedProjectId = preferredProjectId;
        projectSelect.value = preferredProjectId;
        restoredAnything = true;
    } else if (preferredProjectId) {
        selectedProjectId = "";
        projectSelect.value = "";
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
    pollMonitoringBadge();
    setInterval(pollMonitoringBadge, 60000);
}

init();
function complexityScoreClient(text = "") {
    const t = text || "";
    let score = 0;
    if (t.includes("```") || (t.includes("{") && t.includes("}"))) score += 0.3;
    if ((t.match(/\?/g) || []).length >= 2) score += 0.2;
    if (t.length > 800) score += 0.2;
    return Math.min(1, score);
}
