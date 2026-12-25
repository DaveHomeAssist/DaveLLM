// context-menu.js: the right click menu of chats, projects, messages, project files, artifacts and nodes.
// Classic script loaded after the app's own scripts (see index.html); it shares their globals.
//
// The menu holds no action of its own. An entry presses the visible button of the item, or calls the
// function another control calls, so a confirmation, a disabled state and a refusal stay the same.
// The visible buttons stay. A text field, a link and selected text keep the system's own menu.

const byDataset = (selector, key) => (value) => [...document.querySelectorAll(selector)].find((item) => item.dataset[key] === value);
const buttonEntry = (button, label, danger = false) => ({ label, danger, disabled: button.disabled, run: () => button.click() });

function projectEntries(projectId) {
    return [
        { label: "Start a chat in this project", run: () => { setConsoleView("chat"); return openProjectWorkspace(projectId); } },
        { label: "Show only this project's chats", run: () => { setConsoleView("chat"); setConvoProjectFilter(projectId); } },
    ];
}

function recordEntries(record) {
    return [...record.querySelectorAll(".project-record-actions button")]
        .map((button) => buttonEntry(button, button.textContent, button.classList.contains("danger-text")));
}

// What can be right clicked. `again` finds the item after its list was drawn again; an item without it
// closes the menu when it goes. `text` marks an item whose words a touch reader selects by a long press.
const CONTEXT_ITEMS = [
    {
        selector: ".convo-item",
        id: (row) => row.dataset.conversationId,
        again: byDataset(".convo-item", "conversationId"),
        name: (row) => `Chat ${row.querySelector(".convo-title")?.textContent || ""}`,
        entries(row) {
            const press = (action, label, danger) => {
                const button = row.querySelector(`[data-action="${action}"]`);
                return button ? [buttonEntry(button, label, danger)] : [];
            };
            return [
                { label: "Open", run: () => switchConversation(row.dataset.conversationId) },
                ...press("rename", "Rename"), ...press("export", "Export as markdown"),
                ...press("clear", "Clear messages…", true), ...press("delete", "Delete chat…", true),
            ];
        },
    },
    {
        selector: ".project-toggle",
        id: (row) => row.dataset.projectId,
        again: byDataset(".project-toggle", "projectId"),
        name: (row) => `Project ${row.querySelector(".project-toggle-name").textContent}`,
        entries: (row) => [
            buttonEntry(row, row.getAttribute("aria-expanded") === "true" ? "Hide chats" : "Show chats"),
            { label: "Open project page", run: () => openProjectHome(row.dataset.projectId) },
            ...projectEntries(row.dataset.projectId),
        ],
    },
    {
        selector: "#projectCards .card",
        id: (card) => card.dataset.projectId,
        again: byDataset("#projectCards .card", "projectId"),
        name: (card) => `Project ${card.querySelector("h3").textContent}`,
        entries: (card) => [buttonEntry(card.querySelector("button"), "Open project page"), ...projectEntries(card.dataset.projectId)],
    },
    {
        selector: "#responseBox .message",
        text: true,
        name: () => "Message",
        // Add to notepad works on selected text, and selected text keeps the system's menu.
        entries: (message) => [...message.querySelectorAll(".message-actions button:not([data-needs-selection])")]
            .map((button) => buttonEntry(button, button.classList.contains("action-icon") ? button.title : button.textContent)),
    },
    { selector: ".project-record", name: (record) => record.querySelector("strong").textContent, entries: recordEntries },
    {
        selector: ".node-card",
        id: (card) => card.dataset.nodeId,
        again: byDataset(".node-card", "nodeId"),
        name: (card) => `Node ${card.querySelector(".node-name").textContent}`,
        entries(card) {
            const use = card.querySelector("button");
            const details = card.querySelector("details");
            return [
                buttonEntry(use, use.textContent),
                { label: details.open ? "Hide connection details" : "Show connection details", run: () => { details.open = !details.open; } },
                { label: "Check all nodes again", run: () => refreshCluster() },
            ];
        },
    },
];

let contextMenu = null;  // { element, kind, id, anchor, returnTo, watch, top } while one is open
let selectedBeforePress = null;

// The item a menu can open for at this element, or null where the system's own menu stays.
function contextItemAt(target) {
    if (!(target instanceof Element) || target.closest("input, textarea, select, a[href], [contenteditable]")) return null;
    for (const kind of CONTEXT_ITEMS) {
        const anchor = target.closest(kind.selector);
        if (anchor) return { kind, anchor };
    }
    return null;
}

function selectionTouches(element) {
    const selection = window.getSelection();
    return Boolean(selection && !selection.isCollapsed && selection.toString().trim() && selection.containsNode(element, true));
}

