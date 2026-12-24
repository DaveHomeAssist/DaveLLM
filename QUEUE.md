# DaveLLM Queue (`DaveHomeAssist/DaveLLM`)

> **How to Claim (Codex, Claude and the Grok bots):** these steps are complete. No other file is needed to follow them.
>
> 1. **Sync.** `git fetch origin && git pull --rebase origin main`, then read this file again. Read [CLAUDE.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/CLAUDE.md) and [AGENTS.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/AGENTS.md) before the first claim.
> 2. **Pick.** Take the highest priority `open` task (P1 before P2 before P3) whose `depends_on` is `none` or done. Never pick a `blocked` task. A `claimed` task can be taken over only when its `lease_until` passed more than 15 minutes ago and its owner has pushed no commit for it in the last 30 minutes.
> 3. **Claim.** In that task only, set `status: claimed`, `claimed_by: <agent>:<host or bot>`, `claimed_at: <now>` and `lease_until: <now + 2 hours>`, as ISO 8601 times with an offset. Commit this file alone as `queue: claim <ID> (<agent>) [skip ci]` and push to `main`. The claim holds once the push is accepted.
> 4. **If the push is rejected,** fetch, rebase and read the task again. If someone else holds it now, drop your claim commit and pick another task. Never force push, and never overwrite an active claim.
> 5. **Work.** Recheck the lines the task cites first, because main moves quickly. Work on a branch or in a worktree of your own. For a code change, write the failing test first and run the check list in CLAUDE.md. Renew `lease_until` with another claim commit before it runs out.
> 6. **Deliver.** Rebase on `origin/main`, push the tested work straight to `main` once main CI is green, and read the CI result back for that commit. Open no pull request. A push that starts a CI run cancels the run in progress on `main`, because the workflow cancels in progress runs of the same branch: before you push code, wait until no run is in progress there. If a later push cancelled your run, the next complete run that contains your commit is your evidence. Never put `[skip ci]` on a commit that changes anything but this file, and never push one on top of code commits that have not had their own CI run: GitHub reads it from the last commit of a push.
> 7. **Close.** Tick the box, set `status: done`, put the commit in `branch_or_pr` and the evidence in `notes`, and push `queue: complete <ID> (<agent>) [skip ci]`. Record the result in [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) and, for a change a user can see, in [CHANGELOG.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/CHANGELOG.md). If you cannot finish, set `status: open` with what you learned, or `status: blocked` with the exact blocker, and clear the claim fields.
>
> **Never without Dave's word in the task itself:** act on an open decision (D4, D7 to D12, D15 to D19, L18, R7, DL-FP-01), update or restart an installed router or change its packages, load a model on any node but the router Mac's own, touch ComfyUI or Notion, delete a branch, a chat or a log, or cut a release. Also never spend money, send anything outside the repository, or start subagents.

**Who owns what.** This file owns one thing: who holds a task now (`status`, `claimed_by`, the lease). [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) owns the plan, the evidence and the decisions, and its task and finding IDs are used here unchanged. If the two disagree on whether work is wanted, decided or finished, NEXT_STEPS.json wins and this file gets corrected. If they disagree on who is working on it, this file wins.

- **Window:** Wed Dec 23, 2026 to Tue Jan 5, 2027
- **Baseline:** `main` at `6c304cf`, read 2026-12-23T06:51:09+00:00
- **Reviewed:** 2026-12-23T08:05:08+00:00 at `aa580a2` (DLQ-48). The next window is defined in the first three phases of [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), and this file is in line with it
- **Started:** 2026-12-23T12:37:35+00:00, by Dave, for the fourteen tasks of the window that need no decision (DLQ-55 to DLQ-67 and DLQ-71). His word is recorded in NEXT_STEPS.json (`evidence.windowStart_20261223`, at `56d8f6d`), and the fourteen are open here since then. It covers no open decision and nothing on an installed router: every task that waits on Dave is unchanged
- **Scope:** what is still open. DLQ-01 to DLQ-29, DLQ-31 to DLQ-38, DLQ-40 to DLQ-44 and DLQ-49 to DLQ-52 are delivered (DLQ-13 without its live check, DLQ-26 without its Notion part) and are not listed again.
- **Sources:** [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) at the baseline, the [tool roadmap](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/DAVELLM_TOOL_ROADMAP.md) (all 100 tools are delivered in source, so it adds no task), and two interface defects seen in screenshots on 2026-12-20
- **Status words:** `open` can be claimed, `claimed` is held, `blocked` waits on what its `depends_on` names, `done` is delivered with evidence

| Group at 2026-12-24T08:23:48+00:00 | Tasks | Count |
|---|---|---|
| Claimable now (`open`) | DL-14 | 1 |
| Held by an agent (`claimed`) | none | 0 |
| Waiting on another task of the window | DLQ-71 | 1 |
| Waiting on Dave | DLQ-39, DLQ-13, DLQ-30, DLQ-45, DLQ-46, DLQ-47, DLQ-26, D11, D12, L18, R7, DL-FP-01, L14, DLQ-53, DLQ-54, DLQ-68, DLQ-69, DLQ-70 | 18 |
| Done | DLQ-48, SHOT-2, L17, L13, SHOT-1, L12, L16, L15, L21, DLQ-55, L22, DLQ-60, DLQ-61, DLQ-56, DLQ-57, DLQ-58, L23, L20, DLQ-59, DLQ-62, DLQ-63, DLQ-64, DLQ-65, L24, DLQ-66, DLQ-67 | 26 |

The table is a snapshot of that time. Each task's own `status` line is what counts.

---

## Phase A: Claimable now

These are recorded defects that wait on no decision. NEXT_STEPS.json lists the L items as open and not scheduled. The SHOT items are not in it yet, so whoever claims one adds its finding there with the fix. SHOT-2, L12 and L17 touch the same parts of `static/composer.js`, and SHOT-2 and L12 both change `chat_redo` in `app.py`: check who holds the others before starting, and keep each change small. Since the review of 2026-12-23 all seven are scheduled in the next window, phase 2, of NEXT_STEPS.json.

- [x] **SHOT-2**: Continue joins its text to the partial reply with no space
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:17+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `4c96008`
  - `source:` Screenshot of 2026-12-20, step 4: the finished reply reads "thenand a finished ending"
  - `depends_on:` none
  - `done_when:` A partial reply that ends on a whole word and a continuation that starts with a letter are joined with one space, in the live bubble and in the saved reply alike. Text that already has a space, a line break or punctuation at the join is unchanged. The rule for a reply cut inside a word is written down and tested. Tests in `tests/test_reply_redo.py` and `tests/test_reply_redo.mjs` failed first.
  - `notes:` The router decides the join, so page and saved reply share one rule. Tests in `tests/test_reply_redo.py` failed first; the page test only holds that the page adds no rule of its own. Limit: where the text cannot show whether the reply was cut after a word or inside one, nothing is added. CI green at `54dbce9` (run 51287284281). Not seen on an installed router.

