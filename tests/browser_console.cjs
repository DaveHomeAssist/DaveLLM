// Optional browser acceptance: CONSOLE_URL=http://127.0.0.1:8769 node tests/browser_console.cjs
// Uses Playwright supplied by the developer environment; no runtime dependency.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { watchPolicy } = require('./policy_watch.cjs');
const { holdDialogWidths } = require('./dialog_widths.cjs');
const { launchHeld } = require('./held_browser.cjs');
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
// SHOT-1: a chat with Sources on an earlier reply and on the last one.
const listed = (count) => ({ brain_revision: 4, files: Array.from({ length: count }, (_, i) => `rig-${i + 1}.md`), artifacts: [] });
conversations[2].messages = [
    { role: 'user', content: 'Plan the rig.' }, { role: 'assistant', content: Array.from({ length: 40 }, (_, i) => `Step ${i + 1} of the plan.`).join('\n\n') },
    { role: 'user', content: 'And the focus?' }, { role: 'assistant', content: 'Focus after the plot.', sources: listed(12) },
    { role: 'user', content: 'And the strike?' }, { role: 'assistant', content: 'Strike in reverse.', sources: listed(6) },
];
// DLQ-59: a question the router marks as sent with two images. It keeps the number, never the images.
conversations[1].messages[0].image_count = 2;
const nodes = [{ id: 'fixture', name: 'Fixture GPU', url: 'http://fixture.invalid:11434' }, { id: 'offline', name: 'Offline node', url: 'http://offline.invalid:11434' }];
const model = 'gpt-oss:120b-long-model-name';
// DLQ-31: what the router read from Ollama for the model, and the marks the picker and Cluster both show for it.
// The details are an entry of the router's own answer (tests/test_vision_capabilities.py holds the route to that
// file), under this fixture's model name.
const modelEntry = { ...require('./fixtures/davellm/model_inventory.json').models.find((entry) => entry.id === 'gpt-oss:20b'), id: model };
const modelMarks = 'tools · thinking · up to 128K context · Q4_K_M';
// DLQ-91: a long chat and the place its word for word memory starts at, as the router answers
// (tests/test_long_chat_memory.py holds the route to that file).
const longChat = require('./fixtures/davellm/long_chat.json');
let sent = null;
const requested = [];  // DLQ-37: every path the page asked this router for, in order
let holdReply = false;  // DLQ-24: the router has the message, and the model has not written a word
let askedAgain = null;
let refuseSend = false;  // L17: the router answers 429 before it takes the message
let titleStep = false;  // DLQ-25: a new chat whose first reply fails after the router saved the message
let failReply = false;  // DLQ-55: the node fails before it writes a word, so the router keeps the question alone
// DLQ-58: the model uses its whole output limit for thinking. The events are the ones the router sends for
// a model that lists levels and was asked at High (tests/test_vision_thinking_budget.py holds the route to them).
let limitReply = false;
const limitEvents = require('./fixtures/davellm/output_limit.json').cases.levels.events;
// DLQ-112, DLQ-113: a chat an older router saved a reply without a word in, a send the model ends without a
// word, and an Ask again whose chat was cleared in another window. The events are the router's own
// (tests/test_stream_persistence.py and tests/test_reply_redo.py hold the routes to these files).
const wordless = [{ role: 'user', content: 'Is the desk patched?' }, { role: 'assistant', content: '' }];
const wordlessEvents = require('./fixtures/davellm/reply_empty.json').events;
const notKeptEvents = require('./fixtures/davellm/reply_not_kept.json').events;
let forked = null;  // DLQ-55: what Edit asked the router to copy
// DLQ-55: the router answers a question with the place it keeps it at (the header of tests/test_edit_resend.py),
// so this router counts what it keeps for each chat: a question and, when the reply ends whole, the reply.
const keptCount = Object.fromEntries(conversations.map((chat) => [chat.conversation_id, chat.messages.length]));
let decided = null;
let toolRunBody = null;
let runStatus = 'approval_required';
// DLQ-49: a paused run keeps the calls behind the pending one on that pending call, and lists none
// outside it. The waiting call comes from the fixture tests/test_queued_edit_review.py holds the router to.
const waitingCalls = require('./fixtures/davellm/approval_pause_two_edits.json').pending_call.remaining_calls;
const pending = { call_id: 'call_design', tool_name: 'file.edit', permission: 'write_files', arguments: { path: 'example.txt', old_text: 'before', new_text: 'after', expected_count: 1 }, remaining_calls: waitingCalls, digest: 'fixture-digest', definition_fingerprint: 'fixture-definition', nonce: 'fixture-nonce', expires_at: new Date(now + 300000).toISOString() };
// DLQ-65: a run the router saved to its chat. The file holds what the router answers to the request to
// save it and what the chat holds afterwards (tests/test_tool_ux.py holds the router to that file).
const savedRun = require('./fixtures/davellm/run_saved.json');
let saveAsked = 0;  // how often the page asked this router to save that run
let savedIn = null;  // the chat the run was saved to, the place of its question there, and the chat's title
let savedPlace = null;
let savedTitle = null;
// DLQ-42: the router numbers a run's snapshots (`optimistic_version`), and it answers an approval while
// the approved work goes on. This router does the same for each run the page starts.
let runName = 'run_design';
let runVersion = 3;
let heldAnswer = null;  // set: the answer to an approval waits for it
let eventsDown = false;  // set: the run's event stream cannot be reached
let onRunRead = null;  // set: called with a function that lets the next read of the run's state go on
const run = () => ({ run_id: runName, status: runStatus, reason_code: runStatus, snapshot: { steps: 2, optimistic_version: runVersion, queued_calls: [], pending_call: runStatus === 'approval_required' ? pending : null, transcript: [] } });
(async () => {
    fs.mkdirSync(output, { recursive: true });
    const browser = await launchHeld(chromium, {
        headless: process.env.CONSOLE_VISIBLE !== 'true',
        slowMo: process.env.CONSOLE_VISIBLE === 'true' ? 180 : 0,
    });
    const errors = [];
    try {
        // DLQ-84: each run makes one project in the router behind the fixture, and the phone check needs
        // its row inside the screen, so the projects of earlier runs are taken away first.
        const api = { headers: { 'X-API-Key': 'console-fixture-key' } };
        const listed = await (await fetch(`${base}/projects`, api)).json();
        for (const left of listed.projects.filter((entry) => entry.name.startsWith('Design acceptance '))) {
            assert.ok((await fetch(`${base}/projects/${left.project_id}`, { ...api, method: 'DELETE' })).ok, `could not remove ${left.name}`);
        }
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        await context.addInitScript(() => sessionStorage.setItem('dave_api_key_session', 'console-fixture-key'));
        // DLQ-41: every page this fixture opens is held to the router's content security policy.
        const policy = await watchPolicy(context);
        const page = await context.newPage();
        page.on('pageerror', (error) => errors.push(error.message));
        const serve = async (route) => {
            const url = new URL(route.request().url());
            const path = url.pathname;
            requested.push(path);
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
            if (path === '/conversations/long_chat') return json({ conversation_id: 'long_chat', title: 'Spring show', project_id: null, tool_activity: {}, ...longChat });
            if (path === '/conversations/wordless') return json({ conversation_id: 'wordless', title: 'Desk check', project_id: null, tool_activity: {}, messages: wordless });
            if (path.endsWith('/memories')) return json({ memories: [] });
            if (titleStep && path === '/conversations/from_template') return json({ conversation_id: 'conv_title', template: 'general', project_id: null, system_prompt: '', session_override: '' });
            // The router's copy after the failed reply: the saved message and the title made from it.
            if (path === '/conversations/conv_title') return json({ conversation_id: 'conv_title', title: 'Name three lights', project_id: null, tool_activity: {}, messages: [{ role: 'user', content: 'Name three lights' }] });
            if (path === '/chat/stream') {
                sent = route.request().postDataJSON();
                if (refuseSend) return route.fulfill({ status: 429, contentType: 'application/json', body: '{"detail":"Rate limit exceeded"}' });
                if (holdReply) return;  // never answered: the page waits until the reader presses Stop
                const place = keptCount[sent.conversation_id] ?? 0;
                const headers = { 'X-Dave-Message-Index': String(place), 'Access-Control-Expose-Headers': 'X-Dave-Message-Index' };
                const stream = (events) => route.fulfill({ contentType: 'text/event-stream', headers, body: events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') });
                keptCount[sent.conversation_id] = place + (titleStep || failReply || limitReply ? 1 : 2);
                if (limitReply) return stream(limitEvents);
                if (sent.conversation_id === 'wordless') return stream(wordlessEvents);
                if (titleStep || failReply) return route.fulfill({ contentType: 'text/event-stream', headers, body: `data: {"error":"Node timed out","done":true}\n\ndata: {"token":"","done":true,"message_count":${place + 1}}\n\n` });
                return route.fulfill({ contentType: 'text/event-stream', headers, body: 'data: {"token":"Fixture reply","done":false}\n\ndata: {"done":true}\n\n' });
            }
            if (path === '/conversations/design_3/fork') {
                forked = route.request().postDataJSON();
                // The copy holds what the router keeps before that question: the chat as it was loaded, and
                // the question whose reply failed. The error line under it was never the router's.
                return json({
                    conversation_id: 'design_copy', title: `${conversations[3].title} (edited)`, project_id: null, system_prompt: '',
                    messages: [...conversations[3].messages, { role: 'user', content: 'First try' }], draft: forked.content,
                });
            }
            if (path === '/chat/redo') {
                askedAgain = route.request().postDataJSON();
                if (askedAgain.conversation_id === 'wordless') return route.fulfill({ contentType: 'text/event-stream', body: notKeptEvents.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') });
                // The router's copy afterwards: both exchanges, with the question asked once.
                conversations[0].messages.push(
                    { role: 'user', content: 'Review the next edit.' }, { role: 'assistant', content: 'Fixture reply' },
                    { role: 'user', content: sent.prompt }, { role: 'assistant', content: 'Asked again reply' },
                );
                return route.fulfill({ contentType: 'text/event-stream', body: 'data: {"token":"Asked again reply","done":false}\n\ndata: {"token":"","done":true,"message_count":6}\n\n' });
            }
            if (path === '/tools') return json({ tools: { 'file.edit': { description: 'Edit an existing file', permission: 'write_files' } } });
            if (path === '/tools/agent/runs' && route.request().method() === 'POST') { toolRunBody = route.request().postDataJSON(); return json(run()); }
            if (path === `/tools/agent/runs/${runName}`) {
                const state = run();
                if (onRunRead) await new Promise((goOn) => { const told = onRunRead; onRunRead = null; told(goOn); });
                return json(state);
            }
            if (path.endsWith(`/${runName}/events`)) return eventsDown ? route.abort() : route.fulfill({ contentType: 'text/event-stream', body: '' });
            if (path.endsWith(`/${runName}/decisions`)) {
                decided = route.request().postDataJSON();
                runStatus = decided.decision === 'approve' ? 'running' : 'approval_rejected';
                runVersion += 1;
                const answer = run();
                if (heldAnswer) await heldAnswer;
                return json(answer);
            }
            // DLQ-65: the router saves a run that ended to its chat and says so. This router saves the one
            // run named run_saved. That run's chat was made by the router behind this one, which never
            // sees a run, so this router adds what the save put into the chat to the copy that router
            // sends: the two turns at the end, the activity under the place of the question, and the title
            // a first question gives a chat that has none.
            if (path === '/tools/agent/runs/run_saved/record' && route.request().method() === 'POST') {
                saveAsked += 1;
                savedIn = toolRunBody.conversation_id;
                return json({ ...savedRun.record, conversation_id: savedIn });
            }
            if (savedIn && path === `/conversations/${savedIn}` && route.request().method() === 'GET') {
                const kept = await (await route.fetch()).json();
                savedPlace = kept.messages.length;
                savedTitle = kept.title === 'New Conversation' ? savedRun.title : kept.title;
                return json({
                    ...kept, title: savedTitle, messages: [...kept.messages, ...savedRun.messages],
                    tool_activity: { ...kept.tool_activity, [savedPlace]: savedRun.saved_activity },
                });
            }
            return route.continue();
        };
        await page.route(`${base}/**`, serve);
        await page.goto(base, { waitUntil: 'networkidle' });
        assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
        // DLQ-37: the four controls that did nothing are gone, and nothing polls monitoring data for a hidden
        // badge. The page asks for that data when the Cluster view opens (checked below).
        assert.equal(await page.locator('#routeCost, #routeQuality, #statsContainer, #monitorBadge, #modelFetcher').count(), 0);
        assert.equal(requested.includes('/nodes'), true);
        assert.equal(requested.includes('/monitoring/health'), false);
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
        // DLQ-36: at phone width the four actions under that question wrap as whole buttons. No label
        // breaks onto a second line.
        await page.setViewportSize({ width: 390, height: 844 });
        const questionActions = page.locator('.message-user').last().locator('.message-action');
        assert.deepEqual((await questionActions.allInnerTexts()).map((text) => text.trim()), ['Copy', 'Add to notepad', 'Edit', 'Ask again']);
        // The labels of a message's actions that break onto a second line, and whether each action stays inside its message.
        const brokenLabels = (actions) => actions.evaluateAll((buttons) => buttons.filter((button) => {
            const words = document.createTreeWalker(button, NodeFilter.SHOW_TEXT);
            for (let text = words.nextNode(); text; text = words.nextNode()) {
                const range = document.createRange();
                range.selectNodeContents(text);
                if (range.getClientRects().length > 1) return true;
            }
            return false;
        }).map((button) => button.textContent.trim()));
        const insideMessage = async (message, actions) => {
            const bubble = await message.boundingBox();
            for (const box of await actions.evaluateAll((buttons) => buttons.map((button) => button.getBoundingClientRect().toJSON()))) {
                assert.ok(box.left >= bubble.x && box.right <= bubble.x + bubble.width + 0.5, 'an action leaves its message');
            }
        };
        assert.deepEqual(await brokenLabels(questionActions), [], 'labels that break onto a second line');
        await insideMessage(page.locator('.message-user').last(), questionActions);
        await page.setViewportSize({ width: 1440, height: 900 });
        assert.equal(await page.locator('.message-action', { hasText: 'Regenerate' }).count(), 0);
        await askAgain.click();
        await page.locator('.message-assistant').filter({ hasText: 'Asked again reply' }).waitFor();
        assert.deepEqual(askedAgain, { conversation_id: 'design_0', mode: 'answer', node_id: 'fixture', model, think: 'high' });
        assert.equal(await page.locator('.message-user').filter({ hasText: 'Stop before the first word.' }).count(), 1);
        assert.equal(await page.locator('.message-action', { hasText: 'Ask again' }).count(), 0);
        // DLQ-58: a reply that uses its whole output limit for thinking names a step the page offers, and
        // never the router's request fields. The model lists levels and Thinking is at High here.
        limitReply = true;
        await page.locator('#promptInput').fill('Think it through.');
        await page.locator('#sendBtn').click();
        const limitLine = page.locator('.message-error').filter({ hasText: 'reply length' });
        await limitLine.waitFor();
        limitReply = false;
        assert.equal(sent.think, 'high');
        assert.equal((await limitLine.innerText()).trim(), '❌ Error: The model used its whole reply length for thinking and gave no answer. '
            + 'Press Model beside the message box, set Thinking to Low or Medium, then try again.');
        assert.equal(await page.locator('.message').filter({ hasText: 'max_tokens' }).count(), 0);
        // What the words name is there: Model opens the dialog, whose Thinking control offers both settings
        // and still shows the one the reply used.
        await page.locator('#contextModelBtn').click();
        await page.locator('#runtimeDialog').waitFor({ state: 'visible' });
        assert.equal(await page.locator('#thinkingSelect option:checked').innerText(), 'High');
        for (const lower of ['Low', 'Medium']) assert.equal(await page.locator('#thinkingSelect option', { hasText: new RegExp(`^${lower}$`) }).count(), 1);
        await page.getByRole('button', { name: 'Done', exact: true }).click();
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
        // DLQ-59: the router keeps no attached image, so a redo asks with the text of the question alone.
        // The reply to a question that came with images says so on its button, before the press, and the
        // longer words stay whole at phone width.
        await page.locator('.convo-item').filter({ hasText: 'Ollama context length notes' }).locator('.convo-preview').click();
        const pictured = page.locator('.message-assistant').filter({ hasText: 'Keep the limit explicit.' });
        await pictured.waitFor();
        const replyActions = pictured.locator('.message-action');
        assert.deepEqual((await replyActions.allInnerTexts()).map((text) => text.trim()), ['Copy', 'Add to notepad', 'Regenerate without images']);
        assert.equal(await replyActions.last().getAttribute('aria-label'),
            'Regenerate this reply with the selected node and model. The attached images are not kept, so the model gets only the text of your message');
        await page.setViewportSize({ width: 390, height: 844 });
        // DLQ-77: the question of a loaded chat says what became of its images, whole inside its bubble.
        const note = page.locator('.message-user .message-images-note');
        assert.equal((await note.innerText()).trim(), '2 images were attached. They were not kept.');
        assert.equal(await note.evaluate((element) => {
            const own = element.getBoundingClientRect();
            const bubble = element.closest('.message-user').getBoundingClientRect();
            return own.width > 0 && own.left >= bubble.left && own.right <= bubble.right && bubble.right <= window.innerWidth;
        }), true, 'the images note stays inside its bubble at phone width');
        assert.deepEqual(await brokenLabels(replyActions), [], 'labels that break onto a second line');
        await insideMessage(pictured, replyActions);
        await page.setViewportSize({ width: 1440, height: 900 });
        // SHOT-1: opening Sources on the last reply keeps its whole action row in view for a reader at the
        // end of the chat. On an older reply it moves nobody. Jump to latest shows exactly when the end is
        // out of view.
        await page.locator('.convo-item').filter({ hasText: 'HA routine audit' }).locator('.convo-preview').click();
        await page.locator('.message-assistant').filter({ hasText: 'Strike in reverse.' }).waitFor();
        const settled = () => page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(done, 50)))));
        const press = (sources) => sources.locator('summary').evaluate((summary) => summary.click());  // no scroll of its own
        const chatView = () => page.evaluate(() => {
            const list = document.getElementById('responseBox');
            const [box, row] = [list, [...list.querySelectorAll('.message-assistant .message-actions')].at(-1)].map((el) => el.getBoundingClientRect());
            return {
                rowInView: row.height > 0 && row.top >= box.top - 1 && row.bottom <= box.bottom + 1,
                endInView: list.scrollHeight - list.scrollTop - list.clientHeight <= 40,
                jump: document.getElementById('scrollBottomBtn').classList.contains('visible'),
            };
        });
        for (const [width, height] of [[1280, 800], [390, 844]]) {
            const at = `${width}x${height}`;
            await page.setViewportSize({ width, height });
            await page.evaluate(() => { const list = document.getElementById('responseBox'); list.scrollTop = list.scrollHeight; });
            await settled();
            const [older, last] = [page.locator('.message-sources').first(), page.locator('.message-sources').last()];
            await press(last);
            await settled();
            let seen = await chatView();
            assert.equal(await last.evaluate((details) => details.open), true);
            assert.deepEqual([seen.rowInView, seen.endInView, seen.jump], [true, true, false], `${at}: Sources of the last reply`);
            await press(last);
            await settled();
            seen = await chatView();
            assert.deepEqual([seen.endInView, seen.jump], [true, false], `${at}: Sources closed again`);
            // The reader has to see an older reply to open its Sources. What they look at must stay put,
            // so this measures where the line sits in the window; the browser may correct scrollTop itself.
            const lineTop = () => older.locator('summary').evaluate((summary) => Math.round(summary.getBoundingClientRect().top));
            await older.evaluate((sources) => sources.scrollIntoView({ block: 'center', behavior: 'instant' }));
            await settled();
            const [line, before] = [await lineTop(), await chatView()];
            await press(older);
            await settled();
            seen = await chatView();
            assert.ok(Math.abs(await lineTop() - line) <= 1, `${at}: Sources of an older reply moved the reader`);
            assert.deepEqual([seen.endInView, seen.jump], [false, true], `${at}: Sources of an older reply`);
            await press(older);
            await settled();
            seen = await chatView();
            assert.ok(Math.abs(await lineTop() - line) <= 1, `${at}: closing them moved the reader`);
            assert.deepEqual([seen.endInView, seen.jump], [before.endInView, !before.endInView], `${at}: Sources of an older reply closed again`);
        }
        // L16: on a phone a notice covers no control of the composer or the chips above it, and one that
        // only informs closes by itself. tests/test_console.mjs holds the pointer, the focus and a failure.
        await page.mouse.move(2, 2);  // a pointer over the notice would hold it
        for (const [width, height] of [[390, 844], [375, 667]]) {
            await page.setViewportSize({ width, height });
            await page.evaluate(() => notifyConsole('A reply is still being written. Press Stop to end it, or wait for it to finish. Your draft is kept.'));
            await settled();
            const covered = await page.evaluate(() => {
                const notice = document.getElementById('consoleNotice').getBoundingClientRect();
                const controls = [...document.querySelectorAll('.chat-footer button, .chat-footer select, .chat-footer textarea, .chat-footer summary, #contextStrip button')]
                    .map((el) => [el.id || el.textContent.trim(), el.getBoundingClientRect()]).filter(([, box]) => box.width > 0 && box.height > 0);
                return {
                    controls: controls.length, inView: notice.height > 0 && notice.top >= 0 && notice.bottom <= innerHeight && notice.left >= 0 && notice.right <= innerWidth,
                    under: controls.filter(([, box]) => box.left < notice.right && box.right > notice.left && box.top < notice.bottom && box.bottom > notice.top).map(([name]) => name),
                };
            });
            assert.ok(covered.controls >= 4 && covered.inView, `${width}x${height}: ${JSON.stringify(covered)}`);
            assert.deepEqual(covered.under, [], `${width}x${height}: controls under the notice`);
        }
        await page.locator('#consoleNotice').waitFor({ state: 'hidden', timeout: 12000 });
        await page.setViewportSize({ width: 1440, height: 900 });
        // L17: a message the router refuses offers Send again, which sends the same text once more in the
        // place of the refused one and leaves a newer draft alone.
        refuseSend = true;
        await page.locator('#promptInput').fill('Send me twice.');
        await page.locator('#sendBtn').click();
        await page.locator('.message-error').filter({ hasText: 'Too many messages' }).waitFor();
        refuseSend = false;
        await page.locator('#promptInput').fill('A newer draft');
        sent = null;
        await page.locator('.message-action', { hasText: 'Send again' }).click();
        await page.locator('.message-assistant').filter({ hasText: 'Fixture reply' }).waitFor();
        assert.equal(sent.prompt, 'Send me twice.');
        assert.equal(await page.locator('.message-user').filter({ hasText: 'Send me twice.' }).count(), 1);
        assert.equal(await page.locator('.message-error').count(), 0);
        assert.equal(await page.locator('.message-action', { hasText: 'Send again' }).count(), 0);
        assert.equal(await page.locator('#promptInput').inputValue(), 'A newer draft');
        await page.locator('#promptInput').fill('');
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
        assert.equal(requested.includes('/monitoring/health'), false);
        await page.locator('[data-view="cluster"]').click();
        await page.locator('#clusterChecked').filter({ hasText: 'checked' }).waitFor();
        assert.equal(requested.includes('/monitoring/health'), true);
        // DLQ-37: the view's own column holds the nodes and the two model controls, and no download form.
        assert.deepEqual(await page.locator('#runtimePanel > :not(.panel-header):not(.cluster-monitor)').evaluateAll(
            (blocks) => blocks.filter((block) => block.getClientRects().length).map((block) => block.id || block.className)),
        ['nodesContainer', 'model-warm-row', 'node-auto-row']);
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
        // DLQ-70: what the action does comes first, then the tool with its permission, then the decision.
        assert.match(await page.locator('#runLedgerApproval').innerText(), /Review this action[\s\S]*Edit example\.txt[\s\S]*file\.edit · write files[\s\S]*Approve once/);
        // DLQ-49: the edit waiting behind this one is listed for review, with no decision controls of its own.
        const queued = page.locator('#runLedgerApproval details.queued-edits');
        assert.equal((await queued.locator('summary').innerText()).trim(), '1 more edit next in this step');
        assert.match(await queued.innerText(), /Edit notes\.txt · replaces 1 occurrence[\s\S]*gamma[\s\S]*GAMMA/);
        assert.equal(await queued.locator('button').count(), 0);
        await page.screenshot({ path: `${output}/approval-desktop.png` });
        await page.setViewportSize({ width: 390, height: 844 });
        await page.screenshot({ path: `${output}/approval-phone.png` });
        await page.getByRole('button', { name: 'Reject', exact: true }).click();
        // L22: the click returns before the page's request has to reach this router, so wait for the decision.
        for (let waited = 0; !decided && waited < 10000; waited += 20) await new Promise((resolve) => setTimeout(resolve, 20));
        assert.equal(decided?.decision, 'reject');
        assert.equal(decided.digest, pending.digest);
        assert.equal(decided.nonce, pending.nonce);
        await page.waitForFunction(() => !document.getElementById('sendBtn').disabled);
        // Since 9020cc3 a tool run clears the composer on send (as browser_tool_picker.cjs pins);
        // recovery after a rejection is the run's "Edit request" action, not a kept draft.
        // DLQ-42: the router answers an approval while the approved work goes on, so the answer says
        // "running" and the run's watch shows how the run ends.
        await page.setViewportSize({ width: 1440, height: 900 });
        const card = page.locator('#runLedger');
        const startRun = async (name, prompt) => {
            runName = name; runStatus = 'approval_required'; runVersion = 3; decided = null;
            await page.locator('#promptInput').fill(prompt);
            await page.locator('#sendBtn').click();
            await page.locator(`#runLedgerApproval[data-run-id="${name}"]`).getByRole('button', { name: 'Approve once', exact: true }).waitFor();
        };
        const cardShows = (status) => page.waitForFunction(
            ([name, wanted]) => activeToolRunId === name && document.getElementById('runLedger').dataset.status === wanted,
            [runName, status], { timeout: 10000 });
        const within = (promise, what) => Promise.race([
            promise, new Promise((_, fail) => setTimeout(() => fail(new Error(`Timed out: ${what}`)), 10000)),
        ]);
        await startRun('run_approved', 'Apply the next edit.');
        await page.getByRole('button', { name: 'Approve once', exact: true }).click();
        await cardShows('running');
        assert.equal(decided.decision, 'approve');
        assert.equal(decided.nonce, pending.nonce);
        assert.equal(await page.locator('#runLedgerApproval').isHidden(), true);
        assert.equal(await page.locator('#sendBtn').isDisabled(), true);
        assert.equal(await page.locator('#runLedgerStop').isDisabled(), false);  // approved work can be stopped
        runStatus = 'completed'; runVersion = 6;
        await cardShows('completed');
        await page.waitForFunction(() => !document.getElementById('sendBtn').disabled);
        // An answer that reaches the page after the watch has drawn the end does not take the card back.
        await startRun('run_late', 'Apply one more edit.');
        let sendAnswer;
        heldAnswer = new Promise((resolve) => { sendAnswer = resolve; });
        await page.getByRole('button', { name: 'Approve once', exact: true }).click();
        await within((async () => { while (decided?.decision !== 'approve') await new Promise((r) => setTimeout(r, 20)); })(), 'the approval reached the router');
        runStatus = 'completed'; runVersion = 6;
        await cardShows('completed');
        await page.evaluate(() => toolRunWatcher);  // the watch has ended, with the end of the run drawn
        // The page reads the run's state once more after the late answer. That read is held here, so the
        // card is looked at with the answer in and nothing after it.
        const readAfterAnswer = new Promise((resolve) => { onRunRead = resolve; });
        sendAnswer();
        heldAnswer = null;
        const goOn = await within(readAfterAnswer, 'the page read the run again after the late answer');
        assert.equal(await card.getAttribute('data-status'), 'completed');
        assert.equal(await page.locator('#runLedgerStop').isDisabled(), true);
        assert.equal(await page.locator('#sendBtn').isDisabled(), false);
        goOn();
        // A run whose watch had given up is followed again once its approval is answered.
        eventsDown = true;
        await startRun('run_unwatched', 'Apply the last edit.');
        await page.locator('#runLedgerRetry').waitFor({ state: 'visible', timeout: 10000 });
        assert.match(await page.locator('#runLedgerReason').innerText(), /Event connection lost/);
        eventsDown = false;
        await page.getByRole('button', { name: 'Approve once', exact: true }).click();
        await cardShows('running');
        await page.locator('#runLedgerRetry').waitFor({ state: 'hidden' });
        runStatus = 'completed'; runVersion = 6;
        await cardShows('completed');
        await page.waitForFunction(() => !document.getElementById('sendBtn').disabled);
        // DLQ-65: a run that saved. When a run ends, the page asks the router to save it, loads the chat
        // again as the router keeps it, and shows the answer as a reply of that chat. The run's card
        // is gone, and nothing says that the answer could not be saved. The runs above ended in a
        // router that does not know them, so that router kept nothing of them and the page's copy of
        // their chat holds questions the router's copy does not. This run gets a chat of its own, in
        // which the page and the router count the same turns, as they do outside this fixture.
        const [savedQuestion, savedAnswer] = savedRun.messages.map((message) => message.content);
        await page.locator('#newConvoBtn').click();
        await page.waitForFunction((earlier) => state.sessionId !== earlier && state.conversations[state.sessionId]?.messages.length === 0,
            toolRunBody.conversation_id);
        // DLQ-76: an unsent message and its error line, which only this window holds, sit above the run's
        // question, so on screen it is third where the router keeps it first. The load after the save
        // takes them away, and the run's record has to stay under its own question.
        await page.evaluate(() => {
            state.conversations[state.sessionId].messages.push(
                { role: 'user', content: 'Never sent.', unsent: true }, { role: 'error', content: '❌ Error: not sent' });
            renderMessages();
        });
        await startRun('run_saved', savedQuestion);
        assert.deepEqual(await page.evaluate(() => [liveTurn.conversationId === state.sessionId, liveTurn.index]), [true, 2]);
        await page.getByRole('button', { name: 'Approve once', exact: true }).click();
        await cardShows('running');
        runStatus = 'completed'; runVersion = 6;
        await page.locator('.message-assistant').filter({ hasText: savedAnswer }).waitFor({ timeout: 10000 });
        await page.locator('#runLedger').waitFor({ state: 'detached', timeout: 10000 });
        await page.waitForFunction(() => !document.getElementById('sendBtn').disabled);
        assert.equal(saveAsked, 1, 'the page asks the router once to save the run');
        assert.equal(savedIn, toolRunBody.conversation_id);
        assert.equal(savedPlace, 0, 'the chat held no turn before the run');
        assert.equal(await page.evaluate(() => liveTurn), null);
        assert.equal(await page.getByText('could not be saved').count(), 0);
        assert.equal(await page.getByRole('button', { name: 'Retry save' }).count(), 0);
        // The page holds the chat as the router keeps it: its title, the two turns at their places and
        // what the tools did, filed under the question.
        assert.deepEqual(await page.evaluate(() => {
            const chat = state.conversations[state.sessionId];
            return { chat: state.sessionId, title: chat.title, turns: chat.messages.map((m) => [m.role, m.content, m.routerIndex]), activity: chat.toolActivity };
        }), {
            chat: savedIn, title: savedTitle, activity: { [savedPlace]: savedRun.saved_activity },
            turns: [['user', savedQuestion, savedPlace], ['assistant', savedAnswer, savedPlace + 1]],
        });
        assert.equal(await page.locator('#convoList .convo-title').filter({ hasText: savedTitle }).count(), 1);
        assert.deepEqual(await page.locator('#responseBox .message-user, #responseBox .message-assistant').evaluateAll(
            (bubbles) => bubbles.map((bubble) => bubble.classList.contains('message-user') ? 'user' : 'assistant')), ['user', 'assistant']);
        // Under the question stays the record this tab made of the run while it watched it, with the
        // run's steps. The router's saved copy is for a tab that did not watch the run.
        assert.equal(await page.locator('#responseBox details.tool-activity').count(), 1);
        assert.equal(await page.evaluate(() => inlineRuns.get(JSON.stringify([state.sessionId, 0]))?.details
            === document.querySelector('#responseBox .message-user + details.tool-activity')), true);
        assert.equal(await page.locator('#responseBox .activity-hint').count(), 0);
        // Another tab that opens the chat has only what the router saved. Its list of chats is this
        // fixture's, with the chat as the router behind it lists it, under the title the save gave it.
        // Under the question it draws the steps the router saved: one call, what it was asked, what it
        // gave and how it ended.
        const second = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        await second.addInitScript(() => sessionStorage.setItem('dave_api_key_session', 'console-fixture-key'));
        const secondPolicy = await watchPolicy(second);
        const tab = await second.newPage();
        tab.on('pageerror', (error) => errors.push(error.message));
        let savedListed = null;
        await tab.route(`${base}/**`, async (route) => {
            if (new URL(route.request().url()).pathname !== '/conversations' || route.request().method() !== 'GET') return serve(route);
            savedListed = (await (await route.fetch()).json()).find((chat) => chat.conversation_id === savedIn);
            return route.fulfill({ contentType: 'application/json', body: JSON.stringify([...conversations, { ...savedListed, title: savedTitle }]) });
        });
        await tab.goto(base, { waitUntil: 'networkidle' });
        assert.ok(savedListed, 'the router behind this fixture lists the chat of the saved run');
        await tab.evaluate((id) => switchConversation(id), savedIn);
        await tab.locator('.message-assistant').filter({ hasText: savedAnswer }).waitFor({ timeout: 10000 });
        assert.equal(await tab.locator('#convoList .convo-title').filter({ hasText: savedTitle }).count(), 1);
        assert.deepEqual(await tab.locator('#responseBox .message-user, #responseBox .message-assistant').evaluateAll(
            (bubbles) => bubbles.map((bubble) => bubble.classList.contains('message-user') ? 'user' : 'assistant')), ['user', 'assistant']);
        assert.equal(await tab.locator('#runLedger').isVisible(), false);  // no run card in a tab that ran none
        const savedCall = savedRun.saved_activity.calls[0];
        const activity = tab.locator('#responseBox .message-user + details.tool-activity');
        assert.equal(await tab.locator('#responseBox details.tool-activity').count(), 1);
        assert.equal(await activity.locator(':scope > summary').innerText(), '1 tool call');
        await activity.locator(':scope > summary').click();
        assert.equal(await activity.locator('.run-step > summary').innerText(), '✓ Edit notes.txt · done');
        await activity.locator('.run-step > summary').click();
        assert.equal(await activity.locator('.run-step > p').innerText(), `Duration: ${savedCall.duration_ms} ms`);
        // What the call was asked and what it gave are saved with the chat, so they are there in any tab.
        const savedText = await activity.locator('.run-step > pre').innerText();
        assert.ok(savedText.includes('"new_text": "after"') && savedText.includes(savedCall.output), savedText);
        assert.equal(await activity.locator('.activity-hint').innerText(), 'Saved with the chat. Long text is shortened, and secrets the router recognized are hidden.');
        await secondPolicy.check(tab, 'console fixture, second tab');
        await second.close();
        // DLQ-36: no view overflows the page itself, at phone width, on an ultrawide screen and in a wide
        // window too short for the side rail, in both themes.
        for (const theme of ['light', 'dark']) {
            if (await page.locator('html').getAttribute('data-theme') !== theme) await page.locator('#themeToggle').click();
            for (const [width, height] of [[390, 844], [5120, 1440], [1440, 320]]) {
                await page.setViewportSize({ width, height });
                for (const view of ['chat', 'projects', 'cluster', 'settings']) {
                    await page.evaluate((name) => setConsoleView(name), view);
                    await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
                    const root = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight, innerWidth, innerHeight]);
                    assert.ok(root[0] <= root[2] && root[1] <= root[3], `${theme} ${width}x${height} ${view}: the page overflows ${JSON.stringify(root)}`);
                }
            }
        }
        // DLQ-130: Send a test notification answers beside the button. This browser refuses notifications.
        await page.evaluate(() => setConsoleView('settings'));
        await page.getByRole('button', { name: 'Send a test notification' }).click();
        assert.match(await page.locator('#notifyStatus').innerText(), /blocked/);
        // DLQ-36: on a touch screen every control that shows is at least 44 px tall: in a chat with
        // replies, in the chat list and in the Cluster view.
        const touch = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
        await touch.addInitScript(() => sessionStorage.setItem('dave_api_key_session', 'console-fixture-key'));
        const touchPolicy = await watchPolicy(touch);
        const phone = await touch.newPage();
        phone.on('pageerror', (error) => errors.push(error.message));
        await phone.route(`${base}/**`, serve);
        await phone.goto(base, { waitUntil: 'networkidle' });
        assert.equal(await phone.evaluate(() => matchMedia('(pointer: coarse)').matches), true);
        // DLQ-36: an empty chat on a small touch screen. No control sits under another one, the chips and
        // the message box are whole inside the chat panel, and so are the starting mode cards. Jump to latest used to cover Send here, and the Node chip went under Instructions.
        const frames = () => phone.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
        const emptyChat = () => phone.evaluate(() => {
            const box = (el) => el.getBoundingClientRect();
            const name = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : `.${el.className}`}`;
            const panel = box(document.getElementById('chatPanel'));
            const whole = (el) => box(el).top >= panel.top - 1 && box(el).bottom <= panel.bottom + 1;
            const controls = Array.from(document.querySelectorAll('#chatPanel button, #chatPanel select, #chatPanel textarea'))
                .filter((el) => box(el).width > 0 && box(el).height > 0 && getComputedStyle(el).visibility !== 'hidden');
            const covered = controls.filter(whole).filter((el) => {
                const hit = document.elementFromPoint(box(el).left + box(el).width / 2, box(el).top + box(el).height / 2);
                return !(hit && (hit === el || el.contains(hit)));
            }).map(name);
            const touching = [];
            controls.forEach((a, i) => controls.slice(i + 1).forEach((b) => {
                const [p, q] = [box(a), box(b)];
                if (p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 1 && q.top < p.bottom - 1) touching.push(`${name(a)} and ${name(b)}`);
            }));
            return {
                empty: document.getElementById('chatPanel').classList.contains('is-empty'),
                covered, touching, cut: controls.filter((el) => !whole(el)).map(name),
                strip: whole(document.getElementById('contextStrip')), composer: whole(document.querySelector('.footer-inputs')),
            };
        });
        for (const [width, height] of [[375, 667], [360, 640], [320, 568]]) {
            await phone.setViewportSize({ width, height });
            await frames();
            // The greeting no longer fits and scrolls inside its own box: one touch of it is enough to show Jump to latest.
            await phone.evaluate(() => document.getElementById('responseBox').dispatchEvent(new Event('scroll')));
            const seen = await emptyChat();
            assert.equal(seen.empty, true, `${width}x${height}: an empty chat`);
            assert.deepEqual(seen.covered, [], `${width}x${height}: controls under another element`);
            assert.deepEqual(seen.touching, [], `${width}x${height}: controls that overlap`);
            assert.ok(seen.strip && seen.composer, `${width}x${height}: the chips and the message box are whole`);
            // DLQ-70: at 320 px wide the starting mode cards are whole too.
            assert.deepEqual(seen.cut, [], `${width}x${height}: controls cut by the panel edge`);
        }
        await phone.setViewportSize({ width: 390, height: 844 });
        await frames();
        const shortControls = () => phone.evaluate(() => Array.from(document.querySelectorAll('button, select, summary, input:not([type=checkbox]):not([type=radio]):not([type=file]), textarea'))
            .filter((control) => {
                const box = control.getBoundingClientRect();
                const inView = box.width > 0 && box.bottom > 0 && box.top < innerHeight && box.right > 0 && box.left < innerWidth;
                return inView && getComputedStyle(control).visibility !== 'hidden' && box.height < 43.5;
            })
            .map((control) => `${control.tagName.toLowerCase()}${control.id ? `#${control.id}` : ''} "${(control.textContent || control.getAttribute('aria-label') || '').trim().slice(0, 24)}" ${Math.round(control.getBoundingClientRect().height)}px`));
        await phone.evaluate(() => setMobileTab('history'));
        assert.deepEqual(await shortControls(), [], 'the chat list on a touch screen');
        // DLQ-50: the project made above is a row of that list, and a press opens it. Open or closed it is
        // as tall as every other control.
        const projectRow = phone.locator('#convoList .project-toggle').filter({ hasText: projectName });
        for (const expanded of ['false', 'true']) {
            assert.equal(await projectRow.getAttribute('aria-expanded'), expanded);
            const rowBox = await projectRow.boundingBox();
            assert.ok(rowBox.height >= 43.5 && rowBox.y > 0 && rowBox.y + rowBox.height < 844, `a project row is ${rowBox.height}px tall on a touch screen`);
            if (expanded === 'false') await projectRow.click();
        }
        assert.equal(await phone.locator('#convoList .project-chats').innerText(), 'No chats in this project yet.');
        assert.deepEqual(await shortControls(), [], 'the chat list with an open project on a touch screen');
        await phone.locator('.convo-item').filter({ hasText: 'Router retry backoff' }).locator('.convo-preview').click();
        await phone.locator('.message-assistant').first().waitFor();
        await phone.evaluate(() => showHistory(false));
        assert.ok(await phone.locator('.message-action').count() >= 2);
        assert.deepEqual(await shortControls(), [], 'a chat with replies on a touch screen');
        // DLQ-36: Jump to latest sits on the bottom edge of the message list, whatever the height of the
        // chips and the message box below it. At a fixed distance from the panel edge it covered the Node chip.
        await phone.setViewportSize({ width: 390, height: 600 });
        await frames();
        const panelHeight = await phone.locator('#chatView').evaluate(el => el.getBoundingClientRect().height);
        assert.ok(panelHeight >= 600 - 48 - 62, `Phone chat has only ${panelHeight}px between the rails`);
        await phone.evaluate(() => { const list = document.getElementById('responseBox'); list.scrollTop = 0; list.dispatchEvent(new Event('scroll')); });
        await phone.locator('#scrollBottomBtn.visible').waitFor();
        const jump = await phone.evaluate(() => {
            const box = (el) => el.getBoundingClientRect();
            const [button, list] = [box(document.getElementById('scrollBottomBtn')), box(document.getElementById('responseBox'))];
            const under = Array.from(document.querySelectorAll('.chat-footer button, .chat-footer select, .chat-footer textarea'))
                .filter((el) => box(el).height > 0 && box(el).left < button.right && box(el).right > button.left && box(el).top < button.bottom && box(el).bottom > button.top)
                .map((el) => el.id || el.textContent.trim());
            return { under, inList: button.top >= list.top && button.bottom <= list.bottom + 1 && button.right <= list.right, height: Math.round(button.height) };
        });
        assert.deepEqual(jump.under, [], 'Jump to latest covers a control of the composer');
        assert.equal(jump.inList, true, 'Jump to latest sits inside the message list');
        assert.ok(jump.height >= 44, `Jump to latest is ${jump.height}px tall on a touch screen`);
        await phone.locator('#scrollBottomBtn').click();
        await phone.locator('#scrollBottomBtn.visible').waitFor({ state: 'detached' });
        await phone.setViewportSize({ width: 390, height: 844 });
        await frames();
        // DLQ-91: in a long chat one line stands right above the first message the model gets word for word,
        // inside the message list at each size, and it says so when the summary could not be written.
        for (const failed of [false, true]) {
            longChat.memory.failed = failed;
            await phone.evaluate(async () => { await loadConversationHistory('long_chat'); await switchConversation('long_chat'); });
            const line = phone.locator('#responseBox .memory-line');
            await line.filter({ hasText: failed ? 'could not be summarized' : 'as a short summary' }).waitFor();
            assert.equal(await line.count(), 1);
            for (const [width, height] of [[390, 844], [320, 568], [1280, 800]]) {
                await phone.setViewportSize({ width, height });
                await frames();
                await line.evaluate((el) => el.scrollIntoView({ block: 'center', behavior: 'instant' }));
                await frames();
                const seen = await line.evaluate((el) => {
                    const [box, list] = [el, document.getElementById('responseBox')].map((item) => item.getBoundingClientRect());
                    const around = [el.previousElementSibling, el.nextElementSibling];
                    return {
                        inside: box.left >= list.left && box.right <= list.right && box.height > 0 && el.scrollWidth <= el.clientWidth,
                        above: around[0].querySelector('.message-content').innerText, below: around[1].querySelector('.message-content').innerText,
                    };
                });
                const from = longChat.memory.from_index;
                assert.deepEqual(seen, { inside: true, above: longChat.messages[from - 1].content, below: longChat.messages[from].content }, `${width}x${height}: the memory line`);
                await phone.screenshot({ path: `${output}/memory-line-${failed ? 'failed' : 'summary'}-${width}.png` });
            }
        }
        await phone.setViewportSize({ width: 390, height: 844 });
        await frames();
        // DLQ-112: a reply an older router saved without a word says so inside its bubble. A send the model
        // ends without a word says it too, leaves no bubble, and its question offers Ask again.
        await phone.evaluate(async () => { await loadConversationHistory('wordless'); await switchConversation('wordless'); });
        const wordlessNote = phone.locator('.message-assistant .message-empty-note');
        await wordlessNote.waitFor();
        assert.equal((await wordlessNote.innerText()).trim(), 'The model returned no text.');
        assert.equal(await wordlessNote.evaluate((element) => {
            const [own, bubble] = [element, element.closest('.message')].map((item) => item.getBoundingClientRect());
            return own.height > 0 && own.left >= bubble.left && own.right <= bubble.right && bubble.right <= window.innerWidth;
        }), true, 'the note of a reply without a word stays inside its bubble at phone width');
        await phone.locator('#promptInput').fill('And the racks?');
        await phone.locator('#sendBtn').click();
        const wordlessLine = phone.locator('.message-error').filter({ hasText: 'returned no text' });
        await wordlessLine.waitFor();
        assert.equal((await wordlessLine.innerText()).trim(), `❌ Error: ${wordlessEvents.find((event) => event.error).error}`);
        assert.equal(await phone.locator('.message-assistant').count(), 1, 'a reply without a word leaves no bubble');
        const actionsOf = async (message) => (await message.locator('.message-action').allInnerTexts()).map((text) => text.trim());
        const racks = phone.locator('.message-user').filter({ hasText: 'And the racks?' });
        assert.deepEqual(await actionsOf(racks), ['Copy', 'Add to notepad', 'Edit', 'Ask again']);
        await phone.screenshot({ path: `${output}/reply-without-a-word-390.png` });
        // DLQ-113: that chat is cleared in another window while Ask again writes. The text stays with the
        // router's sentence that it was not kept, and nothing offers to continue it or to write it again.
        await racks.locator('.message-action', { hasText: 'Ask again' }).click();
        const unkept = phone.locator('.message-assistant').filter({ hasText: 'Late answer' });
        await unkept.locator('.message-incomplete').waitFor();
        assert.equal(askedAgain.mode, 'answer');
        assert.equal((await unkept.locator('.message-incomplete').innerText()).trim(), notKeptEvents.find((event) => event.error).error);
        assert.deepEqual(await actionsOf(unkept), ['Copy', 'Add to notepad']);
        assert.equal(await phone.locator('.message-action', { hasText: /Regenerate|Continue|Ask again/ }).count(), 0, 'an action the router would refuse');
        await phone.screenshot({ path: `${output}/reply-not-kept-390.png` });
        await phone.locator('[data-view="cluster"]').click();
        await phone.locator('#clusterChecked').filter({ hasText: 'checked' }).waitFor();
        assert.deepEqual(await shortControls(), [], 'the Cluster view on a touch screen');
        const phoneRoot = await phone.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight, innerWidth, innerHeight]);
        assert.ok(phoneRoot[0] <= phoneRoot[2] && phoneRoot[1] <= phoneRoot[3], `touch phone: the page overflows ${JSON.stringify(phoneRoot)}`);
        await holdDialogWidths(phone);
        await touchPolicy.check(phone, 'console fixture, touch page');
        await touch.close();
        // DLQ-55: Edit names a question by the place the router keeps it at. The error line under a reply
        // that never started is a bubble the router does not keep, so the next question sits one lower on
        // the screen than in the router's copy. Edit sends the router's place, and the copy ends before it.
        const editing = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        await editing.addInitScript(() => sessionStorage.setItem('dave_api_key_session', 'console-fixture-key'));
        const editPolicy = await watchPolicy(editing);
        const editor = await editing.newPage();
        editor.on('pageerror', (error) => errors.push(error.message));
        await editor.route(`${base}/**`, serve);
        await editor.goto(base, { waitUntil: 'networkidle' });
        await editor.locator('.convo-item').filter({ hasText: 'Tailnet ACL cleanup' }).locator('.convo-preview').click();
        await editor.locator('.message-user').filter({ hasText: 'Show the retry configuration.' }).waitFor();
        failReply = true;
        await editor.locator('#promptInput').fill('First try');
        await editor.locator('#sendBtn').click();
        await editor.locator('.message-error').filter({ hasText: 'Node timed out' }).waitFor();
        failReply = false;
        await editor.locator('#promptInput').fill('Second try');
        await editor.locator('#sendBtn').click();
        await editor.locator('.message-assistant').filter({ hasText: 'Fixture reply' }).waitFor();
        // Fifth bubble on the screen, fourth message in the router's copy.
        assert.deepEqual(await editor.evaluate(() => state.conversations[state.sessionId].messages.map((m) => [m.role, m.routerIndex ?? null])),
            [['user', 0], ['assistant', 1], ['user', 2], ['error', null], ['user', 3], ['assistant', null]]);
        await editor.locator('.message-user').filter({ hasText: 'Second try' }).locator('.message-action', { hasText: 'Edit' }).click();
        await editor.locator('.active-convo .convo-title').filter({ hasText: 'Tailnet ACL cleanup (edited)' }).waitFor();
        assert.deepEqual(forked, { message_index: 3, content: 'Second try' });
        assert.equal(await editor.locator('#promptInput').inputValue(), 'Second try');
        // The copy shows the two questions before it and no error line.
        assert.deepEqual([await editor.locator('.message-user').count(), await editor.locator('.message-error').count()], [2, 0]);
        await editPolicy.check(editor, 'console fixture, edit page');
        await editing.close();
        assert.equal(errors.length, 0, errors.join('\n'));
        await policy.check(page, 'console fixture');
        assert.equal(await page.evaluate(() => localStorage.getItem('dave_api_key')), null);
        // Credential entry also renders without a key, and cancellation never persists it.
        const fresh = await browser.newContext();
        const freshPolicy = await watchPolicy(fresh);
        const auth = await fresh.newPage();
        await auth.goto(base, { waitUntil: 'domcontentloaded' });
        await auth.locator('#credentialDialog').waitFor({ state: 'visible' });
        assert.equal(await auth.locator('#credentialInput').getAttribute('type'), 'password');
        await auth.locator('#credentialInput').fill('invalid-fixture-key');
        await auth.locator('#credentialDialog button[value="save"]').click();
        await auth.locator('#credentialStatus').filter({ hasText: /key was rejected/i }).waitFor({ timeout: 5000 });
        assert.ok(await auth.locator('#credentialDialog').isVisible());
        assert.equal(await auth.evaluate(() => sessionStorage.getItem('dave_api_key_session')), null);
        await auth.locator('#credentialDialog button[value="cancel"]').click();
        assert.equal(await auth.evaluate(() => sessionStorage.getItem('dave_api_key_session')), null);
        // DLQ-37: the reason the page stays empty is shown as a notice. It used to go to a line nobody could see.
        await auth.locator('#consoleNotice').waitFor({ state: 'visible', timeout: 5000 });
        assert.equal(await auth.locator('#consoleNotice span').innerText(), 'A session API key is required to load DaveLLM.');
        await auth.locator('#credentialBtn').click();
        await auth.locator('#credentialInput').fill('console-fixture-key');
        await Promise.all([
            auth.waitForEvent('load'),
            auth.locator('#credentialDialog button[value="save"]').click(),
        ]);
        await auth.waitForFunction(() => sessionStorage.getItem('dave_api_key_session') === 'console-fixture-key');
        await freshPolicy.check(auth, 'console fixture, sign-in page');
        console.log('PASS: seven widths, themes, age groups, safe Markdown, runtime picker, inspector, cluster, project creation, exact approval rejection, the queued edit list, an approval answered while the run works, a run that saved to its chat and the saved summary of it in a second tab, streaming, Stop before the first word and Ask again, whole question actions at phone width, the Thinking choice on Send and Ask again, the Thinking settings named when a reply uses its whole limit for thinking, a title after a failed first reply, Sources that keep the actions of the reply in view, a phone notice off the composer that closes by itself, Send again on a refused message, no page overflow in four views at three sizes, 44 px controls on a touch screen, an empty chat on three small touch screens, Jump to latest on the edge of the message list, no control that does nothing and no monitoring request before Cluster opens, Edit that names a question by its place in the saved chat past an error line, a reply without a word and a reply that was not kept each named in words with no action that cannot work, credential cancellation with its notice, 0 content security policy violations on five pages.');
    } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exit(1); });
