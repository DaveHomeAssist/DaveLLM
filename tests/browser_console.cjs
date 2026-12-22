// Optional browser acceptance: CONSOLE_URL=http://127.0.0.1:8769 node tests/browser_console.cjs
// Uses Playwright supplied by the developer environment; no runtime dependency.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.CONSOLE_URL || 'http://127.0.0.1:8769';
const output = process.env.CONSOLE_SCREENSHOTS || '/tmp/davellm-console-acceptance';
const now = Date.now();
const projectName = `Design acceptance ${now}`;
const conversations = [0.1, 48, 96, 240].map((hours, i) => ({
    conversation_id: `design_${i}`, title: ['Router retry backoff', 'Ollama context length notes', 'HA routine audit', 'Tailnet ACL cleanup'][i],
    updated_at: new Date(now - hours * 3600000).toISOString(), created_at: new Date(now - hours * 3600000).toISOString(),
    project_id: null, messages: [{ role: 'user', content: 'Show the retry configuration.' }, { role: 'assistant', content: '## Retry configuration\n\nUse a bounded delay. **Keep the limit explicit.**\n\n```json\n{"limit": 8}\n```\n\n<script>window.untrustedExecuted = true</script>' }],
    last_message: 'Use a bounded delay.', message_count: 2,
}));
const nodes = [{ id: 'fixture', name: 'Fixture GPU', url: 'http://fixture.invalid:11434' }, { id: 'offline', name: 'Offline node', url: 'http://offline.invalid:11434' }];
const model = 'gpt-oss:120b-long-model-name';
// DLQ-31: what the router read from Ollama for the model, and the marks the picker and Cluster both show for it.
// The details are an entry of the router's own answer (tests/test_vision_capabilities.py holds the route to that
// file), under this fixture's model name.
const modelEntry = { ...require('./fixtures/davellm/model_inventory.json').models.find((entry) => entry.id === 'gpt-oss:20b'), id: model };
const modelMarks = 'tools · thinking · up to 128K context · Q4_K_M';
let sent = null;
let holdReply = false;  // DLQ-24: the router has the message, and the model has not written a word
let askedAgain = null;
let titleStep = false;  // DLQ-25: a new chat whose first reply fails after the router saved the message
let decided = null;
let toolRunBody = null;
let runStatus = 'approval_required';
// DLQ-49: a paused run keeps the calls behind the pending one on that pending call, and lists none
// outside it. The waiting call comes from the fixture tests/test_queued_edit_review.py holds the router to.
const waitingCalls = require('./fixtures/davellm/approval_pause_two_edits.json').pending_call.remaining_calls;
const pending = { call_id: 'call_design', tool_name: 'file.edit', permission: 'write_files', arguments: { path: 'example.txt', old_text: 'before', new_text: 'after', expected_count: 1 }, remaining_calls: waitingCalls, digest: 'fixture-digest', definition_fingerprint: 'fixture-definition', nonce: 'fixture-nonce', expires_at: new Date(now + 300000).toISOString() };
const run = () => ({ run_id: 'run_design', status: runStatus, reason_code: runStatus, snapshot: { steps: 2, queued_calls: [], pending_call: runStatus === 'approval_required' ? pending : null, transcript: [] } });
(async () => {
    fs.mkdirSync(output, { recursive: true });
    const browser = await chromium.launch({
        executablePath: process.env.CHROME_BIN || undefined,  // CI uses Playwright's own Chromium
        headless: process.env.CONSOLE_VISIBLE !== 'true',
        slowMo: process.env.CONSOLE_VISIBLE === 'true' ? 180 : 0,
    });
    const errors = [];
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        await context.addInitScript(() => sessionStorage.setItem('dave_api_key_session', 'console-fixture-key'));
        const page = await context.newPage();
        page.on('pageerror', (error) => errors.push(error.message));
        await page.route(`${base}/**`, async (route) => {
            const url = new URL(route.request().url());
            const path = url.pathname;
            const json = (data) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(data) });
            if (path === '/nodes') return json(nodes);
            if (path === '/nodes/status') return json([{ node_id: 'fixture', status: 'online', latency: 9 }, { node_id: 'offline', status: 'offline', latency: null }]);
            if (path === '/nodes/fixture/models') return json({ models: [modelEntry], error: null });
            if (path === '/monitoring/on-call') return json({
                version: 1, error: null,
                current: {
                    checked_at: new Date().toISOString(), overall: 'healthy', summary: 'All targets healthy.', recovery: null,
                    targets: [
                        { name: 'Local', endpoint: 'http://127.0.0.1:8000/health', status: 'healthy', latency_ms: 12.3, http_status: 200 },
                        { name: 'Walter', endpoint: 'http://100.64.0.2:11434/api/tags', status: 'healthy', latency_ms: 85.8, http_status: 200 },
                    ],
                },
                history: [{ checked_at: new Date().toISOString(), overall: 'healthy', summary: 'All targets healthy.' }],
            });
            if (path === '/conversations') return json(conversations);
            if (/^\/conversations\/design_\d$/.test(path)) return json(conversations.find((c) => path.endsWith(c.conversation_id)));
            if (path.endsWith('/memories')) return json({ memories: [] });
            if (titleStep && path === '/conversations/from_template') return json({ conversation_id: 'conv_title', template: 'general', project_id: null, system_prompt: '', session_override: '' });
            // The router's copy after the failed reply: the saved message and the title made from it.
            if (path === '/conversations/conv_title') return json({ conversation_id: 'conv_title', title: 'Name three lights', project_id: null, tool_activity: {}, messages: [{ role: 'user', content: 'Name three lights' }] });
            if (path === '/chat/stream') {
                sent = route.request().postDataJSON();
                if (holdReply) return;  // never answered: the page waits until the reader presses Stop
                if (titleStep) return route.fulfill({ contentType: 'text/event-stream', body: 'data: {"error":"Node timed out","done":true}\n\ndata: {"token":"","done":true,"message_count":1}\n\n' });
                return route.fulfill({ contentType: 'text/event-stream', body: 'data: {"token":"Fixture reply","done":false}\n\ndata: {"done":true}\n\n' });
            }
            if (path === '/chat/redo') {
                askedAgain = route.request().postDataJSON();
                // The router's copy afterwards: both exchanges, with the question asked once.
                conversations[0].messages.push(
                    { role: 'user', content: 'Review the next edit.' }, { role: 'assistant', content: 'Fixture reply' },
                    { role: 'user', content: sent.prompt }, { role: 'assistant', content: 'Asked again reply' },
                );
                return route.fulfill({ contentType: 'text/event-stream', body: 'data: {"token":"Asked again reply","done":false}\n\ndata: {"token":"","done":true,"message_count":6}\n\n' });
            }
            if (path === '/tools') return json({ tools: { 'file.edit': { description: 'Edit an existing file', permission: 'write_files' } } });
            if (path === '/tools/agent/runs' && route.request().method() === 'POST') { toolRunBody = route.request().postDataJSON(); return json(run()); }
            if (path === '/tools/agent/runs/run_design') return json(run());
            if (path.endsWith('/run_design/events')) return route.fulfill({ contentType: 'text/event-stream', body: '' });
            if (path.endsWith('/run_design/decisions')) { decided = route.request().postDataJSON(); runStatus = 'approval_rejected'; return json(run()); }
            return route.continue();
        });
        await page.goto(base, { waitUntil: 'networkidle' });
        assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
        assert.equal(await page.locator('.age-heading').count(), 4);
        assert.equal(await page.locator('.age-fresh.convo-item').count(), 1);
        // Click the preview line: the item's centre can land on its row actions (rename, clear).
        await page.locator('.convo-item').first().locator('.convo-preview').click();
        await page.locator('.code-toolbar').waitFor();
        assert.equal(await page.evaluate(() => window.untrustedExecuted), undefined);
        assert.equal(await page.locator('.code-toolbar span').innerText(), 'json');
        assert.equal(await page.locator('.code-block code').innerText(), '{"limit": 8}');
        // DLQ-33: the Thinking control sits with the model in the Send to dialog and offers exactly what the
        // router's entry lists for this model. The choice is named on the Model chip and travels as `think`.
        assert.equal(await page.locator('#contextThinkingMarker').isVisible(), false);
        // DLQ-36: the Node and Model chips are the one place that shows and changes where a message goes.
        assert.equal(await page.locator('#topbarRuntime').count(), 0);
        assert.match(await page.locator('#contextNodeBtn').innerText(), /^Node\s+Fixture GPU\s+Online$/i);
        assert.equal(await page.locator('#contextNodeDot').getAttribute('class'), 'status-dot status-online');
        await page.locator('#contextNodeBtn').click();
        await page.locator('#runtimeDialog').waitFor({ state: 'visible' });
        assert.deepEqual(await page.locator('#runtimeDialog #thinkingSelect option').allInnerTexts(),
            ['Model default (Medium)', ...modelEntry.thinking.values.map((value) => value[0].toUpperCase() + value.slice(1))]);
        assert.equal(await page.locator('#thinkingSelect option:checked').innerText(), 'Model default (Medium)');
        await page.locator('#thinkingSelect').selectOption({ label: 'High' });
        await page.getByRole('button', { name: 'Done', exact: true }).click();
        assert.equal(await page.locator('#contextThinkingMarker').innerText(), 'Thinking high');
        await page.locator('#promptInput').fill('Review the next edit.');
        const memoryRequest = page.waitForRequest((request) => new URL(request.url()).pathname.endsWith('/memories'));
        await page.locator('#sendBtn').click();
        await page.locator('.message-assistant').filter({ hasText: 'Fixture reply' }).waitFor();
        assert.equal(sent.prompt, 'Review the next edit.');
        // Message text must never travel in a URL, which the router's access log records.
        const memory = await memoryRequest;
        assert.equal(memory.method(), 'POST');
        assert.equal(new URL(memory.url()).search, '');
        assert.deepEqual(memory.postDataJSON(), { query: 'Review the next edit.' });
        assert.equal(sent.model, model);
        assert.equal(sent.node_id, 'fixture');
        assert.equal(sent.think, 'high');
        // DLQ-24: Stop before the first visible word leaves no empty reply, and the question offers
        // Ask again, which gets its reply without sending the question a second time.
        const replies = await page.locator('.message-assistant').count();
        holdReply = true;
        await page.locator('#promptInput').fill('Stop before the first word.');
        await page.locator('#sendBtn').click();
        await page.locator('#sendBtn.is-stop').waitFor();
        await page.locator('.message-assistant').nth(replies).waitFor();  // the bubble that waits on the model
        await page.locator('#sendBtn').click();
        await page.locator('#sendBtn:not(.is-stop)').waitFor();
        holdReply = false;
        assert.equal(await page.locator('.message-assistant').count(), replies, 'Stop before any text leaves no empty reply');
        const askAgain = page.locator('.message-user .message-action', { hasText: 'Ask again' });
        assert.equal(await askAgain.count(), 1);
        assert.equal(await page.locator('.message-action', { hasText: 'Regenerate' }).count(), 0);
        await askAgain.click();
        await page.locator('.message-assistant').filter({ hasText: 'Asked again reply' }).waitFor();
        assert.deepEqual(askedAgain, { conversation_id: 'design_0', mode: 'answer', node_id: 'fixture', model, think: 'high' });
        assert.equal(await page.locator('.message-user').filter({ hasText: 'Stop before the first word.' }).count(), 1);
        assert.equal(await page.locator('.message-action', { hasText: 'Ask again' }).count(), 0);
        // DLQ-25: a first message whose reply fails still titles its chat in the sidebar. Only the
        // title is fetched, so the error line this window shows stays on screen.
        titleStep = true;
        await page.locator('#newConvoBtn').click();
        await page.locator('.active-convo .convo-title').filter({ hasText: 'New Conversation' }).waitFor();
        await page.locator('#promptInput').fill('Name three lights');
        await page.locator('#sendBtn').click();
        await page.locator('.message-error').filter({ hasText: 'Node timed out' }).waitFor();
        await page.locator('.active-convo .convo-title').filter({ hasText: 'Name three lights' }).waitFor();
        assert.equal(await page.locator('#viewTitle').innerText(), 'Name three lights');
        assert.equal(sent.conversation_id, 'conv_title');
        assert.equal(await page.locator('.convo-title').filter({ hasText: 'New Conversation' }).count(), 0);
        assert.equal(await page.locator('.message-error').filter({ hasText: 'Node timed out' }).count(), 1);
        titleStep = false;
        await page.locator('.convo-item').filter({ hasText: 'Router retry backoff' }).locator('.convo-preview').click();
        await page.locator('.message-assistant').filter({ hasText: 'Asked again reply' }).waitFor();
        for (const width of [390, 820, 1024, 1280, 1440, 1920, 5120]) {
            await page.setViewportSize({ width, height: width === 5120 ? 1440 : 900 });
            await page.waitForTimeout(100);
            const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
            assert.equal(overflow, false, `horizontal overflow at ${width}`);
            const send = await page.locator('#sendBtn').boundingBox();
            assert.ok(send && send.y + send.height <= (width === 5120 ? 1440 : 900), `composer outside viewport at ${width}`);
            await page.screenshot({ path: `${output}/chat-${width}.png` });
        }
        await page.setViewportSize({ width: 390, height: 844 });
        assert.equal(await page.locator('#contextModelValue').innerText(), model);
        const selectedModel = await page.locator('#contextModelValue').boundingBox();
        assert.ok(selectedModel.width < 390 && selectedModel.height > 0);
        await page.locator('#contextModelBtn').click();
        await page.locator('#runtimeDialog').waitFor({ state: 'visible' });
        assert.equal(await page.locator('#modelSelect').inputValue(), model);
        assert.equal(await page.locator('#modelSelect option:checked').innerText(), `${model} · tools, thinking`);
        // The marks sit with the picker in the Send to dialog, where the model is chosen.
        assert.equal(await page.locator('#runtimeDialog #modelCapabilities').innerText(), modelMarks);
        assert.equal(await page.locator('#modelCapabilities').isVisible(), true);
        // DLQ-33: the choice is still there at phone width, and Model default forgets it.
        assert.equal(await page.locator('#thinkingSelect option:checked').innerText(), 'High');
        assert.equal(await page.evaluate(() => localStorage.getItem('dave_thinking_by_model')), JSON.stringify({ [model]: 'high' }));
        await page.locator('#thinkingSelect').selectOption({ index: 0 });
        assert.equal(await page.evaluate(() => localStorage.getItem('dave_thinking_by_model')), '{}');
        await page.getByRole('button', { name: 'Done', exact: true }).click();
        assert.equal(await page.locator('#contextThinkingMarker').isVisible(), false);
        await page.locator('#themeToggle').click();
        assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
        await page.screenshot({ path: `${output}/phone-dark.png` });
        await page.locator('#inspectorToggle').click();
        await page.locator('#inspectorPanel').waitFor({ state: 'visible' });
        await page.keyboard.press('Escape');
        assert.equal(await page.locator('#inspectorPanel').isVisible(), false);
        await page.locator('[data-view="cluster"]').click();
        await page.locator('#clusterChecked').filter({ hasText: 'checked' }).waitFor();
        assert.equal(await page.locator('.node-card').count(), 2);
        assert.equal(await page.locator('.model-tag').innerText(), model);
        assert.equal(await page.locator('.model-marks').innerText(), modelMarks);
        assert.equal(await page.locator('#onCallState').innerText(), 'HEALTHY');
        assert.equal(await page.locator('#onCallTargets .oncall-target').count(), 2);
        assert.equal(await page.locator('#onCallHistory .oncall-history-bar').count(), 1);
        await page.keyboard.press('Escape');
        assert.equal(await page.locator('#clusterView').isVisible(), true);
        assert.equal(await page.locator('.node-url').first().isVisible(), false);
        await page.screenshot({ path: `${output}/cluster-phone.png` });
        await page.setViewportSize({ width: 1440, height: 900 });
        assert.equal(await page.locator("#clusterView").isVisible(), true);
        await page.screenshot({ path: `${output}/cluster-desktop.png` });
        await page.locator('[data-view="projects"]').click();
        await page.locator('#newProjectButton').click();
        await page.locator('#newProjectDialog input[name="name"]').fill(projectName);
        await page.locator('#newProjectDialog button[value="create"]').click();
        const projectCard = page.locator('#projectCards .card').filter({ hasText: projectName });
        await projectCard.waitFor();
        await projectCard.getByRole('button', { name: 'Open project' }).click();
        await page.locator('#projectHomeDialog').waitFor({ state: 'visible' });
        await page.locator('#projectHomeStatus').filter({ hasText: 'All four' }).waitFor();
        await page.locator('#projectHomeClose').click();
        await page.locator('[data-view="chat"]').click();
        await page.locator('#promptInput').fill('Review the next edit.');
        await page.locator('#toolPickerToggle').click();
        await page.getByRole('option', { name: /file\.edit/ }).click();
        await page.locator('#sendBtn').click();
        // 9020cc3 moved approvals inline into the run ledger, headed "Review this action".
        await page.getByRole('heading', { name: 'Review this action' }).waitFor();
        assert.deepEqual(toolRunBody.selected_tools, ['file.edit']);
        assert.equal(await page.locator('#sendBtn').isDisabled(), true);
        assert.match(await page.locator('#runLedgerApproval').innerText(), /file\.edit · write files/);
        // DLQ-49: the edit waiting behind this one is listed for review, with no decision controls of its own.
        const queued = page.locator('#runLedgerApproval details.queued-edits');
        assert.equal((await queued.locator('summary').innerText()).trim(), '1 more edit next in this step');
        assert.match(await queued.innerText(), /Edit notes\.txt · replaces 1 occurrence[\s\S]*gamma[\s\S]*GAMMA/);
        assert.equal(await queued.locator('button').count(), 0);
        await page.screenshot({ path: `${output}/approval-desktop.png` });
        await page.setViewportSize({ width: 390, height: 844 });
        await page.screenshot({ path: `${output}/approval-phone.png` });
        await page.getByRole('button', { name: 'Reject', exact: true }).click();
        assert.equal(decided.decision, 'reject');
        assert.equal(decided.digest, pending.digest);
        assert.equal(decided.nonce, pending.nonce);
        await page.waitForFunction(() => !document.getElementById('sendBtn').disabled);
        // Since 9020cc3 a tool run clears the composer on send (as browser_tool_picker.cjs pins);
        // recovery after a rejection is the run's "Edit request" action, not a kept draft.
        assert.equal(errors.length, 0, errors.join('\n'));
        assert.equal(await page.evaluate(() => localStorage.getItem('dave_api_key')), null);
        // Credential entry also renders without a key, and cancellation never persists it.
        const fresh = await browser.newContext();
        const auth = await fresh.newPage();
        await auth.goto(base, { waitUntil: 'domcontentloaded' });
        await auth.locator('#credentialDialog').waitFor({ state: 'visible' });
        assert.equal(await auth.locator('#credentialInput').getAttribute('type'), 'password');
        await auth.locator('#credentialDialog button[value="cancel"]').click();
        assert.equal(await auth.evaluate(() => sessionStorage.getItem('dave_api_key_session')), null);
        console.log('PASS: seven widths, themes, age groups, safe Markdown, runtime picker, inspector, cluster, project creation, exact approval rejection, the queued edit list, streaming, Stop before the first word and Ask again, the Thinking choice on Send and Ask again, a title after a failed first reply, credential cancellation.');
    } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exit(1); });