- [x] **L17**: A question the router refuses cannot be sent again and its draft is cleared
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:31:21+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `d7e9491`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L17
  - `depends_on:` none
  - `done_when:` After the router refuses a send before streaming (for example 413 or 429), or cannot be reached, the reader can send the same text again without typing it. The question is not shown or saved twice, and a draft typed meanwhile is not overwritten. A test in `tests/test_composer.mjs` failed first.
  - `notes:` Send again and Edit on a refused question; its images go with it and a newer draft is kept. Broke a page contract test on main, repaired by `ab805ca`. CI green at `54dbce9` (run 51287284281). Not seen on an installed router.

- [x] **L13**: A tool run ends as model error when the model calls a tool that was not selected
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:16+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `cd940e7`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L13 (second case; DLQ-32 fixed the first)
  - `depends_on:` none
  - `done_when:` A run that ends because the model called a tool that was not offered carries its own reason code and one fixed message, shown in the chat and in the saved summary in place of the general model error. The message holds no model text and no argument. The call is still refused and nothing runs. Router and `static/run-ledger.js` tests failed first.
  - `notes:` Reason code `tool_not_offered` with one fixed message. Router and page tests failed first. CI green at `54dbce9` (run 51287284281). Not seen on an installed router.

- [x] **SHOT-1**: Opening Sources pushes the reply's actions out of view
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:31:21+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `c277e73`
  - `source:` Screenshot of 2026-12-20, step 1: the Copy, Add to notepad and Regenerate row is cut off above Suggested next
  - `depends_on:` none
  - `done_when:` With the reader at the bottom of the chat, opening Sources on the last reply leaves its whole action row in view at 1280x800 and 390x844. Opening Sources on an older reply does not move the reader. Jump to latest shows exactly when the end of the chat is out of view. `tests/browser_console.cjs` checks all three.
  - `notes:` Unit tests failed first. The two sizes and Jump to latest are checked by `tests/browser_console.cjs`, in CI only. CI green at `54dbce9` (run 51287284281). Not seen on an installed router.

- [x] **L12**: Regenerate, Continue and Ask again never show Thinking
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:17+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `c0ee12d`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L12
  - `depends_on:` none
  - `done_when:` `POST /chat/redo` sends the `thinking` status once, when the model reasons before its first visible text, exactly as `/chat/stream` does, and the reply shows it. Other events keep their order. A router test failed first.
  - `notes:` Router tests for the three modes failed first. CI green at `54dbce9` (run 51287284281). Not seen on an installed router.

- [x] **L16**: The console notice never goes away by itself and covers the composer at phone width
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:31:22+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `c7425ce`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L16
  - `depends_on:` none
  - `done_when:` At 390x844 and 375x667 a notice covers no composer control. A notice that only informs closes by itself after a fixed time, but not while it has focus or the pointer, and it can still be dismissed. One that reports a failure stays until dismissed. Unit and browser checks cover this.
  - `notes:` Unit tests failed first. The two phone sizes are checked by `tests/browser_console.cjs`, in CI only. On wider screens the notice still sits at the bottom edge while it shows. CI green at `54dbce9` (run 51287284281). Not seen on an installed router.

- [x] **L15**: An approval that runs out is applied only when the run is next read
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:queue-phase-a`
  - `claimed_at:` `2026-12-23T07:53:17+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `f5c866d`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L15
  - `depends_on:` none
  - `done_when:` A run whose approval lapses ends as `run_expired` within a few seconds of the 300 second limit with no request touching it, and its end time says so. A decision that arrives in time still wins, and a shutdown leaves no timer behind. Router tests failed first.
  - `notes:` One timer for each paused run. Router tests failed first. CI green at `54dbce9` (run 51287284281). Not seen on an installed router.

- [x] **L21**: A test fails when approved work takes longer than a second
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T12:25:06+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `7c4c9b1`
  - `source:` Main CI run 51322282041 at `5a28f3e`, Python 3.13 only: `tests/test_notion_adversarial.py::test_r10_the_live_acceptance_sequence_end_to_end` failed with a `TypeError`, while 3.12 and 3.14 passed. That commit changes data only. Entered by the session that delivered DLQ-42, which owns the cause
  - `depends_on:` none
  - `done_when:` A router built by the test fixture waits for approved work before it answers a decision, so no test that reads the next pause or the end of a run from that answer depends on the speed of the machine. The tests of the one second limit keep their own values. A test failed first, and the CI failure is reproduced before the fix and gone after it.
  - `notes:` Cause: since DLQ-42 a decision is answered after one second at the latest (`DECISION_ANSWER_SECONDS`) with the run as it is. The Notion acceptance test reads the next pending call from that answer. On the runner the approved append was through, but the next pause was not reached within that second, so the answer held no pending call. Forcing a small limit gives the same error at the same lines. The product is as designed: the page follows a run that answers as running. Until the fix lands, a red run with this one failure can be run again. Holder, 2026-12-23T21:52:27+00:00: done. `7c4c9b1` gives every router from the test fixture 30 seconds to answer a decision (`TEST_DECISION_ANSWER_SECONDS` in `tests/conftest.py`), and the tests of the limit keep their own values. The new test failed first (`assert 1.0 >= 30`). On unchanged main the failure came back with one scripted model step slowed to 1.3 seconds: the decision was answered as running after about one second and the test failed. With the fix the same slowed run passes. CI green at `cb97d99`, which contains it (run 51333815225: Python 3.12, 3.13 and 3.14, each with 2,154 passed and 4 skipped, and 246 Node tests). The failed job of run 51322282041 passed on a second attempt with no change, so the failure was intermittent. What made that runner slow was not found. The record is in NEXT_STEPS.json: finding L21 and `evidence.decisionAnswerInTestsL21_20261223`. The lease ran out at 14:25 UTC with the work already on main: the session was stopped from 12:39 to 21:47 UTC and closed the task when it was back.

- [x] **L22**: The console browser fixture reads a rejected decision before the request must have arrived
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T22:34:39+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `66c2399`
  - `source:` Seen on 2026-12-23 by the session that delivered DLQ-55: one of seven local runs of `tests/browser_console.cjs` ended with `TypeError: Cannot read properties of null (reading 'decision')`. Main CI had not shown it. Entered and closed by that session
  - `depends_on:` none
  - `done_when:` The fixture waits until the decision has reached its router before it reads it. The failure is reproduced before the repair and gone after it. The page and the router are unchanged.
  - `notes:` Cause: the fixture pressed Reject and read the decision its router had been given on the next line. The click returns before the page's request has to reach that router, so the read could find nothing. With the router taking the decision 400 ms late, the fixture failed every time at that line. `66c2399` makes it wait for the decision, ten seconds at most, and with the same delay it passes. Tests only. CI green at `05be605`, which contains it (run 51455612448: Python 3.12, 3.13 and 3.14; the console fixture passed on 3.14). Only the read that failed was changed: the other fixtures were not searched for the same pattern.