function openContextMenu({ kind, anchor }, point) {
    closeContextMenu({ restoreFocus: false });
    const entries = kind.entries(anchor);
    if (!entries.length) return false;
    const element = uiElement("div", "context-menu");
    element.setAttribute("role", "menu");
    element.setAttribute("aria-label", kind.name(anchor));
    element.setAttribute("popover", "manual");
    entries.forEach((entry, index) => {
        if (entry.danger && index && !entries[index - 1].danger) {
            const line = uiElement("div", "context-menu-line");
            line.setAttribute("role", "separator");
            element.append(line);
        }
        const item = uiElement("button", entry.danger ? "danger-text" : "", entry.label);
        item.type = "button";
        item.tabIndex = -1;
        item.setAttribute("role", "menuitem");
        if (entry.disabled) item.setAttribute("aria-disabled", "true");
        item.addEventListener("click", () => chooseContextEntry(entry));
        element.append(item);
    });
    // Outside an open dialog the page is inert, so the menu of an item in a dialog lives in that dialog.
    (anchor.closest("dialog[open]") || document.body).append(element);
    const watch = new MutationObserver(followContextItem);
    contextMenu = { element, kind, anchor, id: kind.id?.(anchor), returnTo: document.activeElement, watch, top: anchor.getBoundingClientRect().top };
    element.showPopover();
    const { width, height } = element.getBoundingClientRect();
    element.style.left = `${Math.max(8, Math.min(point.x, innerWidth - width - 8))}px`;
    element.style.top = `${Math.max(8, Math.min(point.y, innerHeight - height - 8))}px`;
    element.addEventListener("keydown", moveInContextMenu);
    element.addEventListener("focusout", (event) => {
        if (contextMenu?.element === element && !element.contains(event.relatedTarget)) closeContextMenu({ restoreFocus: false });
    });
    element.querySelector("button").focus({ preventScroll: true });
    watch.observe(document.body, { childList: true, subtree: true });
    return true;
}

// The lists are built again on many events. The menu stays while its item is still there.
function followContextItem() {
    if (!contextMenu || contextMenu.anchor.isConnected) return;
    const found = contextMenu.kind.again?.(contextMenu.id);
    if (found) Object.assign(contextMenu, { anchor: found, top: found.getBoundingClientRect().top });
    else closeContextMenu();
}

function closeContextMenu({ restoreFocus = true } = {}) {
    if (!contextMenu) return;
    const { element, anchor, returnTo, watch } = contextMenu;
    contextMenu = null;
    watch.disconnect();
    element.remove();
    if (!restoreFocus) return;
    if (returnTo?.isConnected && returnTo !== document.body) returnTo.focus({ preventScroll: true });
    else if (anchor.isConnected) (anchor.tabIndex >= 0 ? anchor : anchor.querySelector("button"))?.focus({ preventScroll: true });
}

// The item may have been drawn again since the menu opened, so the entry is taken from it as it is now.
function chooseContextEntry(entry) {
    if (!contextMenu) return;
    const now = contextMenu.kind.entries(contextMenu.anchor).find((item) => item.label === entry.label);
    if (now?.disabled) return;
    closeContextMenu();
    return now?.run();
}

function moveInContextMenu(event) {
    const items = [...contextMenu.element.querySelectorAll("button")];
    const current = items.indexOf(document.activeElement);
    const next = { ArrowDown: (current + 1) % items.length, ArrowUp: (current + items.length - 1) % items.length, Home: 0, End: items.length - 1 }[event.key];
    if (next !== undefined) items[next].focus();
    else if (event.key === "Escape" || event.key === "Tab") closeContextMenu();
    else return;
    event.preventDefault();
    event.stopPropagation();
}

function initContextMenu() {
    // On a Mac a right click selects the word under the pointer before the menu event, so what was
    // selected is read at the press.
    document.addEventListener("pointerdown", (event) => {
        if (contextMenu && !contextMenu.element.contains(event.target)) closeContextMenu({ restoreFocus: false });
        selectedBeforePress = event.target instanceof Element && selectionTouches(event.target);
    }, true);
    document.addEventListener("contextmenu", (event) => {
        if (contextMenu?.element.contains(event.target)) { event.preventDefault(); return; }
        const item = contextItemAt(event.target);
        // The keyboard's menu key sends the event with no button.
        const byKeyboard = event.button !== 2 && !event.ctrlKey && event.pointerType !== "touch";
        const selected = selectedBeforePress ?? selectionTouches(event.target);
        selectedBeforePress = null;
        if (!item || (byKeyboard ? selectionTouches(event.target) : selected)) return;
        if (item.kind.text && event.pointerType === "touch") return;
        const frame = event.target.getBoundingClientRect();
        if (!openContextMenu(item, byKeyboard ? { x: frame.left, y: frame.bottom } : { x: event.clientX, y: event.clientY })) return;
        if (!byKeyboard) window.getSelection()?.removeAllRanges();
        event.preventDefault();
    });
    // A Mac sends no menu event for Shift F10.
    document.addEventListener("keydown", (event) => {
        selectedBeforePress = null;
        if (event.key !== "F10" || !event.shiftKey || contextMenu || selectionTouches(event.target)) return;
        const item = contextItemAt(event.target);
        const frame = event.target.getBoundingClientRect();
        if (item && openContextMenu(item, { x: frame.left, y: frame.bottom })) event.preventDefault();
    });
    window.addEventListener("resize", () => closeContextMenu());
    window.addEventListener("blur", () => closeContextMenu());
    // Only a scroll that moves the item closes the menu: the event of a scroll that ended just before the
    // press comes after it, and a reply that is being written scrolls another list.
    document.addEventListener("scroll", () => {
        if (contextMenu && Math.abs(contextMenu.anchor.getBoundingClientRect().top - contextMenu.top) > 4) closeContextMenu();
    }, true);
}
