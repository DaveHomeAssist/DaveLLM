// command-palette.js: Ctrl or Cmd K command palette and addressable views (DLQ-20, DL-11).
// Classic script loaded last (see index.html); it shares app.js and console.js globals and runs
// nothing at load except defining functions. initConsoleShell() wires the shortcut and history.

const VIEW_NAMES = { chat: "Chat", projects: "Projects", cluster: "Cluster", live: "Live", settings: "Settings" };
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
    commands.push({ label: "New chat", keywords: "conversation start create", run: () => { setConsoleView("chat"); createNewConversation(); } });
    commands.push({ label: "Search conversations", keywords: "find history", run: () => document.getElementById("searchToggle").click() });
    commands.push({ label: "Warm the selected model", keywords: "load preload ollama", run: () => { setConsoleView("chat"); warmSelectedModel(); } });
    commands.push({ label: "Toggle light or dark theme", keywords: "theme appearance", run: () => themeToggle?.click() });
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
                projectSelect.value = project.project_id;
                projectSelect.dispatchEvent(new Event("change"));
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