- [x] **L23**: The project files browser fixture fills a field before the dialog's first load has ended
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T00:53:05+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `03f9951`
  - `source:` Seen on 2026-12-24 by the session that delivered DLQ-57 and DLQ-58: one of four local runs of `tests/browser_project_files.cjs` read back an empty output folder, with the full Python suite running beside it. Main CI had not shown it. Entered and closed by that session
  - `depends_on:` none
  - `done_when:` The fixture waits for the dialog's first load before it fills the field. The failure is reproduced before the repair and gone after it. The page and the router are unchanged.
  - `notes:` Cause: Project Home is open before its fields are loaded, and the load writes the output folder field. The fixture filled that field and pressed Save, so a load that landed between the two stored an empty folder and the readback failed. A copy of the fixture whose first load answers exactly between the fill and the press failed at the same line with the same values. `03f9951` makes the first open wait for the load, as the second open has since 2026-12-21; with it a copy whose first load answers 400 ms late passed twice. Tests only. CI green at `fb0e73d`, which contains it (run 51480168422: Python 3.12, 3.13 and 3.14; the project files fixture passed on 3.14). Left as it is: the page lets a field of that dialog be typed into while it loads, and the load then replaces what was typed (noted for DLQ-71); the other fixtures were not searched for the same pattern.

- [x] **L24**: The image dialog is wider than a phone screen and scrolls sideways
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T04:27:00+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `b40b918`
  - `source:` Found on 2026-12-24 by the first main CI run of DLQ-65's new browser fixture (run 51506740905), which failed at phone width in the Python 3.14 job. Entered and closed by the session that delivered DLQ-65
  - `depends_on:` none
  - `done_when:` At three phone sizes the dialog cannot scroll sideways and no two of its controls lie on top of each other, as it opens and with the rows for a source image and a mask. The fixture fails before the repair and passes after it with more than one default font. Main CI is green.
  - `notes:` Cause: rows of buttons and the gallery heading did not wrap, and the two columns of a row could not get narrower than the field they hold. On a phone the dialog's content was wider than the dialog, the dialog scrolled sideways, and a part of each row and of the status line was cut off; with Image to image or Inpaint the file field made it 184 px wider still. DLQ-65's fixture compared the refusal line with the screen alone. With the default font of the workspace it was written in, the line ended 4 px inside the screen and the check passed. With DejaVu Sans as the default font the widest row is 15 px wider, the line starts 11 px off the screen, and the pushed fixture fails with the message and at the line CI showed. `b40b918`: four rules under `.image-dialog` in `static/style.css` (rows of buttons and the gallery heading wrap, each column of an `.image-row` is half the row whatever it holds, the collections field fills its column). The fixture now holds, at 390, 375 and 320 px, that the dialog cannot scroll sideways and that no controls overlap, as it opens and with the source image rows, and reads "in view" as inside the part of the dialog that shows. Each rule taken away makes the fixture fail with both fonts. Checked with six default fonts and at fourteen widths. CI green at `b2d0e24`, which contains it (run 51514744733; on 3.14 the fixture passed in Chrome for Testing 149). Kept as a rule: a layout check has to hold with any default font. Left as it is: the eight other dialogs showed no sideways scroll at 390 and 320 px in one scan and are held by no check; the Clear mask button is stretched tall in its row; nothing was looked at on an installed router or on a real phone.

## Phase A2: Defined by the review, started by Dave on 2026-12-23

The review of 2026-12-23 (DLQ-48) defined these fourteen. None waits on a decision. Dave started them on 2026-12-23: his word is recorded in NEXT_STEPS.json (`evidence.windowStart_20261223`), and each is `open` here and can be claimed like a Phase A task. Two wait on other tasks of the window and stay `blocked` until those are done: DLQ-66 on DLQ-65, and DLQ-71, the review, on all the others. The order and the exit gates of the window are in the first three phases of NEXT_STEPS.json. DLQ-55 to DLQ-59 belong to its phase 2, the rest to its phase 3. The finding numbers in `source` (P, Q and R) name rows of the plan's logs, which are kept in the project workspace and not in this repository: each task's notes carry what is needed.

- [x] **DLQ-55**: Make Edit cut the chat at the message that was edited
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T21:54:24+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `8825187`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-23); finding P2 of the plan phase 1 log
  - `depends_on:` none
  - `done_when:` Edit names the message in a way that does not depend on what the page shows, and the copy ends just before that message when an image bubble or an error bubble sits before it. A message the router does not hold offers no Edit. Tests failed first.
  - `notes:` Edit sends the position of a message on the screen. A bubble the router does not hold shifts that position: an image sent in a chat that already has a title, or an error shown with no reply text. Until the chat is opened again, Edit on a later message can answer 400 or open a copy cut at the wrong place. Files: `static/composer.js` (the fork call), `app.py` (`POST /conversations/{id}/fork`, below the pinned handlers), `tests/test_edit_resend.mjs`, the fork tests. Verify: The node and router tests for Edit, then the check list. Holder, 2026-12-23T22:53:11+00:00: done. `8825187` (record `05be605`) makes Edit name a message by the place the router keeps it at: `/chat/stream` answers with the header `X-Dave-Message-Index`, loaded messages carry their place, Edit sends the place and the text, and the router answers 409 and copies nothing when the two do not match. The page then loads the chat again. A question it had no place for is found in the fresh copy and tried once more, and words the router does not hold stay in the chat as a message that was not sent. Tests failed first: four router tests, the page tests in `tests/test_edit_resend.mjs` and `tests/test_composer.mjs`, and a check on the real page with an error line above the question. CI green at `05be605` (run 51455612448: Python 3.12, 3.13 and 3.14, each with 2,158 passed and 4 skipped, and 266 Node tests; the browser fixtures passed on 3.14). Left open for the review (DLQ-71): the tool activity under a question and the kept view of a tool run are still looked up by the position on the screen, and whether that can go wrong was not checked.

