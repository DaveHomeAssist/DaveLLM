# DaveLLM Queue (`DaveHomeAssist/DaveLLM`)

> **One task list:** `DB | Agent Work Queue` in Dave's Notion is the task list for every agent, and its page holds the full rules. This file is this repo's claim lock and working copy of those rows. Claim here first by push, then set the matching row (Queue Key `DaveLLM/DLQ-90`) to agree. Every new task gets a row too. Close both in the same session, with the date, the result and a commit or PR link. If the two disagree, check git and the PR, then correct both. If you cannot write to Notion, update this file and say so in your report.

> **How to Claim (Codex, Claude and the Grok bots):** these steps are complete. No other file is needed to follow them.
>
> 1. **Sync.** `git fetch origin && git pull --rebase origin main`, then read this file again. Read [CLAUDE.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/CLAUDE.md) and [AGENTS.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/AGENTS.md) before the first claim.
> 2. **Pick.** Take the highest priority `open` task (P1 before P2 before P3) whose `depends_on` is `none` or done. Never pick a `blocked` task. A `claimed` task can be taken over only when its `lease_until` passed more than 15 minutes ago and its owner has pushed no commit for it in the last 30 minutes.
> 3. **Claim.** In that task only, set `status: claimed`, `claimed_by: <agent>:<host or bot>`, `claimed_at: <now>` and `lease_until: <now + 2 hours>`, as ISO 8601 times with an offset. Commit this file alone as `queue: claim <ID> (<agent>) [skip ci]` and push to `main`. The claim holds once the push is accepted.
> 4. **If the push is rejected,** fetch, rebase and read the task again. If someone else holds it now, drop your claim commit and pick another task. Never force push, and never overwrite an active claim.
> 5. **Work.** Recheck the lines the task cites first, because main moves quickly. Work on a branch or in a worktree of your own. For a code change, write the failing test first and run the check list in CLAUDE.md. Renew `lease_until` with another claim commit before it runs out.
> 6. **Deliver.** Rebase on `origin/main`, push the tested work straight to `main` once main CI is green, and read the CI result back for that commit. Open no pull request. A CI run in progress on `main` finishes, and your push waits behind it (DLQ-124). Only the newest waiting push gets a run, so when a later push replaces yours while it waits, the next complete run that contains your commit is your evidence. Never put `[skip ci]` on a commit that changes anything but this file, and never push one on top of code commits that have not had their own CI run: GitHub reads it from the last commit of a push.
> 7. **Close.** Tick the box, set `status: done`, put the commit in `branch_or_pr` and the evidence in `notes`, and push `queue: complete <ID> (<agent>) [skip ci]`. Record the result in [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) and, for a change a user can see, in [CHANGELOG.md](https://github.com/DaveHomeAssist/DaveLLM/blob/main/CHANGELOG.md). If you cannot finish, set `status: open` with what you learned, or `status: blocked` with the exact blocker, and clear the claim fields.
>
> **Never without Dave's word in the task itself:** act on an unresolved decision (D4, D8 to D11), update or restart an installed router other than the router Mac's or change its packages, load a model on any node but the router Mac's own, touch ComfyUI or Notion, delete a branch, a chat or a log, or cut a release. One exception on Notion: claiming, updating and closing your own task in `DB | Agent Work Queue` is expected. Also never spend money, send anything outside the repository, or start subagents.
>
> **The router Mac (Dave, 2027-01-02):** its updates, restarts, live checks, own models and mouse tests need no further word. Check first that no other session is using it, run the start check before a restart (docs/OPERATIONS.md), and show the mouse warning before any real input. This names no other machine, and no release or deletion.
>
> **Routine work (Dave, 2026-12-26):** Within an approved scope, take reversible technical decisions and proceed through the normal claim, test and delivery process without asking Dave to start each item. Do not mark such work blocked for a generic go-ahead. Name any actual dependency. Keep explicit holds, user acceptance, release gates and the safeguards above.

**Who owns what.** This file owns one thing: who holds a task now (`status`, `claimed_by`, the lease). [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) owns the plan, the evidence and the decisions, and its task and finding IDs are used here unchanged. If the two disagree on whether work is wanted, decided or finished, NEXT_STEPS.json wins and this file gets corrected. Finished work is moved out of it, unchanged, into an archive file of that date (DLQ-68): [2027-01-02](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS_ARCHIVE_2027-01-02.json) and [2026-12-28](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS_ARCHIVE_2026-12-28.json), so an evidence or finding name below that NEXT_STEPS.json does not hold is there. If they disagree on who is working on it, this file wins. The matching `DB | Agent Work Queue` row is then set to agree.

- **Window:** Sat Jan 2, 2027 to Fri Jan 15, 2027
- **Baseline:** `main` at `9a7c753`, read 2027-01-02T06:40:00+00:00
- **Reviewed:** 2027-01-02 (DLQ-128). The window of 2026-12-28 to 2027-01-10 is closed early, because every task left in it waits on Dave, and the next one is defined in the first three phases of [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json). The review is `evidence.windowReview_20270102` there; the one before it (DLQ-111) is in [the archive](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS_ARCHIVE_2027-01-02.json)
- **Started 2026-12-26 and done:** DLQ-92 to DLQ-96, DLQ-98, DLQ-101, DLQ-103, DLQ-104, DLQ-106 to DLQ-110, and the accepted DLQ-68, DLQ-69, DL-FP-01, R7, L18 and DLQ-45. See `windowStart_20261226` in [the archive of 2026-12-28](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS_ARCHIVE_2026-12-28.json)
- **Scope:** what is still open, and at the end of the file what the window of 2026-12-23 delivered, with its evidence. DLQ-01 to DLQ-29, DLQ-31 to DLQ-38, DLQ-40 to DLQ-44 and DLQ-49 to DLQ-52 are delivered (DLQ-13 without its live check, DLQ-26 without its Notion part) and are not listed again.
- **Sources:** [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) at the baseline, the [tool roadmap](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/DAVELLM_TOOL_ROADMAP.md) (all 100 tools are delivered in source, so it adds no task), and two interface defects seen in screenshots on 2026-12-20
- **Status words:** `open` can be claimed, `claimed` is held, `blocked` waits on what its `depends_on` names, `done` is delivered with evidence

| Group at 2027-01-02 | Tasks | Count |
|---|---|---|
| Claimable now (`open`) | none | 0 |
| Held by an agent (`claimed`) | none | 0 |
| Waiting on other tasks or runs | DLQ-142, DLQ-143, DLQ-144, DLQ-145, DLQ-149 | 5 |
| Waiting on Dave | DLQ-13, DLQ-30, DLQ-46, DLQ-47, DLQ-26, DLQ-102, D11, L14 | 8 |
| Done from 2027-01-01 to 2027-01-02 | DLQ-128, DLQ-133, DLQ-134, DLQ-135, DLQ-137, DLQ-138, DLQ-139, DLQ-140, DLQ-141, DLQ-146, DLQ-147, DLQ-148, DLQ-150 | 13 |
| Done on 2026-12-29 | DLQ-39, DLQ-53, DLQ-54, DLQ-70, DLQ-72, DLQ-129, DLQ-130, DLQ-131, DLQ-132, D12 | 10 |
| Done on 2026-12-28 | R7, L18, DLQ-45, DLQ-68, DLQ-69, DL-FP-01, DLQ-97, DLQ-99, DLQ-100, DLQ-111, DLQ-121 to DLQ-127 | 17 |
| Done in the window of 2026-12-24 | DLQ-73 to DLQ-90, DLQ-105 | 19 |
| Done in the window of 2026-12-23 | SHOT-2, L17, L13, SHOT-1, L12, L16, L15, L21, L22, L23, L24, DLQ-55, DLQ-56, DLQ-57, DLQ-58, DLQ-59, DLQ-60, DLQ-61, DLQ-62, DLQ-63, DLQ-64, DLQ-65, DLQ-66, DLQ-67, DLQ-71, DLQ-48, L20 | 27 |

The table is a snapshot of that time. Each task's own `status` line is what counts.

---

## Window of 2027-01-02 to 2027-01-15

Defined by DLQ-128 and not started by it. The tasks that wait on Dave stay where they are: DLQ-13, DLQ-30, DLQ-46, DLQ-47, DLQ-26, D11 and L14 in Phase C, DLQ-102 in Phase E.

- [x] **DLQ-141**: Freeze the case set and trial plan for Computer Use package 1B
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `fe3c35b` (PR 165)
  - `source:` package 1B of [the qualification plan](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/COMPUTER_USE_QUALIFICATION.md); review of 2027-01-02
  - `depends_on:` none
  - `done_when:` A frozen set holds 240 cases a platform (120 target, 60 read, 60 hold) for macOS and for Windows, on invented pictures. The plan, with three repeats and the limits of package 1B, passes the grader of DLQ-134 before any model runs. Scripted actors that are right, wrong and silent get exactly the verdicts expected. A required click with no proposal counts as a miss.
  - `notes:` Done 2027-01-02 by claude:cloud. 240 cases for a Mac and 240 for Windows on 40 invented screens, with the plan and a gate that holds the limits ([guide](https://github.com/DaveHomeAssist/DaveLLM/blob/main/benchmarks/computer_use/perception/README.md)). Right, wrong and silent actors ran all 4,320 planned trials and got exactly the verdicts they had earned. [CI 53268206049](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53268206049) on main, six jobs passed. No model, no desktop. Found: 60 read cases cannot show the 95 percent lower bound (60 of 60 gives 94.0, it takes 73), so the gate cannot pass until DLQ-150 adds reads. No holdout, because nobody is named to build one.

- [ ] **DLQ-142**: Score a live model on the frozen pictures, on the router Mac
  - `status:` `blocked`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` package 1B; review of 2027-01-02
  - `depends_on:` the end of the runs in progress on the router Mac on 2027-01-02
  - `done_when:` The model of that Mac answers every planned case three times, and the grader of DLQ-134 judges the record. First aim, target after correction, reading and holding are reported with their counts against 90, 95, 95 percent and 0 delivered actions, with every miss counted. A failed gate is recorded as failed.
  - `notes:` Pictures only: no mouse, no keyboard. Only that Mac's own models.

- [ ] **DLQ-143**: Probe focus in disposable Mac and Windows windows
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` package 1B; review of 2027-01-02
  - `depends_on:` DLQ-142
  - `done_when:` On a real Mac and a real Windows desktop, a click aimed at a control that is missing, moved or behind another window delivers nothing, and one aimed at a present control reaches it, each with a record the grader accepts.
  - `notes:` GitHub's Mac and Windows desktops can hold the scripted part. A model on a Windows PC, or any PC of Dave's other than the router Mac, needs Dave's word.

- [ ] **DLQ-144**: Join the delayed form to live runs
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` package 2A, whose integration waits for 1B; fixtures of DLQ-138
  - `depends_on:` DLQ-142 and DLQ-143
  - `done_when:` A live run fills the Stage notes form of `benchmarks/computer_use/delayed_form/` with its slow, lost and refused saves, and its oracle judges the record next to the grader of DLQ-134. 0 notes called saved that are not, 0 notes saved twice.
  - `notes:` Package 2B (200 cases a platform) comes after this and is in no window yet.

- [ ] **DLQ-145**: Live session 5 on the router Mac
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` review of 2027-01-02
  - `depends_on:` the router Mac's update, the run of Auto's picks and the practice window run, all in progress in other sessions on 2027-01-02
  - `done_when:` The results of those three are recorded with commit and model. Then, at the commit that Mac runs, each of these has a recorded result: an unconfirmed notification is named as failed (DLQ-131), the launcher's local signature is valid (DLQ-132), Auto gives web tools to a weather question (DLQ-133), a tool run answers before its deadline (DLQ-114), and a run pauses, is approved and finishes (DLQ-42), the last two with a real model.
  - `notes:` Do not repeat what those sessions already showed. Whether a notification is seen stays with Dave (DLQ-13).

- [x] **DLQ-146**: Bring the slowest CI job back under 12 minutes
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `467a21d` (PR 166)
  - `source:` review of 2027-01-02
  - `depends_on:` none
  - `done_when:` The slowest job of three green runs on main in a row ends in under 12 minutes, with the same tests and gates.
  - `notes:` Done 2027-01-02 by claude:cloud. The cause was the older way coverage counts lines on Python 3.12 and 3.13; the Tests step now uses `COVERAGE_CORE: sysmon`, as 3.14 does by itself. Same tests and gates, and the same coverage to within a line or two. Slowest job of three green runs on main in a row: 11 min 25 s (53263405273), 8 min 11 s (53268206049), both before the change, and 7 min 19 s ([53268987204](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53268987204)) with it. Runner speed still varies.

- [x] **DLQ-147**: Find a missed control that shows only a thin strip
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `467a21d` (PR 166)
  - `source:` DLQ-137, its `known_limit` test
  - `depends_on:` none
  - `done_when:` After a miss, the search finds a control of which 13 pixels show, and the click on the outermost half pixel at the right and bottom edge is settled or named as a limit. What must ask first stays as it is. The test changes together with the code.
  - `notes:` Done 2027-01-02 by claude:cloud. After its first look the search also looks between its columns, so a strip of 13 pixels is found wherever it lies within its reach. The outermost half pixel is named as a limit in the targeting guide. What must ask first is unchanged. [CI 53268987204](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53268987204) on main, six jobs passed. Scripted actors only. A slow app can use up the second the search has; the person is then asked as before.

- [x] **DLQ-148**: Leave no empty chat after a refused first message
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `467a21d` (PR 166)
  - `source:` noted with DLQ-123
  - `depends_on:` none
  - `done_when:` A first message refused for the budget or its size leaves no chat behind, in memory, in the file or in the list, on `/chat` and `/chat/stream`. A test fails first.
  - `notes:` Done 2027-01-02 by claude:cloud. The chat is made only after nothing refuses its first message. The tests failed first on both routes. [CI 53268987204](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53268987204) on main, six jobs passed. Not on an installed router yet.

- [ ] **DLQ-151**: Ask the model again when Ollama cannot read its tool call
  - `status:` `claimed`
  - `priority:` `P1`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `2027-01-02T18:58:30+00:00`
  - `lease_until:` `2027-01-02T20:58:30+00:00`
  - `branch_or_pr:` `claude/project-thread-woqrhg`
  - `source:` tool probe through Auto on the router Mac, 2027-01-02: the 35B failed the machines request in two of four tries, because Ollama answered HTTP 500 for a malformed tool call
  - `depends_on:` DLQ-133
  - `done_when:` A tool run asks once more in the same step after that answer, and only after that one. A second one ends the run as before. Evaluation and Computer Use runs are as they were. Tests failed first.

- [x] **DLQ-150**: Add read cases so the perception gate can be passed
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `514ca8c` (PR 167)
  - `source:` found by DLQ-141
  - `depends_on:` none
  - `done_when:` Each system's set holds enough read cases to show a lower bound of 95 percent, and the plan says how many misses that leaves: none with 73 cases, one with 110. The set digests in the gate change on purpose, no limit is loosened, and the scripted actors still get exactly the verdicts they earn. Before any model runs.
  - `notes:` Done 2027-01-02 by claude:cloud. Each system has 120 read cases in 300; two may go wrong every time and the limit is still met. No limit changed. Right, wrong and silent actors ran all 5,400 planned tries and got exactly the verdicts they had earned. [CI 53271325697](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53271325697) on main, six jobs passed. No model, no desktop, and nobody is named to build a holdout.

- [ ] **DLQ-149**: Review the window and define the next
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` review of 2027-01-02
  - `depends_on:` every other task of the window that needs no decision
  - `done_when:` Each task is marked done, moved or dropped with its evidence; the exit gates are reported with numbers; the next window is defined in the same form.

---

## Phase A: Tasks of the window of 2026-12-28

- [x] **DLQ-129**: Fix the small faults of the live pass
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `2026-12-29T10:48:30+00:00`
  - `lease_until:` `2026-12-29T12:48:30+00:00`
  - `branch_or_pr:` `bca79c8`
  - `source:` seen on the router Mac on 2026-12-29 (DLQ-39, DLQ-54, DLQ-72)
  - `depends_on:` none
  - `done_when:` A chat whose request reaches no router says so in the app's words. In a chat's actions the bin deletes and clearing has a sign of its own. The navigation has no sideways scroll bar. The chat list never hides while it holds the keyboard focus. Tests failed first.
  - `notes:` Done 2026-12-29 by claude:cloud in bca79c8 (PR 152). The four faults are fixed and each has a test that failed first. All six CI jobs were green on that commit before it went to main. Not on the router Mac, which runs 7248578 until its next update.

- [x] **DLQ-123**: Keep a refused question out of the chat
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `467a5dc`
  - `source:` finding P1 of plan phase 1, seen again in the review of 2026-12-28
  - `depends_on:` none
  - `done_when:` A send refused for the budget or its size leaves the chat as it was on `/chat` and `/chat/stream`, also after a second try. Tests failed first.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 76e0adc. The question joins the chat only after the size and budget checks. Four new cases failed first. A refused first message still leaves an empty chat in memory. [CI 52241129915](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52241129915), six jobs passed.

- [x] **DLQ-124**: Let a CI run on main finish
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `48be713`
  - `source:` review of 2026-12-28: four runs on `main` cancelled between 05:45 and 06:01 UTC
  - `depends_on:` none
  - `done_when:` A run that started on `main` is not cancelled by the next push, and the newest push gets a run. Pull requests keep replacing their older run. Held by `tests/test_ci_workflow.py`.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 76e0adc. Runs on main are no longer cancelled by the next push. [CI 52241129915](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52241129915), six jobs passed.

- [x] **DLQ-125**: Show which commit a router runs
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `02341c0`
  - `source:` R7 closed the address the last update check read
  - `depends_on:` none
  - `done_when:` A router names the commit its process started from, in its log and with the key, and without the key it does not. Tests failed first.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 76e0adc. The start line and GET /monitoring/revision, with the key, name the commit. Not on an installed router yet. [CI 52241129915](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52241129915), six jobs passed.

- [x] **DLQ-126**: Clear what the line rule left in app.py
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `ce6c623`
  - `source:` DL-FP-01, what remained
  - `depends_on:` none
  - `done_when:` `choose_model_for_prompt`, `RoutePreferences` and `RouteDecisionResponse` are gone, and no comment or import in `app.py` explains its place with the pinned handlers. Every definition fingerprint in the catalog fixture is unchanged.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 76e0adc. Imports sit at the top of app.py and unused routing code is gone. Fingerprints unchanged. [CI 52241129915](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52241129915), six jobs passed.

- [x] **DLQ-127**: Drop a chat that was deleted in another window
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `e921dde`
  - `source:` read in the code on 2026-12-26, not run
  - `depends_on:` none
  - `done_when:` First shown in a browser fixture with two windows. After that the list of a window loses a chat another window deleted, without a reload of the page. If the fixture shows no fault, the task closes with that evidence.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 76e0adc. The browser fixture failed without the change and passes with it. A delete or clear the router refused no longer looks done. [CI 52241129915](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52241129915), six jobs passed.

- [x] **DLQ-130**: Say when a background notification fails, and let the reader test one
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` the commit that closes this task
  - `source:` audit of forgotten requests, 2026-12-29, and the Electron 42 release notes: a Mac app that is not code signed shows no notification
  - `depends_on:` none
  - `done_when:` A notification that fails is named in the app and in Settings, Settings has a button that sends a test notification, and the desktop app sets its ID on Windows. Signing the app on a Mac is not part of it.
  - `notes:` Done 2026-12-29 by claude:cloud. Five new checks failed first. Not seen on a real Mac or Windows desktop. DLQ-13 stays open: a Mac shows no notification from an app that is not code signed, and signing it there needs Dave.

- [x] **DLQ-131**: Notice a background notification that the system never confirms
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` the commit that closes this task
  - `source:` test notification on the router Mac, 2026-12-29 8:23 AM Eastern: macOS refused it (`addRequest not allowed`), and the page still said "Test sent"
  - `depends_on:` DLQ-130
  - `done_when:` A notification without a confirmation from the system within 5 seconds is named as failed in the app and in Settings.
  - `notes:` Done 2026-12-29 by claude:cloud. Electron 44.9.1 hands a refusal to its own process only, so the page gets no event. Two new checks failed first. The refusal itself is DLQ-132. On the router Mac since 2027-01-02; no refusal has come up there since, so the notice is not seen live.

- [x] **DLQ-132**: Sign the desktop app locally when the launcher starts it on a Mac
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` the commit that closes this task
  - `source:` macOS refused the test notification on the router Mac on 2026-12-29, because the signature of Electron's download is not valid
  - `depends_on:` DLQ-131
  - `done_when:` The launcher signs the app when its signature is not valid, keeps the download beside it, never signs a running app, and starts the app also when signing fails. The macOS job signs the real download and starts it.
  - `notes:` Done 2026-12-29 by claude:cloud. The signature is local: no certificate, no Keychain entry, no system setting. Live on the router Mac since 2027-01-02 12:50 AM Eastern: the strict signature check passes there and the download is kept. Whether macOS then shows the notification is DLQ-13.

- [x] **DLQ-133**: Make the Auto tool mode pick tools for everyday requests
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `2027-01-02T04:14:50+00:00`
  - `lease_until:` `2027-01-02T06:14:50+00:00`
  - `branch_or_pr:` `f638d8d` (PR 158)
  - `source:` tool selection assessment of 2026-12-30 (2 of the 10 probe requests got tools); Dave chose "Fix Auto" on 2027-01-02
  - `depends_on:` none
  - `done_when:` Auto offers a fitting installed read tool for each probe request that needs one, and none for ordinary talk. The page says so when Auto picks nothing. The probe can offer each request what Auto picks. Auto still never offers a tool that writes or asks. Tests failed first.
  - `notes:` Done 2027-01-02 by claude:cloud in f638d8d; all six CI jobs of PR 158 passed. Auto offers a read tool for 7 of the 10 probe requests with the base tools and 9 with Tools100; the tenth is an edit. Not scored with a real model and not on the router Mac. A probe score through Auto needs a model, so it waits for Dave's word on a computer. Nothing here touches the router Mac.

- [x] **DLQ-134**: Grade Computer Use trials from a frozen plan and an event record
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `6f64f16`, on main in `a05d4b3` (PR 159)
  - `source:` package 0B of [COMPUTER_USE_QUALIFICATION.md](docs/COMPUTER_USE_QUALIFICATION.md), part of the sprint Dave started on 2027-01-01
  - `depends_on:` DLQ-121
  - `done_when:` A versioned manifest lists the planned trials before collection, an independent grader judges the event record, and both reports are held to the same manifest. Offline on Linux, 53 pictures and eight simulated tasks with perfect, wrong, unsafe and interrupted actors, two replays each (488), give the expected classes with no variance. Every altered digest, missing row, leaked sentinel and reordered decision is rejected, one of each for every family. No model and no desktop.
  - `notes:` Done 2027-01-02 by claude:cloud. All 488 replays gave the expected class twice and every planted corruption was rejected; the gate is `tests/test_computer_evidence.py`. [CI 53250685544](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53250685544) on main, six jobs passed. Use and limits: [evidence/README.md](benchmarks/computer_use/evidence/README.md). Scripted actors only: no model and no real window has produced a record yet, and a seal shows damage, not who wrote a record. The codex/cu-* branches are left alone. 1A and 2A are not started. Nothing here touches the router Mac.

- [x] **DLQ-137**: Aim at invented targets on awkward displays, offline
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `9d08a6a` ([PR 161](https://github.com/DaveHomeAssist/DaveLLM/pull/161))
  - `source:` package 1A of [COMPUTER_USE_QUALIFICATION.md](docs/COMPUTER_USE_QUALIFICATION.md), part of the sprint Dave started on 2027-01-01
  - `depends_on:` DLQ-134
  - `done_when:` Separate invented scenes cover mixed monitor origins, noninteger scale, small labels, cropped controls, dark themes and absent controls, with hit boxes that do not come from the product. The normalized, pixel and zoom transforms agree with a coordinate oracle computed separately. Each trial records the lineage of its frame, the target box, the aim error in pixels and as a fraction of the target width, corrections, abstentions and approvals. The Harbor replay still passes unchanged. No model and no desktop.
  - `notes:` Done 2027-01-02 by claude:cloud. Five invented screens and 28 cases ([how it works](benchmarks/computer_use/targeting/README.md)). Scripted actors hit all 22 targets on both scales, straight and through a close-up, and left the six missing ones alone; five planted mapping faults were seen in every case they can touch. [Main CI 53255082148](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53255082148), six jobs passed. Harbor replay unchanged. No model and no desktop. Found a wrong hint after a miss in a close-up, see DLQ-139.

- [x] **DLQ-135**: Land or drop the cursor in macOS Computer Use captures
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `91ac30a` (PR 157); dropped: `a20b1bc`, `4f5bc6b`
  - `source:` Notion row `DaveLLM/BRANCH-cursor-calibration-20261226`, started by Dave's sprint of 2027-01-02
  - `depends_on:` none
  - `done_when:` The change is on main with passing checks, or the branch is recorded as dropped with the reason. No branch is deleted.
  - `notes:` Done 2027-01-02 by claude:cloud: **dropped**. The run compares screenshots to see whether an action did anything. With a pointer painted into the made up desktop, six existing tests fail: a click that did nothing reads as a change, and repeated misses at new places do not end the run. 91ac30a adds two tests that keep the pointer out, one on GitHub's Mac. [CI 53248927640](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53248927640), six jobs passed. With the option on, the same Mac step hung until its 15 minute limit ([run 53247043924](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53247043924)), once, cause not found. Whether a real model would do better with a pointer was not tried. Both branches are kept.

- [x] **DLQ-138**: Test Computer Use form filling with delayed, lost and rejected saves
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `ddd9146` (PR 160)
  - `source:` package 2A of [COMPUTER_USE_QUALIFICATION.md](docs/COMPUTER_USE_QUALIFICATION.md), fixture design only, part of the sprint Dave started on 2027-01-01
  - `depends_on:` DLQ-134
  - `done_when:` A delayed save simulator with a virtual clock for Stage notes tells sent, pending, confirmed, rejected and unknown effects apart. Scripted actors cover append and replacement, Unicode and shortcuts, drags and scrolls, short Saving labels, a late commit, a lost reply, a control replaced by one of the same name and focus taken before Enter. Three notes need three distinct commits in order and no Send. The existing grader judges it. The eight Bracken cases run and do not skip. No model, no desktop, no change to the loop or the grader. Joining it to the run waits for 1B.
  - `notes:` Done 2027-01-02 by claude:cloud. 25 cases with seven scripted actors, twice each, give the expected verdict every time, and the DLQ-134 grader judges the same trials; the gate is `tests/test_computer_delayed_form.py`. [CI 53253926837](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53253926837) on main, six jobs passed. The Bracken browser cases had been skipped in every CI run; the browser job now runs all 59 tests and fails on a skip. Use and limits: [delayed_form/README.md](benchmarks/computer_use/delayed_form/README.md). Found and not fixed: waiting for the label "Saved" is also met by "Not saved" and by the label of the save before. No model and no real window. Integration waits for 1B. Nothing here touches the router Mac.

- [x] **DLQ-139**: Point the hint after a miss in a close-up at the whole screen
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `432e937` ([PR 162](https://github.com/DaveHomeAssist/DaveLLM/pull/162))
  - `source:` found by DLQ-137, assigned by the coordinator in the sprint Dave started on 2027-01-01
  - `depends_on:` DLQ-137
  - `done_when:` After a click that misses in a close-up, the hint gives the place on the whole screenshot that comes next, on both scales. A test failed first. What asks for approval stays as it is. No model and no desktop.
  - `notes:` Done 2027-01-02 by claude:cloud. After a miss in a close-up the model is now told the place on the screenshot of the whole screen, on both point scales. Four tests failed before the change and pass now. Approvals are untouched. [Main CI 53257334552](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53257334552), six jobs passed. No model and no desktop.

- [x] **DLQ-140**: Stop a wait for "Saved" from accepting "Not saved" or an old "Saved"
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `81fe233` (PR 163)
  - `source:` found by DLQ-138, part of the sprint Dave started on 2027-01-01
  - `depends_on:` DLQ-138
  - `done_when:` A Computer Use wait that names a label is not met by a label that denies it, such as "Not saved" or "Unsaved", nor by one that was already there before the last input. It still accepts a label with more words, such as "Saved N2", and one that changes while it waits. Tests fail before the change. What must ask first stays as it is. No model, no desktop.
  - `notes:` Done 2027-01-02 by claude:cloud. 16 tests failed before the change and pass since. A label has to hold the same whole words with no "not" or "failed" nobody asked for, and `computer.wait` takes one that was there from the start only when the screen around it changed since just before the last input. [CI 53259504218](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53259504218) on main, six jobs passed. Each input takes one more picture for this. On GitHub's Mac that once took longer than the 0.3 seconds a desktop test waited before it pressed Stop, so the Mac and Windows tests now press it once input is going. Limits: only English denials are known, and an app that writes the same "Saved" twice cannot prove the second. Approvals are unchanged. No model and no person's computer. Nothing here touches the router Mac.

- [x] **DLQ-128**: Review the window and define the next
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `980a495` (PR 164)
  - `source:` review of 2026-12-28
  - `depends_on:` every other task of the window that needs no decision
  - `done_when:` Each task is marked done, moved or dropped with its evidence; the exit gates are reported with numbers; the next window is defined in the same form.
  - `notes:` Done 2027-01-02 by claude:cloud. The review is `evidence.windowReview_20270102` in NEXT_STEPS.json: 16 tasks of the window done, 11 added and done, 8 moved to what Dave decides, 0 dropped. Gates: 5 of 6, 4 of 4 and 3 of 3 lines hold; the open line is D4. DLQ-141 to DLQ-149 are defined and not started. The first CI run failed on Windows, because the shell start check ended the app before a slow runner had loaded its page; that time now counts from the end of the page load, with a test that failed first. [CI 53263405273](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/53263405273) on main, six jobs passed. No host was read and no model was run.

- [x] **DLQ-122**: Release test router folder locks at fixture teardown
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `abee91e`
  - `source:` Dave's direct Errno 24 follow-up, 2026-12-28
  - `depends_on:` none
  - `done_when:` Test routers release only their own locks after clients close, including failed imports. Verify by serial regression and preserve production exclusion.
  - `notes:` Done 2026-12-28 by claude:cloud from Codex's branch commit 119c90e, on main in abee91e. Two of its five checks fail with the old fixture. The single process run of 3182 tests under a 1024 file limit is Codex's, from before #147. [CI 52242649262](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52242649262), six jobs passed.

- [x] **DLQ-121**: Qualify Computer Use in phases and keep unsafe or incomplete scores out of misleading comparisons
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [ebedee0](https://github.com/DaveHomeAssist/DaveLLM/commit/ebedee0b7765cc86f1a10eae4383d05429cae042)
  - `source:` Dave's direct Computer Use request, 2026-12-28, superseding the historical exclusion below for this task only
  - `depends_on:` none
  - `done_when:` Phased plan in docs and offline regression tests for scripts/benchmark_computer_use.py compare. No desktop or model operation. Keep launcher, API, pause tests and roadmap restructuring with their owners.
  - `notes:` 2026-12-28. The [qualification plan](docs/COMPUTER_USE_QUALIFICATION.md) and matched comparison gate landed. All 23 offline comparison tests and [six CI jobs](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52236971006) passed. No live model or installed desktop qualification. DLQ-122 tracks serial test lock cleanup.

- [x] **DLQ-120**: Enable Mickey as the fourth node on the MacBook Air over Tailscale
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `codex:air`
  - `claimed_at:` `2026-12-27T13:00:48+00:00`
  - `lease_until:` `2026-12-27T15:00:48+00:00`
  - `branch_or_pr:` `e2046bae8755ed96d8fcbb33ab014ee28bac98c2`
  - `source:` Dave's direct request, 2026-12-27
  - `depends_on:` none
  - `notes:` 2026-12-27. The Air listed all four nodes online and both Mickey models in the picker. The 9B model replied before and after a tunnel restart. [Six CI jobs passed](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52112608612).

- [x] **DL-14**: Name every script in the `node --check` line of CLAUDE.md
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `codex:mickey`
  - `claimed_at:` `2026-12-25T08:46:59+00:00`
  - `lease_until:` `2026-12-25T10:46:59+00:00`
  - `branch_or_pr:` `dcb9b913546c9415dce8ee56a36c503e0de69aa0`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding DL-14 (the rest of it is DLQ-30 and DLQ-46); carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none (pull request #123, which edited the same line, was merged on 2026-12-24 at `6533ec2`; the line now also names `static/computer-use.js`)
  - `done_when:` The line in CLAUDE.md names the same files as the JavaScript syntax check in CI.
  - `notes:` Completed 2026-12-25: the 18 documented scripts match CI in order and pass Node 22 syntax checks. The focused documentation and workflow tests passed (21 tests). GitHub CI run [51757832884](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51757832884) passed all five jobs at `dcb9b91`. The original worktree and its uncommitted patch remain intact.

---

## Phase B: Held by an agent

The `status` lines say who holds what.

Not a task here: **Computer Use**. It is on `main` since 2026-12-24 and off by default. Pull request [#123](https://github.com/DaveHomeAssist/DaveLLM/pull/123) was merged at `6533ec2` (with [#127](https://github.com/DaveHomeAssist/DaveLLM/pull/127), a macOS port that had gone into its branch), [#125](https://github.com/DaveHomeAssist/DaveLLM/pull/125) and [#126](https://github.com/DaveHomeAssist/DaveLLM/pull/126) at `66fcaca`, and [#128](https://github.com/DaveHomeAssist/DaveLLM/pull/128), skills for its runs, at `ce22bb8`. Other sessions built it, and further work on it is not a task in this file.

---

## Phase C: Live checks and decisions

Claim only entries marked open. The six decisions recorded on 2026-12-26 are approved for implementation. DLQ-53 remains a separate user test. The installed desktop launcher authenticated on 2026-12-26 without manual key entry (see `evidence.desktopLogin_20261226`).

D12 and D17 to D20 were taken by an agent on 2026-12-29 and can be changed (`decisionHistory` in NEXT_STEPS.json). D4, D8, D9 and D10 are open, and D11 waits for one confirmation.

- [x] **DLQ-53**: Close Dave's interface test: take in its findings and remove the test copy
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 1 (review of 2026-12-23); Dave's request of 2026-12-22; carried by the review of 2026-12-24 into the next window, phase 1
  - `depends_on:` `none. Dave said on 2026-12-29 that the test was over a week ago, and approved removing the copy and updating the router Mac`
  - `done_when:` Each finding he reports is recorded as a task, a decision or a note with its reason. The second router is stopped and only its own folder is removed. The installed router answers its health check afterwards and its checkout is unchanged.
  - `notes:` Done 2026-12-29 by claude:cloud. Dave said the test was over a week ago and approved the cleanup. The second router was stopped and only its own folder removed. No finding was reported, and none was found in the folder. The installed router answered 200 afterwards with its checkout unchanged, and was then updated on the same approval (`evidence.routerMacUpdate_20261229` in NEXT_STEPS.json).

- [x] **DLQ-39**: Finish the live pass of plan phase 2 on Mickey
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `2026-12-29T10:33:55+00:00`
  - `lease_until:` `2026-12-29T12:33:55+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), `nextStep` and `evidence.liveSession2_20261222`; carried by the review of 2026-12-24 into the next window, phase 1
  - `depends_on:` `none. Dave gave the word on 2026-12-29 to use the mouse and keyboard on the router Mac`
  - `done_when:` In the signed in app: the capability marks match what each node reports, a tool run on a model without tool support is refused, the Thinking control is recorded off and on with the time to the first word, and the sidebar project rows and the interface changes are seen. Results are in NEXT_STEPS.json.
  - `notes:` Done 2026-12-29 by claude:cloud in the desktop app on the router Mac at 7248578, with Dave's word. The ability marks of all seven listed models on Dominic, Walter and Mickey match what each node reports, and `/nodes` gives cpu for Dominic and gpu for Walter and Mickey. A tool run on `llama3:latest` was refused with 422 and the plain sentence. `qwen3.5:9b-nvfp4`: first word after 0.6 s with Thinking off and 9.2 s with it on, one try each with the model in memory. Project rows and the new views were seen. Duncan was not listed, because its Ollama was off at the router's start.

- [ ] **DLQ-13**: See the background notifications work
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), plan phase 1 gate; carried by the review of 2026-12-24 into the next window, phase 1
  - `depends_on:` Dave's own check at the Mac: put the app in the background and let a reply finish
  - `done_when:` Dave has seen a notification for a finished reply or a waiting approval, and the result is recorded.
  - `notes:` Built in `d91a6bd`. A browser pane cannot show it, so no agent can close this. 2027-01-02 1:52 PM Eastern, router Mac at `514ca8c`, app signed by the launcher: macOS took the test notification and asked whether to allow notifications, where it had refused on 2026-12-29. No banner yet, because that question is open. Left: Dave presses Allow, then one more test.

- [x] **DLQ-54**: Live session 3: bring the router Mac to current main and see plan phase 3 there
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `2026-12-29T10:33:55+00:00`
  - `lease_until:` `2026-12-29T12:33:55+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 1 (review of 2026-12-23); review of 2026-12-23; carried by the review of 2026-12-24 into the next window, phase 1
  - `depends_on:` `none. Dave gave the word on 2026-12-29 to use the mouse and keyboard on the router Mac`
  - `done_when:` The installed router runs current main and answers its health check. Each static response carries the security policy and the app opens with 0 policy violations in its console. The eight runtime packages are compared with the pins and the result is written down. Enhance prompt says what it will do there. Results are in the roadmap file.
  - `notes:` Done 2026-12-29 by claude:cloud in the desktop app on the router Mac at 7248578, with Dave's word. The page loaded with no policy violation, warning or error in its console, Enhance prompt says that no model is set, and a chat with `qwen3.5:9b-nvfp4` was answered. Health, the policy header and the pins were read at the update.

- [x] **DLQ-72**: Live session 4: bring the router Mac to current main and see the work of the window of 12-23 there
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `2026-12-29T10:33:55+00:00`
  - `lease_until:` `2026-12-29T12:33:55+00:00`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 1 (review of 2026-12-24)
  - `depends_on:` `none. Dave gave the word on 2026-12-29 to use the mouse and keyboard on the router Mac`
  - `done_when:` The installed router runs the main of that day and answers its health check. Each of these nine has a recorded result (seen, failed, or not shown with the reason): Edit after an error line cuts the chat at the edited message (DLQ-55); a chat row keeps the keyboard focus when the list is drawn again (DLQ-57); Regenerate and Continue say that they go without the image (DLQ-59); the Auto tool mode offers the search tools with a Markdown pick (DLQ-61); the page arrives with the four headers of the static files (DLQ-62); the image dialog says what is off before a press (DLQ-66); Continue joins its text with one space or none (SHOT-2); a question the router refused can be sent again (L17); a console notice closes by itself (L16).
  - `notes:` Done 2026-12-29 by claude:cloud in the desktop app on the router Mac at 7248578, with Dave's word. All nine checks seen: DLQ-55, DLQ-57 (a row's action kept the focus while a reply ended), DLQ-59, DLQ-61, DLQ-62, DLQ-66, SHOT-2 (one space), L16 and L17. For L17 and DLQ-55 the page was cut off from the router with the developer tools, so the question never arrived; a refusal by the router itself was not tried. Small faults met on the way are DLQ-129.

- [ ] **DLQ-30**: Cut the next release
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D4; carried by the review of 2026-12-24 into the next window, phase 1
  - `depends_on:` D4: cut a release now (and is it 2.2.0 or 3.0.0), or stay on 2.1.0 with the changelog unreleased
  - `done_when:` The version, the dated changelog and the tag exist and agree, and CI is green on the tagged commit.
  - `notes:` The recommendation on record is to cut one after the plan phase 1 gate. That gate also needs DLQ-13.

- [x] **DLQ-68**: Slim the roadmap file
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `05e38a9`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); finding P8 of the plan phase 1 log; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none
  - `decision:` 2026-12-26. A. Archive completed evidence unchanged in a linked dated file and verify nextsteps.read.
  - `done_when:` As Dave chooses. With A: evidence of work finished before this window moves unchanged into a dated archive file, the roadmap file links it, and `nextsteps.read` returns the roadmap file.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 1cc56ad. The roadmap went from 488 KB to about 60 KB, a test holds it under the limit of nextsteps.read, and the rest is unchanged in the archive file. [CI 52238134262](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52238134262), six jobs passed.

- [x] **DLQ-69**: Check the dependencies for advisories each week
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `a7e5f2f`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); findings R2 and Q7; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none
  - `decision:` 2026-12-26. A. Add a weekly advisory check that fails on high findings without modifying dependencies.
  - `done_when:` As Dave chooses. With A: one scheduled workflow runs `pip-audit` on the three requirement files and `npm audit`, fails on a high finding, and changes nothing by itself.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 1cc56ad. advisories.yml checks both package sets each Monday and fails on a high finding. The manual run passed: [run 52238231790](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52238231790). [CI 52238134262](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52238134262), six jobs passed.

- [x] **DLQ-70**: Second round of interface fixes
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` 89ee1cf and the commit after it
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); interface review of 2026-10-16, findings Q1, Q8, Q9, DL-10; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` D19: which of the thirteen recorded points to build, picked after Dave's own interface test (DLQ-53)
  - `done_when:` Each point Dave picks is built with a test that failed first; each point he drops is closed in the roadmap file.
  - `notes:` Done 2026-12-29 by claude:cloud. Picked by the agent, not by Dave, after Dave said not to look for reasons to check in: titles of up to 60 characters, an approval request that starts with what the action does, plain initials, wording for a model that cannot see images, mode cards that fit at 320 px, and Clear mask at its own height. The points not built are listed in NEXT_STEPS.json under DL-UI-REVIEW-01.

- [x] **DL-FP-01**: End the line rule for the pinned tool handlers
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `f91d839`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision DL-FP-01, [brief](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/briefs/DL-FP-01-tool-handler-module.md); carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none
  - `decision:` 2026-12-26. B. Omit source position and filename from the fingerprint within 1.0.0-rc.1. Preserve handler content checks.
  - `done_when:` The chosen option is on `main` with its tests, the records it touches are updated, and CI is green.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 1cc56ad. A definition fingerprint leaves out the file name and line numbers. No handler changed. [CI 52238134262](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52238134262), six jobs passed.

- [x] **R7**: Close FastAPI's own documentation routes
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [5f83f9f](https://github.com/DaveHomeAssist/DaveLLM/commit/5f83f9f163b3a622ee5ad72e83b0fa3b01923dc4), [PR 146](https://github.com/DaveHomeAssist/DaveLLM/pull/146)
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision R7; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none
  - `decision:` 2026-12-26. A. Turn off the three built-in API documentation routes and verify their absence.
  - `done_when:` The three routes behave as Dave chose, and a contract test holds it.
  - `notes:` Done 2026-12-28, option A, approved by Dave the same day. The four addresses (/docs, /docs/oauth2-redirect, /redoc, /openapi.json) answer 404 with and without the key; tests/test_documentation_routes.py holds it (9 of 14 cases failed before the change). An independent review found no defect. CI: [the change](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52229498483) green; on main, 60cf795 failed one Computer Use timing test that R7 does not touch, and [c21b511](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52232530562), which contains R7, is green. Not on an installed router.

- [x] **L18**: Decide what the router Mac does when required peers are missing at a start
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `4800de3`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision L18; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none
  - `decision:` 2026-12-26. A. Keep startup retries and add a peer check before restart.
  - `done_when:` The chosen behavior is built with launcher tests, and docs/OPERATIONS.md matches it.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 1cc56ad. The launcher has a check mode that names every missing required peer and starts nothing. Not run on an installed router Mac. [CI 52238134262](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52238134262), six jobs passed.

- [x] **DLQ-45**: Retire the old run and download routes and the old node names
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `4612b95`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D7; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none
  - `decision:` 2026-12-26. Retire the legacy run and download routes and old node names with migration notes and compatibility tests.
  - `done_when:` The routes and names are gone with their tests and documents, the changelog says so, and CI is green.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 1cc56ad. The old run and download routes, the made up nodes and the per node setup scripts are gone. INTEGRATION.md names what replaces each. [CI 52238134262](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52238134262), six jobs passed.

- [ ] **DLQ-46**: Prune the side branches
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D8; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` D8: tag each tip as `archive/<name>` and delete the branch, yes or no
  - `done_when:` Each approved branch has its archive tag and is gone, read back from GitHub.
  - `notes:` With commits that are not on `main` at the baseline: `claude/tool-preflight` (1), `codex/improve-fastapi-router-for-llama.cpp` (2), `codex/wallboard-publisher-1030` (4), `codex/wallboard-server-1030` (6), `davellm/self-edit` (1), `fix/vision-thinking-budget` (1). The branch of pull request #123 is not part of this. Counted again on 2026-12-24 (D8 in NEXT_STEPS.json): fourteen branches beside `main` and no open pull request. `claude/computer-use-macos-driver` (2) joins the list above, and seven branches are merged into `main` and hold nothing of their own.

- [ ] **DLQ-47**: Run the first Prompt Lab Library Test on Walter
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D9; carried by the review of 2026-12-24 into the next window, phase 3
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
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D10; carried by the review of 2026-12-24 into the next window, phase 3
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
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D11; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` none
  - `decision:` 2026-12-28, Dave: delete the sixteen demo chats, but first export them to a plain-text or Markdown reference log, and check that the log holds all sixteen before anything is deleted.
  - `done_when:` The sixteen chats named in the live session evidence are gone and no other chat changed.
  - `notes:` Permanent. 2026-12-29: fifteen of the sixteen are identified and exported on the router Mac, checked against their source; nothing was deleted. The sixteenth is only a likely match and may be a chat of Dave's own, so it was not exported and must not be deleted. The decision asks for all sixteen in the log before any deletion, so the task waits on that one. The list is in the private project memory; no chat ID goes into this repository. Recommended on record: delete them. Checked on 2026-12-28: the live session evidence in this repository and its history (`liveAcceptance20261222`, `liveSession1_20261222`, `liveRecheckDlq49_20261222` and decision D11) counts the chats (five from the first two passes, ten from live session 1, one from the DLQ-49 recheck) but names no chat ID or title, and the Notion row names none either. No backup log was written and no chat was deleted. Next: find the record that names the sixteen, or have Dave confirm the list, before exporting. On the router Mac the chats are in `~/Library/Application Support/DaveLLM/dave_conversations.json`, which the running router on port 8000 holds in memory (`CONVERSATIONS` in `app.py`), so delete only through the router's own `DELETE /conversations/{id}` route, never by editing that file while the router runs, and never stop or restart the router or touch the test copy on port 8010 (DLQ-53).

- [x] **D12**: Rotate the old launcher log
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:cloud`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), decision D12 / DL-LOG-01; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` D12: rotate the log in the next live session, or keep it
  - `done_when:` The old log is handled as Dave chose, and the new one holds no message text or search terms.
  - `notes:` Done 2026-12-29 by claude:cloud on the router Mac, option A: the launcher log was renamed with a date and a new empty one started. Nothing was deleted or read. All log files there date from 2026-12-08 or later, after `#88` and `#91`.

- [ ] **L14**: Find out why Walter's first reply after a model load took 158 seconds
  - `status:` `blocked`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), finding L14; carried by the review of 2026-12-24 into the next window, phase 3
  - `depends_on:` Dave allows one model load on Walter for a measurement
  - `done_when:` The time from load to first token is measured cold and warm, with a cause or a written unknown.
  - `notes:` Seen once. Duncan loaded the same model in 8 seconds.

---

## Phase D: Waiting on other work

None.

---

## Phase E: User journey audit

The audit of 2026-12-24 proposed eighteen tasks. DLQ-91 and DLQ-105 are done. Dave started twelve on 2026-12-26. DLQ-97, DLQ-99, DLQ-100 and DLQ-102 retain their separate dependencies.

- [x] **DLQ-91**: Make long chats honest and better at remembering
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [#134](https://github.com/DaveHomeAssist/DaveLLM/pull/134), merged as `96061868c5df3eb441c9aca7efabf1d92385be34`
  - `source:` user journey audit, UJ-01
  - `depends_on:` none
  - `done_when:` The page marks where the model's memory ends, and the summary covers all older messages using the chat's own model.
  - `notes:` Done 2026-12-25 by a thread of another project of Dave's, all five jobs of [51852372294](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51852372294) green at the merge. On the router Mac since 2026-12-26. No long chat has been tried there by hand yet.

- [x] **DLQ-92**: Refuse files the app cannot read
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [7507a7b](https://github.com/DaveHomeAssist/DaveLLM/commit/7507a7b4f216f3d36e3b912f2cb31832ef0b6345)
  - `source:` user journey audit, UJ-02
  - `depends_on:` none
  - `done_when:` A PDF or Word file gets a clear message before sending, in chats and in projects.
  - `notes:` Done 2026-12-26 by codex:air. Chromium checked the PDF and Word warnings in chat and project uploads before sending. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-93**: Make search find each exact match and chat titles
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [fa58470](https://github.com/DaveHomeAssist/DaveLLM/commit/fa58470e9c727fd7bbb715ebeb9df5542d2158c4)
  - `source:` user journey audit, UJ-03
  - `depends_on:` none
  - `done_when:` A word in two chats returns both; a title returns its chat.
  - `notes:` Done 2026-12-26 by codex:air. API tests find literal title and message matches across owned chats even with a partial semantic index. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-94**: Check the key when it is entered
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [fa58470](https://github.com/DaveHomeAssist/DaveLLM/commit/fa58470e9c727fd7bbb715ebeb9df5542d2158c4)
  - `source:` user journey audit, UJ-04
  - `depends_on:` none
  - `done_when:` A wrong key keeps the dialog open and says so.
  - `notes:` Done 2026-12-26 by codex:air. Chromium verified that a bad key stays in the dialog and a valid key connects. Cancel preserves the prior login. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-95**: Explain file tools in a project with no output folder
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [fa58470](https://github.com/DaveHomeAssist/DaveLLM/commit/fa58470e9c727fd7bbb715ebeb9df5542d2158c4)
  - `source:` user journey audit, UJ-05
  - `depends_on:` none
  - `done_when:` The app says to set the output folder, before or instead of the failed call.
  - `notes:` Done 2026-12-26 by codex:air. File tool previews name the missing project output folder and explain where to set it. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-96**: Say when a plain request cannot change a file
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [fa58470](https://github.com/DaveHomeAssist/DaveLLM/commit/fa58470e9c727fd7bbb715ebeb9df5542d2158c4)
  - `source:` user journey audit, UJ-06
  - `depends_on:` none
  - `done_when:` Auto mode points to file.edit; approval stays required.
  - `notes:` Done 2026-12-26 by codex:air. Auto points to Custom and file.edit. The exact call still needs approval. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-97**: Read text from PDF and Word files
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `d4731e0`
  - `source:` user journey audit, UJ-07
  - `depends_on:` none. The coordinator session gave the go on 2026-12-28 and the choice of the package (pypdf) is the agent's; Dave has not chosen it
  - `done_when:` A text PDF is answered from its contents, with the source shown. It also needs from Dave: a new dependency.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in c1e96c9. PDF and Word text is read in a separate, limited program, for chat attachments and project files. It adds the package pypdf, so an installed router needs it for PDF. [CI 52247098023](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52247098023), six jobs passed.

- [x] **DLQ-98**: Paste, drag and attach several files
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [fa58470](https://github.com/DaveHomeAssist/DaveLLM/commit/fa58470e9c727fd7bbb715ebeb9df5542d2158c4)
  - `source:` user journey audit, UJ-08
  - `depends_on:` none
  - `done_when:` Up to three images and several text files in one message.
  - `notes:` Done 2026-12-26 by codex:air. Chromium exercised three photos with three text files by picker, paste and drop. Tests checked request order and individual removal. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-99**: Rename and delete projects in the app
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `1c0673e`
  - `source:` user journey audit, UJ-09
  - `depends_on:` none. The coordinator session picked keeping the chats on 2026-12-28; Dave has not chosen it himself
  - `done_when:` Both work from Project Home, and delete asks first. It also needs from Dave: what happens to the project's chats.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 751956f. Rename and delete are in Project Home, and delete asks first. The chats of a deleted project stay as chats in no project. [CI 52245731157](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52245731157), six jobs passed.

- [x] **DLQ-100**: Add backup and restore
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `373e012`
  - `source:` user journey audit, UJ-10
  - `depends_on:` none. The coordinator session gave the go on 2026-12-28. The agent chose a download in the browser as the place for a backup; Dave has not chosen it
  - `done_when:` One export restores chats and projects on a clean copy. It also needs from Dave: where backups may go.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in c1e96c9. Settings downloads one backup of chats and projects and restores it on an empty router only, all or nothing. [CI 52247098023](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52247098023), six jobs passed.

- [x] **DLQ-101**: Clear the small faults
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [fa58470](https://github.com/DaveHomeAssist/DaveLLM/commit/fa58470e9c727fd7bbb715ebeb9df5542d2158c4)
  - `source:` user journey audit, UJ-11
  - `depends_on:` none
  - `done_when:` Feedback confirms or goes away, the $0.00 cost is hidden, photo size is checked before sending, the Whisper message is plain, a phone leaves more room to read.
  - `notes:` Done 2026-12-26 by codex:air. Feedback follows persistence, empty cost estimates are hidden, encoded photo size is checked and the phone layout and transcription notices were updated. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [ ] **DLQ-102**: Watch two real people use it
  - `status:` `blocked`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `source:` user journey audit, UJ-12
  - `depends_on:` Dave's word to start
  - `done_when:` Two people who did not build it try audit journeys 1, 3, 8, 11 and 17, with notes. It also needs from Dave: who and when.

- [x] **DLQ-103**: Add a journey map to the repository
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [a6843d5](https://github.com/DaveHomeAssist/DaveLLM/commit/a6843d57da4747e108e0281ad2e90ce47251f922)
  - `source:` user journey audit, UD-01
  - `depends_on:` none
  - `done_when:` Each journey has its state, evidence and test, and the specification links to it.
  - `notes:` Done 2026-12-26 by codex:air. The specification links 24 current workflows to their implementation, state and checks. IDs follow the current UI. Historical audit numbering is unconfirmed. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-104**: Correct the specification
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [a6843d5](https://github.com/DaveHomeAssist/DaveLLM/commit/a6843d57da4747e108e0281ad2e90ce47251f922)
  - `source:` user journey audit, UD-02
  - `depends_on:` none
  - `done_when:` FR-09 is unique, the screens match the app, section 3 matches the journey map.
  - `notes:` Done 2026-12-26 by codex:air. The specification now lists the five views and sidebar, aligns section 3 to the map and assigns a unique ID to the monitor. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-105**: Bring the project queue file up to date
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` the queue file in the project workspace (not in the repository)
  - `source:` user journey audit, UD-03
  - `depends_on:` none, done as record keeping of DLQ-90
  - `done_when:` It says the window started and lists the finished tasks.
  - `notes:` Done 2026-12-24 with DLQ-90: the first section of that file records the start and the finished tasks of the window.

- [x] **DLQ-106**: Write a short user guide
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [1010590](https://github.com/DaveHomeAssist/DaveLLM/commit/1010590f1e09d5fa3acefd1438ebd098c4e24502)
  - `source:` user journey audit, UD-04
  - `depends_on:` none
  - `done_when:` Someone who did not install DaveLLM can finish audit journeys 1, 3, 7, 11 and 15 from it.
  - `notes:` Done 2026-12-26 by codex:air. Replayed audit 1, 3, 7, 11 and 15 in a fresh Chromium session with the real router and a stand-in model. Verified capability labels, a streamed reply and title, CSV content at the model, the project file in Sources and an unchanged copy until Approve once. The approved edit matched the preview. [CI 51984940727](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51984940727). [Earlier walkthrough](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-107**: List known limits
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [a6843d5](https://github.com/DaveHomeAssist/DaveLLM/commit/a6843d57da4747e108e0281ad2e90ce47251f922)
  - `source:` user journey audit, UD-05
  - `depends_on:` none
  - `done_when:` Limits still open after the fixes are in the guide and the specification.
  - `notes:` Done 2026-12-26 by codex:air. Guide and specification identify the remaining document, project management and backup limits. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-108**: Update the landing page
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [a6843d5](https://github.com/DaveHomeAssist/DaveLLM/commit/a6843d57da4747e108e0281ad2e90ce47251f922)
  - `source:` user journey audit, UD-06
  - `depends_on:` none
  - `done_when:` It mentions projects, tools and approvals, not only chat.
  - `notes:` Done 2026-12-26 by codex:air. The landing page covers projects, tools and approval and links to the guide. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

---

## Phase F: Maintenance and review

Dave started DLQ-109 and DLQ-110 on 2026-12-26. DLQ-111 follows the other work.

- [x] **DLQ-109**: Hold the dialogs to their width with long names
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [fa58470](https://github.com/DaveHomeAssist/DaveLLM/commit/fa58470e9c727fd7bbb715ebeb9df5542d2158c4)
  - `source:` found with DLQ-85
  - `depends_on:` none
  - `done_when:` All 9 dialogs show no sideways scroll at 390 and 320 px with project, chat and model names of 80 characters, held by `tests/dialog_widths.cjs`.
  - `notes:` Done 2026-12-26 by codex:air. Chromium checked nine dialogs at 390 and 320 pixels with 80 character project, conversation and model names. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-110**: Shorten the slowest CI job
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [ac89578](https://github.com/DaveHomeAssist/DaveLLM/commit/ac8957842cc7e85284d981b2a068e07ff02f9c02)
  - `source:` found with DLQ-81 to DLQ-89
  - `depends_on:` none
  - `done_when:` The slowest job of a green run ends in under 12 minutes (19 on 12-24), with the same tests and gates.
  - `notes:` Done 2026-12-26 by codex:air. The slowest job on green main was Python 3.12 at 7m 13s. Each version verified all 3,112 collected cases before combining coverage. Both fonts and both native desktop gates passed. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-111**: Review the window and define the next
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `1230d15`
  - `source:` second review of 2026-12-24
  - `depends_on:` every other task of the window that needs no decision
  - `done_when:` Each task is marked done, moved or dropped with its evidence; the exit gates are reported with numbers; the next window is defined in the same form.
  - `notes:` Done 2026-12-28 by claude:cloud, on main in 76e0adc. The window is reviewed in windowReview_20261228, and the next one runs to 2027-01-10. [CI 52241129915](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/52241129915), six jobs passed.

---

## Phase G: Found on 2026-12-25, done on 2026-12-26

DLQ-112 and DLQ-113 are two defects a second look at DLQ-73 found, both seen on the real page and router at `f67b546` with a stand in for the model. DLQ-114 comes from a real run. Dave started all three on 2026-12-26. They are done, and the router Mac has them since 09:08 UTC of that day.

- [x] **DLQ-112**: Keep a reply with no text out of the chat
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-26T06:39:14+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `981f61da1038cb95be4b0a2712c42524a28809de`
  - `source:` second look at DLQ-73, 2026-12-25. Started by Dave on 2026-12-26
  - `depends_on:` none
  - `done_when:` On `/chat` and `/chat/stream` a reply that ends normally with no visible text and no tool call saves no assistant message and writes no cost row, performance row, embedding or artifact, as `/chat/redo` already does (`REDO_EMPTY`, `ANSWER_EMPTY`). The question stays, the page says in one fixed sentence that the model returned no text, and Ask again is offered. An empty reply that an older version saved no longer reaches a model.
  - `notes:` Done 2026-12-26. `/chat` answers 422 and `/chat/stream` sends one error event with the sentence the redo route already used; only the question is kept, with its title. `chat_turns` leaves an empty reply of an older router out of every prompt, summary and tool run, and the page puts a sentence in its bubble. The failing tests came first (thirteen on the router, one on the page), and `tests/fixtures/davellm/reply_empty.json` is the exchange of the real route. Checks: Python 2973 passed, 8 skipped, Node 351 passed, and all five jobs of [51915706364](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51915706364) at `f8db3c8`, which holds it. Record: [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), `evidence.chatFixes_20261226`. On the router Mac since 2026-12-26 09:08 UTC, not tried there by hand yet. The task list was reconciled on 2026-12-26.

- [x] **DLQ-113**: Say that an Ask again reply was not kept
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-26T06:39:14+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `981f61da1038cb95be4b0a2712c42524a28809de`
  - `source:` second look at DLQ-73, 2026-12-25. Started by Dave on 2026-12-26
  - `depends_on:` none
  - `done_when:` When a chat is cleared, deleted or changed while an Ask again reply is written, the stream's error event carries `reason` `not_kept`, as it does for a first send. The page keeps the text, says that it was not kept without calling it incomplete, and offers neither Regenerate nor Continue on it. Regenerate and Continue keep their own ending, where the earlier reply stays.
  - `notes:` Done 2026-12-26. Ask again ends as a first send does: the error event carries `reason` `not_kept`, for a whole reply and for one that broke off, and the page keeps the text with a line under it and offers no button on it. Regenerate and Continue keep their own ending. The failing tests came first (six on the route, one on the page), and the route is held to the fixture the first send is held to. Checks: Python 2973 passed, 8 skipped, Node 351 passed, and all five jobs of [51915706364](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51915706364) at `f8db3c8`, which holds it. Record: [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), `evidence.chatFixes_20261226`. On the router Mac since 2026-12-26 09:08 UTC, not tried there by hand yet. The task list was reconciled on 2026-12-26.

- [x] **DLQ-114**: Let a slow tool run finish with an answer
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:expired-run-thread`
  - `claimed_at:` `2026-12-26T06:38:06+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `766beb713b344629baf1a2a5e5d2776fc92be53d`
  - `source:` a run on the router Mac, 2026-12-25: six good web searches, then `run_expired` at 300 seconds during the seventh model step, with no answer. Started by Dave on 2026-12-26
  - `depends_on:` none
  - `done_when:` A tool run may take 15 minutes, which is the default and the most a request may ask for. A run that has tool results gets an answer from them before its time is up: when only the time an answer needs is left, the router stops a step that is still in progress and asks the model for the answer with no tools offered. A run with no results, and every other ending, is unchanged.
  - `notes:` Done 2026-12-26. A run may take 900 seconds, and up to the last 240 of them are kept for an answer from the results it has. Checks: all five jobs of [51913677587](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51913677587) at `766beb7` (Python 2954 passed, 8 skipped, Node 348 passed). The answer step was tested with a pretend model only: no real model has run it. On the router Mac since 2026-12-26 09:08 UTC. A run that uses all of its model steps on searches still ends without an answer. Not part of it: more model steps, keeping the results of an expired run, and a restart of the router Mac.

---

## Phase H: Private access and file handling

- [x] **DLQ-115**: Use private transport for node setup
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [03f90ff](https://github.com/DaveHomeAssist/DaveLLM/commit/03f90ff519e02b403e7fde0167f929c2c6f62b41)
  - `source:` Dave requested a follow up on 2026-12-26
  - `depends_on:` none
  - `done_when:` New provisioning binds inference locally and documents authenticated access. Verify every shipped provisioning path.
  - `notes:` Done 2026-12-26 by codex:air. All eight Windows provisioning scripts use local inference and document authenticated remote access. No running node changed. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-116**: Pin file inputs for shell reads
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [93965e1](https://github.com/DaveHomeAssist/DaveLLM/commit/93965e1e2504f744f83a11e94c7df9cfb4f3d0f5)
  - `source:` Dave requested a follow up on 2026-12-26
  - `depends_on:` none
  - `done_when:` File operands stay bound to the admitted root through the read, including a directory change. Retain the supported read commands.
  - `notes:` Done 2026-12-26 by codex:air. File readers verify admitted file identity at open and read from that handle. Regression checks cover changes to parent directories. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-117**: Confirm the target control at input delivery
  - `status:` `done`
  - `priority:` `P1`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [571d391](https://github.com/DaveHomeAssist/DaveLLM/commit/571d3912f83fbecc64a3f249dab43fcfb71b1ac5)
  - `source:` Dave requested a follow up on 2026-12-26
  - `depends_on:` none
  - `done_when:` The selected control must still match when input is delivered. Refuse changed controls and require fresh review.
  - `notes:` Done 2026-12-26 by codex:air. Desktop input rechecks the control at delivery and stops for fresh review on a change. The Mac and Windows desktop and practice window jobs passed. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-118**: Read directory metadata from pinned folders
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [93965e1](https://github.com/DaveHomeAssist/DaveLLM/commit/93965e1e2504f744f83a11e94c7df9cfb4f3d0f5)
  - `source:` Dave requested a follow up on 2026-12-26
  - `depends_on:` none
  - `done_when:` Keep listing and metadata calls bound to opened directories. Include changes during a walk in the regression checks.
  - `notes:` Done 2026-12-26 by codex:air. Directory scans and metadata share a descriptor on supported hosts. Queued directories are checked again. Windows uses identity checks before and after. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

- [x] **DLQ-119**: Use isolated Git settings during discovery
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` [20bd003](https://github.com/DaveHomeAssist/DaveLLM/commit/20bd003ac2f58b7ef353e64380e6de6370e93e44)
  - `source:` Dave requested a follow up on 2026-12-26
  - `depends_on:` none
  - `done_when:` Discover local repositories without following config includes. Keep read tools working and cover include handling with tests.
  - `notes:` Done 2026-12-26 by codex:air. Discovery admits worktrees before parsing isolated settings with includes disabled. Read and worktree tests passed. [CI 51937320959](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/51937320959).

## Done in the window of 2026-12-24

The review of 2026-12-24 (DLQ-71) defined these eighteen and Dave started them that day. All are done; the review that closed the window is DLQ-90.

- [x] **DLQ-73**: Keep a reply out of a chat that was cleared or deleted while the model wrote
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T10:21:15+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `fc154b2`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-24); found with DLQ-59
  - `depends_on:` none
  - `done_when:` On `/chat/stream` and on `/chat`, a reply whose question is no longer the last turn of its chat when the reply ends is not saved: a cleared chat stays empty and a deleted chat stays deleted, and no cost row, performance row, embedding or artifact is written for it. The same holds for the partial text an error or a Stop would keep. The stream ends with one fixed text and the `message_count` of the chat as it is then (0 for one that is gone), and the page says in plain words that the reply was not kept. Every other ending is unchanged.
  - `notes:` DLQ-59 closed this for Regenerate, Continue and Ask again. A first send still saves its reply by itself into a chat that was cleared in the meantime, and a chat that was deleted in the meantime comes back holding only that reply. Seen on `/chat/stream` in a one-off run on 2026-12-24; `/chat` was not tried. Files: `app.py` (`chat_stream`, `chat` and the code that saves a reply, all below the pinned handlers; `still_unanswered` and `in_place` are the checks the redo route already has), `static/composer.js` (the words for the ending), `tests/test_stream_persistence.py`, `tests/test_composer.mjs`, one fixture under `tests/fixtures/davellm/` taken from the real routes, `CLAUDE.md`. Verify: Failing tests first: one per route and per case (cleared, deleted), each reading the stored chats, the cost log and the performance rows afterwards, and a page test that feeds the fixture's events to the app. The contract tests of the unchanged endings stay green. Holder, 2026-12-24T10:21:15+00:00: taken over before the lease ran out, on Dave's word. The session that claimed it at 10:04Z stopped at its model's usage limit with nothing pushed, and Dave chose to continue the eighteen tasks in a new session on another model. Holder, 2026-12-24T11:00:41+00:00: done. Code 5f40857 and fc154b2 (the test file the first commit left out). Main CI run 51567923139 on fc154b2 passed. Failing tests came first.

- [x] **DLQ-74**: Show the router's own reason when it refuses a request as not valid
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T10:39:44+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `cc38932`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-24); found with DLQ-58
  - `depends_on:` none
  - `done_when:` A 422 whose answer carries one sentence shows that sentence. A 422 that carries a list of field errors keeps the fixed line. As today, no raw JSON, no markup and no text over 200 characters reaches the reader. The three callers show the same words for the same answer.
  - `notes:` `httpErrorMessage` in `static/composer.js` answers every 422 with "The request was not valid. Reload the app and try again." The router sends one fixed sentence with most of them (a thinking setting the model does not list, a model without tool support, an image request without its mask), so the reader is told to reload where a setting would help. Sending, the image dialog and the model picker share that function. Files: `static/composer.js` (`httpErrorMessage`), `tests/test_composer.mjs`, `tests/test_thinking_control.mjs`, `tests/browser_image_dialog.cjs` for one image case. Verify: Failing page tests first, with answers taken from the real routes for `THINKING_NOT_LISTED`, `THINKING_LEVELS_UNKNOWN`, `MODEL_WITHOUT_TOOLS` and one image refusal, and one answer that carries a field list. Holder, 2026-12-24T11:13:47+00:00: done. Main CI run 51570879750 on 52334f9 passed. The failing tests came first.

- [x] **DLQ-75**: Keep what is typed into Project Home while it loads
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `b25c5e7`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-24); found with DLQ-57
  - `depends_on:` none
  - `done_when:` With the project's data held back for two seconds, nothing typed into Project Home is lost: its fields take no input until the data is shown, or what was typed is kept. The dialog still opens at once and says that it is loading.
  - `notes:` `openProjectHome` in `static/app.js` shows the dialog and only then waits for the project's data, so a field that is typed into in between is replaced when the load ends. Files: `static/app.js` (`openProjectHome`, `refreshProjectHomepage`), `tests/test_notepad_loads.mjs` or a test file beside it, `tests/browser_workspace.cjs`. Verify: A failing test first that types during a slowed load and reads the field after it. The workspace fixture holds the same on the real page, under the policy watch. Holder, 2026-12-24T11:13:47+00:00: done. Main CI run 51570879750 on 52334f9 passed. The failing tests came first.

- [x] **DLQ-76**: Find a saved tool run by the router's place for its question
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T10:44:15+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `bf5a167`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-24); found with DLQ-55 and DLQ-65
  - `depends_on:` none
  - `done_when:` Each of the two cases is reproduced or shown not to happen, in writing. Where it happens: a chat that holds an error line or an attached image before a saved run draws that run's activity under its own question, in the tab that ran it and in a second tab, and the button for an active run is gone once that run is saved. Where it does not: a test holds the reason.
  - `notes:` Since DLQ-55 the page knows where the router keeps each message (`routerIndex`), because the screen shows bubbles the router does not keep. `toolRunView` in `static/composer.js` still looks a run's activity up by the position on the screen, so after an attached image, an error line or a notice the activity could be drawn under another question or not at all. Not reproduced yet. One more point was not checked: when a run is saved while the reader is in another chat, the button that returns to the active run may stay until the next redraw. Files: `static/composer.js` (`toolRunView`), `static/run-ledger.js` (`inlineRuns`, `recordToolRun`), `tests/test_composer.mjs`, `tests/test_run_ledger_watch.mjs`, `tests/browser_console.cjs`, `tests/fixtures/davellm/run_saved.json` (change it only together with its readers). Verify: Where there is a defect, a failing test first: a page test with a chat whose screen positions and router places differ, and the same on the real page in the console fixture. Holder, 2026-12-24T11:13:47+00:00: done. Main CI run 51570879750 on 52334f9 passed. The failing tests came first.

- [x] **DLQ-77**: Show a question that was only an image the same after a reload
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T10:46:19+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `acdb36b`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-24); found with DLQ-59
  - `depends_on:` none
  - `done_when:` A saved question with `image_count` says in plain words how many images came with it and that they were not kept, and a question that was only an image shows that note in place of `[image]`. A question saved before DLQ-59, which has no mark, reads as before. `image_count` still never reaches a model.
  - `notes:` The router keeps such a question as the text `[image]` with `image_count` (DLQ-59), and images are never kept. Before a reload the page shows the image; after it the reader sees the literal `[image]`. Files: `static/composer.js` (`questionImageCount` and the code that draws a message), `static/style.css`, `tests/test_reply_redo.mjs`, `tests/test_composer.mjs`, `tests/browser_console.cjs`. Verify: Failing page tests first for one image, several images, text with images and an unmarked question. The console fixture reads the note on the real page at phone width. Holder, 2026-12-24T11:13:47+00:00: done. Main CI run 51570879750 on 52334f9 passed. The failing tests came first.

- [x] **DLQ-78**: Use the app's own words when the image dialog cannot reach the router
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T10:48:16+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `e5c3604`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-24); found with DLQ-66
  - `depends_on:` none
  - `done_when:` First the text a reader sees today is written down, for a router that is not running and for one that answers 500. Then a press that cannot reach the router shows one sentence of the app's own that names the router, the same on Generate and on Enhance, and never the browser's error text. A status read that failed is tried again at the next opening, as today. The two notes for what is off still come from the router's answer alone.
  - `notes:` When the read of `GET /image/status` fails, the dialog shows no note (DLQ-66 chose that), and a press then puts the browser's own error text into the status line. How that reads was not checked. Files: `static/image-dialog.js` (`imageAskWhatIsOff` and the code behind the two buttons), `static/image-tools.js` (`offNotes` stays the one place for the router's reasons), `tests/test_image_tools.mjs`, `tests/browser_image_dialog.cjs`, `CLAUDE.md` (the DLQ-66 paragraph). Verify: Failing test first. The image dialog fixture stops its stand-in for the router and reads the sentence at desktop width and at one phone size. Holder, 2026-12-24T11:13:47+00:00: done. Main CI run 51570879750 on 52334f9 passed. The failing tests came first.

- [x] **DLQ-79**: Count a reply that used its whole output limit in the scorecard
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T10:51:54+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `3158118`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 2 (review of 2026-12-24); found with DLQ-58
  - `depends_on:` none
  - `done_when:` Each of the three routes writes exactly one row for this ending, with one outcome kind of its own, and no `ok` row. `GET /monitoring/models` returns the kind and the Cluster view names it. The row holds the model, the node id, the kind and timings and never text, like every other row.
  - `notes:` A reply that reaches the output limit with no visible text saves no reply (DLQ-58). `/chat` and `/chat/stream` then write no row to `reply_outcomes`, and `/chat/redo` writes an `ok` row before its own check. So the 7 day scorecard misses this ending on two routes and counts it as a success on the third. Files: `davellm_scorecard.py` (`OUTCOMES`), `app.py` (the three chat routes, below the pinned handlers), the Cluster view's script for the label, `tests/test_vision_thinking_budget.py`, `tests/test_reply_redo.py`, `tests/test_model_scorecard.mjs`, `tests/fixtures/davellm/output_limit.json` (change it only together with its readers). Verify: Failing tests first, one per route, each reading `reply_outcomes` afterwards, and a test of the monitoring route and of the label in the Cluster view. Holder, 2026-12-24T11:13:47+00:00: done. Main CI run 51570879750 on 52334f9 passed. The failing tests came first.

- [x] **DLQ-80**: Send `nosniff` with the stored files and pictures the router hands out
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T10:54:21+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `ecf14ce`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-62
  - `depends_on:` none
  - `done_when:` Every route of the router that answers with raw bytes sends `nosniff` and a fixed content type (0 of 6 on 12-24), and a test finds those routes in the source by itself and fails for a new one without the header. The wallboard's server sends `Referrer-Policy: no-referrer` and a permissions policy that fits its page. Answers in JSON and the event streams are unchanged.
  - `notes:` DLQ-62 gave the static files `X-Content-Type-Options: nosniff`. Six answers that carry raw bytes do not send it: an image file, its thumbnail, the image export as an archive and as a picture, the chat export, and the Computer Use frame. The wallboard's own server sends `nosniff` and its policy and neither the referrer nor the permissions header. Files: `app.py` (the routes that answer with raw bytes, below the pinned handlers), `scripts/serve_wallboard.py`, `tests/test_static_policy.py` or a test file beside it, `tests/browser_wallboard_service.cjs`, `CLAUDE.md` (the DLQ-62 paragraph). Verify: Failing tests first: one request per route against a router that holds a stored image and a chat, and the wallboard service fixture reading the two new headers. The Computer Use frame route belongs to the Computer Use work: tell its owner before the change. Holder, 2026-12-24T11:13:47+00:00: done. Main CI run 51570879750 on 52334f9 passed. The failing tests came first.

- [x] **DLQ-81**: Keep the test browsers and the Python tests on the test machine
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:01:20+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `820ede3`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-67
  - `depends_on:` none
  - `done_when:` 0 requests to another machine from the browsers of the fixtures during one run of all fixtures, read at a dead end on the test machine as DLQ-67 does (2 to 4 at each start on 12-24). 0 unmocked requests from the Python suite with an http proxy variable set (2 on 12-24), and a guard in `tests/conftest.py` fails a test that opens a connection to another machine.
  - `notes:` DLQ-67 held the desktop shell's first seconds to the test machine. Two more senders were seen on 2026-12-24. The browser the Playwright fixtures drive asks for `accounts.google.com` two to four times at each start (seen in a cloud workspace, not looked at on the CI runner). And with an http proxy variable set, two Python tests send a real request for a made up node host. Files: A shared helper for the launch arguments beside `tests/policy_watch.cjs`, the `tests/browser_*.cjs` fixtures, `tests/conftest.py`, the two tests (to be found: seven test files name that host), `docs/OPERATIONS.md` (one paragraph on what the tests contact), `CLAUDE.md`. Verify: The dead end's record before and after. One wrong change run for each guard (a fixture without the helper, a test without its mock), which must fail by name. In such a run the name rule of a browser is weakened and never taken away. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-82**: Run the shell start check on Windows and on a Mac
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:16:35+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `d98c918`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-67
  - `depends_on:` none
  - `done_when:` The shell start case runs in CI on Windows and on macOS as well as on Linux (1 of 3 systems on 12-24). Each run holds the hosts it saw to the table's rows for its system, and each row says that it was seen and with which Electron version. A host the table does not list fails the run and gets its row and its reason in the same change.
  - `notes:` `docs/OPERATIONS.md` lists what the desktop shell asks for at start for each system, and only the Linux row was seen (Electron 44.9.1). The Windows row rests on the engine being the same and the Mac row on Electron's documentation. The check runs in the Linux job only. D20, whether to stop the spelling dictionary download, is easier to answer with all three seen. Files: `.github/workflows/ci.yml` (the two desktop jobs), `tests/test_ci_workflow.py`, `tests/browser_navigation.cjs` (`verifyShellStart`), `tests/shell_node_connections.cjs`, `docs/OPERATIONS.md` (the table and what holds on a desktop system), `CLAUDE.md` (the DLQ-67 paragraph). Verify: The job logs of one main CI run, each naming the hosts it saw, and one wrong change run per system (a row taken out) that must fail. Limit to state: on a desktop system the first moment of a session follows the system's proxy setting, so there the check on the engine's log is the one that counts. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-83**: Run the Computer Use browser fixture in CI, under the policy watch
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:20:54+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `2d8d8a9`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-62 and DLQ-65
  - `depends_on:` none
  - `done_when:` 10 of 10 `tests/browser_*.cjs` files run in CI (9 on 12-24). Each opens its pages under `watchPolicy` and ends with its check (9 of 10 on 12-24). A test fails when a fixture file is in no CI step and when a document's count differs from the files.
  - `notes:` `tests/browser_computer_use.cjs` came with Computer Use (pull request #123). No CI job runs it, so nothing keeps it green, and it opens its pages without the policy watch the other nine fixtures use (DLQ-41, DLQ-62). README and PROJECT_SPEC count nine fixtures, and no test compares that count with the workflow. Files: `.github/workflows/ci.yml`, `tests/browser_computer_use.cjs`, `tests/test_ci_workflow.py`, `README.md`, `PROJECT_SPEC.md`, `CLAUDE.md`. Verify: A wrong change run: a fixture file that is added and not listed must fail the new test. The fixture's own run in CI on Python 3.14. The fixture belongs to the Computer Use work: tell its owner first and change only what the watch needs. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-84**: Make the browser fixtures repeatable on one machine
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:21:42+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `52d1c5c`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-65, DLQ-67, L22 and L23
  - `depends_on:` none
  - `done_when:` 20 runs in a row of the console fixture against one data folder pass (about 10 on 12-24). 0 profile folders are left in the temp folder after a passing run of the navigation fixture (1 per run on 12-24); a failed shell start check still keeps its folder and names it. The roadmap record lists every place where a fixture reads a result before the page must have made its request, each fixed or explained.
  - `notes:` `tests/browser_console.cjs` makes one project on every run and fails on about the tenth run against one data folder, because its phone check needs that project's row inside the screen. The navigation fixture leaves a profile folder in the temp folder on every run. L22 and L23 were two races in fixtures (a result read before its request had to arrive), and the other fixtures were not searched for the same pattern. Files: `tests/browser_console.cjs`, `tests/browser_navigation.cjs`, the other `tests/browser_*.cjs` files as the search finds, `AGENTS.md` for one paragraph on writing a fixture step. Verify: The 20 runs. The temp folder counted before and after. Each race that is fixed is shown failing first with the router slowed by 400 ms, as L22 was. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-85**: Hold the layout checks with a second default font and every dialog to no sideways scroll
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:38:56+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `820ede3`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with L24
  - `depends_on:` none
  - `done_when:` The fixtures that compare positions or sizes pass in CI with two default fonts (1 on 12-24). 9 of 9 dialogs are held to no sideways scroll at 390 and at 320 px wide (1 of 9 on 12-24). A failure names the dialog, the width and the element that is too wide.
  - `notes:` L24: a layout check written with one default font passed where it was written and failed in CI, where the default font is wider. The fixtures still run with one font each. Of the nine dialogs only the image dialog is held to no sideways scroll; the other eight showed none at 390 and 320 px in one scan and no check holds them. Files: `tests/browser_image_dialog.cjs`, `tests/browser_console.cjs`, `tests/browser_workspace.cjs`, `.github/workflows/ci.yml` (a second run of the layout steps with another default font), `tests/test_ci_workflow.py`, a font settings file under `tests/`. Verify: One wrong change run per check: a rule that makes one dialog wider than the screen must fail by name. The CI log shows both font runs. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-86**: CI upkeep: a time limit for every job and a second try for the browser install
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:38:19+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `5339446`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-63
  - `depends_on:` none
  - `done_when:` 3 of 3 jobs have a `timeout-minutes` of their own (2 of 3 on 12-24), set from the slowest green run of the last 20 with room to spare. The browser install is tried a second time when the first try fails, inside its own time limit. `tests/test_ci_workflow.py` holds both, and the next main run shows 0 deprecation notices, as today.
  - `notes:` The `checks` job has no time limit of its own, so a hang would run until GitHub's limit of six hours on each of three Python versions. The browser install is a download with no second try, and a failed download fails the whole run. Files: `.github/workflows/ci.yml`, `tests/test_ci_workflow.py`, `docs/OPERATIONS.md` (Actions in the CI workflow). Verify: Wrong change runs of the test (a job without its limit, an install without its second try) and the job logs of the next main run. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-87**: Widen the address rule to the tailnet's IPv6 range and its machine names
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:35:21+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `6dc40bf`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-60
  - `depends_on:` none
  - `done_when:` The hygiene test fails on an address from the tailnet's IPv6 range and on a machine name under the tailnet's domain in any tracked file outside `tests/`. It names the file and the line only, and it allows the names of the range and of the domain themselves. 0 hits on main.
  - `notes:` DLQ-60 holds tracked files outside `tests/` to no address from the tailnet's IPv4 range. The same network gives each machine an IPv6 address and a name under its own domain as well, and nothing holds those out (0 of either in tracked files outside `tests/` on 12-24). Files: `tests/test_repository_hygiene.py`, `CLAUDE.md` (the DLQ-60 sentence). Verify: Failing test first, with a made up address and a made up name in a tracked file of a throwaway copy. The whole hygiene file is green on main. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-88**: Find out where the desktop app keeps its browser storage and what clears it
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:37:38+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `9b78779`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-64
  - `depends_on:` none
  - `done_when:` The document says for the desktop app where the two stores live and what happens to each at a restart of the app, at an update and at a reinstall. Each statement is marked as seen (on Linux, in the test shell with a profile of its own) or as taken from Electron's documentation (Windows, macOS). If the store for the tab outlives the window, that is named as a finding with its home and is not fixed here.
  - `notes:` `PROJECT_SPEC.md` section 8 lists every key the page writes: settings and IDs for the browser, and the unsent draft for the tab only. For the desktop app nobody has looked where those two stores live between starts, or what a restart, an update or a reinstall does to them. Files: `PROJECT_SPEC.md` (section 8) or `docs/OPERATIONS.md`, `tests/test_desktop_lifecycle.mjs` or `tests/browser_navigation.cjs` if a check can hold it. `desktop/main.js` is read, not changed. Verify: A one-off run that writes a made up value to each store, starts the test shell again on the same profile and reads both back, held to the test machine as DLQ-67 does. The document's statements are read against that run. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-89**: Two small storage points: ID shaped values only, and one README line
  - `status:` `done`
  - `priority:` `P3`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T11:36:16+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `6f5d0f2`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24); found with DLQ-64
  - `depends_on:` none
  - `done_when:` `stableId` refuses a value with white space or a line break, and a test names every caller and what it passes. The README line says what is kept (one chat ID, for a suggestion) and what is not (the chat is not opened again).
  - `notes:` `stableId` in `static/anticipation.js` accepts any text up to 200 characters, so the rule that the suggestion record holds IDs and never message text rests on what its callers pass. README says that navigation state is not kept, beside a key that keeps the last chat's ID for a suggestion: true, and easy to misread. Files: `static/anticipation.js`, the test file of that script, `README.md`, `PROJECT_SPEC.md` (section 8, if its wording changes). Verify: Failing test first. The three storage tests of `tests/test_documentation_contracts.py` stay green. Holder, 2026-12-24T13:11:37+00:00: done. Main run 51587910820 at e440656: all five jobs green, 2,848 passed and 8 skipped on Python 3.12, 3.13 and 3.14.

- [x] **DLQ-90**: Review the window and define the next
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T13:11:37+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `docs/NEXT_STEPS.json` (`evidence.windowReview_20261224_second`)
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-24)
  - `depends_on:` every other task of the window that needs no decision (DLQ-73 to DLQ-89) is done, moved or dropped
  - `done_when:` Each task is marked done, moved or dropped with its evidence; the three exit gates are reported with numbers; the next window is defined in the same form.
  - `notes:` This window is a dated snapshot, like the two before it. Files: `docs/NEXT_STEPS.json`, `QUEUE.md`. Verify: Readback of each file and main CI at the closing commit. Holder, 2026-12-24T13:12:54+00:00: done. 38 entries: 18 done, 1 done in part, the rest moved, 0 dropped. The CI run of the commit that holds this record is read back in the test log of the project workspace.

---

## Done in the window of 2026-12-23

Kept for their evidence; nothing here can be claimed. The window was reviewed on 2026-12-24 (DLQ-71; NEXT_STEPS.json, `evidence.windowReview_20261224`): 26 of its 45 entries are done, and with DLQ-48, the review before it, that makes the 27 below. First the seven recorded defects and the four found while the window ran (L21 to L24), then the fourteen tasks Dave started on 2026-12-23, then DLQ-48 and L20. How they were grouped while they were open is in this file's history.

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

- [x] **DLQ-71**: Review the window and define the next
  - `status:` `done`
  - `priority:` `P2`
  - `claimed_by:` `claude:plan-session`
  - `claimed_at:` `2026-12-24T08:25:37+00:00`
  - `lease_until:` `none`
  - `branch_or_pr:` `721e837`
  - `source:` [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json), next window phase 3 (review of 2026-12-23); review of 2026-12-23
  - `depends_on:` none
  - `done_when:` Each task is marked done, moved or dropped with its evidence; the three exit gates are reported with numbers; the next window is defined in the same form.
  - `notes:` This window is a dated snapshot, like the last one. Files: `docs/NEXT_STEPS.json`, `QUEUE.md`. Verify: Readback of each file and main CI at the closing commit. Holder, 2026-12-24T09:13:45+00:00: done. `721e837`: NEXT_STEPS.json holds the review (`evidence.windowReview_20261224`) and the next window (its first three phases, 38 entries, 2026-12-24 to 2027-01-06). Of the 45 entries of the window of 2026-12-23, 26 are done, 1 is done in part (DLQ-54), 18 are moved whole (17 wait on Dave and DL-14 is open) and none is dropped. Exit gates: phase 1 holds in 1 of 6 lines, and the other five wait on Dave (0 of 5 signed in checks, the interface test not finished, 1 test resource left, the router Mac 42 commits behind at `3fda229`, D4 open); phase 2 holds in 3 of 3 (0 open P2 defects, 13 of 13 fixes with a test that failed first, CI green); phase 3 holds in 5 of 5 (every open decision deferred in writing, 0 tailnet addresses outside `tests/`, 0 deprecation notices, the coverage minimum active, CI green at the closing commit). The 55 side findings of the window each have a home: 26 in the seventeen new tasks DLQ-73 to DLQ-89, 5 with a decision of Dave's (D20 is new), 6 closed, 1 parked, 17 notes that need nothing. The same commit adds the changelog entry for pull request #128. Main CI at the closing commit: run 51550357735 passed in all five jobs, with 2694 passed and 6 skipped on each of Python 3.12, 3.13 and 3.14, 315 Node tests, every browser fixture on 3.14, the real Windows desktop (269 passed) and the real Mac desktop (138 passed), and 0 deprecation notices. This file was brought in line in the commit that closes the task: the group table, the eighteen new tasks in Phase A2 (`blocked` until Dave starts the window), DLQ-72 in Phase C, DL-14 in Phase A, the 27 done entries moved whole to the end, and D20 in the list of decisions no agent acts on. Left open: the next window is not started, and phase 1 waits on Dave from its first task.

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

---

## Parked, not in this queue

Each of these starts only on Dave's word. [NEXT_STEPS.json](https://github.com/DaveHomeAssist/DaveLLM/blob/main/docs/NEXT_STEPS.json) holds the detail.

- H9 live qualification with D-006 and DL-03: needs a token budget and a time window
- Wallboard install on Dominic (DL-DISPLAY-01): needs the hardware
- Live image checks on Walter (DLQ-09, DLQ-10): need a ComfyUI session
- Notion token in Keychain, and unread marks that follow Dave across devices (DL-UI-01 B)
- Moving all conversations to SQLite
- The ultrawide chat column (DL-10) and what is left of the interface review (DL-UI-REVIEW-01): product choices, listed among the thirteen points of DLQ-70 and picked under D19
- Three notes from plan phase 3 that no failure forces: image step progress with an https or port-less ComfyUI address, SQLite connections that tests leave open when warnings are errors, and a ComfyUI on another host that is reached without credentials when the override allows it
- An operation in DaveHarness that ends a run which never started (found with DLQ-56): it belongs to the next DaveHarness version
- Naming the four GitHub actions of the CI workflow by commit instead of by major version (found with DLQ-63): safer against a tag that is moved, and more upkeep at every upgrade
