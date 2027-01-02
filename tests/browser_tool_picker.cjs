// Focused acceptance for the composer tool picker. Uses a disposable local router.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { watchPolicy } = require('./policy_watch.cjs');
const { launchHeld } = require('./held_browser.cjs');

const base = process.env.CONSOLE_URL || 'http://127.0.0.1:8769';
let submitted = null;
let recorded = 0;
// The page shows a finished run's status only until the run is saved and the chat is loaded again, a few
// hundredths of a second with these instant answers, and a locator wait looks at the page only now and
// then. So the save is answered once the status was read.
let statusRead;
const statusWasRead = new Promise((resolve) => { statusRead = resolve; });

(async () => {
    const browser = await launchHeld(chromium, {
        headless: process.env.CONSOLE_VISIBLE !== 'true',
        slowMo: process.env.CONSOLE_VISIBLE === 'true' ? 220 : 0,
    });
    try {
        const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
        await context.addInitScript(() => sessionStorage.setItem('dave_api_key_session', 'console-fixture-key'));
        const policy = await watchPolicy(context);  // DLQ-41
        const page = await context.newPage();
        await page.route(`${base}/**`, async (route) => {
            const request = route.request();
            const path = new URL(request.url()).pathname;
            const json = (value) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(value) });
            if (path === '/nodes') return json([{ id: 'fixture', name: 'Fixture', url: 'http://fixture.invalid:11434' }]);
            if (path === '/nodes/status') return json([{ node_id: 'fixture', status: 'online', latency: 5 }]);
            if (path === '/nodes/fixture/models') return json({ models: [{ id: 'fixture-model' }], error: null });
            if (path === '/conversations') return json([]);
            if (path === '/projects') return json([]);
            if (path === '/monitoring/health') return json({ model_health: {}, recent_errors: [] });
            if (path === '/monitoring/on-call') return json({ version: 1, current: null, history: [], error: 'No hourly status has been recorded yet.' });
            if (path === '/monitoring/models') return json({ days: 7, models: [] });
            if (path === '/monitoring/runs') return json({ runs: [], write_failures: 0 });
            if (path === '/tools') return json({ tools: {
                'calc.eval': { description: 'Evaluate bounded arithmetic', permission: 'read' },
                'json.validate': { description: 'Validate JSON text', permission: 'read' },
                'md.outline': { description: 'List the headings of a Markdown file', permission: 'read', approval_required: false },
                'file.search': { description: 'Search files for text', permission: 'read', approval_required: false },
                'file.list': { description: 'List a folder', permission: 'read', approval_required: false },
            } });
            if (path === '/tools/agent/runs' && request.method() === 'POST') {
                submitted = request.postDataJSON();
                return json({ run_id: 'run_picker', status: 'completed', reason_code: 'completed', snapshot: { transcript: [], pending_call: null } });
            }
            if (path === '/tools/agent/runs/run_picker/events') return route.fulfill({ contentType: 'text/event-stream', body: 'data: {"run_id":"run_picker","sequence":1,"kind":"terminal","status":"completed"}\n\n' });
            if (path === '/tools/agent/runs/run_picker') return json({ run_id: 'run_picker', status: 'completed', reason_code: 'completed', snapshot: { transcript: [], pending_call: null, last_content: '108' } });
            // DL-TOOLUX-01 B1: a run opens a conversation, and its answer is saved there when it ends.
            if (path === '/conversations/from_template') return json({ conversation_id: 'conv_picker', project_id: null, system_prompt: '' });
            if (path === '/tools/agent/runs/run_picker/record') {
                await statusWasRead;
                recorded += 1;
                return json({ recorded: true, conversation_id: 'conv_picker', messages: 2 });
            }
            if (path === '/conversations/conv_picker') return json({ title: 'Calculate 12 * 9.', project_id: null, messages: [
                { role: 'user', content: 'Calculate 12 * 9.' }, { role: 'assistant', content: '108' }] });
            return route.continue();
        });
        await page.goto(base, { waitUntil: 'domcontentloaded' });
        await page.locator('#toolPickerToggle').waitFor({ state: 'visible' });
        assert.equal(await page.locator('#runToolsBtn').count(), 0);

        // DLQ-61: Auto is the mode a new browser starts in. A Markdown tool comes with the tools that find
        // a file when the draft names no path, and alone when it names one.
        await page.locator('#promptInput').fill('Outline of the setup guide');
        await page.locator('#toolPreview').filter({ hasText: /^Auto · md\.outline · file\.search · file\.list$/ }).waitFor();
        await page.locator('#promptInput').fill('Outline of docs/setup.md');
        await page.locator('#toolPreview').filter({ hasText: /^Auto · md\.outline$/ }).waitFor();

        // DLQ-133: a draft Auto picks nothing for says so, also on a phone, where the note stays inside the page.
        const nothing = page.locator('#toolPreview').filter({ hasText: /^Auto · no tools picked\. Your message goes as plain chat\.$/ });
        await page.locator('#promptInput').fill('Tell me a joke');
        await nothing.waitFor();
        for (const size of [{ width: 390, height: 844 }, { width: 320, height: 568 }]) {
            await page.setViewportSize(size);
            const box = await nothing.boundingBox();
            assert.ok(box && box.x >= 0 && box.x + box.width <= size.width, `the note fits at ${size.width} px`);
        }
        await page.setViewportSize({ width: 1280, height: 800 });
        await page.locator('#promptInput').fill('');
        await nothing.waitFor({ state: 'hidden' });

        await page.locator('#promptInput').fill('/calc');
        await page.getByRole('option', { name: /calc\.eval/ }).click();
        assert.equal(await page.locator('#promptInput').inputValue(), '');
        assert.equal(await page.locator('#selectedTools').innerText(), 'calc.eval ×');

        await page.locator('#promptInput').fill('Calculate 12 * 9.');
        // A tool run needs a node and a model, and the page is still loading them when the picker shows.
        await page.locator('#contextModelValue').filter({ hasText: 'fixture-model' }).waitFor();
        await page.locator('#sendBtn').click();
        await page.locator('#runLedgerStatus').filter({ hasText: 'completed' }).waitFor();
        assert.equal(recorded, 0);
        statusRead();
        assert.deepEqual(submitted.selected_tools, ['calc.eval']);
        assert.equal(submitted.messages.at(-1).content, 'Calculate 12 * 9.');
        assert.equal(submitted.conversation_id, 'conv_picker');
        assert.equal(await page.locator('#promptInput').inputValue(), '');
        await page.waitForFunction(() => document.body.innerText.includes('108'));
        assert.equal(recorded, 1);

        await page.setViewportSize({ width: 390, height: 844 });
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
        assert.equal(overflow, false);
        await policy.check(page, 'tool picker fixture');
        console.log('Tool picker browser acceptance passed: the Auto pick for a Markdown tool with and without a path, a picked tool run, with 0 content security policy violations.');
    } finally {
        await browser.close();
    }
})().catch((error) => { console.error(error); process.exitCode = 1; });