- [x] **DLQ-56**: End a tool run whose task failed
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T23:15:56+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `a928f12`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-23); finding R12 of the plan phase 3 log
  - `depends_on:` none (L15, which changed the same part of `app.py`, is done at `f5c866d`: read its change first)
  - `done_when:` A run whose task raised ends in a terminal state with one fixed message and a reason code, is recorded like any other ended run, and leaves the error's type name in the recent errors. No message holds exception text. Tests failed first.
  - `notes:` A run whose task fails with an error of its own stays `running` in the router's memory until the store drops it an hour later. Approved work leaves a line in the recent errors since DLQ-42; the start of a run leaves nothing. Seen only in a test with a failure put in on purpose. Files: `app.py` (`create_agent_run` and the task callbacks, below the pinned handlers), `tests/test_agent_run_limits.py`. Verify: The run limit and lifecycle tests, then the check list. Holder, 2026-12-24T00:35:44+00:00: done. `a928f12` (record `13b9604`): both run tasks, the start of a run and the work that follows an approval, run inside `_run_task`. A task that fails with an error of its own leaves `tool_run_task` with the exception's type name in the recent errors, never its text, and when the failure left the run `running` the router ends it through the harness's own cancel and records it like any other ended run. The run then names its cause, reason code `run_task_failed` with one fixed message, which `runCause` in `static/run-ledger.js` lists. Five router tests in `tests/test_agent_run_limits.py` and two page tests failed first; `tests/fixtures/davellm/run_task_failed.json` is the run and its saved activity that both sides read. The first CI run at `13b9604` (51470104503) was cancelled when pull request #123 was merged into `main`. CI run 51471531460 at `6533ec2`, the merge that contains both commits, passed on Python 3.12, 3.13 and 3.14: 2,503 passed and 6 skipped each, 289 Node tests, the browser fixtures on 3.14, and the Windows and macOS desktop jobs. Left as it is: a run whose task fails before its first write is stored stays `created` in the store until the store drops it, because the harness has no operation that ends such a run.

- [x] **DLQ-57**: Keep the keyboard focus on a chat row when the list is drawn again
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T23:31:48+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `adf162f`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-23); finding Q12 of the plan phase 2 log
  - `depends_on:` none
  - `done_when:` The focused chat row, or the control inside it that had the focus, has it again after a redraw. Tests failed first.
  - `notes:` A chat row that has the keyboard focus loses it when the list is drawn again, for example when a reply starts or ends. DLQ-50 keeps the focus for project rows only. Files: `static/app.js` (`renderConversationList`), `tests/test_sidebar_projects.mjs`, `tests/browser_sidebar.cjs`. Verify: The sidebar node tests and the sidebar browser fixture. Holder, 2026-12-24T01:29:21+00:00: done. `adf162f` (record `05530b5`): a chat row that held the focus has it again after the list is drawn anew, and so has an action inside it, whether the keyboard or the pointer put it there. A chat row carries `data-conversation-id` and each of its four actions `data-action`; `focusedChatRow` reads the place before the list is built again and `focusChatRow` gives the focus back without scrolling the list, to the row first and then to the action. The box of a rename gives the focus back to its row. The style rule for a row's actions changed with it: they show under the pointer, for a focus the keyboard reached, or while the focus is inside the row. Four tests in `tests/test_sidebar_projects.mjs` and a check on the real page in `tests/browser_sidebar.cjs` failed first. Pushed in one push with DLQ-58 and the test repair L23, so one CI run is the evidence for the three: run 51480168422 at `fb0e73d`, which contains them, passed on Python 3.12, 3.13 and 3.14 (2,602 passed and 6 skipped each), with 305 Node tests, the browser fixtures on 3.14, and the Windows and macOS desktop jobs. Left as it is: a chat that leaves the list takes the focus with it, and a row pressed with the pointer keeps the focus without showing its actions, which rests on `:focus-visible` and was seen in Chromium only.

- [x] **DLQ-58**: Make the output limit message name only what the app offers
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T23:47:51+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `485f891`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-23); what is left of finding L3
  - `depends_on:` none
  - `done_when:` The message a reader sees names a step the app offers for the model that answered: the Thinking control when the model lists a lower setting, otherwise a plain statement that the reply hit its limit. The router's error string for other clients is unchanged or changed in one place with its tests. Tests failed first.
  - `notes:` When a model spends its whole output limit on thinking, the router answers "Disable thinking or increase max_tokens". The app has no control for the limit, and some models list thinking levels with no off value. Files: `app.py` (the message, below the pinned handlers), `static/composer.js`, the contract tests that pin the message. Verify: The contract tests and `tests/test_thinking_control.mjs`. Holder, 2026-12-24T01:29:21+00:00: done. `485f891` (record `26dd77a`): when a model spends its whole output limit before it answers, the router's sentence now gives only advice the model allows (disable thinking where an off value is listed or no list is held, lower thinking where only named levels are below, increase `max_tokens` alone otherwise), and on `/chat/stream` and `/chat/redo` the error event also carries `reason` `output_limit` and `lower_thinking`; every other error event is as it was. The page never shows that sentence: `streamErrorText` in `static/composer.js` names the Thinking control with the lower settings it offers, only while the control shows the model that answered, and otherwise states that the reply reached its length limit. Router tests in `tests/test_vision_thinking_budget.py` and ten page tests failed first; `tests/fixtures/davellm/output_limit.json` holds the stream's events that both sides read, and a step of `tests/browser_console.cjs` replays them on the real page. Lines 1 to 1601 of `app.py` are unchanged. Pushed in one push with DLQ-57 and L23: CI run 51480168422 at `fb0e73d`, which contains it, passed on Python 3.12, 3.13 and 3.14 (2,602 passed and 6 skipped each), with 305 Node tests, the browser fixtures on 3.14, and the Windows and macOS desktop jobs. Left as it is: only the level names low, medium and high are ranked; `/chat` keeps a plain sentence as its 422 detail; no run against a real model.

