# DaveLLM Queue (`DaveHomeAssist/DaveLLM`)

> **How to Claim (Codex, Claude and the Grok bots):** these steps are complete. No other file is needed to follow them.
>
> 1. **Sync.** `git fetch origin && git pull --rebase origin main`, then read this file again. Read [CLAUDE.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/CLAUDE.md) and [AGENTS.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/AGENTS.md) before the first claim.
> 2. **Pick.** Take the highest priority `open` task (P1 before P2 before P3) whose `depends_on` is `none` or done. Never pick a `blocked` task. A `claimed` task can be taken over only when its `lease_until` passed more than 15 minutes ago and its owner has pushed no commit for it in the last 30 minutes.
> 3. **Claim.** In that task only, set `status: claimed`, `claimed_by: <agent>:<host or bot>`, `claimed_at: <now>` and `lease_until: <now + 2 hours>`, as ISO 8601 times with an offset. Commit this file alone as `queue: claim <ID> (<agent>) [skip ci]` and push to `main`. The claim holds once the push is accepted.
> 4. **If the push is rejected,** fetch, rebase and read the task again. If someone else holds it now, drop your claim commit and pick another task. Never force push, and never overwrite an active claim.
> 5. **Work.** Recheck the lines the task cites first, because main moves quickly. Work on a branch or in a worktree of your own. For a code change, write the failing test first and run the check list in CLAUDE.md. Renew `lease_until` with another claim commit before it runs out.
> 6. **Deliver.** Rebase on `origin/main`, push the tested work straight to `main` once main CI is green, and read the CI result back for that commit. Open no pull request. Never put `[skip ci]` on a commit that changes anything but this file, and never push one on top of code commits that have not had their own CI run: GitHub reads it from the last commit of a push.
> 7. **Close.** Tick the box, set `status: done`, put the commit in `branch_or_pr` and the evidence in `notes`, and push `queue: complete <ID> (<agent>) [skip ci]`. Record the result in [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) and, for a change a user can see, in [CHANGELOG.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/CHANGELOG.md). If you cannot finish, set `status: open` with what you learned, or `status: blocked` with the exact blocker, and clear the claim fields.
>
> **Never without Dave's word in the task itself:** act on an open decision (D4, D7 to D12, L18, L20, R7, DL-FP-01), update or restart an installed router or change its packages, load a model on any node but the router Mac's own, touch ComfyUI or Notion, delete a branch, a chat or a log, cut a release, or merge pull request #123. Also never spend money, send anything outside the repository, or start subagents.

**Who owns what.** This file owns one thing: who holds a task now (`status`, `claimed_by`, the lease). [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) owns the plan, the evidence and the decisions, and its task and finding IDs are used here unchanged. If the two disagree on whether work is wanted, decided or finished, NEXT_STEPS.json wins and this file gets corrected. If they disagree on who is working on it, this file wins.

- **Window:** Wed Dec 23, 2026 to Tue Jan 5, 2027
- **Baseline:** `main` at `6c304cf`, read 2026-12-23T06:51:09+00:00
- **Scope:** what is still open. DLQ-01 to DLQ-29, DLQ-31 to DLQ-38, DLQ-40 to DLQ-44 and DLQ-49 to DLQ-52 are delivered (DLQ-13 without its live check, DLQ-26 without its Notion part) and are not listed again.
- **Sources:** [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) at the baseline, the [tool roadmap](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/DAVELLM_TOOL_ROADMAP.md) (all 100 tools are delivered in source, so it adds no task), and two interface defects seen in screenshots on 2026-12-20
- **Status words:** `open` can be claimed, `claimed` is held, `blocked` waits on what its `depends_on` names, `done` is delivered with evidence

| Group at the baseline | Tasks | Count |
|---|---|---|
| Claimable now | SHOT-2, L17, L13, SHOT-1, L12, L16, L15 | 7 |
| Held by an agent | DLQ-48 | 1 |
| Waiting on Dave | DLQ-39, DLQ-13, DLQ-30, DLQ-45, DLQ-46, DLQ-47, DLQ-26, D11, D12, L18, L20, R7, DL-FP-01, L14 | 14 |
| Waiting on pull request #123 | DL-14 | 1 |

---

## Phase A: Claimable now

These are recorded defects that wait on no decision. NEXT_STEPS.json lists the L items as open and not scheduled. The SHOT items are not in it yet, so whoever claims one adds its finding there with the fix. SHOT-2, L12 and L17 touch the same parts of `static/composer.js`, and SHOT-2 and L12 both change `chat_redo` in `app.py`: check who holds the others before starting, and keep each change small.

