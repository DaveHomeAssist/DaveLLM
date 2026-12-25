// command-palette.js: Ctrl or Cmd K command palette and addressable views (DLQ-20, DL-11).
// Classic script loaded last (see index.html); it shares app.js and console.js globals and runs
// nothing at load except defining functions. initConsoleShell() wires the shortcut and history.

const VIEW_NAMES = { chat: "Chat", projects: "Projects", cluster: "Cluster", live: "Live", settings: "Settings" };

// Every shortcut, in one list: runShortcut acts on the entries that have `run`, the palette shows their keys
// and Settings lists them all. "Mod" is Cmd on a Mac and Ctrl elsewhere, never both, because Ctrl K and
// Ctrl N edit text on a Mac. A browser keeps Mod N for its own new window, so only the desktop app has it.
const SHORTCUTS = [
    { id: "palette", key: "k", keys: "Mod K", does: "Open the command palette", run: () => openCommandPalette() },
    { id: "new-chat", key: "n", keys: "Mod N", does: "Start a new chat", desktop: true, run: () => { setConsoleView("chat"); createNewConversation(); } },
    { id: "send", keys: "Enter", does: "Send the message" },
    { id: "new-line", keys: "Shift Enter", does: "Start a new line in the message" },
    { id: "tools", keys: "/ or @", does: "Choose a tool, at the start of the message" },
    { id: "menu", keys: "Shift F10", does: "Open the menu of the chat, project, message, file or node that has the focus" },
    { id: "close", keys: "Esc", does: "Close the open dialog, menu or side panel" },
];

function onMac() {
    return /Mac|iPhone|iPad/.test(navigator.platform || "");
}

function availableShortcuts() {
    return SHORTCUTS.filter((shortcut) => !shortcut.desktop || window.__DAVE_DESKTOP__);
}

function shortcutKeys(shortcut) {
    return shortcut.keys.replace("Mod", onMac() ? "Cmd" : "Ctrl");
}

// A shortcut never acts behind an open dialog. The press is still taken, so the browser's own use of the
// same keys does not surprise a reader who is in a form.
function runShortcut(event) {
    const [mod, other] = onMac() ? [event.metaKey, event.ctrlKey] : [event.ctrlKey, event.metaKey];
    if (!mod || other || event.altKey || event.shiftKey || event.isComposing) return;
    const shortcut = availableShortcuts().find((item) => item.run && item.key === event.key.toLowerCase());
    if (!shortcut) return;
    event.preventDefault();
    if (!event.repeat && !document.querySelector("dialog[open]")) shortcut.run();
}

function renderShortcutReference() {
    const list = document.getElementById("shortcutList");
    list.replaceChildren();
    for (const shortcut of availableShortcuts()) {
        const row = uiElement("div", "shortcut-row");
        const keys = uiElement("dt");
        keys.append(uiElement("kbd", "", shortcutKeys(shortcut)));
        row.append(keys, uiElement("dd", "", shortcut.does));
        list.append(row);
    }
    document.getElementById("commandPaletteHint").textContent =
        `Enter runs · arrows move · Esc closes · ${shortcutKeys(SHORTCUTS[0])} opens`;
}

function showShortcutReference() {
    setConsoleView("settings");
    const heading = document.getElementById("shortcutsHeading");
    heading.scrollIntoView({ block: "center" });
    heading.focus({ preventScroll: true });
}

let paletteCommands = [];
let paletteShown = [];
let paletteIndex = 0;
let paletteReturnFocus = null;

// Commands whose label or keywords contain every typed word, label prefix matches first.
function paletteMatches(commands, query) {
    const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
    const scored = [];
    commands.forEach((command, order) => {
        const label = command.label.toLowerCase();
        const haystack = `${label} ${(command.keywords || "").toLowerCase()}`;
        if (!words.every((word) => haystack.includes(word))) return;
        const rank = words.length && label.startsWith(words[0]) ? 0 : 1;
        scored.push({ command, rank, order });
    });
    scored.sort((a, b) => a.rank - b.rank || a.order - b.order);
    return scored.map((item) => item.command);
}