- [x] **DLQ-59**: Close four gaps of Regenerate, Continue and Ask again
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T01:13:22+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `4b25479`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-23); findings P4 to P7 of the plan phase 1 log
  - `depends_on:` none (SHOT-2, L12 and L17, which changed the same functions, are done: read their changes first)
  - `done_when:` Each of the four has a test that failed first. For the image case the page either sends the image again or says before the press that the image is not sent, and the choice is written down.
  - `notes:` Four small things the redo paths do differently from a normal send: Regenerate on a reply to a question with an image asks with the text only; a redo writes no cost row and no performance row; a redo that streams while its chat is cleared writes to the old message list; a copy made by Edit from an untitled chat keeps the name "New Conversation (edited)". Files: `app.py` (`chat_redo`, the fork route), `static/composer.js`, `tests/test_reply_redo.py`, `tests/test_reply_redo.mjs`. Verify: The redo tests, then the check list. Holder, 2026-12-24T01:46:31+00:00: done. `4b25479` (record `760c864`): four places where Regenerate, Continue and Ask again did something else than a first send. A redo whose reply is saved writes the cost line and the performance row a first send writes (`log_reply_usage`), counting the text the request added and the question it answers, and a redo that saves nothing writes none. A redo acts on the chat as the router keeps it when the reply ends (`in_place` inside `chat_redo`, one check for the three modes): a chat that was cleared or deleted while the model wrote gets nothing saved or stored, and the stream says the conversation changed with the count of the chat as it is. The image case, the choice that was to be written down: attached images are not kept, so they are not sent again, the router marks a saved question that came with images with `image_count` (for the reader only), and the page words Regenerate and Continue "without image" with the reason in the label and offers no Ask again there. The copy Edit makes of an untitled chat is titled from its messages and no longer stays "New Conversation (edited)". Each of the four had tests that failed first (18 router cases and 4 page tests failed against the code of main). Main CI run 51483230373 at `760c864` is green on all five jobs: 2,621 Python tests passed and 6 were skipped on each of Python 3.12, 3.13 and 3.14, 309 Node tests, the browser fixtures on 3.14, and the Windows and the Mac desktop job. Limits: questions saved before the change carry no mark; a redo of a question that was only an image asks with the text "[image]"; a cleared or deleted chat is noticed only when the reply ends; a first send has a sibling gap this task leaves alone (its reply is saved into a cleared or deleted chat by itself, seen in a throwaway probe on 2026-12-24 and noted for DLQ-71); no run against a real model and none on an installed router.

- [x] **DLQ-60**: Take the node address out of the public operations doc
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T22:41:44+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `9d18441`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding R3 of the plan phase 3 log
  - `depends_on:` none
  - `done_when:` The sample shows a placeholder. A hygiene test fails on any address in that range in a tracked file outside the tests, and it failed first. The line stays in Git history, which is Dave's call like the sample files of D1.
  - `notes:` `docs/OPERATIONS.md` shows a sample command with an address in the tailnet range beside a node's name. It is the only such address in a tracked file. Whether it is a real one was not checked, and it does not need to be. Files: `docs/OPERATIONS.md`, `tests/test_repository_hygiene.py`. Verify: The hygiene tests. Holder, 2026-12-23T23:13:29+00:00: done. `9d18441` (record `dabda1b`) shows the placeholder `<ollama-host>` in the sample command of `docs/OPERATIONS.md`, and `tests/test_repository_hygiene.py` now fails on an address from the tailnet range in any tracked file outside `tests/`, naming the file and the line only. The test failed first and named that one line; no other tracked file held such an address. The tests keep made up addresses, and the range's own name is allowed. CI run 51458502733 at `dabda1b` passed on Python 3.12, 3.13 and 3.14: 2,169 passed and 4 skipped each, 266 Node tests, and the browser fixtures on 3.14. Left as it is: the old line stays in Git history, which is Dave's call; the rule covers the IPv4 range only, not a tailnet's IPv6 prefix or machine names (none was in a tracked file on 2026-12-23).

- [x] **DLQ-61**: Offer the search tools together with a Markdown pick in Auto tool mode
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T22:58:16+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `395d0d9`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding Q6 of the plan phase 2 log
  - `depends_on:` none
  - `done_when:` A draft that selects `md.outline` or `md.section` and names no path also offers `file.search` and `file.list`, filtered as today to installed tools that need no approval. A draft that names a path offers what it offers today. Tests failed first.
  - `notes:` In the app's Auto tool mode a request such as "outline of the setup guide" selects only `md.outline`, so the model cannot look for the file first. The deeper folder map of DLQ-35 helps only two folders down. Files: `static/tool-routing.js`, its tests. Verify: The tool routing tests and the tool picker browser fixture. Holder, 2026-12-23T23:31:41+00:00: done. `395d0d9` (record `1be9621`): in the Auto tool mode a draft that selects `md.outline` or `md.section` and names no path also gets `file.search` and `file.list`, under the same filter as before (installed, read permission, no approval) and inside the cap of four tools; `namesPath` in `static/tool-routing.js` says what a path is. Two routing tests in `tests/test_composer.mjs` and one check on the real page in `tests/browser_tool_picker.cjs` failed first, and a third routing test holds what must not change (a draft that names a path or holds a web address, and a draft with no Markdown tool). CI run 51461465123 at `1be9621` passed on Python 3.12, 3.13 and 3.14: 2,169 passed and 4 skipped each, 269 Node tests, and the browser fixtures on 3.14. Left as it is: the path check reads the form of the words only, so a product name with a dot reads as a file name and keeps the old pick; no run against a model was made, and the plain language probe sends its own fixed tool list, not the Auto pick.

- [x] **DLQ-62**: Add the three missing response headers to static files
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T01:33:06+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `b2fb797`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding R8 of the plan phase 3 log
  - `depends_on:` none
  - `done_when:` Every file the static mount sends, and every 304, carries the three headers with fixed values. API routes are unchanged. Tests failed first, and the seven browser fixtures still pass.
  - `notes:` No answer of the router carries `X-Content-Type-Options`, `Referrer-Policy` or `Permissions-Policy`. The security policy of DLQ-41 does not replace them. Files: `app.py` (`RevalidatedStaticFiles`, below the pinned handlers), `tests/test_static_policy.py`, `CLAUDE.md`. Verify: The static policy tests and the browser fixtures. Holder, 2026-12-24T02:21:38+00:00: done. `b2fb797` (record `f0944bb`): every file the static mount sends, and every 304, carries three more headers beside the content security policy, from one table in `app.py` (`STATIC_SECURITY_HEADERS`). `X-Content-Type-Options: nosniff`, so a browser never guesses the type of a file, with the types of the pages, scripts, style sheets and SVG images fixed in `STATIC_CONTENT_TYPES`, because the framework takes a type from the host's own table and a host that calls a script plain text would have it refused. `Referrer-Policy: no-referrer`, so no request of the page and no followed link names the address the page came from. `Permissions-Policy` takes thirteen device and sensor features the page does not use away from it and keeps the microphone for voice input. API routes, FastAPI's own documentation routes and the mount's 404 and 405 are unchanged. `tests/test_static_policy.py` (51 tests, seven failed first) holds the headers on every file of the bundle, on a 304, on a part of a file and on a HEAD answer, holds the types on a host whose table calls every file plain text, and fails on a first use of a feature the header takes away. The fixtures get all four headers from `staticHeaders()` and `watchPolicy` asks the browser what they did: no request named its page, and the page's own feature policy says what the header says. Main CI run 51488685634 at `f0944bb` passed on all five jobs: 2,647 passed and 6 skipped on Python 3.12, 3.13 and 3.14, 309 Node tests, the seven Chromium fixtures and the desktop fixture on 3.14 with the new checks, 269 passed on the Windows desktop job and 138 on the Mac one. Left open: API routes carry none of the three, the routes that send stored files and images among them; only browsers built on Chromium read `Permissions-Policy`; `bluetooth` is not on the list; the wallboard service sends `nosniff` and its own policy only; no check on macOS, on Windows, in an installed desktop app or on an installed router, which sends the headers only after its next update.

