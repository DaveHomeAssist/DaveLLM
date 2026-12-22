// computer-use.js: Live Computer Use viewport, timeline, and run controls.
// Classic script loaded after notifications.js. Shares app.js globals. DOM text only.

const LIVE_STATUS_LABELS = {
    idle: "Idle",
    running: "Running",
    paused: "Paused",
    waiting_approval: "Waiting Approval",
    stopped: "Stopped",
    completed: "Completed",
    failed: "Failed",
};
const LIVE_DONE = ["completed", "stopped", "failed"];

let liveRunId = null;
let liveAbort = null;
let liveCursor = 0;
let livePending = null;
let liveFrameUrl = null;
let liveBusy = false;
let liveFrameStamp = null;
let liveTimelineKey = "";

function liveEl(id) {
    return document.getElementById(id);
}

function setLiveStatus(status) {
    const pill = liveEl("liveStatusPill");
    if (!pill) return;
    const key = LIVE_STATUS_LABELS[status] ? status : "idle";
    pill.dataset.status = key;
    pill.textContent = LIVE_STATUS_LABELS[key] || status;
}

async function computerRequest(path, options = {}) {
    const response = await fetch(routerEndpoint(path), {
        ...options,
        headers: authHeaders({ "Content-Type": "application/json", ...(options.headers || {}) }),
    });
    if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(typeof body.detail === "string" ? body.detail : `Computer Use request failed (${response.status})`);
    }
    const type = response.headers.get("content-type") || "";
    if (type.includes("application/json")) return response.json();
    return response;
}

function renderLivePreflight(status) {
    const box = liveEl("livePreflight");
    if (!box) return;
    if (!status.enabled) {
        box.dataset.ready = "false";
        box.textContent = "Computer Use is off. Set DAVE_ENABLE_TOOLS=true and DAVE_ENABLE_COMPUTER_USE=true, then restart.";
        return;
    }
    const capability = status.capability || {};
    renderLiveMonitors(capability.monitors || []);
    const permission = liveEl("livePermissions");
    if (permission) permission.hidden = !Object.values(capability.permissions || {}).includes(false);
    const observeOnly = !capability.available && capability.observe_available;
    const modelId = typeof modelSelect !== "undefined" ? modelSelect.value : "";
    const vision = Boolean(state.modelMeta?.[modelId]?.vision);
    if (!capability.available) {
        box.dataset.ready = "false";
        box.textContent = `${observeOnly ? "Observe only works now. " : ""}${capability.reason || "Desktop control is not available on this host."}`;
        return;
    }
    if (!modelId) {
        box.dataset.ready = "false";
        box.textContent = "Select a vision-capable model before starting Computer Use.";
        return;
    }
    if (!vision) {
        box.dataset.ready = "false";
        box.textContent = "Select a vision-capable model before starting Computer Use.";
        return;
    }
    const monitors = Array.isArray(capability.monitors) ? capability.monitors.length : 0;
    box.dataset.ready = "true";
    box.textContent = `Ready · ${capability.driver} driver · ${monitors} monitor${monitors === 1 ? "" : "s"} · DPI aware ${capability.dpi_aware ? "yes" : "no"} · ${modelId}`;
}

function renderLiveMonitors(monitors) {
    const select = liveEl("liveMonitor");
    if (!select) return;
    const chosen = select.value;
    select.replaceChildren(...[{ id: "", name: "Main monitor" }, ...monitors].map((monitor) => {
        const option = document.createElement("option");
        option.value = String(monitor.id);
        option.textContent = monitor.width ? `${monitor.name} (${monitor.width}×${monitor.height})` : monitor.name;
        return option;
    }));
    select.value = [...select.options].some((option) => option.value === chosen) ? chosen : "";
    select.closest("label").hidden = monitors.length < 2;
}

// A reloaded page has forgotten its run. The router has not, so pick it up again.
async function reattachLiveRun() {
    if (liveRunId) return refreshLiveRun();
    const { run } = await computerRequest("/computer/active");
    if (!run || liveRunId) return null;
    liveRunId = run.run_id;
    const shown = await refreshLiveRun();
    watchLiveRun(liveRunId);
    return shown;
}

async function askComputerPermissions() {
    try {
        await computerRequest("/computer/permissions", { method: "POST", body: "{}" });
        await refreshComputerUse();
    } catch (error) {
        liveEl("livePreflight").textContent = error.message;
    }
}

async function refreshComputerUse() {
    try {
        const status = await computerRequest("/computer/status");
        renderLivePreflight(status);
        if (status.enabled) await reattachLiveRun();
    } catch (error) {
        const box = liveEl("livePreflight");
        if (box) {
            box.dataset.ready = "false";
            box.textContent = error.message;
        }
    }
}

