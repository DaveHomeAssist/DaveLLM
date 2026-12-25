// DLQ-20: the palette filters commands by every typed word, and the console views are addressable.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/command-palette.js", import.meta.url), "utf8");
const context = {};
vm.createContext(context);
vm.runInContext(`${source}\nglobalThis.paletteMatches = paletteMatches; globalThis.viewFromHash = viewFromHash;`, context);
const labels = (list) => [...list].map((command) => command.label);
const commands = [
    { label: "Go to Chat", keywords: "view" }, { label: "Go to Cluster", keywords: "view" },
    { label: "New chat", keywords: "conversation" }, { label: "Use node Walter", keywords: "node runtime walter online" },
    { label: "Open project Show Ops", keywords: "project" },
];

test("an empty query lists every command in order", () => {
    assert.deepEqual(labels(context.paletteMatches(commands, "")), labels(commands));
});

test("every word must match the label or keywords, and label prefixes rank first", () => {
    assert.deepEqual(labels(context.paletteMatches(commands, "chat")), ["Go to Chat", "New chat"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "new")), ["New chat"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "walter online")), ["Use node Walter"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "CLUSTER")), ["Go to Cluster"]);
    assert.deepEqual(labels(context.paletteMatches(commands, "zebra")), []);
});

test("only the console views come from a hash", () => {
    for (const view of ["chat", "projects", "cluster", "live", "settings"]) assert.equal(context.viewFromHash(`#${view}`), view);
    for (const other of ["", "#", "#admin", "#constructor", "#__proto__", "cluster"]) {
        assert.equal(context.viewFromHash(other), other === "cluster" ? "cluster" : null);
    }
});

test("the palette builds its rows with DOM text only", () => {
    assert.doesNotMatch(source, /innerHTML|insertAdjacentHTML|outerHTML/);
});

function shortcutPage({ platform = "Linux x86_64", desktop = true, dialog = null } = {}) {
    const ran = [];
    const page = vm.createContext({
        navigator: { platform }, window: { __DAVE_DESKTOP__: desktop }, document: { querySelector: () => dialog },
        setConsoleView: (view) => ran.push(view), createNewConversation: () => ran.push("new"),
    });
    vm.runInContext(`${source}\nopenCommandPalette = () => ran.push("palette");\nglobalThis.shortcuts = () => availableShortcuts().map(shortcutKeys);`, Object.assign(page, { ran }));
    const press = (key, held = {}) => {
        let taken = false;
        page.runShortcut({ key, preventDefault() { taken = true; }, ...held });
        return taken;
    };
    return { ran, press, shortcuts: () => [...page.shortcuts()] };
}

test("Ctrl holds the shortcuts, and Cmd alone holds them on a Mac, where Ctrl K and Ctrl N edit text", () => {
    const other = shortcutPage();
    assert.deepEqual([other.press("k", { ctrlKey: true }), other.press("N", { ctrlKey: true }), other.press("k", { metaKey: true })], [true, true, false]);
    assert.deepEqual(other.ran, ["palette", "chat", "new"]);
    const mac = shortcutPage({ platform: "MacIntel" });
    assert.deepEqual([mac.press("k", { ctrlKey: true }), mac.press("n", { ctrlKey: true }), mac.press("k", { metaKey: true })], [false, false, true]);
    assert.deepEqual(mac.ran, ["palette"]);
    assert.equal(other.press("k", { ctrlKey: true, shiftKey: true }), false);
});

test("a shortcut takes the press behind an open dialog and does nothing", () => {
    const page = shortcutPage({ dialog: {} });
    assert.deepEqual([page.press("n", { ctrlKey: true }), page.press("k", { ctrlKey: true })], [true, true]);
    assert.deepEqual(page.ran, []);
});

test("a browser keeps Ctrl N, and the list of shortcuts names it only in the desktop app", () => {
    const browser = shortcutPage({ desktop: false });
    assert.equal(browser.press("n", { ctrlKey: true }), false);
    assert.deepEqual(browser.shortcuts().slice(0, 2), ["Ctrl K", "Enter"]);
    assert.deepEqual(shortcutPage({ platform: "MacIntel" }).shortcuts().slice(0, 2), ["Cmd K", "Cmd N"]);
});