- [x] **DLQ-63**: CI upkeep: current action versions, and the browser install in a step of its own
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T02:08:46+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `11579ba`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); findings R5 and P11
  - `depends_on:` none
  - `done_when:` The four actions are on their current major versions, read from their release pages on the day. The browser install has a step and a time limit of its own. No check is dropped and the coverage commands are unchanged. One CI run shows 0 deprecation notices from the actions.
  - `notes:` The four GitHub actions the workflow uses target a Node version GitHub has deprecated and print a notice on each run. One step installs the browser and runs three fixtures under a single five minute limit, so a slow download fails the job before a fixture starts. That happened once, on 12-22. Files: `.github/workflows/ci.yml`, `tests/test_coverage_gate.py` only if a command line moves. Verify: Main CI on the three Python versions, read back. Holder, 2026-12-24T03:16:24+00:00: done. `11579ba` (record `636d060`): the four GitHub actions the checks use are on their current major version, 7, in all three jobs: `actions/checkout`, `actions/setup-python`, `actions/setup-node` and `actions/upload-artifact`. The browser install for the fixtures is a step of its own with ten minutes of its own, ahead of every step that runs a browser fixture; before, it shared one five minute limit with three fixtures. No command of any job was dropped or changed, and the coverage commands are as they were (the 48 command lines of the three jobs are the same before and after). `tests/test_ci_workflow.py` (5 tests, four failed first) holds every `uses:` line to one table of versions and the install to its own step. `docs/OPERATIONS.md` has the routine for raising an action and `CLAUDE.md` the rule. Proof: run 51492371255 on main, all five jobs green, 2,652 passed and 6 skipped on Python 3.12, 3.13 and 3.14, 309 Node tests, 269 passed on the Windows desktop and 138 on the Mac desktop, the fixtures with 0 policy violations, and 0 lines that say `deprecat` in the five job logs against 57 in the run before (51483230373); each job's setup names the actions at v7, and the install took 30 seconds. Left open: the release pages were read as stored copies, not copies of the day (a search of the day found no major 8, and the run shows that 7 exists and runs); the actions are named by major version and not pinned to a commit; no retry and no browser cache for the install.

- [x] **DLQ-64**: Bring the spec's browser storage rule in line with the app
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T02:33:28+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `f2183ed`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding Q11 of the plan phase 2 log
  - `depends_on:` none
  - `done_when:` The section lists every key the scripts write to lasting storage and keeps the rule that none holds message text, names of attachments, addresses or the key. A test compares the list with the scripts, and it failed first.
  - `notes:` `PROJECT_SPEC.md` section 8 allows only the suggestion preferences in the browser's lasting storage. The app keeps more than a dozen other settings there (the theme, the sort, the open project rows and others), each built on a decided task. None is meant to hold message content. Files: `PROJECT_SPEC.md`, a documentation contract test. Verify: The documentation contract tests. Holder, 2026-12-24T03:30:14+00:00: done. `f2183ed` (record `42e4d8f`): `PROJECT_SPEC.md` section 8 has a part of its own for the browser: a table of the sixteen keys the page's scripts write to `localStorage`, with what each holds and the script that writes it, the two keys that last only as long as the tab (`sessionStorage`), and the five keys the page removes at startup and no longer writes. The rule is kept and covers every key now: none holds message text, the name or the body of an attachment, an address, the API key or a system prompt, and a key holds a setting or IDs. Three new tests in `tests/test_documentation_contracts.py` read the writes out of `static/*.js` and compare them with the tables, so a key added without a row fails; the comparison failed first with fifteen keys written and not listed, and 23 wrong changes to the section and the scripts each fail a test. `CLAUDE.md` has the rule for a new key and the README points to the list. No script, page or router file changed. Proof: run 51498595026 on main, all five jobs green, 2,689 passed and 6 skipped on Python 3.12, 3.13 and 3.14, 310 Node tests, 269 passed on the Windows desktop and 138 on the Mac desktop, the fixtures with 0 policy violations, 0 deprecation notices. Left open: the tests compare key names and writing scripts, and what a value holds is read by a person; the suggestion record's own check accepts any short string as an ID; a comment in a script that names a store fails the test on purpose; where a browser or the desktop app keeps that storage, and when it is cleared, was not looked at.

- [x] **DLQ-65**: Hold the image dialog and a saved run in browser fixtures
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T03:16:35+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `b468fc6`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); findings R15, R17 and R24 of the plan phase 3 log
  - `depends_on:` none
  - `done_when:` A fixture opens the image dialog and reads both refusal messages on the real page. The console fixture shows one run that saved. One route test pins the order of the two Enhance refusals. Each was seen failing first.
  - `notes:` No browser fixture opens the image dialog, so its two refusal messages are held only by route tests. The console fixture has no route for saving a run, so it never shows a run that saved. No test holds which refusal Enhance gives when the node is unknown and no model is set. Files: `tests/browser_console.cjs` or a fixture of its own with the policy watch, `tests/test_comfy_image_generation.py`. Verify: The fixtures on Python 3.14 in CI. Holder, 2026-12-24T05:28:19+00:00: done. `b468fc6` (record `3788e8c`): `tests/browser_image_dialog.cjs` starts a router of its own whose generator address is refused and that has no Enhance model, opens the image dialog the way a reader does, and reads both refusals on the real page, word for word. The console fixture shows one tool run that saved to its chat, held to `tests/fixtures/davellm/run_saved.json` together with the route tests. One route test pins that Enhance names the missing model before it looks at the node. Each was seen failing first. The first CI run (51506740905) FAILED in the Python 3.14 job at the new fixture, at phone width: the image dialog was wider than a phone screen, and the fixture compared with the screen alone, which held only with the narrower default font of the workspace it was written in. Repaired by L24 (`b40b918`, record `b2d0e24`). CI green at `b2d0e24` (run 51514744733: Python 3.12, 3.13 and 3.14 with 2691 passed and 6 skipped, Node 310, real Windows desktop 269, real Mac desktop 138; on 3.14 the image dialog fixture and the fixture step after it passed in Chrome for Testing 149). Left as it is: the fixture holds the dialog as it opens and with the rows for a source image, not every state of it; the image button stays two presses away, which is a point for the interface list and no defect; nothing was looked at on an installed router.

