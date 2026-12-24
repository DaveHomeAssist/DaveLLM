// computer-use.js: Live Computer Use viewport, timeline, and run controls.
// Classic script loaded after notifications.js. Shares app.js globals. DOM text only.

const LIVE_STATUS_LABELS = {
    idle: "Idle",
    checking: "Checking clicks",
    running: "Running",
    paused: "Paused",
    waiting_approval: "Waiting for you",
    completed: "Completed",
    stopped: "Stopped",
    approval_rejected: "You said no",
    approval_expired: "Approval timed out",
    step_limit: "Step limit reached",
    time_limit: "Time limit reached",
    model_error: "Model failed",
    model_timeout: "Model timed out",
    error_budget: "Kept failing",
    no_progress: "Nothing was changing",
    error: "Failed",
};
const LIVE_STEP_LABELS = {
    running: "Doing it now", done: "Done", partial: "Partly done", failed: "Failed", stopped: "Stopped first",
};
const LIVE_MODEL_ADVICE = "Pick a model that lists both vision and tools, such as qwen3.5 or qwen3-vl.";

let liveRunId = null;
let liveRun = null;
let liveStatus = null;       // the last /computer/status answer
let liveAbort = null;
let liveCursor = 0;
let liveTicket = 0;          // only the newest refresh may draw
let liveFrameKey = "";
let liveFrameUrl = null;
let liveStarting = false;

function liveEl(id) {
    return document.getElementById(id);
}

function liveSay(message, ready = false) {
    const box = liveEl("livePreflight");
    if (!box) return;
    box.dataset.ready = String(ready);
    box.textContent = message;
}

function liveStatusLabel(status) {
    return LIVE_STATUS_LABELS[status] || `Ended: ${String(status).replaceAll("_", " ")}`;
}

async function computerRequest(path, options = {}) {
    const response = await fetch(routerEndpoint(path), {
        ...options,
        headers: authHeaders({ "Content-Type": "application/json", ...(options.headers || {}) }),
    });
    if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        const error = new Error(typeof body.detail === "string" ? body.detail : `Computer Use request failed (${response.status})`);
        error.status = response.status;
        throw error;
    }
    return response.json();
}

// Ready or not ------------------------------------------------------------------------------------

function renderLivePreflight() {
    if (!liveStatus) return;
    const capability = liveStatus.capability || {};
    const modelId = modelSelect.value;
    if (!liveStatus.enabled) {
        liveSay("Computer Use is off. Set DAVE_ENABLE_TOOLS=true and DAVE_ENABLE_COMPUTER_USE=true, then restart.");
        return;
    }
    if (!capability.available) {
        liveSay(capability.reason || "Desktop control is not available on this host.");
        return;
    }
    if (!modelId) {
        liveSay(LIVE_MODEL_ADVICE);
        return;
    }
    const meta = state.modelMeta?.[modelId];
    const missing = [...(meta?.vision ? [] : ["vision"]), ...(modelLacksTools(meta) ? ["tools"] : [])];
    if (missing.length) {
        liveSay(`${modelId} does not list ${missing.join(" or ")}. ${LIVE_MODEL_ADVICE}`);
        return;
    }
    liveSay(`Ready · ${modelId}`, true);
}

function renderLiveMonitors(monitors) {
    const select = liveEl("liveMonitor");
    if (!select) return;
    const key = JSON.stringify(monitors);
    if (select.dataset.key === key) return;
    select.dataset.key = key;
    select.replaceChildren(...monitors.map((monitor) => {
        const option = document.createElement("option");
        option.value = String(monitor.id);
        option.textContent = `${monitor.id + 1}: ${monitor.name || "Monitor"}${monitor.width ? ` (${monitor.width}×${monitor.height})` : ""}`;
        return option;
    }));
}

async function renderLiveHotkey() {
    const box = liveEl("liveHotkey");
    if (!box) return;
    const hotkey = typeof window.__DAVE_STOP_HOTKEY__ === "function" ? await window.__DAVE_STOP_HOTKEY__().catch(() => "") : "";
    box.hidden = !hotkey;
    box.textContent = hotkey ? `${hotkey} stops it from any app.` : "";
}