// The view a location hash names, or null; only the four console views are addressable.
function viewFromHash(hash) {
    const name = String(hash || "").replace(/^#/, "");
    return Object.hasOwn(VIEW_NAMES, name) ? name : null;
}

function buildPaletteCommands() {
    const commands = [];
    for (const [view, label] of Object.entries(VIEW_NAMES)) {
        commands.push({ label: `Go to ${label}`, keywords: "view open show", run: () => setConsoleView(view) });
    }
    commands.push({ label: "New chat", keywords: "conversation start create", shortcut: "new-chat", run: () => { setConsoleView("chat"); createNewConversation(); } });
    commands.push({ label: "Search conversations", keywords: "find history", run: () => focusConversationSearch() });
    commands.push({ label: "Warm the selected model", keywords: "load preload ollama", run: () => { setConsoleView("chat"); warmSelectedModel(); } });
    commands.push({ label: "Toggle light or dark theme", keywords: "theme appearance", run: () => themeToggle?.click() });
    commands.push({ label: "Keyboard shortcuts", keywords: "keys help reference", run: () => showShortcutReference() });
    for (const node of state.nodes || []) {
        const status = state.nodeStatus?.[node.id]?.status || "unknown";
        commands.push({
            label: `Use node ${node.name}`, keywords: `node runtime ${node.id} ${status}`,
            run: async () => {
                state.selectedNode = node.id;
                nodeSelect.value = node.id;
                nodeSelect.dispatchEvent(new Event("change"));
            },
        });
    }
    for (const project of projects || []) {
        commands.push({
            label: `Open project ${project.name || project.project_id}`, keywords: "project home",
            run: () => {
                setConsoleView("chat");
                openProjectWorkspace(project.project_id);
            },
        });
    }
    return commands;
}

function renderPalette() {
    const list = document.getElementById("commandPaletteList");
    const input = document.getElementById("commandPaletteInput");
    paletteShown = paletteMatches(paletteCommands, input.value).slice(0, 12);
    paletteIndex = Math.min(paletteIndex, Math.max(0, paletteShown.length - 1));
    list.replaceChildren();
    paletteShown.forEach((command, index) => {
        const item = document.createElement("li");
        item.id = `commandPaletteItem${index}`;
        item.setAttribute("role", "option");
        item.setAttribute("aria-selected", String(index === paletteIndex));
        item.textContent = command.label;
        const shortcut = command.shortcut && availableShortcuts().find((entry) => entry.id === command.shortcut);
        if (shortcut) item.append(uiElement("kbd", "", shortcutKeys(shortcut)));
        item.addEventListener("mousedown", (event) => { event.preventDefault(); runPaletteCommand(index); });
        list.append(item);
    });
    if (!paletteShown.length) {
        const empty = document.createElement("li");
        empty.className = "command-palette-empty";
        empty.textContent = "No matching command";
        list.append(empty);
    }
    if (paletteShown.length) input.setAttribute("aria-activedescendant", `commandPaletteItem${paletteIndex}`);
    else input.removeAttribute("aria-activedescendant");
}

function openCommandPalette() {
    const dialog = document.getElementById("commandPalette");
    if (dialog.open) return;
    paletteReturnFocus = document.activeElement;
    paletteCommands = buildPaletteCommands();
    paletteIndex = 0;
    const input = document.getElementById("commandPaletteInput");
    input.value = "";
    renderPalette();
    dialog.showModal();
    input.focus();
}

function closeCommandPalette() {
    const dialog = document.getElementById("commandPalette");
    if (dialog.open) dialog.close();
}

async function runPaletteCommand(index) {
    const command = paletteShown[index];
    if (!command) return;
    paletteReturnFocus = null;
    closeCommandPalette();
    await command.run();
}

function initCommandPalette() {
    const dialog = document.getElementById("commandPalette");
    const input = document.getElementById("commandPaletteInput");
    input.addEventListener("input", () => { paletteIndex = 0; renderPalette(); });
    input.addEventListener("keydown", (event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            const count = paletteShown.length;
            if (count) paletteIndex = (paletteIndex + (event.key === "ArrowDown" ? 1 : count - 1)) % count;
            renderPalette();
        } else if (event.key === "Enter") {
            event.preventDefault();
            runPaletteCommand(paletteIndex);
        }
    });
    dialog.addEventListener("close", () => { paletteReturnFocus?.focus?.(); paletteReturnFocus = null; });
    dialog.addEventListener("click", (event) => { if (event.target === dialog) closeCommandPalette(); });
    // DL-11: each view has its own history entry, so Back returns to the previous view in the app.
    window.addEventListener("popstate", () => setConsoleView(viewFromHash(location.hash) || "chat", { fromHistory: true }));
}
