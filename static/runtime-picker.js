// runtime-picker.js: node and model selection, warm-up, memory box
// Classic script loaded after app.js (see index.html); it shares app.js globals and
// runs no code that app.js needs before init(). DLQ-18 split it out of app.js.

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

// DLQ-31: the selected model's marks, in words, under the picker.
function renderModelCapabilities() {
    renderSelectedTools();  // DLQ-32: the tool modes follow what the selected model can do
    modelCapabilities.textContent = modelCapabilityMarks(getSelectedModelMeta()).join(" · ");
    renderThinkingControl();
}

// DLQ-33: the Thinking control offers what the selected model lists, with the saved choice selected.
// It stays hidden for a model with nothing to choose.
function renderThinkingControl() {
    const meta = getSelectedModelMeta();
    const chosen = thinkingSetting(meta, savedThinkingChoices());
    const options = thinkingOptions(meta);
    thinkingRow.hidden = options.length === 0;
    thinkingSelect.replaceChildren(...options.map((option) => {
        const item = document.createElement("option");
        item.textContent = option.label;
        item.selected = option.value === chosen;
        return item;
    }));
}

function chooseSelectedThinking() {
    const meta = getSelectedModelMeta();
    const option = thinkingOptions(meta)[thinkingSelect.selectedIndex];
    if (!meta || !option) return;
    chooseThinking(meta.id, option.value);
    updateContextStrip();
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
                opt.textContent = modelOptionLabel(meta);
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
        renderModelCapabilities();
        updateImageSupportNotice();
        updateContextStrip();
        renderPredictions();
        // DLQ-84: the Live view's Ready line follows the list, which is set here without a change event.
        if (typeof renderLivePreflight === "function") renderLivePreflight();
        return modelSelect.value;
    } catch (err) {
        if (stale()) return null;
        console.error("Failed to load models:", err);
        state.modelMeta = {};
        replaceSelectOptions(modelSelect, "Error loading models");
        modelSelect.disabled = false;
        renderModelCapabilities();
        updateContextStrip();
        renderPredictions();
        // DLQ-84: the Live view's Ready line follows the list, which is set here without a change event.
        if (typeof renderLivePreflight === "function") renderLivePreflight();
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