async function refreshComputerUse() {
    try {
        liveStatus = await computerRequest("/computer/status");
        renderLivePreflight();
        renderLiveMonitors(liveStatus.capability?.monitors || []);
        await renderLiveHotkey();
        if (liveStatus.active_run_id && liveStatus.active_run_id !== liveRunId) {
            await showLiveRun(liveStatus.active_run_id);
            watchLiveRun(liveRunId);
        } else if (liveRunId) {
            await refreshLiveRun();
        }
    } catch (error) {
        liveSay(error.message);
    }
}

// Drawing a run -------------------------------------------------------------------------------------

function placeReticle(overlay, frame) {
    const img = liveEl("liveFrame");
    const reticle = liveEl("liveReticle");
    const badge = liveEl("liveActionBadge");
    const shown = Boolean(img && !img.hidden && overlay && overlay.frame_x != null && frame);
    if (reticle) reticle.hidden = !shown;
    if (badge) badge.hidden = !shown;
    if (!shown) return;
    const left = `${overlay.frame_x * img.clientWidth / Math.max(1, frame.scaled_width)}px`;
    const top = `${overlay.frame_y * img.clientHeight / Math.max(1, frame.scaled_height)}px`;
    for (const mark of [reticle, badge]) {
        mark.style.left = left;
        mark.style.top = top;
    }
    badge.textContent = overlay.preview || "Action";
}

async function loadLiveFrame(runId, frame) {
    const key = `${runId}:${frame.number}`;
    const img = liveEl("liveFrame");
    if (!img || key === liveFrameKey) return;
    const response = await fetch(routerEndpoint(`/computer/runs/${runId}/frame`), { headers: authHeaders() });
    if (!response.ok || runId !== liveRunId) return;
    const blob = await response.blob();
    if (liveFrameUrl) URL.revokeObjectURL(liveFrameUrl);
    liveFrameUrl = URL.createObjectURL(blob);
    liveFrameKey = key;
    img.onload = () => placeReticle(liveRun?.overlay, liveRun?.frame);
    img.src = liveFrameUrl;
    img.hidden = false;
    liveEl("liveViewportEmpty").hidden = true;
    liveEl("liveFrameMeta").textContent = `${frame.region ? "Close-up · " : ""}Monitor ${frame.monitor + 1} · ${frame.physical_width}×${frame.physical_height} · ${Math.round(Number(frame.scale) * 100)}% scale`;
}

function liveStepRow() {
    const row = document.createElement("li");
    const title = document.createElement("strong");
    const outcome = document.createElement("p");
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Step details";
    const body = document.createElement("p");
    details.append(summary, body);
    row.append(title, outcome, details);
    return row;
}

// Rows are kept and updated in place, so details you opened stay open.
function renderLiveTimeline(history) {
    const list = liveEl("liveTimeline");
    if (!list) return;
    const rows = [...list.children].slice(0, history.length);
    while (rows.length < history.length) rows.push(liveStepRow());
    history.forEach((item, index) => {
        const [title, outcome, details] = rows[index].children;
        rows[index].dataset.status = item.status || "done";
        title.textContent = `${index + 1}. ${item.preview || item.action}`;
        const expected = { met: ". ", timed_out: ", but " }[item.expected?.status];
        outcome.textContent = `${LIVE_STEP_LABELS[item.status] || "Done"}${expected ? `${expected}${item.expected.text}.` : ""}`;
        const where = item.screen_x == null ? "" : ` · at ${item.screen_x}, ${item.screen_y} on screen`;
        details.children[1].textContent = `${item.result || "In progress"}${where} · ${item.window || "unknown window"}`;
    });
    if (rows.length !== list.children.length || rows.some((row, index) => row !== list.children[index])) list.replaceChildren(...rows);
}