// While a call waits, the markers show where that call would land, never where the last one did.
function liveMarkers(run) {
    if (run.pending) {
        const labels = run.pending.points?.length > 1 ? ["Waiting: drag from here", "to here"] : ["Waiting for you"];
        return (run.pending.points || []).map((point, index) => ({ ...point, waiting: true, label: labels[index] }));
    }
    const last = run.overlay;
    return last && last.frame_x != null ? [{ ...last, waiting: false, label: last.result || last.action || "Action" }] : [];
}

function placeMarkers(run) {
    const img = liveEl("liveFrame");
    const markers = img && !img.hidden && run.frame ? liveMarkers(run) : [];
    [["liveReticle", "liveActionBadge"], ["liveReticleEnd", "liveActionBadgeEnd"]].forEach(([reticleId, badgeId], index) => {
        const marker = markers[index];
        const reticle = liveEl(reticleId);
        const badge = liveEl(badgeId);
        if (!reticle || !badge) return;
        reticle.hidden = badge.hidden = !marker;
        if (!marker) return;
        const left = `${marker.frame_x * img.clientWidth / Math.max(1, run.frame.scaled_width)}px`;
        const top = `${marker.frame_y * img.clientHeight / Math.max(1, run.frame.scaled_height)}px`;
        for (const node of [reticle, badge]) {
            node.style.left = left;
            node.style.top = top;
            node.dataset.waiting = String(marker.waiting);
        }
        badge.textContent = marker.label;
    });
}

async function loadLiveFrame(runId, frame) {
    const img = liveEl("liveFrame");
    const empty = liveEl("liveViewportEmpty");
    const stamp = `${runId}:${frame.captured_at}`;
    if (!img || stamp === liveFrameStamp) return;
    const response = await fetch(routerEndpoint(`/computer/runs/${runId}/frame?thumb=false`), {
        headers: authHeaders(),
    });
    if (!response.ok) return;
    const blob = await response.blob();
    if (liveFrameUrl) URL.revokeObjectURL(liveFrameUrl);
    liveFrameUrl = URL.createObjectURL(blob);
    liveFrameStamp = stamp;
    img.src = liveFrameUrl;
    img.hidden = false;
    await img.decode().catch(() => {});  // markers need the picture's size
    if (empty) empty.hidden = true;
    const meta = liveEl("liveFrameMeta");
    if (meta && frame) {
        meta.textContent = `${frame.scaled_width}×${frame.scaled_height} from ${frame.physical_width}×${frame.physical_height} · ${frame.dpi} DPI · ${Number(frame.scale).toFixed(2)}x`;
    }
}

function renderLiveTimeline(history) {
    const list = liveEl("liveTimeline");
    const key = `${liveRunId}:${(history || []).length}`;
    if (!list || key === liveTimelineKey) return;  // keep opened step details open
    liveTimelineKey = key;
    list.replaceChildren(...(history || []).map((item, index) => {
        const row = document.createElement("li");
        const title = document.createElement("strong");
        title.textContent = `${index + 1}. ${item.action}`;
        const preview = document.createElement("p");
        preview.textContent = item.preview || item.result || "";
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = "Step details";
        const body = document.createElement("p");
        const where = item.screen_x == null ? "no screen point" : `screen ${item.screen_x}, ${item.screen_y}`;
        body.textContent = `${item.result || "done"} · ${where} · ${item.window || "unknown window"}`;
        details.append(summary, body);
        row.append(title, preview, details);
        return row;
    }));
}

function renderLiveApproval(pending) {
    const box = liveEl("liveApproval");
    livePending = pending || null;
    if (!box) return;
    box.hidden = !pending;
    const preview = liveEl("liveApprovalPreview");
    if (preview) preview.textContent = pending
        ? `${pending.preview || pending.tool_name}${pending.window ? `. Window: ${pending.window}` : ""}` : "";
}

async function refreshLiveRun() {
    if (!liveRunId) return null;
    const run = await computerRequest(`/computer/runs/${liveRunId}`);
    setLiveStatus(run.status);
    const meta = liveEl("liveRunMeta");
    if (meta) meta.textContent = `Step ${run.step || 0} · ${Number(run.elapsed_s || 0).toFixed(1)} s`;
    const thought = liveEl("liveThought");
    if (thought) thought.textContent = run.thought || "The model plan and each verified step will show here.";
    renderLiveTimeline(run.history);
    renderLiveApproval(run.pending);
    if (run.frame) {
        await loadLiveFrame(liveRunId, run.frame);
        placeMarkers(run);
    }
    const summary = liveEl("liveSummary");
    if (summary) {
        const done = LIVE_DONE.includes(run.status);
        summary.hidden = !done;
        if (done) {
            summary.replaceChildren();
            const heading = document.createElement("h3");
            heading.textContent = { completed: "What it did", failed: "The run ended early" }[run.status] || "Stopped";
            const text = document.createElement("p");
            const steps = (run.history || []).map((item) => item.preview || item.action).join(" · ");
            text.textContent = [run.error, run.summary || steps || "No desktop actions ran."].filter(Boolean).join(" ");
            summary.append(heading, text);
        }
    }
    return run;
}

