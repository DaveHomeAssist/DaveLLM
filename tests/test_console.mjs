import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const context = vm.createContext({});
vm.runInContext(readFileSync(new URL('../static/console.js', import.meta.url), 'utf8'), context);
const now = Date.parse('2026-10-01T12:00:00Z');
const age = (hours) => context.conversationAge({ updated_at: new Date(now - hours * 3600000).toISOString() }, now);

test('panel widths preserve a usable chat column and reject invalid saved values', () => {
    const result = context.consolePanelLayout(1300, { history: 560, inspector: 960 }, { history: true, inspector: true });
    assert.ok(result.widths.history + result.widths.inspector + 24 <= 820);
    assert.ok(result.widths.history >= 220);
    assert.ok(result.widths.inspector >= 280);
    const invalid = context.consolePanelLayout(3700, { history: '900', inspector: Infinity }, { history: true, inspector: true }, true);
    assert.equal(invalid.widths.history, 360);
    assert.equal(invalid.widths.inspector, 560);
    const narrow = context.consolePanelLayout(1100, { inspector: 960 }, { history: false, inspector: true });
    assert.equal(narrow.widths.inspector, 608);
    assert.equal(narrow.maximum.inspector, 608);
});

test('age bands cover every boundary without losing the requested categories', () => {
    for (const [hours, band] of [[0, 'fresh'], [23.99, 'fresh'], [24, 'recent'], [71.99, 'recent'], [72, 'week'], [168, 'week'], [168.01, 'old']]) {
        assert.equal(age(hours).band, band, `${hours} hours`);
    }
    assert.equal(age(-1).text, '0m');
    assert.equal(context.conversationAge({ updated_at: 'invalid' }, now).band, 'unknown');
    assert.equal(context.conversationAge({ created_at: new Date(now).toISOString() }, now).band, 'fresh');
});

test('the pre-send size line warns only over the node limit and credits a warm cache', () => {
    assert.equal(context.promptSizeText(null, 'Duncan'), null);
    assert.equal(context.promptSizeText({ prompt_tokens: 'n/a' }, 'Duncan'), null);
    const over = context.promptSizeText({ prompt_tokens: 13520, prompt_token_limit: 2500, over_limit: true }, 'Duncan');
    assert.equal(over.over, true);
    assert.equal(over.text, '≈13,520 tokens · Duncan reads ~2,500 quickly');
    assert.match(over.title, /may take several minutes/);
    const under = context.promptSizeText({ prompt_tokens: 1240, prompt_token_limit: 2500, over_limit: false }, 'Duncan');
    assert.deepEqual([under.text, under.over], ['≈1,240 tokens', false]);
    const unprofiled = context.promptSizeText({ prompt_tokens: 900, prompt_token_limit: null, over_limit: false });
    assert.equal(unprofiled.text, '≈900 tokens');
    const warm = context.promptSizeText({ prompt_tokens: 12, prompt_token_limit: 2500, over_limit: false, reads_new_message_only: true }, 'Duncan');
    assert.deepEqual([warm.text, warm.over], ['≈12 new tokens to read', false]);
    assert.match(warm.title, /^Duncan still holds the rest/);
    assert.match(context.promptSizeText({ prompt_tokens: 3000, prompt_token_limit: 2500, over_limit: true }).text, /this node reads/);
});

