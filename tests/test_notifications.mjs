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