- [ ] **SHOT-2**: Continue joins its text to the partial reply with no space
  - `status:` `claimed`
  - `priority:` `P2`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:17+00:00`
  - `lease_until:` `2026-12-23T09:53:17+00:00`
  - `branch_or_pr:` `none`
  - `source:` Screenshot of 2026-12-20, step 4: the finished reply reads "thenand a finished ending"
  - `depends_on:` none
  - `done_when:` A partial reply that ends on a whole word and a continuation that starts with a letter are joined with one space, in the live bubble and in the saved reply alike. Text that already has a space, a line break or punctuation at the join is unchanged. The rule for a reply cut inside a word is written down and tested. Tests in `tests/test_reply_redo.py` and `tests/test_reply_redo.mjs` failed first.
  - `notes:` Still present at `6c304cf`, by reading the code; not reproduced in a browser. `chat_redo` in `app.py` saves `prefix + full_response`, and the redo stream in `static/composer.js` appends each token to the earlier text. The join has not changed since DLQ-07 (`9bf72dd`). The screenshot came from a stub node whose text had no leading space. A real model often sends that space itself, and how often is not known. A space added blindly would split a word the stream was cut inside, and the text alone cannot always tell the two apart. The router and the page must use one rule.

- [ ] **L17**: A question the router refuses cannot be sent again and its draft is cleared
  - `status:` `claimed`
  - `priority:` `P2`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:31:21+00:00`
  - `lease_until:` `2026-12-23T09:31:21+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L17
  - `depends_on:` none
  - `done_when:` After the router refuses a send before streaming (for example 413 or 429), or cannot be reached, the reader can send the same text again without typing it. The question is not shown or saved twice, and a draft typed meanwhile is not overwritten. A test in `tests/test_composer.mjs` failed first.
  - `notes:` Rechecked at `6c304cf`: the composer is emptied before the request, the catch branch only sets `question.unsent = true`, and the reply actions offer nothing for an unsent question. Attached images are cleared as well, so say what happens to them.

- [ ] **L13**: A tool run ends as model error when the model calls a tool that was not selected
  - `status:` `claimed`
  - `priority:` `P2`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:16+00:00`
  - `lease_until:` `2026-12-23T09:53:16+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L13 (second case; DLQ-32 fixed the first)
  - `depends_on:` none
  - `done_when:` A run that ends because the model called a tool that was not offered carries its own reason code and one fixed message, shown in the chat and in the saved summary in place of the general model error. The message holds no model text and no argument. The call is still refused and nothing runs. Router and `static/run-ledger.js` tests failed first.
  - `notes:` Rechecked at `6c304cf`: `_invoke_harness_model_once` in `app.py` raises `Model called a tool that was not selected`, and nothing turns that into a reason a reader can act on. That this caused the run seen live is likely and not confirmed. DLQ-32 (`23b1499`) is the pattern to follow: a usage status, then a labelled report in `_lifecycle_response`.

- [ ] **SHOT-1**: Opening Sources pushes the reply's actions out of view
  - `status:` `claimed`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:31:21+00:00`
  - `lease_until:` `2026-12-23T09:31:21+00:00`
  - `branch_or_pr:` `none`
  - `source:` Screenshot of 2026-12-20, step 1: the Copy, Add to notepad and Regenerate row is cut off above Suggested next
  - `depends_on:` none
  - `done_when:` With the reader at the bottom of the chat, opening Sources on the last reply leaves its whole action row in view at 1280x800 and 390x844. Opening Sources on an older reply does not move the reader. Jump to latest shows exactly when the end of the chat is out of view. `tests/browser_console.cjs` checks all three.
  - `notes:` Still present at `6c304cf`, by reading the code; not reproduced in a browser. The row is not hidden behind the Suggested next strip: `.response` is the scrolling part and `.chat-footer` sits below it. Opening the `details` element makes the chat taller, no code listens for its `toggle` event, and so the row ends up below the visible part until the reader scrolls. `updateScrollBottomButton` does not run either, so Jump to latest does not appear. More bottom padding would not fix it. See `replySourcesView` in `static/composer.js` and `followLatest` in `static/app.js`.

- [ ] **L12**: Regenerate, Continue and Ask again never show Thinking
  - `status:` `claimed`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:17+00:00`
  - `lease_until:` `2026-12-23T09:53:17+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L12
  - `depends_on:` none
  - `done_when:` `POST /chat/redo` sends the `thinking` status once, when the model reasons before its first visible text, exactly as `/chat/stream` does, and the reply shows it. Other events keep their order. A router test failed first.
  - `notes:` Rechecked at `6c304cf`: only the generator of `/chat/stream` sends `status: thinking`; `redo_generator` never reads `chunk.thinking`. The page already handles the status in its redo stream.