- [x] **DLQ-66**: Say in the image dialog what is off before a press
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T05:28:32+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `48928b2`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding R18 of the plan phase 3 log
  - `depends_on:` none
  - `done_when:` Opening the dialog reads the status once. Generate and Enhance say why they are not available before a press, in the router's own fixed words. Tests failed first.
  - `notes:` The page reads `/image/status` nowhere. That image generation is off, or that Enhance has no model, reaches a reader only after a press on Generate or Enhance. After its next update the router Mac will be in exactly that state. Files: `static/image-dialog.js`, `static/image-tools.js`, their tests. Verify: `tests/test_image_tools.mjs` and the fixture of DLQ-65. Holder, 2026-12-24T06:12:43+00:00: done. done. `48928b2` (record `7cafc12`): `GET /image/status` gives a `reason` for a generator that does not answer too, and says under `enhance` whether a model is set, with the message a request without one gets. The image dialog asks once each time it opens and shows the router's own reason at its top when image generation is off or Enhance prompt has no model. The buttons stay usable, a router that cannot be asked leaves no note, and the dialog opens at its top, so the notes are not scrolled away on a small phone. `tests/browser_image_dialog.cjs` starts two routers (both parts off; nothing off, with a stand-in for the generator that can stop answering) and holds this on the real page at seven sizes, `tests/test_image_tools.mjs` holds the function that words the notes, and `tests/test_comfy_image_generation.py` the route. Each was seen failing first. CI run 51520800557 passed in all five jobs: Python 2694 passed and 6 skipped on 3.12, 3.13 and 3.14, Node 313, every browser fixture on 3.14, real Windows desktop 269, real Mac desktop 138. Not checked: a real phone, where the keyboard may move the view. At its first opening the notes arrive after the dialog is drawn and push the form down once.

- [x] **DLQ-67**: Find out what the desktop shell contacts at start
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T05:49:08+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `9b707e9`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding R10 of the plan phase 3 log
  - `depends_on:` none
  - `done_when:` The fixture records every host the shell asks for at start. Each is either switched off with a documented Electron setting or listed in the operations doc with its reason. The window settings of DLQ-41 are unchanged.
  - `notes:` In the Electron fixture the desktop shell tried to reach an update host of the browser engine at start. It comes from the engine inside Electron and not from DaveLLM code. What an installed desktop app does was not seen. Files: `desktop/main.js`, `tests/browser_navigation.cjs`, `docs/OPERATIONS.md`. Verify: The navigation fixture and `tests/test_desktop_lifecycle.mjs`. Holder, 2026-12-24T08:23:48+00:00: done. done. `9b707e9` (record `5ffea56`): at start the real desktop shell asks for one outside host apart from its router, `redirector.gvt1.com`, the browser engine's spelling dictionary download (seen on Linux with Electron 44.9.1; Windows too and macOS not, by Electron's documentation). No DaveLLM code makes the request and Electron documents no setting that switches it off, so `desktop/main.js` is unchanged and the window settings of DLQ-41 are as they were. `docs/OPERATIONS.md` (What the desktop shell contacts at start) lists the host with its reason, and `verifyShellStart` in `tests/browser_navigation.cjs` holds that table: it starts the real shell, sends every outside request of the engine to a dead end on the test machine, reads the engine's network log, records the shell's own Node connections with the new `tests/shell_node_connections.cjs`, and fails when the hosts it saw are not the rows of the table. Also found: a session of the engine follows the system's proxy setting for its first moment, whatever the command line says; the fixture closes that moment where the setting comes from the environment, and the doc says what holds elsewhere. 35 wrong changes were each caught by the test meant for it. CI run 51541698841 passed in all five jobs: Python 2694 passed and 6 skipped on 3.12, 3.13 and 3.14, Node 315, every browser fixture on 3.14 (the new case saw the same one host on the runner as in the workspace), real Windows desktop 269, real Mac desktop 138, 0 deprecation notices. Left open: whether the shell should stop the download, which ends spell checking on Windows and Linux, is the new decision D20 for Dave; Windows, macOS and an installed app were not seen.

- [ ] **DLQ-71**: Review the window and define the next
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); review of 2026-12-23
  - `depends_on:` every other task of the window that needs no decision (DLQ-55 to DLQ-67) is done, moved or dropped
  - `done_when:` Each task is marked done, moved or dropped with its evidence; the three exit gates are reported with numbers; the next window is defined in the same form.
  - `notes:` This window is a dated snapshot, like the last one. Files: `docs/NEXT_STEPS.json`, `QUEUE.md`. Verify: Readback of each file and main CI at the closing commit.

---

## Phase B: Held by an agent

- [x] **DLQ-48**: Review the two weeks and define the next window
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-23T06:58:40+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `aa580a2`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), plan phase 3 and `nextStep`
  - `depends_on:` none; tasks still blocked at review time are answered or deferred in writing
  - `done_when:` Each gated item is answered or deferred in writing in NEXT_STEPS.json, the next window is defined there, and this file is brought in line with it.
  - `notes:` Entered by the author of this file, not by the holder: the Claude session that delivers the plan has committed to `main` task by task up to the baseline and names DLQ-48 as its next step. The lease is an estimate. If it runs out and step 2 allows a takeover, treat the task as open. Holder, 2026-12-23T06:58:40+00:00: claim confirmed and lease renewed. The review is in work; its result goes to NEXT_STEPS.json first, and this file follows it. Holder, 2026-12-23T08:05:08+00:00: done. NEXT_STEPS.json at `aa580a2` holds the review (`evidence.planReview_20261223`: 23 of 29 plan tasks done, 2 done in part, 4 moved on their decisions, none dropped, and the three exit gates with numbers) and the next window (its first three phases, 41 entries). Main CI: the run for that commit (51274593370) passed on Python 3.13 and 3.14, and later pushes to `main` cancelled its 3.12 job twice. Run 51280488582 at `ab805ca`, which contains `aa580a2`, passed on Python 3.12, 3.13 and 3.14. Deferred in writing: DLQ-30 (D4), DLQ-45 (D7), DLQ-46 (D8), DLQ-47 (D9), and the second parts of DLQ-29 (as DLQ-13) and DLQ-39. This file was brought in line in the commit that closes the task: the group table, Phase A2, five entries added to Phase C, D15 to D19 in the list of decisions no agent acts on, and one rule in step 6 about pushes that cancel a CI run.

