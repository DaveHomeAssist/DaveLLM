// The Live view: every run state has a name and a reason, and Stop always works.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/computer-use.js", import.meta.url), "utf8");
const html = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
const loop = readFileSync(new URL("../davellm_computer_loop.py", import.meta.url), "utf8");

class Element {
    constructor(tag = "div") {
        Object.assign(this, { tag, hidden: false, disabled: false, textContent: "", value: "", dataset: {}, style: {}, children: [], listeners: {}, open: false });
    }
    addEventListener(kind, handler) { this.listeners[kind] = handler; }
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children = items; }
    click() { return this.listeners.click(); }
    text() { return [this.textContent, ...this.children.map((item) => item.text())].join(" "); }
}

const READY = {
    enabled: true, active_run_id: null,
    capability: { available: true, driver: "mock", dpi_aware: true, monitors: [
        { id: 0, name: "Primary", width: 1920, height: 1080, primary: true }, { id: 1, name: "Right", width: 1280, height: 720 },
    ] },
};
const RUN = {
    run_id: "run_1", mode: "live", status: "running", reason: "", finished: false, can_continue: false, step: 1, elapsed_s: 2,
    thought: "", summary: "", pending: null, frame: null, overlay: null, history: [], click_check: null, skills: null, step_limit: null, time_limit: null,
};