- [ ] **L16**: The console notice never goes away by itself and covers the composer at phone width
  - `status:` `claimed`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:31:22+00:00`
  - `lease_until:` `2026-12-23T09:31:22+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L16
  - `depends_on:` none
  - `done_when:` At 390x844 and 375x667 a notice covers no composer control. A notice that only informs closes by itself after a fixed time, but not while it has focus or the pointer, and it can still be dismissed. One that reports a failure stays until dismissed. Unit and browser checks cover this.
  - `notes:` Rechecked at `6c304cf`: `notifyConsole` in `static/console.js` sets no timer, and `.console-notice` in `static/style.css` is fixed 80px above the bottom edge on small screens. Open pull request #123 changes both files, so keep the change small.

- [ ] **L15**: An approval that runs out is applied only when the run is next read
  - `status:` `claimed`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:17+00:00`
  - `lease_until:` `2026-12-23T09:53:17+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L15
  - `depends_on:` none
  - `done_when:` A run whose approval lapses ends as `run_expired` within a few seconds of the 300 second limit with no request touching it, and its end time says so. A decision that arrives in time still wins, and a shutdown leaves no timer behind. Router tests failed first.
  - `notes:` Rechecked at `6c304cf`: `_expire_lapsed_approval` in `app.py` is called only from request handlers. Read the DLQ-14 and DLQ-42 rules in CLAUDE.md first. New `app.py` code goes below the pinned tool handlers.

---

## Phase B: Held by an agent

- [ ] **DLQ-48**: Review the two weeks and define the next window
  - `status:` `claimed`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T06:58:40+00:00`
  - `lease_until:` `2026-12-23T08:58:40+00:00`
  - `branch_or_pr:` `main`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), plan phase 3 and `nextStep`
  - `depends_on:` none; tasks still blocked at review time are answered or deferred in writing
  - `done_when:` Each gated item is answered or deferred in writing in NEXT_STEPS.json, the next window is defined there, and this file is brought in line with it.
  - `notes:` Entered by the author of this file, not by the holder: the Claude session that delivers the plan has committed to `main` task by task up to the baseline and names DLQ-48 as its next step. The lease is an estimate. If it runs out and step 2 allows a takeover, treat the task as open. Holder, 2026-12-23T06:58:40+00:00: claim confirmed and lease renewed. The review is in work; its result goes to NEXT_STEPS.json first, and this file follows it.

Also owned elsewhere, and not a task here: **pull request [#123](https://github.com/DaveHomeAssist/DaveLLM/pull/123)** (Computer Use, branch `cursor/computer-use-live-agent-f09a`). Other sessions hold it, and it waits on a live test on a Windows PC. Do not push to it, merge it or rebase it.

---

## Phase C: Waiting on Dave

No agent claims these. When Dave answers, record the answer in NEXT_STEPS.json first, then set the task to `open` here.

- [ ] **DLQ-39**: Finish the live pass of plan phase 2 on Mickey
  - `status:` `blocked`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), `nextStep` and `evidence.liveSession2_20261222`
  - `depends_on:` Dave enters the key in the app on the Mac (L19), and the Mac is free
  - `done_when:` In the signed in app: the capability marks match what each node reports, a tool run on a model without tool support is refused, the Thinking control is recorded off and on with the time to the first word, and the sidebar project rows and the interface changes are seen. Results are in NEXT_STEPS.json.
  - `notes:` The first half is done: Mickey runs `164365c` and the ten request probe has its baseline (9 passed, 0 failed, 1 skipped).

- [ ] **DLQ-13**: See the background notifications work
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), plan phase 1 gate
  - `depends_on:` Dave's own check at the Mac: put the app in the background and let a reply finish
  - `done_when:` Dave has seen a notification for a finished reply or a waiting approval, and the result is recorded.
  - `notes:` Built in `d91a6bd`. A browser pane cannot show it, so no agent can close this.

- [ ] **DLQ-30**: Cut the next release
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D4
  - `depends_on:` D4: cut a release now (and is it 2.2.0 or 3.0.0), or stay on 2.1.0 with the changelog unreleased
  - `done_when:` The version, the dated changelog and the tag exist and agree, and CI is green on the tagged commit.
  - `notes:` The recommendation on record is to cut one after the plan phase 1 gate. That gate also needs DLQ-13.

- [ ] **DLQ-45**: Retire the old run and download routes and the old node names
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D7
  - `depends_on:` D7: retire `/tools/agent/run`, `/tools/agent/resume`, `/models/download` and the old node names in the cluster scripts, yes or no
  - `done_when:` The routes and names are gone with their tests and documents, the changelog says so, and CI is green.
  - `notes:` Recommended on record: retire them.

- [ ] **DLQ-46**: Prune the side branches
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D8
  - `depends_on:` D8: tag each tip as `archive/<name>` and delete the branch, yes or no
  - `done_when:` Each approved branch has its archive tag and is gone, read back from GitHub.
  - `notes:` With commits that are not on `main` at the baseline: `claude/tool-preflight` (1), `codex/improve-fastapi-router-for-llama.cpp` (2), `codex/wallboard-publisher-1030` (4), `codex/wallboard-server-1030` (6), `davellm/self-edit` (1), `fix/vision-thinking-budget` (1). The branch of pull request #123 is not part of this.

- [ ] **DLQ-47**: Run the first Prompt Lab Library Test on Walter
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D9
  - `depends_on:` D9: allow the test on Walter, with a dry run first, yes or no
  - `done_when:` A dry run and one real run are recorded with their scores (DL-EVAL-01 milestone 3).
  - `notes:` It loads a model on Walter.

- [ ] **DLQ-26**: Bring the private project records up to date
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D10
  - `depends_on:` D10: Dave says to use Notion for this
  - `done_when:` The private records match `main` and were read back.
  - `notes:` The repository part was delivered in `619b855`.

- [ ] **D11**: Delete the sixteen demo chats on the router Mac
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D11
  - `depends_on:` D11: delete them, yes or no
  - `done_when:` The sixteen chats named in the live session evidence are gone and no other chat changed.
  - `notes:` Permanent. Recommended on record: delete them.

- [ ] **D12**: Rotate the old launcher log
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D12 / DL-LOG-01
  - `depends_on:` D12: rotate the log in the next live session, or keep it
  - `done_when:` The old log is handled as Dave chose, and the new one holds no message text or search terms.
  - `notes:` The old log still holds text written before `#88` and `#91`.