async function watchLiveRun(runId) {
    if (liveAbort) liveAbort.abort();
    liveAbort = new AbortController();
    liveCursor = 0;
    try {
        while (liveRunId === runId && !liveAbort.signal.aborted) {
            const response = await fetch(
                routerEndpoint(`/computer/runs/${runId}/events?stream=true&after=${liveCursor}`),
                { headers: authHeaders({ Accept: "text/event-stream" }), signal: liveAbort.signal },
            );
            if (!response.ok || !response.body) throw new Error("Computer Use event stream unavailable");
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";
            while (liveRunId === runId && !liveAbort.signal.aborted) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                let boundary;
                while ((boundary = buffer.indexOf("\n\n")) !== -1) {
                    const frame = buffer.slice(0, boundary);
                    buffer = buffer.slice(boundary + 2);
                    const data = frame.split("\n").find((line) => line.startsWith("data: "));
                    if (!data) continue;
                    const event = JSON.parse(data.slice(6));
                    if (event.sequence <= liveCursor) continue;
                    liveCursor = event.sequence;
                    await refreshLiveRun();
                    if (event.kind === "terminal" || event.kind === "stopped") return;
                }
            }
            const run = await refreshLiveRun();
            if (!run || LIVE_DONE.includes(run.status)) return;
        }
    } catch (error) {
        if (error.name === "AbortError") return;
        const box = liveEl("livePreflight");
        if (box) box.textContent = error.message;
    }
}

async function startLiveRun() {
    if (liveBusy) return;
    const prompt = (liveEl("livePrompt")?.value || "").trim();
    if (!prompt) {
        liveEl("livePreflight").textContent = "Describe the task before starting.";
        return;
    }
    if (!state.selectedNode || !modelSelect.value) {
        liveEl("livePreflight").textContent = "Select a node and a vision-capable model before starting Computer Use.";
        return;
    }
    liveBusy = true;
    try {
        const run = await computerRequest("/computer/runs", {
            method: "POST",
            body: JSON.stringify({
                prompt,
                node_id: state.selectedNode,
                model: modelSelect.value,
                mode: liveEl("liveMode").value,
                monitor: liveEl("liveMonitor")?.value ? Number(liveEl("liveMonitor").value) : null,
            }),
        });
        liveRunId = run.run_id;
        setLiveStatus(run.status);
        await refreshLiveRun();
        watchLiveRun(liveRunId);
    } catch (error) {
        liveEl("livePreflight").textContent = error.message;
        setLiveStatus("idle");
    } finally {
        liveBusy = false;
    }
}

async function liveControl(path) {
    if (!liveRunId) return;
    try {
        await computerRequest(`/computer/runs/${liveRunId}/${path}`, { method: "POST", body: "{}" });
        await refreshLiveRun();
    } catch (error) {
        liveEl("livePreflight").textContent = error.message;
    }
}

// Never needs a run id: this must work even when the page has lost track of the run.
async function stopLive() {
    try {
        const { run } = await computerRequest("/computer/stop", { method: "POST", body: "{}" });
        if (run && !liveRunId) liveRunId = run.run_id;
        if (liveRunId) await refreshLiveRun();
        else setLiveStatus("stopped");
    } catch (error) {
        liveEl("livePreflight").textContent = `Stop did not reach DaveLLM: ${error.message}. Hold Escape on that computer to stop it.`;
    }
}

async function decideLive(decision) {
    if (!liveRunId || !livePending) return;
    try {
        await computerRequest(`/computer/runs/${liveRunId}/decisions`, {
            method: "POST",
            body: JSON.stringify({
                call_id: livePending.call_id,
                digest: livePending.digest,
                definition_fingerprint: livePending.definition_fingerprint,
                permission: livePending.permission,
                nonce: livePending.nonce,
                decision,
            }),
        });
        await refreshLiveRun();
    } catch (error) {
        liveEl("livePreflight").textContent = error.message;
    }
}

function initComputerUse() {
    liveEl("liveStart")?.addEventListener("click", startLiveRun);
    liveEl("livePause")?.addEventListener("click", () => liveControl("pause"));
    liveEl("liveResume")?.addEventListener("click", () => liveControl("resume"));
    liveEl("liveStop")?.addEventListener("click", stopLive);
    liveEl("livePermissions")?.addEventListener("click", askComputerPermissions);
    window.addEventListener("resize", () => { if (liveRunId && document.body.dataset.view === "live") refreshLiveRun().catch(() => {}); });
    liveEl("liveApprove")?.addEventListener("click", () => decideLive("approve"));
    liveEl("liveReject")?.addEventListener("click", () => decideLive("reject"));
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initComputerUse);
else initComputerUse();