function navigationHarness() {
    const document = { body: { dataset: {} }, activeElement: null };
    const elements = new Map();
    const buttons = [];
    for (const view of ['chat', 'projects', 'cluster', 'live', 'settings']) {
        const panel = {
            id: `${view}View`, hidden: view !== 'chat',
            focus(options) {
                assert.equal(this.hidden, false, 'focus must never enter an inactive view');
                assert.equal(options.preventScroll, true);
                document.activeElement = this;
            },
        };
        elements.set(panel.id, panel);
        buttons.push({ tagName: 'BUTTON', dataset: { view }, attributes: {},
            setAttribute(name, value) { this.attributes[name] = value; },
            removeAttribute(name) { delete this.attributes[name]; } });
    }
    const skip = { attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } };
    document.getElementById = (id) => elements.get(id);
    document.querySelectorAll = () => [document.body, ...buttons];
    document.querySelector = () => skip;
    const location = { hash: '' };
    const pushed = [];
    const history = { pushState(_state, _title, url) { pushed.push(url); location.hash = url; } };
    const shell = vm.createContext({ document, location, history });
    vm.runInContext(readFileSync(new URL('../static/console.js', import.meta.url), 'utf8'), shell);
    vm.runInContext('renderProjectCards = () => {}; refreshCluster = () => {}; updateConsoleContext = () => {};', shell);
    return { shell, document, elements, buttons, skip, pushed };
}

test('every view switch exposes one active target and moves focus beyond navigation', () => {
    const { shell, document, elements, buttons, skip } = navigationHarness();
    for (const view of ['projects', 'cluster', 'live', 'settings', 'chat']) {
        shell.setConsoleView(view);
        assert.equal(document.body.dataset.view, view);
        assert.equal(document.activeElement.id, `${view}View`);
        assert.equal(skip.attributes.href, `#${view}View`);
        assert.deepEqual([...elements.values()].filter((item) => !item.hidden).map((item) => item.id), [`${view}View`]);
        assert.deepEqual(buttons.filter((button) => button.attributes['aria-current'] === 'page').map((button) => button.dataset.view), [view]);
    }
});

test('DL-11: each view change pushes one history entry, and Back (fromHistory) pushes none', () => {
    const { shell, pushed } = navigationHarness();
    shell.setConsoleView('cluster');
    shell.setConsoleView('cluster');
    shell.setConsoleView('settings');
    assert.deepEqual(pushed, ['#cluster', '#settings']);
    shell.setConsoleView('cluster', { fromHistory: true });
    assert.deepEqual(pushed, ['#cluster', '#settings']);
});

test('same-view updates and initial setup do not steal focus from an input', () => {
    const { shell, document } = navigationHarness();
    const input = { id: 'draft' };
    document.activeElement = input;
    shell.setConsoleView('chat');
    assert.equal(document.activeElement, input);
    shell.setConsoleView('settings');
    document.activeElement = input;
    shell.setConsoleView('settings');
    assert.equal(document.activeElement, input);
});

test('skip activation explicitly focuses the active view without fragment navigation', () => {
    const { shell, document } = navigationHarness();
    for (const view of ['chat', 'projects', 'cluster', 'live', 'settings']) {
        shell.setConsoleView(view);
        let prevented = false;
        document.activeElement = null;
        shell.skipToConsoleContent({ preventDefault() { prevented = true; } });
        assert.equal(prevented, true);
        assert.equal(document.activeElement.id, `${view}View`);
    }
});

test('unknown views fall back to the visible chat landmark', () => {
    const { shell, document, skip } = navigationHarness();
    shell.setConsoleView('projects');
    shell.setConsoleView('unknown');
    assert.equal(document.activeElement.id, 'chatView');
    assert.equal(skip.attributes.href, '#chatView');
});

test('DLQ-36: the page title names the open view', () => {
    const { shell, document } = navigationHarness();
    shell.setConsoleView('chat');
    assert.equal(document.title, 'Chat · DaveLLM');
    for (const [view, name] of [['projects', 'Projects'], ['cluster', 'Cluster'], ['settings', 'Settings'], ['chat', 'Chat']]) {
        shell.setConsoleView(view);
        assert.equal(document.title, `${name} · DaveLLM`);
    }
    shell.setConsoleView('unknown');
    assert.equal(document.title, 'Chat · DaveLLM');
    shell.setConsoleView('cluster', { fromHistory: true });
    assert.equal(document.title, 'Cluster · DaveLLM');
});