- [ ] **L18**: Decide what the router Mac does when required peers are missing at a start
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision L18
  - `depends_on:` L18: A keep the retry and add a check mode, B start with the nodes that answer, C leave it
  - `done_when:` The chosen behavior is built with launcher tests, and docs/OPERATIONS.md matches it.
  - `notes:` Recommended on record: A.

- [ ] **L20**: Bring the router Mac's packages to the pinned versions
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision L20
  - `depends_on:` L20: install them with the next authorized update, or wait for a release
  - `done_when:` The installed versions match requirements.txt, the earlier ones are written down, and the health check answers after the restart.
  - `notes:` Recommended on record: with the next authorized update. The checks before a restart are in docs/OPERATIONS.md.

- [ ] **R7**: Close FastAPI's own documentation routes
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision R7
  - `depends_on:` R7: A turn `/docs`, `/redoc` and `/openapi.json` off, B require the key, C leave them
  - `done_when:` The three routes behave as Dave chose, and a contract test holds it.
  - `notes:` Recommended on record: A.

- [ ] **DL-FP-01**: End the line rule for the pinned tool handlers
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision DL-FP-01, [brief](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/briefs/DL-FP-01-tool-handler-module.md)
  - `depends_on:` DL-FP-01: A move the handlers, B leave the position out of the fingerprint, C keep the rule. With B, also whether it stays within 1.0.0-rc.1
  - `done_when:` The chosen option is on `main` with its tests, the records it touches are updated, and CI is green.
  - `notes:` Recommended on record: B, within 1.0.0-rc.1.

- [ ] **L14**: Find out why Walter's first reply after a model load took 158 seconds
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L14
  - `depends_on:` Dave allows one model load on Walter for a measurement
  - `done_when:` The time from load to first token is measured cold and warm, with a cause or a written unknown.
  - `notes:` Seen once. Duncan loaded the same model in 8 seconds.

---

## Phase D: Waiting on other work

- [ ] **DL-14**: Name every script in the `node --check` line of CLAUDE.md
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding DL-14 (the rest of it is DLQ-30 and DLQ-46)
  - `depends_on:` pull request #123, which edits the same line, is merged or closed
  - `done_when:` The line in CLAUDE.md names the same files as the JavaScript syntax check in CI.
  - `notes:` Missing at the baseline: `static/console.js`, `static/on-call.js` and `static/wallboard.js`. A note under the list names them meanwhile.

---

## Parked, not in this queue

Each of these starts only on Dave's word. [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) holds the detail.

- H9 live qualification with D-006 and DL-03: needs a token budget and a time window
- Wallboard install on Dominic (DL-DISPLAY-01): needs the hardware
- Live image checks on Walter (DLQ-09, DLQ-10): need a ComfyUI session
- Notion token in Keychain, and unread marks that follow Dave across devices (DL-UI-01 B)
- Moving all conversations to SQLite
- The ultrawide chat column (DL-10) and what is left of the interface review (DL-UI-REVIEW-01): product choices
