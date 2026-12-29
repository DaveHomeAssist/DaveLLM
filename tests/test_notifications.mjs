// DLQ-13 (DL-UI-02 option A): notify only in the background, with a fixed phrase and the chat title only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/notifications.js", import.meta.url), "utf8");
const context = {};
vm.createContext(context);
vm.runInContext(`${source}\nglobalThis.shouldNotify = shouldNotify; globalThis.notificationContent = notificationContent;`, context);

test("notifications show only when the app is hidden or unfocused, allowed, and switched on", () => {
    const away = { hidden: true, focused: false, permission: "granted" };
    assert.equal(context.shouldNotify("on", away), true);
    assert.equal(context.shouldNotify("on", { hidden: false, focused: false, permission: "granted" }), true);
    assert.equal(context.shouldNotify("on", { hidden: false, focused: true, permission: "granted" }), false);
    assert.equal(context.shouldNotify("off", away), false);
    assert.equal(context.shouldNotify("on", { ...away, permission: "default" }), false);
    assert.equal(context.shouldNotify("on", { ...away, permission: "denied" }), false);
});

test("the content is a fixed phrase and the conversation title, trimmed", () => {
    assert.deepEqual({ ...context.notificationContent("approval", "Patch list") }, { title: "A tool needs your approval", body: "Patch list" });
    assert.deepEqual({ ...context.notificationContent("reply", "") }, { title: "Reply finished", body: "DaveLLM" });
    assert.equal(context.notificationContent("run", "x".repeat(200)).body.length, 80);
});

test("no message text reaches a notification", () => {
    const call = source.slice(source.indexOf("function notifyInBackground"));
    assert.match(call, /notificationContent\(kind, state\.conversations\[conversationId\]\?\.title\)/);
    assert.doesNotMatch(call, /\.content|messages/);
});

test("the desktop bridge only focuses the window and passes nothing", () => {
    const preload = readFileSync(new URL("../desktop/preload.js", import.meta.url), "utf8");
    assert.match(preload, /exposeInMainWorld\("__DAVE_FOCUS_WINDOW__", \(\) => ipcRenderer\.send\("dave:focus-window"\)\)/);
    const main = readFileSync(new URL("../desktop/main.js", import.meta.url), "utf8");
    const handler = main.slice(main.indexOf('ipcMain.on("dave:focus-window"'));
    assert.match(handler.slice(0, 300), /BrowserWindow\.fromWebContents\(event\.sender\)/);
});

// DLQ-130: a notification that the system refuses says so in the app and in Settings, and Settings can send a test one.
function page({ permission = "granted", refuses = false, asked = permission } = {}) {
    const made = [];
    const notices = [];
    const timers = new Map();
    const elements = Object.fromEntries(["notifyBackground", "notifyStatus", "notifyTest"].map((id) => [id, {
        checked: false, textContent: "", events: {}, addEventListener(type, run) { this.events[type] = run; },
    }]));
    class Notification {
        static permission = permission;
        static async requestPermission() { Notification.permission = asked; return asked; }
        constructor(title, options) {
            if (refuses) throw new TypeError("Illegal constructor");
            Object.assign(this, { title, ...options, events: {} });
            made.push(this);
        }
        addEventListener(type, run) { this.events[type] = run; }
        close() {}
    }
    const sandbox = {
        Notification, state: { conversations: { c1: { title: "Patch list" } } }, localStorage: { getItem: () => null, setItem() {} },
        document: { hidden: true, hasFocus: () => false, getElementById: (id) => elements[id] },
        notifyConsole: (message, options) => notices.push([message, options?.failure]), window: {},
        setTimeout: (run, ms) => { timers.set(timers.size + 1, { run, ms }); return timers.size; }, clearTimeout: (id) => { timers.set(id, null); },
    };
    vm.createContext(sandbox);
    vm.runInContext(`${source}\ninitNotifications(); globalThis.notify = notifyInBackground; globalThis.FAILED = NOTIFY_FAILED;`, sandbox);
    return { sandbox, made, notices, elements, timers };
}