function renderLiveSummary(run) {
    const box = liveEl("liveSummary");
    if (!box) return;
    box.hidden = !run.finished;
    if (!run.finished) return;
    const heading = document.createElement("h3");
    heading.textContent = run.status === "completed" ? "What it did" : liveStatusLabel(run.status);
    const last = (run.history || []).at(-1);
    const lines = [run.reason, run.summary];
    if (run.status !== "completed") lines.push(last ? `Last action: ${last.preview} (${last.result})` : "Nothing was done on the desktop.");
    box.replaceChildren(heading, ...lines.filter(Boolean).map((line) => {
        const text = document.createElement("p");
        text.textContent = line;
        return text;
    }));
}

function renderLiveRun(run) {
    if (run.run_id !== liveRun?.run_id) {
        liveEl("liveMode").value = run.mode;
        liveEl("livePrompt").value ||= run.prompt || "";
    }
    liveRun = run;
    const pill = liveEl("liveStatusPill");
    pill.dataset.status = run.status;
    pill.textContent = liveStatusLabel(run.status);
    liveEl("liveRunMeta").textContent = `Step ${run.step || 0} · ${Number(run.elapsed_s || 0).toFixed(1)} s`;
    liveEl("liveThought").textContent = run.thought || "What the model says, and each step it takes, will show here.";
    const check = run.click_check;
    liveEl("liveClickCheck").hidden = !check?.asks;
    liveEl("liveClickCheck").textContent = check?.asks
        ? `This model hit ${check.hits} of ${check.targets} practice targets, so it asks before every click.` : "";
    const { loaded = [], left_out: leftOut = [] } = run.skills || {};
    liveEl("liveSkills").hidden = !loaded.length && !leftOut.length;
    liveEl("liveSkills").textContent = `Skills: ${loaded.join(", ") || "none"}.${leftOut.length
        ? ` Left out because the model's window is too small: ${leftOut.join(", ")}.` : ""}`;
    renderLiveTimeline(run.history || []);
    liveEl("liveApproval").hidden = !run.pending;
    liveEl("liveApprovalPreview").textContent = run.pending?.preview || "";
    renderLiveSummary(run);
    liveEl("liveStart").disabled = !run.finished;
    liveEl("livePause").disabled = run.finished || run.status === "paused";
    liveEl("liveResume").disabled = run.status !== "paused";
    liveEl("liveContinue").hidden = !run.can_continue;
    placeReticle(run.overlay, run.frame);
}

async function refreshLiveRun() {
    if (!liveRunId) return null;
    const runId = liveRunId;
    const ticket = ++liveTicket;
    try {
        const run = await computerRequest(`/computer/runs/${runId}`);
        if (ticket !== liveTicket || runId !== liveRunId) return run;
        renderLiveRun(run);
        if (run.frame) await loadLiveFrame(runId, run.frame);
        return run;
    } catch (error) {
        if (error.status !== 404 || runId !== liveRunId) throw error;
        liveAbort?.abort();
        liveRunId = null;
        liveEl("liveStart").disabled = false;
        liveEl("liveStatusPill").textContent = LIVE_STATUS_LABELS.idle;
        liveSay("DaveLLM restarted, so the last run is gone. You can start a new one.");
        return null;
    }
}

function showLiveRun(runId) {
    if (runId !== liveRunId) {
        liveRunId = runId;
        liveCursor = 0;
        liveEl("liveTimeline").replaceChildren();
    }
    return refreshLiveRun();
}

// One refresh for each batch of events, however many arrive together.
async function readLiveEvents(runId, signal) {
    const response = await fetch(
        routerEndpoint(`/computer/runs/${runId}/events?stream=true&after=${liveCursor}`),
        { headers: authHeaders({ Accept: "text/event-stream" }), signal },
    );
    if (!response.ok || !response.body) return;
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (runId === liveRunId) {
        const { done, value } = await reader.read();
        if (done) return;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop();
        for (const frame of frames) {
            const id = frame.split("\n").find((line) => line.startsWith("id: "));
            if (id) liveCursor = Math.max(liveCursor, Number(id.slice(4)));
        }
        if (frames.length) await refreshLiveRun();
    }
}

