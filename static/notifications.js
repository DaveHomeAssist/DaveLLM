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
// DLQ-130: the system can refuse a notification without a word. On a Mac it does so for an app without a valid signature.
const NOTIFY_FAILED = "The system did not show a DaveLLM notification. Check that notifications are allowed for it in the system settings. On a Mac, close DaveLLM and open it with DaveLLM Launcher, which signs it.";
const NOTIFY_TEST_SENT = "Test sent. If nothing appears, check that notifications are allowed for DaveLLM in the system settings.";
const notifiedKeys = new Set();
// DLQ-131: Electron passes no word of a refusal to the page, so a notification that is not confirmed in time failed.
const NOTIFY_WAIT_MS = 5000;
let notifyFailed = false;
let notifyTests = 0;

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
    const note = showNotification(title, { body, tag: key }, () => {
        if (!notifyFailed) notifyConsole(NOTIFY_FAILED, { failure: true });
        notifyFailed = true;
        describeNotifications();
    }, describeNotifications);
    if (!note) return;
    note.addEventListener("click", () => {
        if (typeof window.__DAVE_FOCUS_WINDOW__ === "function") window.__DAVE_FOCUS_WINDOW__();
        else window.focus();
        note.close();
        setConsoleView("chat");
        if (conversationId && state.conversations[conversationId] && state.sessionId !== conversationId) switchConversation(conversationId);
    });
}

// Makes one notification. A refusal comes as an event, as an exception where a page may not make one, or as
// silence: the "show" event, which says that the system took the notification, then never comes.
function showNotification(title, options, failed, shown) {
    try {
        const note = new Notification(title, options);
        const wait = setTimeout(failed, NOTIFY_WAIT_MS);
        note.addEventListener("error", () => { clearTimeout(wait); failed(); });
        note.addEventListener("show", () => { clearTimeout(wait); notifyFailed = false; shown(); });
        return note;
    } catch {
        failed();
        return null;
    }
}

// The line under the toggle in Settings: why no notification can come, or nothing.
function describeNotifications() {
    const status = document.getElementById("notifyStatus");
    if (typeof Notification === "undefined") status.textContent = "This browser does not support notifications.";
    else if (Notification.permission === "denied") status.textContent = "Notifications are blocked for this site in the browser settings.";
    else if (notifyFailed) status.textContent = NOTIFY_FAILED;
    else if (Notification.permission === "default" && document.getElementById("notifyBackground").checked) status.textContent = "Switch this off and on once to let the browser ask for permission.";
    else status.textContent = "";
}

// Send a test notification: shown while the app is in front too, because the reader asked for it. The page
// cannot see the screen, so it says that the test was sent and never that it arrived.
async function sendTestNotification() {
    if (typeof Notification !== "undefined" && Notification.permission === "default") await Notification.requestPermission();
    if (typeof Notification === "undefined" || Notification.permission !== "granted") return describeNotifications();
    const status = document.getElementById("notifyStatus");
    status.textContent = NOTIFY_TEST_SENT;
    showNotification("DaveLLM test", { body: "Notifications work.", tag: `test-${notifyTests += 1}` }, () => {
        notifyFailed = true;
        status.textContent = NOTIFY_FAILED;
    }, () => { status.textContent = NOTIFY_TEST_SENT; });
}

function initNotifications() {
    const toggle = document.getElementById("notifyBackground");
    if (!toggle) return;
    toggle.checked = notifySetting() !== "off";
    toggle.addEventListener("change", async () => {
        try { localStorage.setItem(NOTIFY_KEY, toggle.checked ? "on" : "off"); } catch { /* the setting stays for this page only */ }
        // A browser asks for permission only after a user gesture, so this change is the moment to ask.
        if (toggle.checked && typeof Notification !== "undefined" && Notification.permission === "default") {
            await Notification.requestPermission();
        }
        describeNotifications();
    });
    document.getElementById("notifyTest").addEventListener("click", sendTestNotification);
    describeNotifications();
}