Not a task here: **Computer Use**. It is on `main` since 2026-12-24 and off by default. Pull request [#123](https://github.com/DaveHomeAssist/DaveLLM/pull/123) was merged at `6533ec2` (with [#127](https://github.com/DaveHomeAssist/DaveLLM/pull/127), a macOS port that had gone into its branch), and [#125](https://github.com/DaveHomeAssist/DaveLLM/pull/125) and [#126](https://github.com/DaveHomeAssist/DaveLLM/pull/126) at `66fcaca`. Other sessions built it, and further work on it is not a task in this file.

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

- [x] **L20**: Bring the router Mac's packages to the pinned versions
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision L20
  - `depends_on:` none (Dave gave his go on 2026-12-23, to another session, for option A: with the update)
  - `done_when:` The installed versions match requirements.txt, the earlier ones are written down, and the health check answers after the restart.
  - `notes:` Recommended on record: with the next authorized update. The checks before a restart are in docs/OPERATIONS.md. 2026-12-24: done outside this file, by another session on Dave's go, together with the update of the installed router to `3fda229` and one restart. Read back the same evening by `claude:plan-session`, without a key: all eight packages that `requirements.txt` pins are installed at the pinned versions, the checkout is at `3fda229` with nothing changed in it, and the health check answers. Reported by the session that did it and not read back: the versions the host had were written down there first. No repository change. Record: NEXT_STEPS.json, `evidence.routerMacUpdate_20261224`.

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

Added by the review of 2026-12-23. Two more decisions it opened have no task yet and are in NEXT_STEPS.json only: D17 (raise the coverage minimum for the tool harness from 85 to 88) and D18 (whether a router on Windows is a target for the tools).

- [ ] **DLQ-53**: Close Dave's interface test: take in its findings and remove the test copy
  - `status:` `blocked`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 1 (review of 2026-12-23); Dave's request of 2026-12-22
  - `depends_on:` Dave writes that his interface test is finished
  - `done_when:` Each finding he reports is recorded as a task, a decision or a note with its reason. The second router is stopped and only its own folder is removed. The installed router answers its health check afterwards and its checkout is unchanged.
  - `notes:` A second router runs beside the installed one on the router Mac for Dave's own interface test. What he finds is the first outside look at the app since the first queue, and the copy must go when he is done. Files: No repository file until a finding becomes a task. The roadmap file takes the findings. Verify: Readback from the router Mac: process list, health check, checkout state. The session that set the second router up does this one (`claude:plan-session`). No other agent stops or removes anything on the Mac.

- [ ] **DLQ-54**: Live session 3: bring the router Mac to current main and see plan phase 3 there
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 1 (review of 2026-12-23); review of 2026-12-23
  - `depends_on:` The update and the one restart are done (2026-12-24, see the notes). Open: DLQ-53 and Dave entering the key in the app (L19) for the checks in the signed in app, and his answer on the model for Enhance prompt
  - `done_when:` The installed router runs current main and answers its health check. Each static response carries the security policy and the app opens with 0 policy violations in its console. The eight runtime packages are compared with the pins and the result is written down. Enhance prompt says what it will do there. Results are in the roadmap file.
  - `notes:` Until 2026-12-24 the installed router ran the commit of the evening of 12-22 and nothing of plan phase 3 had run on a real machine: the package pins, the security policy, the run limit for approved work and the image settings. 2026-12-24: on Dave's go another session brought the installed router to `3fda229` with the pinned packages (L20) and restarted it once. Read back by `claude:plan-session`, without a key: the checkout is at `3fda229`, the health check answers, the page is sent with the security policy header, a route that needs the key answers 401 without one, and the eight runtime packages are at the pins. Still open: the app was not opened with a key, so its console, Enhance prompt, a chat, a model run and a tool run are unseen there. Record: NEXT_STEPS.json, `evidence.routerMacUpdate_20261224`. Files: No repository file. `docs/OPERATIONS.md` holds the checks before a restart. Verify: The checks before a restart, then readback of the checkout, the health check and the page.

- [ ] **DLQ-68**: Slim the roadmap file
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding P8 of the plan phase 1 log
  - `depends_on:` D15: move the evidence of work finished before this window into a dated archive file (recommended), raise the tool's limit, or leave it
  - `done_when:` As Dave chooses. With A: evidence of work finished before this window moves unchanged into a dated archive file, the roadmap file links it, and `nextsteps.read` returns the roadmap file.
  - `notes:` `docs/NEXT_STEPS.json` is 341 KB since the review of 2026-12-23. The project's own `nextsteps.read` tool refuses it, and every agent that follows the claim file reads it first. Its evidence section alone is 152 KB. Files: `docs/NEXT_STEPS.json`, a new dated archive file beside it, the tests that read the roadmap. Verify: The documentation contract tests and one `nextsteps.read` call in a test.

- [ ] **DLQ-69**: Check the dependencies for advisories each week
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); findings R2 and Q7
  - `depends_on:` D16: one scheduled workflow that fails on a high finding and changes nothing (recommended), or no schedule. DLQ-63 first (same folder)
  - `done_when:` As Dave chooses. With A: one scheduled workflow runs `pip-audit` on the three requirement files and `npm audit`, fails on a high finding, and changes nothing by itself.
  - `notes:` Advisories are checked only when someone pushes. GitHub's own alerts cannot be read by an agent session, and one alert of 12-22 is still unread. Files: A new workflow file under `.github/workflows/`, `docs/OPERATIONS.md`. Verify: One manual run of the workflow, read back.

- [ ] **DLQ-70**: Second round of interface fixes
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); interface review of 2026-10-16, findings Q1, Q8, Q9, DL-10
  - `depends_on:` D19: which of the ten recorded points to build, picked after Dave's own interface test (DLQ-53)
  - `done_when:` Each point Dave picks is built with a test that failed first; each point he drops is closed in the roadmap file.
  - `notes:` Ten interface points are recorded and not decided, and Dave's own test will add to them: titles cut at 30 characters on the router; the approval card leads with permission and call IDs; the avatar looks like a control; "Model is text-only" reads as no tools; Warm model and Auto node sit apart from the model picker; nothing outside the Cluster view shows that a model has failures; tool runs send no Thinking setting; the output limit has no control; an ultrawide window leaves about 3,500 px unused; the starting mode cards are cut at 320 px. Files: `static/`, `app.py` for the title length, the browser fixtures. Verify: The browser fixtures at 390, 1440 and 5120 px.

---

## Phase D: Waiting on other work

- [ ] **DL-14**: Name every script in the `node --check` line of CLAUDE.md
  - `status:` `open`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding DL-14 (the rest of it is DLQ-30 and DLQ-46)
  - `depends_on:` none (pull request #123, which edited the same line, was merged on 2026-12-24 at `6533ec2`; the line now also names `static/computer-use.js`)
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
- The ultrawide chat column (DL-10) and what is left of the interface review (DL-UI-REVIEW-01): product choices, listed as the ten points of DLQ-70 and picked under D19
- Three notes from plan phase 3 that no failure forces: image step progress with an https or port-less ComfyUI address, SQLite connections that tests leave open when warnings are errors, and a ComfyUI on another host that is reached without credentials when the override allows it