test("a notification that fails is named once in the app and stays in Settings until one is shown", () => {
    const { sandbox, made, notices, elements } = page();
    sandbox.notify("reply", "c1", "one");
    assert.equal(elements.notifyStatus.textContent, "");
    made[0].events.error();
    sandbox.notify("reply", "c1", "two");
    made[1].events.error();
    assert.deepEqual(notices, [[sandbox.FAILED, true]]);
    assert.equal(elements.notifyStatus.textContent, sandbox.FAILED);
    assert.match(sandbox.FAILED, /did not show/);
    sandbox.notify("reply", "c1", "three");
    made[2].events.show();
    assert.equal(elements.notifyStatus.textContent, "");
});

// DLQ-131: Electron tells the page nothing when a Mac refuses a notification: no error event and no close event.
test("a notification that the system never confirms counts as failed", async () => {
    const { sandbox, made, notices, elements, timers } = page();
    sandbox.notify("reply", "c1", "one");
    assert.equal(timers.get(1).ms, 5000);
    timers.get(1).run();
    assert.deepEqual(notices, [[sandbox.FAILED, true]]);
    assert.equal(elements.notifyStatus.textContent, sandbox.FAILED);
    await elements.notifyTest.events.click();
    timers.get(2).run();
    assert.equal(elements.notifyStatus.textContent, sandbox.FAILED);
    made[1].events.show();
    assert.match(elements.notifyStatus.textContent, /^Test sent/, "a late confirmation takes the failure back");
});

test("a confirmed or refused notification does not wait for an answer any longer", () => {
    const { sandbox, made, timers, notices } = page();
    sandbox.notify("reply", "c1", "one");
    made[0].events.show();
    assert.equal(timers.get(1), null);
    sandbox.notify("reply", "c1", "two");
    made[1].events.error();
    assert.equal(timers.get(2), null);
    assert.equal(notices.length, 1);
});

test("a browser that refuses to make a notification does not break the reply that asked for it", () => {
    const { sandbox, notices } = page({ refuses: true });
    sandbox.notify("reply", "c1", "one");
    assert.deepEqual(notices, [[sandbox.FAILED, true]]);
});

test("Settings sends a test notification in the foreground and never says that it arrived by itself", async () => {
    const { sandbox, made, notices, elements } = page();
    await elements.notifyTest.events.click();
    assert.deepEqual([made[0].title, made[0].body], ["DaveLLM test", "Notifications work."]);
    assert.match(elements.notifyStatus.textContent, /^Test sent\. If nothing appears/);
    made[0].events.show();
    assert.match(elements.notifyStatus.textContent, /^Test sent\. If nothing appears/);
    await elements.notifyTest.events.click();
    assert.notEqual(made[0].tag, made[1].tag);
    made[1].events.error();
    assert.equal(elements.notifyStatus.textContent, sandbox.FAILED);
    assert.deepEqual(notices, [], "the answer is beside the button already");
});

test("a test asks for the permission first and sends nothing without it", async () => {
    const allowed = page({ permission: "default", asked: "granted" });
    await allowed.elements.notifyTest.events.click();
    assert.equal(allowed.made.length, 1);
    const refused = page({ permission: "default", asked: "denied" });
    await refused.elements.notifyTest.events.click();
    assert.equal(refused.made.length, 0);
    assert.match(refused.elements.notifyStatus.textContent, /blocked/);
});

test("the desktop app names itself to Windows, which shows no notification from a program without an ID", () => {
    const main = readFileSync(new URL("../desktop/main.js", import.meta.url), "utf8");
    assert.match(main, /if \(process\.platform === "win32"\) app\.setAppUserModelId\(process\.execPath\);/);
    assert.ok(main.indexOf("setAppUserModelId") < main.indexOf("app.whenReady()"));
});