async function watchLiveRun(runId) {
    liveAbort?.abort();
    const watch = new AbortController();
    liveAbort = watch;
    while (runId === liveRunId && !watch.signal.aborted) {
        try {
            await readLiveEvents(runId, watch.signal);
            const run = await refreshLiveRun();
            if (!run || run.finished) return;
        } catch (error) {
            if (watch.signal.aborted) return;
            liveSay("Lost contact with DaveLLM. Trying again.");
        }
        await new Promise((resolve) => setTimeout(resolve, 1000));
    }
}

// Controls ---------------------------------------------------------------------------------------------

function liveLimit(id, scale = 1) {
    const value = Number(liveEl(id)?.value);
    return Number.isFinite(value) && value > 0 ? value * scale : null;
}

async function startLiveRun() {
    if (liveStarting) return;
    const prompt = (liveEl("livePrompt").value || "").trim();
    if (!prompt) {
        liveSay("Describe the task before starting.");
        return;
    }
    if (!state.selectedNode || !modelSelect.value) {
        liveSay(LIVE_MODEL_ADVICE);
        return;
    }
    liveStarting = true;
    liveEl("liveStart").disabled = true;
    try {
        const monitor = liveEl("liveMonitor").value;
        const run = await computerRequest("/computer/runs", {
            method: "POST",
            body: JSON.stringify({
                prompt,
                node_id: state.selectedNode,
                model: modelSelect.value,
                mode: liveEl("liveMode").value,
                monitor: monitor === "" ? null : Number(monitor),
                step_limit: liveLimit("liveStepLimit"),
                total_wall_seconds: liveLimit("liveTimeLimit", 60),
            }),
        });
        renderLivePreflight();
        await showLiveRun(run.run_id);
        watchLiveRun(run.run_id);
    } catch (error) {
        liveEl("liveStart").disabled = false;
        liveSay(error.message);
    } finally {
        liveStarting = false;
    }
}

async function liveControl(path, body = {}) {
    if (!liveRunId) return;
    try {
        await computerRequest(`/computer/runs/${liveRunId}/${path}`, { method: "POST", body: JSON.stringify(body) });
        await refreshLiveRun();
        if (path === "continue") watchLiveRun(liveRunId);
    } catch (error) {
        liveSay(error.message);
    }
}

// Stop names no run and waits for nothing else on this page.
async function stopLive() {
    try {
        const { stopped } = await computerRequest("/computer/stop", { method: "POST", body: "{}" });
        if (!liveRunId && !stopped.length) liveSay("Nothing was running. Desktop input is blocked until you start a run.");
    } catch (error) {
        liveSay(`Stop did not get through: ${error.message}. Press it again, or quit DaveLLM.`);
        return;
    }
    await refreshLiveRun().catch((error) => liveSay(error.message));
}

function decideLive(decision) {
    const pending = liveRun?.pending;
    if (!pending) return null;
    const { call_id, digest, definition_fingerprint, permission, nonce } = pending;
    return liveControl("decisions", { call_id, digest, definition_fingerprint, permission, nonce, decision });
}

function initComputerUse() {
    liveEl("liveStart")?.addEventListener("click", startLiveRun);
    liveEl("livePause")?.addEventListener("click", () => liveControl("pause"));
    liveEl("liveResume")?.addEventListener("click", () => liveControl("resume"));
    liveEl("liveContinue")?.addEventListener("click", () => liveControl("continue"));
    liveEl("liveStop")?.addEventListener("click", stopLive);
    liveEl("liveApprove")?.addEventListener("click", () => decideLive("approve"));
    liveEl("liveReject")?.addEventListener("click", () => decideLive("reject"));
    modelSelect?.addEventListener("change", renderLivePreflight);
    window.addEventListener("resize", () => placeReticle(liveRun?.overlay, liveRun?.frame));
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initComputerUse);
else initComputerUse();