// L16. Seen live on 2026-12-22: a notice stayed until it was dismissed. One that only informs now closes by
// itself, but not under the pointer or the keyboard focus; one that reports a failure stays.
function noticeHarness() {
    const timers = new Map();
    let clock = 0;
    let ids = 0;
    const listeners = {};
    const span = { textContent: '' };
    const button = { addEventListener: (type, handler) => { button[type] = handler; } };
    const notice = {
        hidden: true,
        querySelector: (selector) => (selector === 'span' ? span : button),
        addEventListener: (type, handler) => { listeners[type] = handler; },
    };
    const page = vm.createContext({
        document: { getElementById: (id) => { assert.equal(id, 'consoleNotice'); return notice; } },
        setTimeout: (run, ms) => { ids += 1; timers.set(ids, { run, at: clock + ms }); return ids; },
        clearTimeout: (id) => timers.delete(id),
    });
    vm.runInContext(readFileSync(new URL('../static/console.js', import.meta.url), 'utf8'), page);
    page.initConsoleNotice();
    const pass = (ms) => {
        clock += ms;
        for (const [id, timer] of [...timers]) if (timer.at <= clock) { timers.delete(id); timer.run(); }
    };
    return { page, notice, span, button, pass, on: (type) => listeners[type]() };
}
const NOTICE_MS = 8000;

test('L16: a notice that informs closes by itself, and a newer one gets its full time', () => {
    const { page, notice, span, pass } = noticeHarness();
    page.notifyConsole('The project notepad is empty.');
    pass(NOTICE_MS - 1);
    assert.equal(notice.hidden, false);
    page.notifyConsole('Select an audio file to transcribe.');
    pass(NOTICE_MS - 1);
    assert.equal(notice.hidden, false);
    assert.equal(span.textContent, 'Select an audio file to transcribe.');
    pass(1);
    assert.equal(notice.hidden, true);
});

test('L16: a notice stays under the pointer or the focus, then closes after its full time', () => {
    const { page, notice, pass, on } = noticeHarness();
    page.notifyConsole('Read this slowly.');
    on('pointerenter');
    pass(NOTICE_MS * 3);
    assert.equal(notice.hidden, false);
    on('focusin');
    on('pointerleave');
    pass(NOTICE_MS * 3);
    assert.equal(notice.hidden, false, 'the focus still holds it');
    on('focusout');
    pass(NOTICE_MS - 1);
    assert.equal(notice.hidden, false);
    pass(1);
    assert.equal(notice.hidden, true);
});

test('L16: a failure stays until it is dismissed, and dismissing works for every notice', () => {
    const { page, notice, button, pass, on } = noticeHarness();
    page.notifyConsole('Export failed: no space', { failure: true });
    pass(NOTICE_MS * 10);
    assert.equal(notice.hidden, false);
    on('pointerenter');
    on('focusin');
    button.click();
    assert.equal(notice.hidden, true);
    // The pointer and the focus went with the notice, so they do not hold the next one.
    page.notifyConsole('The project notepad is empty.');
    pass(NOTICE_MS);
    assert.equal(notice.hidden, true);
});

test('L16: every notice that reports a failure is marked as one', () => {
    const failed = /failed|could not|a session API key is required/i;
    const seen = { failure: 0, informs: 0 };
    for (const name of ['app', 'composer', 'console', 'run-ledger', 'runtime-picker', 'image-dialog', 'command-palette']) {
        const script = readFileSync(new URL(`../static/${name}.js`, import.meta.url), 'utf8');
        for (const line of script.split('\n').filter((text) => /\bnotifyConsole\(["`]/.test(text))) {
            assert.equal(/\{ failure: true \}\)/.test(line), failed.test(line), `${name}.js: ${line.trim()}`);
            seen[failed.test(line) ? 'failure' : 'informs'] += 1;
        }
    }
    assert.ok(seen.failure >= 10 && seen.informs >= 10, JSON.stringify(seen));
});
