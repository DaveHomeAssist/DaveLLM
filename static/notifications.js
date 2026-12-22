// notifications.js: background notifications for approvals and finished replies and runs (DLQ-13, DL-UI-02 option A).
// Classic script loaded last (see index.html). Nothing runs at load; initNotifications() is
// called from init(). Notifications show only while the app is hidden or unfocused, carry the
// conversation title and never message text, and a click brings the app forward on that chat.

const NOTIFY_KEY = "dave_notify_background";
const NOTIFY_TEXT = {
    approval: "A tool needs your approval",
    run: "Tool run finished",
    reply: "Reply finished",
};
const notifiedKeys = new Set();

// Whether to notify now: the setting is on, the app is in the background, and the platform allows it.
function shouldNotify(setting, { hidden, focused, permission }) {
    return setting !== "off" && (hidden || !focused) && permission === "granted";
}

// The notification's title and body: a fixed phrase and the conversation title, nothing else.
function notificationContent(kind, conversationTitle) {
    const title = String(conversationTitle || "").trim().slice(0, 80) || "DaveLLM";
    return { title: NOTIFY_TEXT[kind] || "DaveLLM", body: title };
}

function notifySetting() {
    try { return localStorage.getItem(NOTIFY_KEY) || "on"; } catch { return "on"; }
}

// kind is approval, run or reply; key makes repeats of one event (a re-rendered approval) show once.
function notifyInBackground(kind, conversationId, key) {
    if (typeof Notification === "undefined" || notifiedKeys.has(key)) return;
    if (!shouldNotify(notifySetting(), { hidden: document.hidden, focused: document.hasFocus(), permission: Notification.permission })) return;
    notifiedKeys.add(key);
    const { title, body } = notificationContent(kind, state.conversations[conversationId]?.title);
    const note = new Notification(title, { body, tag: key });
    note.addEventListener("click", () => {
        if (typeof window.__DAVE_FOCUS_WINDOW__ === "function") window.__DAVE_FOCUS_WINDOW__();
        else window.focus();
        note.close();
        setConsoleView("chat");
        if (conversationId && state.conversations[conversationId] && state.sessionId !== conversationId) switchConversation(conversationId);
    });
}

function initNotifications() {
    const toggle = document.getElementById("notifyBackground");
    const status = document.getElementById("notifyStatus");
    if (!toggle) return;
    const describe = () => {
        if (typeof Notification === "undefined") status.textContent = "This browser does not support notifications.";
        else if (Notification.permission === "denied") status.textContent = "Notifications are blocked for this site in the browser settings.";
        else if (Notification.permission === "default" && toggle.checked) status.textContent = "Switch this off and on once to let the browser ask for permission.";
        else status.textContent = "";
    };
    toggle.checked = notifySetting() !== "off";
    toggle.addEventListener("change", async () => {
        try { localStorage.setItem(NOTIFY_KEY, toggle.checked ? "on" : "off"); } catch { /* the setting stays for this page only */ }
        // A browser asks for permission only after a user gesture, so this change is the moment to ask.
        if (toggle.checked && typeof Notification !== "undefined" && Notification.permission === "default") {
            await Notification.requestPermission();
        }
        describe();
    });
    describe();
}