// A page with just the Live view's elements and a server that answers from `routes`.
function page(routes = {}, meta = { vision: true, capabilities: ["vision", "tools"] }) {
    const elements = {};
    for (const [, id] of html.matchAll(/id="(live[A-Za-z]*)"/g)) elements[id] = new Element();
    const requests = [];
    const context = {
        document: { readyState: "complete", getElementById: (id) => elements[id] || null, createElement: (tag) => new Element(tag), addEventListener() {} },
        state: { selectedNode: "node", modelMeta: { m: meta } },
        modelSelect: { value: "m", addEventListener() {} },
        modelLacksTools: (item) => Array.isArray(item?.capabilities) && !item.capabilities.includes("tools"),
        routerEndpoint: (path) => path, authHeaders: (headers) => headers || {},
        URL: { createObjectURL: () => "blob:frame", revokeObjectURL() {} },
        AbortController, TextDecoder, setTimeout: (run, ms) => setTimeout(run, ms).unref(), clearTimeout, setInterval: () => 0, clearInterval() {}, console,
        window: { addEventListener() {} },
        async fetch(path, options = {}) {
            const key = `${options.method || "GET"} ${path}`;
            requests.push({ key, body: options.body ? JSON.parse(options.body) : null });
            const answer = routes[key] ?? routes[path];
            const status = answer === undefined ? 404 : answer?.httpStatus || 200;
            return {
                ok: status < 400, status, body: null, headers: { get: () => "application/json" },
                json: async () => (answer === undefined ? { detail: "not found" } : answer), blob: async () => ({}),
            };
        },
    };
    context.globalThis = context;
    vm.createContext(context);
    vm.runInContext(source, context);
    return { elements, requests, context, keys: () => requests.map((item) => item.key) };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

test("the Live view uses DOM text only", () => {
    assert.doesNotMatch(source, /\.innerHTML|insertAdjacentHTML|outerHTML/);
    assert.match(html, /Emergency Stop/);
});

test("every way a run can end has its own label, and none of them reads Idle", async () => {
    const statuses = new Set([...loop.matchAll(/(?:SessionEnded|halt_session|end_session)\((?:session, )?"(\w+)"/g)].map((item) => item[1]));
    assert.ok(statuses.size >= 8, [...statuses].join());
    for (const status of statuses) {
        const view = page({ "/computer/status": READY, "/computer/runs/run_1": { ...RUN, status, reason: "Because of this.", finished: true, can_continue: status !== "completed" } });
        await view.context.showLiveRun("run_1");
        assert.notEqual(view.elements.liveStatusPill.textContent, "Idle", status);
        assert.doesNotMatch(view.elements.liveStatusPill.textContent, /_/, status);
        assert.equal(view.elements.liveSummary.hidden, false, status);
        assert.match(view.elements.liveSummary.text(), /Because of this\./, status);
        assert.equal(view.elements.liveContinue.hidden, status === "completed", status);
    }
});

test("a run that stopped short shows how far its last action got", async () => {
    const view = page({ "/computer/status": READY, "/computer/runs/run_1": {
        ...RUN, status: "stopped", reason: "You stopped it.", finished: true, can_continue: true,
        history: [{ action: "computer.type", preview: "Type “abcdef”", status: "partial", result: "typed 3 of 6 characters, then stopped" }],
    } });
    await view.context.showLiveRun("run_1");
    assert.match(view.elements.liveSummary.text(), /typed 3 of 6 characters/);
    assert.match(view.elements.liveTimeline.text(), /Partly done/);
});

test("Stop asks for no run id, so it works after a reload and when the page lost track", async () => {
    const view = page({ "/computer/status": READY, "POST /computer/stop": { stopped: [] } });
    await view.elements.liveStop.click();
    assert.ok(view.keys().includes("POST /computer/stop"));
});

test("Stop is not held back by a start that is still on its way", async () => {
    const view = page({ "/computer/status": READY, "POST /computer/stop": { stopped: [] } });
    view.elements.livePrompt.value = "task";
    view.elements.liveStart.click();
    await view.elements.liveStop.click();
    assert.ok(view.keys().includes("POST /computer/stop"));
});

test("a Stop that could not be delivered says so and says what to do", async () => {
    const view = page({ "/computer/status": READY, "POST /computer/stop": { httpStatus: 500, detail: "boom" } });
    await view.elements.liveStop.click();
    assert.match(view.elements.livePreflight.textContent, /Stop did not get through/);
});

test("opening the view attaches to the run that is already going", async () => {
    const view = page({ "/computer/status": { ...READY, active_run_id: "run_1" }, "/computer/runs/run_1": RUN });
    await view.context.refreshComputerUse();
    await settle();
    assert.equal(view.elements.liveStatusPill.textContent, "Running");
    assert.ok(view.keys().some((key) => key.includes("/computer/runs/run_1/events")));
    assert.equal(view.elements.liveStart.disabled, true);
    assert.equal(view.elements.livePause.disabled, false);
});

test("attaching to a run shows that run's mode and task", async () => {
    const view = page({ "/computer/status": { ...READY, active_run_id: "run_1" }, "/computer/runs/run_1": { ...RUN, mode: "live", prompt: "Tidy the notes" } });
    view.elements.liveMode.value = "step";
    await view.context.refreshComputerUse();
    assert.equal(view.elements.liveMode.value, "live");
    assert.equal(view.elements.livePrompt.value, "Tidy the notes");
    view.elements.livePrompt.value = "my next task";
    await view.context.refreshLiveRun();
    assert.equal(view.elements.livePrompt.value, "my next task");
});

test("the picture is fetched again only when there is a new one", async () => {
    const frame = { number: 4, scaled_width: 10, scaled_height: 10, physical_width: 10, physical_height: 10, dpi: 96, scale: 1, monitor: 0 };
    const routes = { "/computer/status": READY, "/computer/runs/run_1": { ...RUN, frame }, "/computer/runs/run_1/frame": {} };
    const view = page(routes);
    await view.context.showLiveRun("run_1");
    await view.context.refreshLiveRun();
    assert.equal(view.keys().filter((key) => key.endsWith("/frame")).length, 1);
    routes["/computer/runs/run_1"] = { ...RUN, frame: { ...frame, number: 5 } };
    await view.context.refreshLiveRun();
    assert.equal(view.keys().filter((key) => key.endsWith("/frame")).length, 2);
});

test("step details you opened stay open while the run goes on", async () => {
    const step = { action: "computer.click", preview: "Click “Notes”", status: "done", result: "left click x1" };
    const routes = { "/computer/status": READY, "/computer/runs/run_1": { ...RUN, history: [step] } };
    const view = page(routes);
    await view.context.showLiveRun("run_1");
    const row = view.elements.liveTimeline.children[0];
    row.children.find((item) => item.tag === "details").open = true;
    routes["/computer/runs/run_1"] = { ...RUN, history: [step, step] };
    await view.context.refreshLiveRun();
    assert.equal(view.elements.liveTimeline.children.length, 2);
    assert.equal(view.elements.liveTimeline.children[0], row);
    assert.equal(row.children.find((item) => item.tag === "details").open, true);
});

test("a run starts on the chosen monitor, with limits only when you set them", async () => {
    const view = page({ "/computer/status": READY, "POST /computer/runs": RUN, "/computer/runs/run_1": RUN });
    await view.context.refreshComputerUse();
    assert.deepEqual(view.elements.liveMonitor.children.map((item) => item.value), ["0", "1"]);
    view.elements.livePrompt.value = "task";
    view.elements.liveMode.value = "live";
    view.elements.liveMonitor.value = "1";
    await view.elements.liveStart.click();
    let sent = view.requests.find((item) => item.key === "POST /computer/runs").body;
    assert.deepEqual([sent.monitor, sent.mode, sent.step_limit, sent.total_wall_seconds], [1, "live", null, null]);
    view.requests.length = 0;
    view.elements.liveStepLimit.value = "20";
    view.elements.liveTimeLimit.value = "5";
    await view.context.startLiveRun();
    sent = view.requests.find((item) => item.key === "POST /computer/runs").body;
    assert.deepEqual([sent.step_limit, sent.total_wall_seconds], [20, 300]);
});

test("Continue carries on the same run", async () => {
    const ended = { ...RUN, status: "step_limit", reason: "Limit.", finished: true, can_continue: true };
    const view = page({ "/computer/status": READY, "/computer/runs/run_1": ended, "POST /computer/runs/run_1/continue": RUN });
    await view.context.showLiveRun("run_1");
    await view.elements.liveContinue.click();
    assert.ok(view.keys().includes("POST /computer/runs/run_1/continue"));
});

test("a model needs both vision and tools before Start", async () => {
    for (const [meta, missing] of [
        [{ vision: true, capabilities: ["vision"] }, /tools/], [{ vision: false, capabilities: ["tools"] }, /vision/],
    ]) {
        const view = page({ "/computer/status": READY }, meta);
        await view.context.refreshComputerUse();
        assert.equal(view.elements.livePreflight.dataset.ready, "false");
        assert.match(view.elements.livePreflight.textContent, missing);
        assert.match(view.elements.livePreflight.textContent, /qwen3\.5/);
    }
});

test("the page says when this model has to ask before clicking", async () => {
    const view = page({ "/computer/status": READY, "/computer/runs/run_1": { ...RUN, click_check: { space: "grid", hits: 2, targets: 4, asks: true } } });
    await view.context.showLiveRun("run_1");
    assert.match(view.elements.liveClickCheck.textContent, /2 of 4/);
    assert.equal(view.elements.liveClickCheck.hidden, false);
});

test("the page names the skills a run follows, and the ones that did not fit", async () => {
    const skills = { loaded: ["desktop-basics", "text-and-forms"], left_out: ["browser-basics"] };
    const { elements, context } = page({ "/computer/runs/run_1": { ...RUN, skills } });
    await context.showLiveRun("run_1");
    assert.equal(elements.liveSkills.hidden, false);
    assert.equal(elements.liveSkills.textContent, "Skills: desktop-basics, text-and-forms. Left out because the model's window is too small: browser-basics.");
    const without = page({ "/computer/runs/run_1": RUN });
    await without.context.showLiveRun("run_1");
    assert.equal(without.elements.liveSkills.hidden, true);
});

test("the Stop hotkey is shown only when the desktop app registered it", async () => {
    const view = page({ "/computer/status": READY });
    await view.context.refreshComputerUse();
    assert.equal(view.elements.liveHotkey.hidden, true);
    view.context.window.__DAVE_STOP_HOTKEY__ = async () => "Ctrl+Alt+Esc";
    await view.context.refreshComputerUse();
    assert.equal(view.elements.liveHotkey.hidden, false);
    assert.match(view.elements.liveHotkey.textContent, /Ctrl\+Alt\+Esc/);
});

test("a step shows whether what it was meant to do happened", async () => {
    const step = { action: "computer.click", preview: "Click “Save”", status: "done", result: "left click x1", window: "Notes" };
    const history = [
        { ...step, expected: { status: "met", text: "“Save As” is in front", seconds: 0.8 } },
        { ...step, expected: { status: "timed_out", text: "“Save As” did not come to the front", seconds: 5 } },
        { ...step, expected: null },
    ];
    const view = page({ "/computer/status": READY, "/computer/runs/run_1": { ...RUN, history } });
    await view.context.showLiveRun("run_1");
    const rows = view.elements.liveTimeline.children.map((row) => row.children[1].textContent);
    assert.equal(rows[0], "Done. “Save As” is in front.");
    assert.equal(rows[1], "Done, but “Save As” did not come to the front.");
    assert.equal(rows[2], "Done");
});

test("the picture says when it is a close-up", async () => {
    const frame = { number: 4, scaled_width: 960, scaled_height: 540, physical_width: 480, physical_height: 270, dpi: 96, scale: 1, monitor: 0,
        region: { x: 480, y: 540, width: 480, height: 270 } };
    const view = page({ "/computer/status": READY, "/computer/runs/run_1": { ...RUN, frame }, "/computer/runs/run_1/frame": {} });
    await view.context.showLiveRun("run_1");
    assert.match(view.elements.liveFrameMeta.textContent, /^Close-up · Monitor 1 · 480×270/);
});
