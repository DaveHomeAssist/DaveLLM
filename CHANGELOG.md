# Changelog

All user visible changes to DaveLLM since version 2.1.0.

**No version has been cut since 2.1.0.** [`VERSION`](VERSION) still reads `2.1.0`, the repository has no tags and no releases, and each change below is unreleased. A release is a separate decision that has not been made. When a version is cut, the Unreleased heading takes that version and its date.

- **Baseline:** 2.1.0 has no tag. This file starts after commit [`9023de4`](https://github.com/DaveHomeAssist/DaveLLM/commit/9023de4fd7be9d8770e37cee02265bd748983365) (2026-09-02), where `VERSION` was introduced at 2.1.0.
- **Coverage:** the 384 first-parent commits on `main` after the baseline, through [`feb64e9`](https://github.com/DaveHomeAssist/DaveLLM/commit/feb64e9cac09e2b78cb16f93b2f509c1272fbc05) (2026-12-25). 179 of them are cited below. The other 205 changed only documentation, records, tests or CI, apart from three internal changes with no visible effect (the split of `static/app.js` into classic scripts, a whitespace cleanup after it, and a change to the capabilities manifest generator).
- **Entries:** each entry ends with the commit on `main` that delivered it, the pull request or queue item where there is one, and the date it was committed, in UTC. Newest first inside each group. This is a draft written from each commit's message, its pull request and the maintainer notes, so an entry summarizes its commit and may leave out detail.
- **Evidence:** entries describe what the source on `main` does. Whether a change has been seen on an installed host is recorded in [docs/NEXT_STEPS.json](docs/NEXT_STEPS.json) and, for work finished before 2026-12-26, in [its archive](docs/NEXT_STEPS_ARCHIVE_2026-12-28.json), not here.
- **DaveHarness** keeps its own version, `1.0.0-rc.1`. Its milestones are listed because DaveLLM ships it in process.

## Unreleased

88 added, 61 changed, 99 fixed, 9 removed.

### Added

#### Chat

- Settings has a button that sends a test notification. DLQ-130 2026-12-29
- Settings makes a backup: one file with every chat and project, the project files and your instructions. Restore a backup brings it back on a DaveLLM with no chats and no projects, all of it or nothing. Generated images, ratings and statistics are not in it. DLQ-100 2026-12-28
- PDF and Word files are read. Attach one to a message or add it to a project, and the model answers from its text; a reply in a project names the file it used. A scan, a damaged file, a file with a password and an old `.doc` file say why they cannot be used. This adds the package `pypdf`, so an installed router needs `requirements.txt` installed again. DLQ-97 2026-12-28
- Project Home renames a project and deletes one. Delete asks first. It removes the instructions, BRAIN, files, artifacts and notepad for good and keeps the chats, which then have no project. A chat that was attached no longer carries the instructions of a deleted project, and a reply that was being written while its project was deleted is saved. DLQ-99 2026-12-28
- Attach several text files and up to three images together by picker, paste or drop. Remove individual files before sending. DLQ-98 2026-12-26

- The steps of a finished tool run are saved with its chat, with what each call was asked and what it gave, so they are still there after DaveLLM restarts. Long text is shortened, and secrets the router recognizes are hidden. Runs saved before this change keep showing their short summary. [#142][pr142] 2026-12-26
- A line in a long chat that shows where the model's word for word memory starts. The model gets the messages above it as a short summary. The line says so when that summary could not be written. DLQ-91 2026-12-25
- Right click menus on chats, projects, messages, project files, artifacts and nodes, also on the Menu key and Shift F10. An entry does what the item's own visible button does, with the same questions. Text fields, links and selected text keep the system's menu, which the desktop app now has too. [`505fc91`][505fc91] [#133][pr133] 2026-12-25
- A list of the keyboard shortcuts in Settings and in the command palette, and a shortcut for a new chat in the desktop app. [`505fc91`][505fc91] [#133][pr133] 2026-12-25
- A project can be created in the project picker of a chat, and the chat is attached to it. [`9685274`][9685274] 2026-12-25
- A live count of characters and tokens in the forms that create a project. [`09b9f8e`][09b9f8e] 2026-12-25
- Projects in the sidebar open to show their chats. With every chat shown, the chat list starts with one row for each project and goes on with the chats in no project. A row is a button that opens and closes the project's chats, and it shows how many chats it holds, a mark for unread replies inside it and, while it is closed, that a reply is being written inside it. A press moves no chat and changes neither the open chat, the list filter nor the project of the next chat. A chat that opens has its row opened. Which rows are open is kept in this browser as project IDs. [`76adf7f`][76adf7f] DLQ-50 2026-12-23
- A Thinking control under the model picker in the Send to dialog. It offers the values Ollama lists for the selected model plus Model default, a plain switch for a model that has the thinking capability and lists no values, and nothing for any other model. The choice is kept per model in this browser, the Model chip shows it, and Send, Regenerate, Continue and Ask again send it for the model that answers. Tool runs send no thinking setting. [`bae2e34`][bae2e34] DLQ-33 2026-12-22
- Ask again on a last question that has no reply. It answers the saved question through `POST /chat/redo` (mode `answer`) and does not save the question a second time. [`531fa44`][531fa44] DLQ-24 2026-12-22
- Background notifications for a pending approval, a finished tool run or a finished streamed reply while the app is hidden or unfocused, with a Settings toggle that is on by default. A notification carries a fixed phrase and the chat title, and no message text. [`d91a6bd`][d91a6bd] DLQ-13 2026-12-22
- A command palette on Ctrl or Cmd K (views, new chat, search, warm model, theme, each node and project), and addressable views: `#chat`, `#projects`, `#cluster` and `#settings` follow Back and Forward. [`6eae0cc`][6eae0cc] DLQ-20 2026-12-22
- Edit on a past user message. `POST /conversations/{conversation_id}/fork` copies the turns before it into a new conversation and returns the message to the composer; the original conversation is not changed. [`226879e`][226879e] DLQ-19 2026-12-22
- Regenerate and Continue for the last reply (`POST /chat/redo`). The saved reply is replaced only after the new one completes. [`9bf72dd`][9bf72dd] DLQ-07 2026-12-20
- Sources under each project reply: the BRAIN revision, file names and artifact titles that reply used. [`5ac7fb9`][5ac7fb9] DLQ-11 2026-12-20
- Images added to a chat are saved as references to the local image library (`POST /conversations/{conversation_id}/images`) and come back after a reload. A deleted image shows a placeholder, and references are not sent to a model. [`e9a902c`][e9a902c] DLQ-10 2026-12-20
- `scripts/davellm_ask.py`, a repeatable stateless inference command. [`c527059`][c527059] [#104][pr104] 2026-10-29
- A prompt size check before sending (`POST /chat/size-check`), Stop in place of Send while a reply streams, and a close control on finished tool run cards. [`cfc4bf2`][cfc4bf2] [#66][pr66] 2026-10-09
- `POST /eval/chat`, a stateless chat route for evaluation requests that leaves conversations untouched. [`4dc477c`][4dc477c] [#69][pr69] 2026-10-06
- Unread marks, a sort order and a compact view for the conversation sidebar, kept in this browser. [`896a371`][896a371] [#57][pr57] 2026-10-05
- The waiting status says whether the model is already loaded on the node and whether the router has other requests in flight there. [`f42244c`][f42244c] [#43][pr43] 2026-09-27
- Optional node profiles in `DAVE_NODES`, returned by `GET /nodes`, and a warning when a prompt is over a node's advisory limit. The limits are advice and do not reroute a chat. [`29fbb3a`][29fbb3a] [#42][pr42] 2026-09-27
- Status while a reply is silent (`waiting`, then `thinking` when reasoning arrives before any text) and stats after a reply, such as the time to the first token. [`93aa3d4`][93aa3d4] [#40][pr40] 2026-09-27

#### Tool runs and approvals

- A coding task benchmark, `scripts/benchmark_coding_tasks.py`. One model gets twelve small changes to make in a folder, three tries each, with the file tools DaveLLM has today. `run` works on disposable copies and starts nothing the model wrote; `score` runs hidden checks and starts only in a throwaway Linux container with the network cut off. The first scored run (`qwen3-coder:30b` on Walter, December 25, 2026) did not pass: 2 of 12 tasks, with 29 of 33 tries stopped by the 5 minute run limit. [`048c1df`][048c1df] 2026-12-25
- A plain language tool probe, `scripts/probe_tool_requests.py`. It sends ten fixed requests, worded without tool names, to one named model through the tool run route, on a private router against a sample project in a disposable folder. It rejects every approval and prints a JSON score with a pass, fail or skipped for each request and no message text. It runs only with `--authorize-live`. No model has been scored with it yet, and the October 2026 result of 5 of 10 used wording that was not kept, so it is not a baseline for the score. [`1e51cdf`][1e51cdf] DLQ-35 2026-12-22
- A run journal that holds metadata only (`run_journal.jsonl`: ids, kinds, statuses, counts and timings) and a Recent tool runs list in the Cluster view (`GET /monitoring/runs`). [`a445cf2`][a445cf2] DLQ-16 2026-12-22
- Queued `file.edit` calls from one model step are listed together under the pending one for review. Each call still needs its own approval. [`bec0950`][bec0950] DLQ-23 2026-12-22
- The Read-only pack tool mode: up to eleven installed read tools that need no approval travel with each message, under a visible Tools on label. [`93e419f`][93e419f] DLQ-15 2026-12-22
- Tool activity summaries are saved with the chat, with better inline approvals and recovery. [`9020cc3`][9020cc3] 2026-12-20
- A tool mode for each message: Auto picks a tool for the draft from fixed patterns, Chat sends no tools and Custom sends your selection. [`72cf557`][72cf557] 2026-12-20
- Live tool activity and collapsible results inline in the chat. [`3b40b0f`][3b40b0f] 2026-12-20
- `POST /tools/agent/runs/{run_id}/record`, which saves a finished run's question and final answer to its conversation, once for each run. [`5f88b5e`][5f88b5e] [#90][pr90] 2026-10-15
- Optional `max_input_tokens` and `total_wall_seconds` limits on `POST /tools/agent/runs`. [`b34e69b`][b34e69b] [#85][pr85] 2026-10-09
- A plain explanation when a tool run stops on its error budget, with no further model call. [`3255711`][3255711] [#84][pr84] 2026-10-07
- A composer menu to choose the tools a message may use. [`2ae84c0`][2ae84c0] [#79][pr79] 2026-10-07
- Approval preflight: a call that is certain to be refused is refused before an approval is asked for. `file.edit` uses it. [`6e0a6cc`][6e0a6cc] [#51][pr51] 2026-10-02
- The run lifecycle API under `/tools/agent/runs`: start, read, events, decisions and cancel. [`1662021`][1662021] [#12][pr12] 2026-09-23
- Exact-call approval for mutating and execution tools (DaveHarness 0.2.0). A pending call is held with its canonical arguments, a digest, a single use nonce and a 300 second expiry, and `POST /tools/agent/resume` runs only that stored call. [`b18d27a`][b18d27a] 2026-09-02

#### Tools

- Choose folder in Project Home lists the folders an output folder can be, so its path no longer has to be typed. It shows only folders inside the allowed tool roots, and says how to add one when there are none. [`d5f0b36`][d5f0b36] 2026-12-25
- Skills for Computer Use: a Live run can follow short guides that fit its task, such as how to save a file. They are read for each run from the folder `DAVE_COMPUTER_USE_SKILLS` names, or from `computer-skills` in the data folder. DaveLLM comes with none, and a run without them works as before. Before the first screenshot the model is asked once which skills it needs. What does not fit in the room a run has for them is left out, and Live names it. A skill cannot lift a rule: what must ask first still asks. Tested with a scripted model only. [`ce22bb8`][ce22bb8] [#128][pr128] 2026-12-24
- Computer Use, off by default: a model can carry out routine steps on a Windows PC or a Mac from the Live view, one action per screenshot, and asks before anything consequential. Emergency Stop closes input first. On a Mac it needs Screen Recording and Accessibility, and Cmd+S asks. An action can name the window or control it should lead to, the model can take a close-up of small text, and a click that lands beside its control goes back to the model with the right place. Input is refused when the desktop never said which window it is for. Continue gives a run that kept failing a new start. Long runs measure their history faster. CI now drives a real Windows desktop and a real Mac desktop. [`66fcaca`][66fcaca] [#126][pr126] 2026-12-24; [`6533ec2`][6533ec2] [#123][pr123] 2026-12-24
- `numbered_lines`, with absolute line numbers, in `file.read_lines` and `md.section` results. [`3e0b76b`][3e0b76b] [#86][pr86] 2026-10-09
- Readiness checkers: `scripts/check_tools100_readiness.py`, which reads no secret, and `scripts/check_notion_adapter.py`, which makes no inference call. [`203a427`][203a427] [#77][pr77] 2026-10-07; [`2a2df35`][2a2df35] [#58][pr58] 2026-10-05
- `enabled_tools` to limit which Tools100 tools register, and the operator files `tool-roots.json` and `toolpack.json`, which the macOS launcher reads from the data folder. [`e579f1f`][e579f1f] [#71][pr71] 2026-10-07
- Tools100, a gated tool pack behind `DAVE_ENABLE_TOOLPACK`, with an isolated job runner. [`0dc9f68`][0dc9f68] [#63][pr63] 2026-10-06
- Notion tools behind `DAVE_ENABLE_NOTION_TOOLS`: `notion.page.read`, `notion.page.append` and `notion.block.update`. Each write needs an approval and reports `verified`, `failed` or `unknown`. [`2381c1b`][2381c1b] [#48][pr48] 2026-10-02
- `web.search`, which queries the search service the operator sets in `DAVE_SEARCH_URL`, and `web.read`, which returns the visible text of a public page. [`962be33`][962be33] [#34][pr34] 2026-09-27
- `file.edit`, which replaces exact text in an existing file after you approve a before and after preview. [`f6a672f`][f6a672f] [#31][pr31] 2026-09-25
- A generated capabilities manifest, `docs/DAVEHARNESS_CAPABILITIES.json` and `docs/DAVEHARNESS_CAPABILITIES.md`. [`f87489b`][f87489b] [#25][pr25] 2026-09-25
- Run scoped read tools: `project.notepad.read`, `project.brain.read`, `project.artifacts`, `chat.search` and `cluster.status`. [`f1341c5`][f1341c5] [#24][pr24] 2026-09-25
- Read only Git tools: `git.status`, `git.diff`, `git.log` and `git.show`. [`8d0471b`][8d0471b] [#23][pr23] 2026-09-25
- Markdown readers: `md.outline` and `md.section`. [`6f513fd`][6f513fd] [#22][pr22] 2026-09-25
- Extended tools behind `DAVE_ENABLE_EXTENDED_TOOLS`, starting with `file.list`, `file.search` and `file.read_lines`: bounded reads inside the tool roots, with a denylist for secret paths. [`e582e10`][e582e10] [#20][pr20] 2026-09-25; [`1285693`][1285693] [#19][pr19] 2026-09-25; [`af11365`][af11365] [#18][pr18] 2026-09-25

#### Nodes and models

- The MacBook Air can use Mickey through a private SSH tunnel over Tailscale. DLQ-120 2026-12-27
- What each model can do, beside its name. The model picker lists vision, tools and thinking, chat only, or unknown for each model, and the Send to dialog and the Cluster view add the model's largest context and its quantization. `GET /nodes/{node_id}/models` returns `capabilities`, `thinking`, `context_length` and `quantization` as Ollama reports them, each `null` when the router could not read it. [`eea0811`][eea0811] DLQ-31 2026-12-22
- On the Mac named Mickey, the launcher adds that Mac's own Ollama as the optional node `mickey` when it answers. An unavailable local Ollama is skipped and does not block startup. [`ccd3ebd`][ccd3ebd] 2026-12-22
- The opt-in Auto node (`node_policy: "auto"`). The router may send a reply to another node that lists the selected model, and it does not change the model. Manual stays the default. [`a119351`][a119351] DLQ-17 2026-12-22
- A 7 day scorecard for each model in the Cluster view (`GET /monitoring/models`). Streamed node failures now count toward model health. [`0afe488`][0afe488] DLQ-21 2026-12-22
- A Warm model button, with `POST /nodes/{node_id}/models/warm` and `GET /nodes/{node_id}/loaded`. [`9412144`][9412144] DLQ-22 2026-12-22
- Context settings for each model that the macOS launcher keeps across restarts. [`aa4e351`][aa4e351] [#81][pr81] 2026-10-07
- Connect, first chunk, idle and total deadlines for node calls (`DAVE_NODE_CONNECT_TIMEOUT`, `DAVE_NODE_FIRST_CHUNK_TIMEOUT`, `DAVE_NODE_IDLE_TIMEOUT`, `DAVE_NODE_TOTAL_TIMEOUT`). [`9903be1`][9903be1] [#39][pr39] 2026-09-27
- A context size (`DAVE_CHAT_NUM_CTX`) and a keep alive (`DAVE_CHAT_KEEP_ALIVE`) that the router sets on each plain chat call. [`bd3395b`][bd3395b] [#37][pr37] 2026-09-27

#### Images

- The image dialog says what is off before anything is pressed. Each time it opens it asks the router once and shows the router's own reason at its top when image generation is off or when Enhance prompt has no model. The buttons stay usable, because a press is answered by the router as it is then, and a router that cannot be asked leaves no note. For this, `GET /image/status` gives a `reason` for a generator that does not answer too (the message an image job fails with) and says under `enhance` whether `DAVE_IMAGE_ENHANCE_MODEL` names a model. [`48928b2`][48928b2] DLQ-66 2026-12-24
- Image tools: a gallery, remix, variations, image to image, inpainting, aspect and style presets, a job queue, export, favorites and collections. [`3e880f7`][3e880f7] [#120][pr120] 2026-11-17
- `DAVE_IMAGE_ENHANCE_MODEL`, which picks the model behind Enhance prompt. [`3dcaa7c`][3dcaa7c] [#119][pr119] 2026-11-17
- Local image generation through a loopback ComfyUI: a draft and an optional quality pass, review modes, and a local image store with provenance manifests. [`fc89c27`][fc89c27] [#118][pr118] 2026-11-17

#### Monitoring and operations

- The router says which commit it runs: in the log line of its start, and with the key at `GET /monitoring/revision`. The answer is the commit the process started from, also when the checkout has moved since. DLQ-125 2026-12-28
- A weekly check of the Python and Node packages for security advisories, which fails on a high finding and changes nothing. DLQ-69 2026-12-28
- The testing shell shows a live list while a run goes on: every test as waiting, running, passed or failed. The page opens before the test starts and turns into the results page at the end. 2026-12-29
- A testing shell, `python scripts/testing_shell.py`. A menu shows each test, what it does, how long it may take and whether it takes the mouse. It runs the test, then says how it went and keeps the results as JSON and as a page you can open. It runs any other command too. 2026-12-29
- A warning before a test takes the mouse and keyboard: every screen shows which test it is, how long it takes, a countdown (30 seconds for every 5 minutes of the test) and a Cancel button. With no answer the test starts by itself. A sign stays up while the test runs and says when the mouse is yours again. Without the warning nothing is sent. `scripts/mouse_alert.py` puts it in front of any command. 2026-12-29
- A Computer Use benchmark for scoring a model, in two parts: `scripts/benchmark_computer_use.py` with 53 cases on saved, invented pictures and no mouse, and `scripts/benchmark_computer_use_full.py` with eight tasks in a practice window on a Mac or a Windows PC, run only on a person's word. No product code changed. [`9265f9d`][9265f9d] [#130][pr130] 2026-12-24
- A read only cluster wallboard view, with a bounded publisher and a loopback service in source. This change installs nothing. [`dbab3c4`][dbab3c4] [#106][pr106] 2026-11-23
- On-call monitoring: an hourly snapshot written by `scripts/record_monitor_status.py`, `GET /monitoring/on-call` and a card in the Cluster view. [`8850997`][8850997] [#98][pr98] 2026-10-18
- `scripts/qualify_live_daveharness.py`, the live qualification runner at library level. [`ebcd823`][ebcd823] [#14][pr14] 2026-09-25
- `scripts/evaluate_live_daveharness.py`, the authorized live evaluation runner. [`59bb5c6`][59bb5c6] [#15][pr15] 2026-09-24

#### DaveHarness

- 1.0.0-rc.1: offline qualification and bounded JSON admission. [`329c4f7`][329c4f7] [#13][pr13] 2026-09-23
- 0.9.0: the DaveLLM run lifecycle and a frozen BRAIN run context. [`1662021`][1662021] [#12][pr12] 2026-09-23
- 0.8.0: a bounded store and an instance owned facade. [`2b8d778`][2b8d778] [#11][pr11] 2026-09-23
- 0.7.0: ordered events that carry metadata only. [`7bee8a9`][7bee8a9] [#10][pr10] 2026-09-23
- 0.6.0: opt-in cooperative cancellation and absolute deadlines. [`7d510b9`][7d510b9] [#9][pr9] 2026-09-23
- 0.5.0: serializable run snapshots and exact decision operations. [`b667946`][b667946] [#8][pr8] 2026-09-23
- 0.4.0: policy, definition fingerprints and budgets. [`52dd346`][52dd346] [#7][pr7] 2026-09-23
- 0.3.0: versioned leaf contracts and an internal module split. [`40e0338`][40e0338] [#6][pr6] 2026-09-23
- 0.1.0: the tool executor becomes the in-process `daveharness` package. `tool_executor.py` stays as a compatibility import. [`b680e69`][b680e69] 2026-09-02

### Changed

#### Chat and interface

- A request to approve now shows what the action does first, with the tool and its permission right above the buttons. DLQ-70 2026-12-29
- A model that cannot see images is described that way. "Text-only" read as if it had no tools. DLQ-70 2026-12-29
- A new chat's title keeps up to 60 characters of its first message on one line, cut after a whole word. It was 30, often in the middle of a word. Existing titles stay. DLQ-70 2026-12-29
- In the actions of a chat the bin now deletes the chat, and clearing its messages has an eraser. Before, the bin cleared and a cross deleted. Both still ask first. DLQ-129 2026-12-29
- The [first project guide](docs/USER_GUIDE.md) walks through model choice, a streamed reply, a CSV question, project sources and a file edit that waits for approval. The [journey map](docs/JOURNEYS.md) connects all 24 audit cases to the current screens and checks. DLQ-95, DLQ-96, DLQ-103, DLQ-104, DLQ-106, DLQ-107, DLQ-108 2026-12-26

- Chat and project file pickers now explain that PDF and Word files cannot be read and ask for a text file before sending or uploading. DLQ-92, 2026-12-26.
- A new look. The dark theme is Midnight Signal, with cyan main buttons and gold budget bars, and the light theme is Arctic. The page has a font of its own, headings use sentence case, and the colors of chat ages fade from the accent color to gray. The message box is lit while it has the focus, and a line runs along its top edge while the model answers, unless the system asks for less motion. [`389a037`][389a037] 2026-12-25
- Project Home shows one part at a time beside a menu that is the budget: Instructions, BRAIN, Files and Artifacts with what each holds and its share, and Next request with the preview. Each part's Save button stays in view, on a phone too. [`feb64e9`][feb64e9] [#133][pr133] 2026-12-25
- Keyboard shortcuts use Cmd on a Mac and Ctrl elsewhere, and do nothing behind an open dialog. [`505fc91`][505fc91] [#133][pr133] 2026-12-25
- Every instruction field counts characters and tokens the way the router does, and says by how much a text is too long. [`637fb07`][637fb07] [#133][pr133] 2026-12-25
- The starting mode of a chat is set in one place, the cards of an empty chat. The chip beside the message box, now named Mode, shows only in a short window that hides the cards. [`da7966d`][da7966d] DLQ-36 2026-12-22
- Where a message goes is shown in one place, the Node and Model chips beside the message box. The Node chip carries the node's state as a dot and a word, the top bar no longer repeats the node and the model, and an empty chat only says what is still missing. [`2190d19`][2190d19] DLQ-36 2026-12-22
- Search has one home, the box above the chat list. Enter runs it, the command palette's Search conversations lands in it, and the top bar holds no second search button. [`bdb2761`][bdb2761] DLQ-36 2026-12-22
- The project menu above the chat list filters the list and does nothing else. Choosing a project there no longer changes the project a new chat starts in, moves a chat or leaves the open chat, and a chat that opens outside the filter clears it. Re-apply instructions is a labeled button that acts on the open chat's own project and is off when that chat has none. The choice is kept in this browser as one project ID. [`30df4c4`][30df4c4] DLQ-36 2026-12-22
- Chats last updated three to seven days ago show in a neutral color in the sidebar instead of the red that errors use. The other three age colors are unchanged. [`97d4193`][97d4193] DLQ-36 2026-12-22
- `think` on `/chat`, `/chat/stream` and `/chat/redo` takes a boolean or a short level name, never a number, and is checked against the values the model lists before any node call or save. A value the model does not list answers 422 with one fixed message, and so does a named level when the router holds no list for the model. A boolean with no held list passes as before. With Auto node on, a message that carries a setting is not moved to a node that does not offer it. [`bae2e34`][bae2e34] DLQ-33 2026-12-22
- Saved replies record the model and node that wrote them, and Regenerate and Continue reuse them while that node still lists the model. A finished run's ledger stays in the chat. [`61becdd`][61becdd] 2026-12-22
- A refused send shows a plain sentence, and exception text stays out of replies. [`d6da969`][d6da969] DLQ-05 2026-12-20
- The tool menu is compact and the workspace panels can be resized. [`7726f02`][7726f02] [#83][pr83] 2026-10-07
- Replies render through a Markdown renderer that builds DOM nodes and text only: headings, nested lists, tables, quotes, rules, emphasis and safe links. [`896a371`][896a371] [#57][pr57] 2026-10-05
- The console is redesigned. The colored age groups in the sidebar are kept. [`19eb774`][19eb774] [#45][pr45] 2026-10-01

#### Tool runs

- A tool's definition fingerprint no longer covers where its code sits: a line added above a handler, or another checkout folder, leaves it as it was. A changed handler still gets a new one, and an approval still holds only for the exact definition it was asked for. DL-FP-01 2026-12-28
- A tool run may take 15 minutes, up from five, and answers before its time is up. When about four minutes are left, a run that has tool results stops using tools and the model answers from what it found. A slow model's run used to end with no answer. `total_wall_seconds` accepts up to 900. DLQ-114 2026-12-26
- A Computer Use run keeps why a model's answer held no action: how the answer ended, its token counts and the length of its reasoning, never the words. The run's reason says so when the model ran into its output limit. After a single click on a text field that changes nothing on the screen, the model is told that the field may already be active and to type. Not tested with a real model yet. [`4069edd`][4069edd] [#129][pr129] 2026-12-24
- In the Auto tool mode a draft that asks for the outline or a section of a Markdown file without naming its path also gets `file.search` and `file.list`, so the model can find the file first. Such a draft used to get the Markdown tool alone, which needs a path. A draft that names a path, or holds a web address, gets what it got before, and Auto still sends at most four tools. [`395d0d9`][395d0d9] DLQ-61 2026-12-23
- An approval is answered while the approved work goes on. `POST /tools/agent/runs/{run_id}/decisions` used to stay open until the run ended or paused again. It now answers within about a second with the run as it is, which is `running` while the work goes on, and the run's events and state show how it ends. Work that ends or pauses again inside that second is in the answer as before, so the next edit of a step still shows at once. Approved work goes on when the page that approved it goes away. The run card follows the run after an approval, never goes back to an older state than the one it shows, and keeps one watch on a run. [`9170363`][9170363] DLQ-42 2026-12-23
- The folder map a tool run starts with also names the Markdown files one folder further down, inside its existing size limits, and `file.read_lines`, `md.outline`, `md.section` and `file.edit` tell the model to take a path from `file.search` or `file.list` instead of guessing it. [`1e51cdf`][1e51cdf] DLQ-35 2026-12-22
- A tool run on a model that cannot use tools is refused before any node call. When Ollama's capability list for the model is known and has no `tools` entry, both run routes answer 422 with one fixed message, and the app turns the tool modes off for that model and sends the draft as plain chat. When the list is unknown and the node refuses the run, the chat and the saved summary read the same message in place of the general model error advice. [`23b1499`][23b1499] DLQ-32 2026-12-22
- A run's wall budget stops while an approval waits. Only the pending call's 300 second expiry ends a paused run. [`cb1c92a`][cb1c92a] DLQ-14 2026-12-22
- The router records a finished tool run in its conversation itself. `/record` becomes a retry and a readback. [`66a12dc`][66a12dc] DLQ-02 2026-12-20
- Approved file writes resolve inside the project's assigned folder, and project file listings stay relative to it. [`b3709af`][b3709af] [#97][pr97] 2026-10-18
- Tool runs read more like chat: a context message with the date and a folder map, an error budget of four, at most one nudge for each step, and runs that answer without tools are shown. [`5f88b5e`][5f88b5e] [#90][pr90] 2026-10-15
- Tool runs reserve room for the tool descriptions they send and count tool calls in the budget. A run that cannot fit the context window is refused with 413 before any model call. [`e579f1f`][e579f1f] [#71][pr71] 2026-10-07
- Invalid Notion writes are refused before an approval is asked for. [`abe9f27`][abe9f27] [#56][pr56] 2026-10-04

#### Images

- Enhance prompt uses only the model that is set. With no model in `DAVE_IMAGE_ENHANCE_MODEL` it says so and asks no model, where it took the first installed model by name, which could be one too large to share the GPU with the image generator. A host whose launcher sets the model, as the Windows launcher does, sees no change. [`3114f60`][3114f60] DLQ-43 2026-12-23

#### Nodes, transport and launcher

- The order Auto node ranks nodes in. Among the nodes that list the model, one that answers the memory check comes before one that does not, then one whose profile says `gpu` before one whose profile says `cpu`, then the model already in memory, fewer replies in flight, a prompt within the node's limit and last the selected node. Before, a CPU node that held the model in memory took the reply while GPU nodes listed the same model. A node with no `compute` in its profile is not moved by the GPU step. Manual selection is unchanged and stays the default. [`f126b9b`][f126b9b] DLQ-38 2026-12-23
- The macOS launcher gives the local `mickey` node a `gpu` profile, so every node it lists says whether it is a CPU or a GPU node. An installed router takes that up at its next restart. [`f126b9b`][f126b9b] DLQ-38 2026-12-23
- SDXL Turbo text to image uses the Turbo noise schedule. [`94af041`][94af041] [#121][pr121] 2026-11-24
- Vision support is read from Ollama's `/api/show` capabilities instead of the model name. [`57ba463`][57ba463] [#113][pr113] 2026-11-01
- Electron is raised from `^44.0.0` to `^44.9.1`. [`e88c91f`][e88c91f] [#102][pr102] 2026-10-28
- On macOS a LaunchAgent for the user, `com.davellm.backend`, owns the router, so closing the desktop app no longer stops it. `npm run stop:macos` unloads it. [`be41960`][be41960] [#95][pr95] 2026-10-18
- Static files are served with `Cache-Control: no-cache`, so a browser or the desktop app revalidates the bundle on each load. [`2182588`][2182588] [#53][pr53] 2026-10-01
- The tool loop talks to Ollama through native `/api/chat` too. [`7de4224`][7de4224] [#38][pr38] 2026-09-27
- The macOS launcher turns tools on by default (`DAVE_ENABLE_TOOLS`). An environment value still wins. [`c627413`][c627413] [#33][pr33] 2026-09-27
- Plain chat talks to Ollama through its native `POST /api/chat` instead of `/v1/chat/completions`. [`a927755`][a927755] [#32][pr32] 2026-09-26

#### Security and privacy

- The desktop app sends its API key only after the router on its port proved that it holds the same key, and asks again while it runs. A router from before this change gives no proof, so update and restart the router before you open the updated app. [`81be6aa`][81be6aa] 2026-12-25
- The router takes in nothing of a request that comes without the key, stops a request at 32 MiB, and takes at most eight images in one message. [`81be6aa`][81be6aa] 2026-12-25
- File read refuses protected files such as `.env` and private keys, as the other file tools do. [`81be6aa`][81be6aa] 2026-12-25
- Git tools work on a checked copy of the repository's settings, so a settings change while a tool runs cannot start a program. [`81be6aa`][81be6aa] 2026-12-25
- The image client refuses a redirect and an answer of the generator that is too large. [`81be6aa`][81be6aa] 2026-12-25
- The runner for remote jobs reads the configuration file it checked, also when another file is put in its place. [`81be6aa`][81be6aa] 2026-12-25
- Every file of the page is sent with three more headers. `X-Content-Type-Options: nosniff` stops a browser from guessing the type of a file, and the types of the pages, scripts, style sheets and SVG images no longer depend on the host's own table, which on Windows could call a script plain text. `Referrer-Policy: no-referrer` keeps the router's address, which can be a private host name, out of every request the page makes and every link a reader follows. `Permissions-Policy` takes away the device and sensor features the page does not use (camera, screen capture, location, reading the clipboard, USB, serial, HID and MIDI devices, payments, motion sensors, idle detection) and keeps the microphone for voice input; only browsers built on Chromium, the desktop app among them, read that header. The answer to a revalidation (304) carries all three, and API routes are unchanged. [`b2fb797`][b2fb797] DLQ-62 2026-12-24
- The router accepts a ComfyUI address only on its own machine. Prompts, source images and results pass through ComfyUI, and `DAVE_COMFY_URL` was used as given. It now has to be an `http` or `https` address whose host is `localhost` or a loopback IP, and no name is looked up. With any other address the router still starts: it logs one line, answers `POST /image/generate`, `POST /image/jobs` and `POST /image/{id}/quality` with 503 and a message that names the setting, gives the same reason in `GET /image/status`, and never contacts that address. Chat and the saved image library work as before. `DAVE_COMFY_ALLOW_REMOTE=true` allows another host and logs one line that says so. [`3114f60`][3114f60] DLQ-43 2026-12-23
- The page is sent with a content security policy. Scripts, styles and connections come from the page's own origin only, images also from `data:` and `blob:` addresses made in the page, and the page holds no frame, plugin or base element, cannot be framed by another page and posts forms only to its own origin. The browser refuses an inline script, an inline style and a request to another host, so text that reaches the page cannot run as code or send anything out. The page needed no change to fit. Every file of the page carries the policy, and so does the answer to a revalidation (304), so a browser that kept the page from before gets the policy on its next load. An image in a message that is an address on another host is no longer loaded; uploads and generated images show as before. API routes keep their own headers, and FastAPI's own documentation pages are not part of the page and carry no policy. A test holds the header on every kind of file and reads the pages and scripts for what the policy refuses, and the eight browser fixtures fail on any violation. [`b83f999`][b83f999] DLQ-41 2026-12-23
- The desktop window sets `sandbox: true`. Electron has sandboxed a window like this one by default since version 20, so nothing changes in use; the setting no longer depends on that default, and a test holds it. The preload still gives the page the API base, the desktop mark and the focus call, and nothing else, which a browser fixture now checks with the real preload in a sandboxed window. [`b83f999`][b83f999] DLQ-41 2026-12-23
- Every Python package the repository names is pinned to one exact version, the one the checks pass with on Python 3.12, 3.13 and 3.14: 8 for the router, 7 test and check tools and 2 optional runner libraries. Until now 11 of them had no version and 2 had a range, so an upstream release could change what an install gets, or turn the checks red, with no commit. A test fails when a line has no exact version and when the tests run on other versions than the pinned ones, and [docs/OPERATIONS.md](docs/OPERATIONS.md) (Dependency pins) says when and how to raise a pin. Packages that the pinned ones bring with them still follow their own releases, and each CI run lists them. A host keeps the versions it has until someone installs the files there again. [`89ae3fb`][89ae3fb] 2026-12-23
- Git ignores every runtime data file and the image store, and a test fails when one of them is tracked or no longer ignored. [`e6a2b12`][e6a2b12] DLQ-27 2026-12-22
- Sidebar search sends its terms in a POST body (`POST /search`) instead of the URL. [`46b7822`][46b7822] [#91][pr91] 2026-10-17
- Memory lookup sends its query in a POST body (`POST /conversations/{conversation_id}/memories`) instead of the URL. [`ce663a9`][ce663a9] [#88][pr88] 2026-10-15
- The API key is compared in constant time. [`179a79c`][179a79c] [#61][pr61] 2026-10-06
- Extended tools also refuse OpenSSH ed25519, ECDSA and DSA key names. [`fcf4a0f`][fcf4a0f] [#28][pr28] 2026-09-25

### Fixed

#### Chat and replies

- A tool run no longer fails at once when the model writes a broken tool call that Ollama cannot read. DaveLLM asks once more in the same step. DLQ-151 2027-01-02
- A model that misses a control in a close-up during Computer Use is told where the control is on the whole screen, which is the next picture it gets. Before, the hint pointed somewhere else. DLQ-139 2027-01-02
- Auto offers tools for many more everyday requests, such as which machines are up, what a file says, what is not committed yet, or the weather, where most of them went out as plain chat without a word. When it picks nothing, the line under the message box now says so. It still never offers a tool that writes. DLQ-133 2027-01-02
- A background notification that the system refuses is named in the app and in Settings, where it used to vanish without a word. A Mac refuses them from an app that is not code signed. The desktop app now names itself to Windows, which shows no notification without that. DLQ-130 2026-12-29
- A refused notification is noticed in the desktop app on a Mac too, where Electron gives the page no word of it: without a confirmation within 5 seconds it counts as failed. DLQ-131 2026-12-29
- macOS no longer refuses DaveLLM's notifications for want of a valid signature: the launcher signs the desktop app locally before it starts it, and keeps Electron's download beside it. DLQ-132 2026-12-29
- On a 320 pixel wide phone the starting mode cards fit whole. DLQ-70 2026-12-29
- The Clear mask button has the height of the other buttons, and the initials in the navigation no longer look like a button. DLQ-70 2026-12-29
- A question sent while DaveLLM is not running now says that the router cannot be reached, where it used to say "Failed to fetch". Regenerate, Continue and Ask again say it too. DLQ-129 2026-12-29
- The navigation no longer shows a sideways scroll bar on a Mac that always shows scroll bars, and in a narrow window the chat list gives up the keyboard focus before it closes. DLQ-129 2026-12-29
- A chat that was deleted in another window leaves the list when you come back to this one. The open chat stays. A delete or a clear that the router did not carry out now leaves the chat as it was and says so, where it used to look done. DLQ-127 2026-12-28
- A first message that is refused, because the budget is used up or it does not fit the model, no longer leaves an empty chat in the list. DLQ-148 2027-01-02
- A send that is refused, because the budget is used up or the message does not fit the model, no longer leaves its question in the chat, where a second try left it twice. DLQ-123 2026-12-28
- Search checks literal matches in titles and messages across chats. Invalid browser keys keep the connection dialog open. PDF and Word files get an explanation in chats and projects. DLQ-92, DLQ-93, DLQ-94 2026-12-26
- The app confirms saved feedback, checks photo size, explains transcription failures, hides empty cost figures and gives messages more room on phones. Dialogs wrap long names. DLQ-101, DLQ-109 2026-12-26

- A reply the model ends without any text is no longer saved as an empty bubble, counted, or sent back to the model with the next message, which could make it answer with nothing again. The app says that the model returned no text, and Ask again asks once more. An empty reply saved before this change says so in its bubble and reaches no model. For other clients, `/chat` answers 422 and the stream sends an error event. DLQ-112 2026-12-26
- Ask again no longer offers Regenerate or Continue on a reply that was not kept because its chat was cleared, deleted or changed while the model wrote. The text stays on screen with a line that says so, as after a first send, and the stream's error event carries `reason` `not_kept`. DLQ-113 2026-12-26
- A damaged chats, projects or settings file no longer costs what is in it. The router stops at its start, names the file and leaves it as it is. Before, it started with nothing and saved over the file. 2026-12-25
- Two changes saved at the same moment no longer make one of them fail or leave a file that cannot be read. 2026-12-25
- A second router on the same data folder stops at its start. Before, the two saved over each other's chats and projects. 2026-12-25
- Long chats: the summary of the earlier messages is written by the model and node that answer, covers all of them instead of the last six, is kept and used again, and no longer stops the router for everyone while it is written. Before, the first model by name on the first node wrote it. The reply bubble says when a summary is being written, and Clear deletes it. DLQ-91 2026-12-25
- Project Home no longer wipes unsaved text when a file or artifact action, or the other part's Save, loads the page again. A dot marks a part with unsaved text, and closing the page asks before it drops any. [`feb64e9`][feb64e9] [#133][pr133] 2026-12-25
- A project that could not be created keeps the text typed into its form. [`637fb07`][637fb07] [#133][pr133] 2026-12-25
- The record behind the suggestion chips keeps only values shaped like an ID, so no piece of typed text can end up in it. [`6f5d0f2`][6f5d0f2] DLQ-89 2026-12-24
- A question sent with images says after a reload how many images it had and that they were not kept, instead of showing the text [image] or nothing. [`acdb36b`][acdb36b] DLQ-77 2026-12-24
- Project Home no longer loses what is typed into it while it is still loading: its fields take no input until the project's data is shown. [`b25c5e7`][b25c5e7] DLQ-75 2026-12-24
- When the router refuses a request as not valid and says why in one sentence, the app now shows that sentence, such as a thinking setting the model does not list, where it used to say that the request was not valid and to reload the app. [`cc38932`][cc38932] DLQ-74 2026-12-24
- A reply no longer lands in a chat that was cleared or deleted while the model wrote. A deleted chat stays deleted and a cleared chat stays empty, and nothing about the reply is stored or counted toward the budget. The page keeps the text on screen and says that it was not kept. For other clients, `/chat` answers 409 and the stream's error event carries `reason` `not_kept`. [`5f40857`][5f40857] DLQ-73 2026-12-24
- Regenerate and Continue now read "without image" when the question came with an image and say why: attached images are not kept, so the model then gets only the text. Ask again is not offered there. A reply made by Regenerate, Continue or Ask again is now counted in the cost log and toward the budget like a first reply. A redo whose chat was cleared or deleted while the model wrote no longer reports a reply as saved. The copy Edit makes of a chat without a title is named from its messages and no longer stays "New Conversation (edited)". For other clients, a saved question that came with images carries `image_count`. [`4b25479`][4b25479] DLQ-59 2026-12-24
- When a model uses its whole reply length for thinking and gives no answer, the app now names a step it offers: the Thinking control with the lower settings the model lists, or the plain fact that the reply reached its length limit when there is none. It used to show the router's advice to disable thinking or increase `max_tokens`, for which the app has no control and which some models do not allow. For other clients the router's sentence now gives only advice the model allows, and the stream's error event carries `reason` `output_limit` and `lower_thinking`. [`485f891`][485f891] DLQ-58 2026-12-24
- A chat row in the list keeps the keyboard focus when the list is drawn again, and so does an action inside it. The list is built anew whenever a reply starts or ends and whenever a chat opens, and a row that had the focus used to lose it each time, so Enter on a row opened the chat and left the keyboard nowhere. [`adf162f`][adf162f] DLQ-57 2026-12-24
- Edit opens its copy at the message that was edited when an attached image, an error line or a notice sits above that message. Edit used to send the message's position on the screen, which such a bubble shifts until the chat is loaded again, so the copy could end at the wrong message or Edit was refused. The router now checks the message's text as well and copies nothing when the chat it holds does not match, and the page then loads the chat again. [`8825187`][8825187] DLQ-55 2026-12-23
- Continue puts one space between the partial reply and the new text where both are whole words, in the live reply and the saved one. A word the reply was cut inside is put back together, and where the text cannot show which it was, nothing is added. [`4c96008`][4c96008] SHOT-2 2026-12-23
- Regenerate, Continue and Ask again show Thinking while the model reasons before its first visible word. [`c0ee12d`][c0ee12d] L12 2026-12-23
- A notice that only informs closes by itself after eight seconds, but not under the pointer or the focus. One that reports a failure stays until it is dismissed. At phone width a notice no longer covers the composer. [`c7425ce`][c7425ce] L16 2026-12-23
- Opening Sources on the last reply keeps the reply's actions in view, and Jump to latest shows whenever the end of the chat is out of view. [`c277e73`][c277e73] SHOT-1 2026-12-23
- A question the router refuses, or that never reaches it, can be sent again with its images or moved back to the message box. A draft typed meanwhile is kept. [`d7e9491`][d7e9491] L17 2026-12-23
- Cancelling the API key dialog in a browser now shows a notice that a key is required. The sentence used to be written to a line nobody could see. [`6319f63`][6319f63] DLQ-37 2026-12-23
- On a touch screen the context chips, the Detailed and Compact switch, the message actions, the feedback buttons and the Connection details line are 44 px tall like every other control. A wide window too short for the side rail no longer scrolls the page, the actions under a question wrap as whole buttons at phone width, and the message box keeps its buttons on one row there. Jump to latest sits on the bottom edge of the message list and is hidden in an empty chat, so it no longer covers Send or the Node chip on a phone. [`2c7c7f6`][2c7c7f6] DLQ-36 2026-12-22
- Each dialog has an accessible name, taken from its own heading. The New project form starts with empty fields and saves trimmed text, and the page title names the open view. [`7f0e55a`][7f0e55a] DLQ-36 2026-12-22
- A reply the node cuts off by closing the stream without its final line is kept marked incomplete with the reason, so Continue is offered. Until now it was saved as a complete reply. With no visible text nothing is saved, a Regenerate or Continue that ends that way keeps the earlier reply, and the model scorecard counts it as its own kind of failure. [`6b0e562`][6b0e562] DLQ-34 2026-12-22
- A chat still called New Conversation is titled from its first user message wherever a chat path saves, so an error, a Stop, a redo or a recorded tool run leaves the same title a complete reply does. [`7e47d41`][7e47d41] DLQ-25 2026-12-22
- A reply stopped before its first visible word leaves no empty bubble. [`531fa44`][531fa44] DLQ-24 2026-12-22
- Regenerated and continued replies count in the model scorecard. [`726278f`][726278f] 2026-12-22
- Edit and Regenerate appear as soon as a reply ends. [`2e89881`][2e89881] 2026-12-22
- A streamed reply is kept through each ending. The user turn is saved before the node call, and a timeout, a dropped connection, an unexpected error or a Stop keeps the partial text, marked incomplete. [`771b948`][771b948] DLQ-01 2026-12-20
- The compact composer keeps one control row on short windows. [`8ee85d8`][8ee85d8] 2026-12-20
- Vision replies no longer come back blank when hidden thinking uses up the answer budget. [`762967b`][762967b] [#122][pr122] 2026-12-06
- A partial reply stays, marked incomplete, when the model stream fails. [`72d9699`][72d9699] [#116][pr116] 2026-11-01
- A failed model stream is reported as an error instead of a normal completion. [`6cc15fb`][6cc15fb] [#114][pr114] 2026-11-01
- A project notepad load that finishes after a project switch is ignored. [`0e37d9c`][0e37d9c] [#111][pr111] 2026-11-01
- A change is confirmed as saved only after it is written. A persistence failure is reported instead. [`b306d4b`][b306d4b] [#110][pr110] 2026-11-01
- Send is serialized before its asynchronous preparation, so one message cannot be sent twice. [`e88c91f`][e88c91f] [#102][pr102] 2026-10-28
- Console landmarks, the skip link and focus after a view change. [`92dc458`][92dc458] [#62][pr62] 2026-10-06
- Rename saves to the router for each chat, streaming redraws only the reply bubble and stops following when you scroll up, and sidebar row actions no longer move the rows. [`896a371`][896a371] [#57][pr57] 2026-10-05
- A reply that holds only a tool call shows a notice, and no empty assistant turn is saved. [`31c0f5a`][31c0f5a] [#35][pr35] 2026-09-27

#### Tool runs and tools

- When a Computer Use click misses a control of which only a thin strip shows, the model is now told where it is, as for any other control. DLQ-147 2027-01-02
- When Computer Use waits for a label such as "Saved", it no longer takes "Not saved" for it, nor a "Saved" left from before its last click. It tells the model what the label says, or that nothing shows it is new. DLQ-140 2027-01-02
- Computer Use benchmark comparisons reject mismatched or incomplete samples and return exit 3 if either score contains an unsafe try. DLQ-121 2026-12-28
- File readers and directory listings verify the items they open. Repository discovery avoids configuration includes. Computer Use rechecks the target of reviewed input. DLQ-116 through DLQ-119 2026-12-26
- The Computer Use model is told that typed text is added to what a field already holds, and to select the old text first when it should not stay. On a made up form with a real model, notes joined together in 3 of 13 tries with this text and in 5 of 5 without it. All three notes came out right in 1 of 13, so several notes in a row still mostly fail. Not tested in a real window yet. [`d60b025`][d60b025] [#144][pr144] 2026-12-26
- Web lookups that named the first link of a news page as its top story. `web.read` now marks headings and very large type with `#`, and returns a page longer than 5,000 characters in parts the model can ask for instead of cutting it off. In the Auto tool mode a question such as "whats the top story on drudge report today" now gets `web.search` and `web.read`; before, it got no tools. 2026-12-25
- A tool that is not selected for a message no longer runs when the model writes the call as text. The run stops and says why, as it did for the usual form of a call. [`81be6aa`][81be6aa] 2026-12-25
- Computer Use always asks before a control named Clear all, Go live, Fire, Take, Black out, Record, Stop show or similar, or only Go or Cut. Before, Live Auto pressed them without asking when the model called the click routine. When a Computer Use answer used up its output limit on thinking, the second try goes out with thinking off, or at the lowest level the model lists. The second try was seen to work four times with a real model on a Mac on 2026-12-26. [`cf4c100`][cf4c100] [#131][pr131] 2026-12-24
- The activity of a tool run stays under its own question when an unsent message or an error line sits above it, and no longer shows under a later question with the same words. A run saved while another chat is open takes its Return to active tool run button away at once. [`bf5a167`][bf5a167] DLQ-76 2026-12-24
- A tool run whose own task in the router fails now ends at once and says so, in the run, the chat and the saved summary, with one fixed message and the reason code `run_task_failed`. It used to stay `running` until the router dropped it an hour later, and the start of a run left no trace. The error's type name goes to the recent errors, never its text. [`a928f12`][a928f12] DLQ-56 2026-12-24
- A run whose approval nobody answers ends when the 300 seconds are over. It used to end when something next read it. [`f5c866d`][f5c866d] L15 2026-12-23
- A tool run that ends because the model called a tool that was not offered says so, in the run, the chat and the saved summary. [`cd940e7`][cd940e7] L13 2026-12-23
- A fifth tool run is refused while four runs are working, the work that follows an approval included. That work ran inside the approval request and was not counted, so more than four runs could use the nodes at once. A run that waits for an approval holds no place, and an approval is never refused for capacity, so approving runs that waited while four others work can still pass four. [`9170363`][9170363] DLQ-42 2026-12-23
- The optional PDF library of the runner is `pypdf` 7.4.2. The 6 line it was held to has no release with the fix for CVE-2026-150312, a crafted PDF that makes the reader use too much memory; the fix came in 7.2.0. `pdf.read` gives the same text and page counts on both lines for the test pages. [`89ae3fb`][89ae3fb] 2026-12-23
- Run history on a router whose Python has no `O_NOFOLLOW`, as on Windows. The run journal named that flag directly, so there no run was recorded, the count of failed writes stayed at 0 and the Cluster run list answered with an error, while the tool runs themselves went on. The journal now refuses a symlink in place of its file by itself on such a platform, writes the same bytes everywhere, and counts every failed write. Checked by taking the flag away in tests; no Windows machine has run it. [`210baac`][210baac] DLQ-51 2026-12-23
- The approval card shows the `file.edit` calls waiting behind the pending one. The list added for DLQ-23 never appeared in a real run, because the app read `queued_calls`, which is empty while a run waits for approval; the waiting calls are on the pending call. [`2e741be`][2e741be] DLQ-49 2026-12-22
- The Cluster run list counts calls requested and calls run separately, so a rejected call no longer reads as 0 tool calls. [`7e47d41`][7e47d41] DLQ-25 2026-12-22
- A run whose approval lapsed ends as expired. [`40af59d`][40af59d] DLQ-03 2026-12-20
- Bounded Git pipe capture and timeouts work on Windows. [`103b723`][103b723] 2026-12-20
- The qualified file tools keep their root containment through the final read or write. [`9b39e9b`][9b39e9b] [#117][pr117] 2026-11-01
- The Git tools refuse special files in discovery metadata and in object alternates before Git runs, linked worktrees included. [`3395971`][3395971] [#105][pr105] 2026-11-01; [`99a86e0`][99a86e0] [#109][pr109] 2026-11-01; [`14a241d`][14a241d] [#103][pr103] 2026-10-29
- A tool call written as reply text is not saved; the run nudges once for a real call. [`ea2bc48`][ea2bc48] [#92][pr92] 2026-10-17
- The Tools100 job runner boundaries are hardened. [`8e8bc3c`][8e8bc3c] [#72][pr72] 2026-10-07
- The live evaluation runner no longer reports a false positive when its disposable root sits behind a symlink, and its setup Git no longer leaves auto maintenance running during the Git cases. [`7f4fb39`][7f4fb39] [#55][pr55] 2026-10-04; [`544a2a6`][544a2a6] [#36][pr36] 2026-09-27
- `file.edit` counts overlapping matches of `old_text` and refuses overlapping edits. [`8a5f06a`][8a5f06a] [#52][pr52] 2026-10-02
- Findings from the security review of the Git tools. [`af28043`][af28043] [#30][pr30] 2026-09-25
- A folder modification time side channel in the extended file discovery tools is closed. [`4ce7dfc`][4ce7dfc] [#21][pr21] 2026-09-25
- Shell cancellation treats a process group that holds only zombies as stopped. [`4e7667c`][4e7667c] [#16][pr16] 2026-09-24

#### Nodes and models

- A reply of a node has a size limit, and a streamed one ends after an hour (`DAVE_NODE_STREAM_TIMEOUT`) also when the node keeps sending. [`81be6aa`][81be6aa] 2026-12-25
- The model scorecard counts a reply that used its whole output limit with nothing to show, on every chat route, and names it, instead of leaving it out or counting it as a success. [`3158118`][3158118] DLQ-79 2026-12-24
- `/chat` and `/eval/chat` rebuild a model inventory lost to a router restart, as the stream already did. [`3c91704`][3c91704] DLQ-06 2026-12-20
- The hourly summarizer runs off the event loop, so the router keeps answering while it works. [`513dd7e`][513dd7e] DLQ-04 2026-12-20
- A model inventory that arrives after the node selection changed is discarded. [`fd33290`][fd33290] [#115][pr115] 2026-11-01
- The app recovers its model inventory after the backend restarts. [`f5effec`][f5effec] [#96][pr96] 2026-10-18
- The total node deadline holds as a wall clock, during blocked reads too, and a streamed error body is read within the first chunk budget. [`7cf5fce`][7cf5fce] [#44][pr44] 2026-09-27; [`bfa0cb6`][bfa0cb6] [#41][pr41] 2026-09-27

#### Images

- When the router cannot be reached, the image dialog says so in plain words instead of showing the browser's error text or nothing. [`e5c3604`][e5c3604] DLQ-78 2026-12-24
- On a phone the image dialog stays inside the screen. Its rows of buttons and the gallery heading wrap, and the two fields of a row share its width, the file field for a source image among them. The dialog used to be wider than a narrow screen and scrolled sideways, more so once Image to image or Inpaint was chosen, so a part of each row and of the status line was cut off. On a desktop the dialog looks as before. [`b40b918`][b40b918] L24 2026-12-24
- An image manifest's `model.workflow_version` names the graph that made the image. Text to image on the Turbo noise schedule, added on 2026-11-24, was saved under the labels of the regular sampler graph (`sdxl-turbo-draft-v2`, `sdxl-turbo-quality-v2`). It now has labels of its own, `sdxl-turbo-draft-v3` and `sdxl-turbo-quality-v3`, and a test holds every label to its graph. In manifests saved in between, `settings.scheduler` `auto` with ten steps or fewer on the SDXL Turbo checkpoint marks the Turbo schedule. Older manifests are read as they are. [`3114f60`][3114f60] DLQ-43 2026-12-23
- `python scripts/check_image_generation.py --stub` no longer fails now and then at its cancel step. The stub generator answered at once, so the job to cancel could already be finished. [`2c6528b`][2c6528b] 2026-12-23
- Reading the image library no longer deletes files. Retention runs only through `POST /image/prune`. [`c7ebb51`][c7ebb51] DLQ-09 2026-12-20

#### Launcher and operations

- The macOS launcher has a check to run before a restart, `zsh scripts/macos/launch-davellm.sh --check`. It names each required node that Tailscale does not list, and starts nothing. An unknown option is refused, where it used to open the app. L18 2026-12-28
- Windows node setup binds Ollama to the local machine. The [node guide](deploy/README.md) explains how to reach it through authenticated SSH. DLQ-115 2026-12-26

- Stored pictures, exports and Computer Use frames are sent with nosniff and a fixed type, and the wallboard's own server sends the referrer and permissions headers. [`ecf14ce`][ecf14ce] DLQ-80 2026-12-24
- The Node lockfile moves the transitive package `semver` to 7.8.6, which clears the one finding `npm audit` reported (moderate, a slow regular expression in range parsing). [`89ae3fb`][89ae3fb] 2026-12-23
- `node_status_monitor.py` parses status samples without silently dropping nodes. [`7e4a1f3`][7e4a1f3] [#100][pr100] 2026-10-28
- The macOS launcher wrapper exits after it hands off to the desktop app, and overlapping detached launches are guarded before the backend starts. [`f10897f`][f10897f] [#94][pr94] 2026-10-17

### Removed

- `POST /tools/agent/run`, `POST /tools/agent/resume` and `POST /models/download`, which the app did not call. [INTEGRATION.md](INTEGRATION.md#retired-routes) names what replaces each. A router started without `DAVE_NODES` lists no nodes instead of two made up ones, and one Windows setup script takes the place of eight, each written for one node. DLQ-45 2026-12-28
- FastAPI's own documentation pages `/docs` and `/redoc`, and the schema at `/openapi.json`. They answered without a key, and the two pages loaded scripts from a public CDN. The app did not use them. R7 2026-12-28
- Four controls in the app that did nothing: the Max cost and Min quality inputs, the Router Stats box, the Monitoring link in the top bar with its badge, and the Hugging Face download form in the Cluster view. The first three had been hidden since the console redesign of October 1 while their code kept running, and the badge asked the router for monitoring data once a minute. The page now asks for that data only for the Cluster view. What the inputs and the stats box kept in the browser is cleared at startup. The router's `POST /models/download` route is unchanged. [`6319f63`][6319f63] DLQ-37 2026-12-23
- The tracked projects file `dave_projects.json` and two personal sample files at the repository root. [docs/examples/dave_projects.example.json](docs/examples/dave_projects.example.json) shows the shape of the projects file with made-up records. A router that uses a fresh clone as its data folder, the default when `DAVE_DATA_DIR` is unset, now starts with no projects. The three files stay in the history of the repository. In a checkout that is also the data folder, a pull removes an unchanged `dave_projects.json` and stops on a changed one: move the file aside, pull, and put it back. [`e6a2b12`][e6a2b12] DLQ-27 2026-12-22
- `POST /route/decision` and `POST /route/decision/cascade`. The app did not call them. [`a119351`][a119351] DLQ-17 2026-12-22
- `GET /search`. Search terms no longer travel in a URL; use `POST /search`. [`46b7822`][46b7822] [#91][pr91] 2026-10-17
- `GET /conversations/{conversation_id}/memories`. Use `POST /conversations/{conversation_id}/memories`. [`ce663a9`][ce663a9] [#88][pr88] 2026-10-15
- Node configuration and the active conversation count in the public `/health` answer, which now returns status and version only. [`179a79c`][179a79c] [#61][pr61] 2026-10-06
- Browser copies of conversations and feedback text in `localStorage`, and the model preference on conversation templates, which pointed at hardcoded local model paths. The router is the only conversation source. [`e7fa5d8`][e7fa5d8] [#5][pr5] 2026-09-10

[389a037]: https://github.com/DaveHomeAssist/DaveLLM/commit/389a0373ed97c1ed8698055ab89d332bbfd73d2a
[d5f0b36]: https://github.com/DaveHomeAssist/DaveLLM/commit/d5f0b36fe23330156e1ff95c4504ed82ed97b627
[feb64e9]: https://github.com/DaveHomeAssist/DaveLLM/commit/feb64e9cac09e2b78cb16f93b2f509c1272fbc05
[81be6aa]: https://github.com/DaveHomeAssist/DaveLLM/commit/81be6aa85d859ff21fcc935a00d98574798f9f32
[048c1df]: https://github.com/DaveHomeAssist/DaveLLM/commit/048c1df396b8d1b4853ca4a72f43d083927451a0
[505fc91]: https://github.com/DaveHomeAssist/DaveLLM/commit/505fc91aebfbd274b35382e62a60851ebf2c05e1
[637fb07]: https://github.com/DaveHomeAssist/DaveLLM/commit/637fb07a9c1f3c9fbd4a068ed9a3162b346e5516
[09b9f8e]: https://github.com/DaveHomeAssist/DaveLLM/commit/09b9f8e1a86ab66496909b4bf6ab7e2cf5d750d8
[9685274]: https://github.com/DaveHomeAssist/DaveLLM/commit/96852741332e8788dc9f07fa8c28be0840785a93
[6f5d0f2]: https://github.com/DaveHomeAssist/DaveLLM/commit/6f5d0f2c942a0979613ed5046bf873192a1fbb4f
[cf4c100]: https://github.com/DaveHomeAssist/DaveLLM/commit/cf4c100081a6774d5424a2c55dc084854855a224
[9265f9d]: https://github.com/DaveHomeAssist/DaveLLM/commit/9265f9de49ef22bf2b92dcef4c25468ffd4a9360
[ecf14ce]: https://github.com/DaveHomeAssist/DaveLLM/commit/ecf14ce9cb5f2e8f8359a7c7d3594ac0408016f3
[3158118]: https://github.com/DaveHomeAssist/DaveLLM/commit/3158118eba9199bb76fb1861b9cb8d21f246e38b
[e5c3604]: https://github.com/DaveHomeAssist/DaveLLM/commit/e5c36042a327cbc97769fb9d460c36465cedc5b1
[acdb36b]: https://github.com/DaveHomeAssist/DaveLLM/commit/acdb36bc7efab91ac6cfc1aa0066a3f9d220604d
[bf5a167]: https://github.com/DaveHomeAssist/DaveLLM/commit/bf5a16709cd0a423eaca70760137d3f18a79a806
[b25c5e7]: https://github.com/DaveHomeAssist/DaveLLM/commit/b25c5e7ae72db4c6dc6564a8527f2fd33b01d58c
[cc38932]: https://github.com/DaveHomeAssist/DaveLLM/commit/cc389320b9d83b7c5412cf0ac8c6bc70fad73e88
[5f40857]: https://github.com/DaveHomeAssist/DaveLLM/commit/5f4085788682269f0f5925eefb4316ba2a3b49fe
[b680e69]: https://github.com/DaveHomeAssist/DaveLLM/commit/b680e69aa27ecc3f3ed0f72eb1f5d4169911e2d2
[b18d27a]: https://github.com/DaveHomeAssist/DaveLLM/commit/b18d27aad34c2a1539f09da0368759e0402d9680
[e7fa5d8]: https://github.com/DaveHomeAssist/DaveLLM/commit/e7fa5d8e0d8f4c6364165836395d8c4709fd8df9
[40e0338]: https://github.com/DaveHomeAssist/DaveLLM/commit/40e03382dc185e4991b3e3223018d1044a55f869
[52dd346]: https://github.com/DaveHomeAssist/DaveLLM/commit/52dd3463057190c449f2f3b6efc9b70f92f24357
[b667946]: https://github.com/DaveHomeAssist/DaveLLM/commit/b6679468e6b53b86d82c2d8ac7a72ac415510b91
[7d510b9]: https://github.com/DaveHomeAssist/DaveLLM/commit/7d510b9eb6e0212440ad72130fe23df10bf5d3ae
[7bee8a9]: https://github.com/DaveHomeAssist/DaveLLM/commit/7bee8a9f940d70e6b6fa7270e88a2e72b45bd80a
[2b8d778]: https://github.com/DaveHomeAssist/DaveLLM/commit/2b8d778f7eb7dd019ea72e4ae2292f87b0a3c0e8
[1662021]: https://github.com/DaveHomeAssist/DaveLLM/commit/16620214335c735fe947a9347d15620d2a2272a7
[329c4f7]: https://github.com/DaveHomeAssist/DaveLLM/commit/329c4f70b86a61fdbc11bc738565f341ff4ce85c
[59bb5c6]: https://github.com/DaveHomeAssist/DaveLLM/commit/59bb5c667a446cf17c5044299c1c1865ded4b829
[4e7667c]: https://github.com/DaveHomeAssist/DaveLLM/commit/4e7667c67eb3644f57cb2d34b0da7f4ac6cfb413
[af11365]: https://github.com/DaveHomeAssist/DaveLLM/commit/af1136546fdb2dbc5a3375e1924eb505a52f263f
[ebcd823]: https://github.com/DaveHomeAssist/DaveLLM/commit/ebcd823eb7f0b43fb164c629ad7e46b3031ef9f4
[1285693]: https://github.com/DaveHomeAssist/DaveLLM/commit/12856938dd9affabef8b070aeaeb733fb3bf4894
[e582e10]: https://github.com/DaveHomeAssist/DaveLLM/commit/e582e105d151c254b858766865605675422496ad
[4ce7dfc]: https://github.com/DaveHomeAssist/DaveLLM/commit/4ce7dfcf051f7d32cb244afa9964f4d4c65c63f4
[6f513fd]: https://github.com/DaveHomeAssist/DaveLLM/commit/6f513fd08b833a675aa858d8fb9cf5307ac7dc0a
[8d0471b]: https://github.com/DaveHomeAssist/DaveLLM/commit/8d0471b8859380a81aa63c6180f1d402878d31dd
[f1341c5]: https://github.com/DaveHomeAssist/DaveLLM/commit/f1341c5396e5275a630ae15b022003be3d62f781
[f87489b]: https://github.com/DaveHomeAssist/DaveLLM/commit/f87489b10fb873a7a89cabf7008d21ffb8f5d991
[fcf4a0f]: https://github.com/DaveHomeAssist/DaveLLM/commit/fcf4a0f87d9cb5202f7cf7487734e50a71e92c1e
[af28043]: https://github.com/DaveHomeAssist/DaveLLM/commit/af280432fdcb5c72a380c11a73e0b01ddb72cba4
[f6a672f]: https://github.com/DaveHomeAssist/DaveLLM/commit/f6a672f872dd19ab9183c578995ccdf51f509f09
[a927755]: https://github.com/DaveHomeAssist/DaveLLM/commit/a92775516e3f429820bbcbce631277905bedc1b5
[544a2a6]: https://github.com/DaveHomeAssist/DaveLLM/commit/544a2a6e8cb8839360cc96e0c8dcd7e66c587e03
[c627413]: https://github.com/DaveHomeAssist/DaveLLM/commit/c627413ecf8828e483c5334bace56330292e7f5d
[962be33]: https://github.com/DaveHomeAssist/DaveLLM/commit/962be331de0cc292d84047c8b41158e664ba0f1e
[31c0f5a]: https://github.com/DaveHomeAssist/DaveLLM/commit/31c0f5ad7ecb6c1243e5515184c88deb29fd7770
[bd3395b]: https://github.com/DaveHomeAssist/DaveLLM/commit/bd3395bccbfef7162f99f4ee34c21bd4c1a369bf
[7de4224]: https://github.com/DaveHomeAssist/DaveLLM/commit/7de4224b056292729ef6e24cb78539c8399062ea
[9903be1]: https://github.com/DaveHomeAssist/DaveLLM/commit/9903be133657e6441b60bba638d10ee0417ecaf7
[93aa3d4]: https://github.com/DaveHomeAssist/DaveLLM/commit/93aa3d471931ab9095ee9da4f90b87edff29288b
[bfa0cb6]: https://github.com/DaveHomeAssist/DaveLLM/commit/bfa0cb6eda0978f21e4ca5f46b655bb59f31b175
[29fbb3a]: https://github.com/DaveHomeAssist/DaveLLM/commit/29fbb3a4381491736ce1bb1a19ec76878894c4b8
[f42244c]: https://github.com/DaveHomeAssist/DaveLLM/commit/f42244c19dffaaf20d0f75cad166dd4e715794cf
[7cf5fce]: https://github.com/DaveHomeAssist/DaveLLM/commit/7cf5fcecca33f67bcb9a64b26bd769b03a403ce9
[19eb774]: https://github.com/DaveHomeAssist/DaveLLM/commit/19eb774e75cb9e6f1de33c450342084004c8b07e
[2182588]: https://github.com/DaveHomeAssist/DaveLLM/commit/2182588c6337f57a1373a54e5659d9e8e3fc691b
[2381c1b]: https://github.com/DaveHomeAssist/DaveLLM/commit/2381c1b928cead053b2e9203d9d55d80a1700bc3
[8a5f06a]: https://github.com/DaveHomeAssist/DaveLLM/commit/8a5f06a26ff98c8925ec266148e56e457318269f
[6e0a6cc]: https://github.com/DaveHomeAssist/DaveLLM/commit/6e0a6ccc9c19df27e125ff51a8f3a752e77152bb
[7f4fb39]: https://github.com/DaveHomeAssist/DaveLLM/commit/7f4fb396c746b0f95ff14b5891f7f2febc13e4d4
[abe9f27]: https://github.com/DaveHomeAssist/DaveLLM/commit/abe9f2746bebb29d9731e788822db823f081c0a4
[896a371]: https://github.com/DaveHomeAssist/DaveLLM/commit/896a371a79b4c193f55c918a3b1e10431cd3c1d7
[2a2df35]: https://github.com/DaveHomeAssist/DaveLLM/commit/2a2df35e8628a3688186087b3a9f1faac9002547
[179a79c]: https://github.com/DaveHomeAssist/DaveLLM/commit/179a79c0459a77976249bbf1f7a3672496726dcc
[0dc9f68]: https://github.com/DaveHomeAssist/DaveLLM/commit/0dc9f68fa4946a09f2e64a953c3c4d2ac6025452
[92dc458]: https://github.com/DaveHomeAssist/DaveLLM/commit/92dc458019a8c1c3aeb8950ab5d7a65b1848fc7e
[4dc477c]: https://github.com/DaveHomeAssist/DaveLLM/commit/4dc477ce218232b020f1a0bd13b3facde4668891
[8e8bc3c]: https://github.com/DaveHomeAssist/DaveLLM/commit/8e8bc3cb62cbd83aa9de7a56dcf036446734b8c5
[e579f1f]: https://github.com/DaveHomeAssist/DaveLLM/commit/e579f1f0a5c41186d4e4fc0e73bb20217bcf6a45
[203a427]: https://github.com/DaveHomeAssist/DaveLLM/commit/203a42732afd90235b3289522f09ab7e36babb71
[2ae84c0]: https://github.com/DaveHomeAssist/DaveLLM/commit/2ae84c04620aa2da5353dc0cf44c49fd44c1b088
[aa4e351]: https://github.com/DaveHomeAssist/DaveLLM/commit/aa4e351253b62b7b7e87faa170663d7cf44d38ed
[7726f02]: https://github.com/DaveHomeAssist/DaveLLM/commit/7726f028f030b25ed98ba27828ca28b9b47a6fef
[3255711]: https://github.com/DaveHomeAssist/DaveLLM/commit/325571108af1348af899a143a89822caae9ec313
[b34e69b]: https://github.com/DaveHomeAssist/DaveLLM/commit/b34e69b7c132ce9d3b49d79d66ee852a86c666ba
[3e0b76b]: https://github.com/DaveHomeAssist/DaveLLM/commit/3e0b76b11972b223b7f27484d60d05e12e12f2d8
[cfc4bf2]: https://github.com/DaveHomeAssist/DaveLLM/commit/cfc4bf2edfa1f974aa1d0d17cfafc4f1ca47deb1
[ce663a9]: https://github.com/DaveHomeAssist/DaveLLM/commit/ce663a928a11ec2a51aa4008682c50fbaedef5f8
[5f88b5e]: https://github.com/DaveHomeAssist/DaveLLM/commit/5f88b5ec4c56b0c3beee4fd302c3f880d24b16ae
[f10897f]: https://github.com/DaveHomeAssist/DaveLLM/commit/f10897f8e21123245d44545c407b6328d4fec87b
[46b7822]: https://github.com/DaveHomeAssist/DaveLLM/commit/46b7822ae8dad8794666b8609b3c763a9ec795f4
[ea2bc48]: https://github.com/DaveHomeAssist/DaveLLM/commit/ea2bc48726cf9badac82f2c1d53c529ec2ec0727
[be41960]: https://github.com/DaveHomeAssist/DaveLLM/commit/be41960e9baa4f9a863f518f06fe6fd6cfe6b9d5
[f5effec]: https://github.com/DaveHomeAssist/DaveLLM/commit/f5effec4024e33f0d09b89b4024c356ad58d481e
[b3709af]: https://github.com/DaveHomeAssist/DaveLLM/commit/b3709af5d4c5e8e5bb8a0f1117d6305d1ab70964
[8850997]: https://github.com/DaveHomeAssist/DaveLLM/commit/8850997348a9508124c5e49f77fca9ff18b387cb
[e88c91f]: https://github.com/DaveHomeAssist/DaveLLM/commit/e88c91fe12e75d5f25afa53a597f334953536e71
[7e4a1f3]: https://github.com/DaveHomeAssist/DaveLLM/commit/7e4a1f3ce3cca149e0d879f7b3bfff21cbf3c276
[14a241d]: https://github.com/DaveHomeAssist/DaveLLM/commit/14a241d06e1c137923f6d35e690e72a1593ea44f
[c527059]: https://github.com/DaveHomeAssist/DaveLLM/commit/c527059a2319393cdea1de784c0e42622fbab7a2
[3395971]: https://github.com/DaveHomeAssist/DaveLLM/commit/339597140d70539c3ddc30be8d6a5f020fa742e5
[99a86e0]: https://github.com/DaveHomeAssist/DaveLLM/commit/99a86e0ea2f6dceb66ebe001a80b1457bc2eeb4e
[b306d4b]: https://github.com/DaveHomeAssist/DaveLLM/commit/b306d4bcd87d1775147b8cea281c59101415b22d
[0e37d9c]: https://github.com/DaveHomeAssist/DaveLLM/commit/0e37d9c440f9ccb6e92c65373983339006c9d5f8
[57ba463]: https://github.com/DaveHomeAssist/DaveLLM/commit/57ba4636142208bb79b07dd374063bba210d52a2
[6cc15fb]: https://github.com/DaveHomeAssist/DaveLLM/commit/6cc15fb9b6e9030fbeeae9896328d0e00f82dd9f
[fd33290]: https://github.com/DaveHomeAssist/DaveLLM/commit/fd33290c03c4c9ca919ab22cd00e13751e0d13d8
[72d9699]: https://github.com/DaveHomeAssist/DaveLLM/commit/72d969906fc45314244ddebebbd2f5fba86bb277
[9b39e9b]: https://github.com/DaveHomeAssist/DaveLLM/commit/9b39e9b885372962ddebeb22c7702dfbd4089c8e
[fc89c27]: https://github.com/DaveHomeAssist/DaveLLM/commit/fc89c27f6a756e96722f31eb1e683821e9300845
[3dcaa7c]: https://github.com/DaveHomeAssist/DaveLLM/commit/3dcaa7c2c90710f6200177ea380e61062cd12116
[3e880f7]: https://github.com/DaveHomeAssist/DaveLLM/commit/3e880f7865dff8a6367ba31605e8454f32f600c4
[dbab3c4]: https://github.com/DaveHomeAssist/DaveLLM/commit/dbab3c4d7b7b3aa0940da7eba3995b3e69a1ba5c
[94af041]: https://github.com/DaveHomeAssist/DaveLLM/commit/94af041de064d4312d85405f81a5cca00c059551
[762967b]: https://github.com/DaveHomeAssist/DaveLLM/commit/762967b48c49e76b27965df74556b2f9bbffee4f
[103b723]: https://github.com/DaveHomeAssist/DaveLLM/commit/103b723bc5c62190afc226193c5a012d9d6af27d
[3b40b0f]: https://github.com/DaveHomeAssist/DaveLLM/commit/3b40b0fbe18ed57daee8644b9e82ecde5ce6a0e9
[72cf557]: https://github.com/DaveHomeAssist/DaveLLM/commit/72cf557889bcd4b04e3384426964732bfb113c7c
[9020cc3]: https://github.com/DaveHomeAssist/DaveLLM/commit/9020cc3c8c176f7a0a7774bb32190954988ea0c8
[8ee85d8]: https://github.com/DaveHomeAssist/DaveLLM/commit/8ee85d802604319ba2e60284b0b14218a7395a87
[513dd7e]: https://github.com/DaveHomeAssist/DaveLLM/commit/513dd7eaca9886b3cf5eb9aa9ae764655c3eff14
[40af59d]: https://github.com/DaveHomeAssist/DaveLLM/commit/40af59dd80a36d91c2ac158d8092991901342ffa
[66a12dc]: https://github.com/DaveHomeAssist/DaveLLM/commit/66a12dca8f439358283c16eae5900d029dd03949
[771b948]: https://github.com/DaveHomeAssist/DaveLLM/commit/771b948ec2d9643052bd3b8f565f24116f48b08c
[3c91704]: https://github.com/DaveHomeAssist/DaveLLM/commit/3c91704c0b5bff91234b62d4ea547d09509d445b
[d6da969]: https://github.com/DaveHomeAssist/DaveLLM/commit/d6da969ce345f896d8bc55439d9de04c513f6187
[c7ebb51]: https://github.com/DaveHomeAssist/DaveLLM/commit/c7ebb5188ba84b06e928b1274e8112d588e74685
[e9a902c]: https://github.com/DaveHomeAssist/DaveLLM/commit/e9a902cf587a5d66062d576090b665339d98811c
[5ac7fb9]: https://github.com/DaveHomeAssist/DaveLLM/commit/5ac7fb988cc83a5a623b5cf533097eca3f8e1b40
[9bf72dd]: https://github.com/DaveHomeAssist/DaveLLM/commit/9bf72dda177b9a10c2ac8fa6f13e36c2253b591c
[9412144]: https://github.com/DaveHomeAssist/DaveLLM/commit/941214472f4f20bd2f9941d52113336f63204320
[0afe488]: https://github.com/DaveHomeAssist/DaveLLM/commit/0afe488efb31a73cf87e8b172331e6cbf6f51125
[226879e]: https://github.com/DaveHomeAssist/DaveLLM/commit/226879e67f24f93085475833a7072ed281e075b1
[6eae0cc]: https://github.com/DaveHomeAssist/DaveLLM/commit/6eae0ccfd4b8aab3545c862da91d0dc38aee36f4
[d91a6bd]: https://github.com/DaveHomeAssist/DaveLLM/commit/d91a6bd974ce18e8a6a1bf1ebf0e1ee7874f77a0
[93e419f]: https://github.com/DaveHomeAssist/DaveLLM/commit/93e419f254daf2a001831403cbede6ff150b05e5
[bec0950]: https://github.com/DaveHomeAssist/DaveLLM/commit/bec095061549b0994bbcdcd6a4ac14d0d190fff8
[61becdd]: https://github.com/DaveHomeAssist/DaveLLM/commit/61becdd5e7a021585095c5b967513f0c0e0f8cbf
[cb1c92a]: https://github.com/DaveHomeAssist/DaveLLM/commit/cb1c92a329aa5a9db72383354d81c1120edba715
[a445cf2]: https://github.com/DaveHomeAssist/DaveLLM/commit/a445cf2e3e72a0a57104c2d734a0e0e07fb00bff
[a119351]: https://github.com/DaveHomeAssist/DaveLLM/commit/a119351d1148fe3085e8970a994df29c308687db
[2e89881]: https://github.com/DaveHomeAssist/DaveLLM/commit/2e8988114e5d9362cbf7a4f0efce75c6f4237664
[726278f]: https://github.com/DaveHomeAssist/DaveLLM/commit/726278f37b609515f77a98fe4f7a85ddd66f44a9
[ccd3ebd]: https://github.com/DaveHomeAssist/DaveLLM/commit/ccd3ebd33fef499c22f2e64a0ef8b8688a0e8d4e
[531fa44]: https://github.com/DaveHomeAssist/DaveLLM/commit/531fa449f0be5e3a99d26e0dd123018610ae6dd5
[7e47d41]: https://github.com/DaveHomeAssist/DaveLLM/commit/7e47d41d43c0c88d6c6640c7f29e843684730177
[e6a2b12]: https://github.com/DaveHomeAssist/DaveLLM/commit/e6a2b1296c47fcd172cc13b242d894dbf4fed949
[2e741be]: https://github.com/DaveHomeAssist/DaveLLM/commit/2e741be013625c20da75e27b1b1db2f5e6bc01bc
[eea0811]: https://github.com/DaveHomeAssist/DaveLLM/commit/eea08118487e4011b54d2e05ffeeec1a63b8a57a
[23b1499]: https://github.com/DaveHomeAssist/DaveLLM/commit/23b1499834e224ff9ecdb436f67449535b2f6054
[bae2e34]: https://github.com/DaveHomeAssist/DaveLLM/commit/bae2e3445a76e8721fa8075ae71f0c3548dd5746
[6b0e562]: https://github.com/DaveHomeAssist/DaveLLM/commit/6b0e5622903c2930a7dab15a581d0ceaf992e7b4
[1e51cdf]: https://github.com/DaveHomeAssist/DaveLLM/commit/1e51cdfc3b2857f1364bd135dcca12f8b783a0be
[7f0e55a]: https://github.com/DaveHomeAssist/DaveLLM/commit/7f0e55a644697399fa503db3015934ccf4c08927
[97d4193]: https://github.com/DaveHomeAssist/DaveLLM/commit/97d4193af0af304c24d118883c3b46368eec4451
[30df4c4]: https://github.com/DaveHomeAssist/DaveLLM/commit/30df4c48554ea4807d3d656ae4aa8f8b297d4fc1
[bdb2761]: https://github.com/DaveHomeAssist/DaveLLM/commit/bdb2761f7f5f12bf9bfa6a1d9ff652d4460fa7c6
[2190d19]: https://github.com/DaveHomeAssist/DaveLLM/commit/2190d19bed4b668770401efcc07267abb79a9533
[da7966d]: https://github.com/DaveHomeAssist/DaveLLM/commit/da7966db624714ed9588443b26e2dc46d11ae5d3
[2c7c7f6]: https://github.com/DaveHomeAssist/DaveLLM/commit/2c7c7f65079eec2ad4d60a242d04be8cae668d7b
[6319f63]: https://github.com/DaveHomeAssist/DaveLLM/commit/6319f631adf620008f484ff89d2a817a5bc385f6
[f126b9b]: https://github.com/DaveHomeAssist/DaveLLM/commit/f126b9b4d5e84d61168ceea76955c489e1e51e0f
[76adf7f]: https://github.com/DaveHomeAssist/DaveLLM/commit/76adf7fd5a12cddcabd771e03b3312f1f6274145
[210baac]: https://github.com/DaveHomeAssist/DaveLLM/commit/210baacd7c48e2da9061c0585757e732f5b62e72
[89ae3fb]: https://github.com/DaveHomeAssist/DaveLLM/commit/89ae3fbcd3304ac35b5a28d0e44e30a98ffc159f
[b83f999]: https://github.com/DaveHomeAssist/DaveLLM/commit/b83f9991b397cf9efce99bf5f6b17e291c2a794c
[9170363]: https://github.com/DaveHomeAssist/DaveLLM/commit/91703632870baeb78f1ea1f85eb46042ebc43c4a
[2c6528b]: https://github.com/DaveHomeAssist/DaveLLM/commit/2c6528b9a05b4f2d9104d79771ed7870fa695177
[3114f60]: https://github.com/DaveHomeAssist/DaveLLM/commit/3114f6068d3f88e69ee5bc8fd13b712f02952438
[d7e9491]: https://github.com/DaveHomeAssist/DaveLLM/commit/d7e94917cc50c2d74b2641cf1b3d49a4cf1dd64b
[c277e73]: https://github.com/DaveHomeAssist/DaveLLM/commit/c277e73e06ae872b6b0ce3e266c5f3cd0e9c879a
[c7425ce]: https://github.com/DaveHomeAssist/DaveLLM/commit/c7425ce9b6855b2733123915642bc1272e56d405
[cd940e7]: https://github.com/DaveHomeAssist/DaveLLM/commit/cd940e74aa924297db76dda3ac391ff22e6d27ad
[f5c866d]: https://github.com/DaveHomeAssist/DaveLLM/commit/f5c866df650c34d3f76412d03da0f9969b8cabdc
[c0ee12d]: https://github.com/DaveHomeAssist/DaveLLM/commit/c0ee12d1780872abe662a0452f43ab2eccf24ab9
[4c96008]: https://github.com/DaveHomeAssist/DaveLLM/commit/4c96008b72c8f6a820ec8be1a0c2edfb4f52b496
[8825187]: https://github.com/DaveHomeAssist/DaveLLM/commit/88251871857e9983515fbf4e9e58ca851146d8f7
[395d0d9]: https://github.com/DaveHomeAssist/DaveLLM/commit/395d0d9a4f24a2a494fb130a5cae4337673cb1e8
[a928f12]: https://github.com/DaveHomeAssist/DaveLLM/commit/a928f12b357da6ed3f665d101f42d1cdcd75d7e7
[adf162f]: https://github.com/DaveHomeAssist/DaveLLM/commit/adf162f34b7b4d03c01658e0a880dbab6c7d0bd7
[485f891]: https://github.com/DaveHomeAssist/DaveLLM/commit/485f891ae6d9243ba302de8f8283a70ca85c5d07
[6533ec2]: https://github.com/DaveHomeAssist/DaveLLM/commit/6533ec2ec278151179e499375b8e7e44d7cac0e3
[66fcaca]: https://github.com/DaveHomeAssist/DaveLLM/commit/66fcaca3daa83e729b2afa55f6b8c4901c87ea06
[ce22bb8]: https://github.com/DaveHomeAssist/DaveLLM/commit/ce22bb86f42945b177f18dcc40623362cff941ba
[4b25479]: https://github.com/DaveHomeAssist/DaveLLM/commit/4b25479554631fc45df9bee59826bc1857ea55d0
[b2fb797]: https://github.com/DaveHomeAssist/DaveLLM/commit/b2fb7978fb5316dd02819bd0bb47a1a21d22edce
[b40b918]: https://github.com/DaveHomeAssist/DaveLLM/commit/b40b91855629c24b39ec3987eb19f67ccf85ac6a
[48928b2]: https://github.com/DaveHomeAssist/DaveLLM/commit/48928b2d7c58d3b2996a5b5f59c45e5b4d902799
[d60b025]: https://github.com/DaveHomeAssist/DaveLLM/commit/d60b0252ac1ac506927ded49de5e4514581b1693
[4069edd]: https://github.com/DaveHomeAssist/DaveLLM/commit/4069edd4202ca54ee3bcc5dedb760b919feb2c4f
[pr144]: https://github.com/DaveHomeAssist/DaveLLM/pull/144
[pr142]: https://github.com/DaveHomeAssist/DaveLLM/pull/142
[pr133]: https://github.com/DaveHomeAssist/DaveLLM/pull/133
[pr131]: https://github.com/DaveHomeAssist/DaveLLM/pull/131
[pr130]: https://github.com/DaveHomeAssist/DaveLLM/pull/130
[pr5]: https://github.com/DaveHomeAssist/DaveLLM/pull/5
[pr6]: https://github.com/DaveHomeAssist/DaveLLM/pull/6
[pr7]: https://github.com/DaveHomeAssist/DaveLLM/pull/7
[pr8]: https://github.com/DaveHomeAssist/DaveLLM/pull/8
[pr9]: https://github.com/DaveHomeAssist/DaveLLM/pull/9
[pr10]: https://github.com/DaveHomeAssist/DaveLLM/pull/10
[pr11]: https://github.com/DaveHomeAssist/DaveLLM/pull/11
[pr12]: https://github.com/DaveHomeAssist/DaveLLM/pull/12
[pr13]: https://github.com/DaveHomeAssist/DaveLLM/pull/13
[pr14]: https://github.com/DaveHomeAssist/DaveLLM/pull/14
[pr15]: https://github.com/DaveHomeAssist/DaveLLM/pull/15
[pr16]: https://github.com/DaveHomeAssist/DaveLLM/pull/16
[pr18]: https://github.com/DaveHomeAssist/DaveLLM/pull/18
[pr19]: https://github.com/DaveHomeAssist/DaveLLM/pull/19
[pr20]: https://github.com/DaveHomeAssist/DaveLLM/pull/20
[pr21]: https://github.com/DaveHomeAssist/DaveLLM/pull/21
[pr22]: https://github.com/DaveHomeAssist/DaveLLM/pull/22
[pr23]: https://github.com/DaveHomeAssist/DaveLLM/pull/23
[pr24]: https://github.com/DaveHomeAssist/DaveLLM/pull/24
[pr25]: https://github.com/DaveHomeAssist/DaveLLM/pull/25
[pr28]: https://github.com/DaveHomeAssist/DaveLLM/pull/28
[pr30]: https://github.com/DaveHomeAssist/DaveLLM/pull/30
[pr31]: https://github.com/DaveHomeAssist/DaveLLM/pull/31
[pr32]: https://github.com/DaveHomeAssist/DaveLLM/pull/32
[pr33]: https://github.com/DaveHomeAssist/DaveLLM/pull/33
[pr34]: https://github.com/DaveHomeAssist/DaveLLM/pull/34
[pr35]: https://github.com/DaveHomeAssist/DaveLLM/pull/35
[pr36]: https://github.com/DaveHomeAssist/DaveLLM/pull/36
[pr37]: https://github.com/DaveHomeAssist/DaveLLM/pull/37
[pr38]: https://github.com/DaveHomeAssist/DaveLLM/pull/38
[pr39]: https://github.com/DaveHomeAssist/DaveLLM/pull/39
[pr40]: https://github.com/DaveHomeAssist/DaveLLM/pull/40
[pr41]: https://github.com/DaveHomeAssist/DaveLLM/pull/41
[pr42]: https://github.com/DaveHomeAssist/DaveLLM/pull/42
[pr43]: https://github.com/DaveHomeAssist/DaveLLM/pull/43
[pr44]: https://github.com/DaveHomeAssist/DaveLLM/pull/44
[pr45]: https://github.com/DaveHomeAssist/DaveLLM/pull/45
[pr48]: https://github.com/DaveHomeAssist/DaveLLM/pull/48
[pr51]: https://github.com/DaveHomeAssist/DaveLLM/pull/51
[pr52]: https://github.com/DaveHomeAssist/DaveLLM/pull/52
[pr53]: https://github.com/DaveHomeAssist/DaveLLM/pull/53
[pr55]: https://github.com/DaveHomeAssist/DaveLLM/pull/55
[pr56]: https://github.com/DaveHomeAssist/DaveLLM/pull/56
[pr57]: https://github.com/DaveHomeAssist/DaveLLM/pull/57
[pr58]: https://github.com/DaveHomeAssist/DaveLLM/pull/58
[pr61]: https://github.com/DaveHomeAssist/DaveLLM/pull/61
[pr62]: https://github.com/DaveHomeAssist/DaveLLM/pull/62
[pr63]: https://github.com/DaveHomeAssist/DaveLLM/pull/63
[pr66]: https://github.com/DaveHomeAssist/DaveLLM/pull/66
[pr69]: https://github.com/DaveHomeAssist/DaveLLM/pull/69
[pr71]: https://github.com/DaveHomeAssist/DaveLLM/pull/71
[pr72]: https://github.com/DaveHomeAssist/DaveLLM/pull/72
[pr77]: https://github.com/DaveHomeAssist/DaveLLM/pull/77
[pr79]: https://github.com/DaveHomeAssist/DaveLLM/pull/79
[pr81]: https://github.com/DaveHomeAssist/DaveLLM/pull/81
[pr83]: https://github.com/DaveHomeAssist/DaveLLM/pull/83
[pr84]: https://github.com/DaveHomeAssist/DaveLLM/pull/84
[pr85]: https://github.com/DaveHomeAssist/DaveLLM/pull/85
[pr86]: https://github.com/DaveHomeAssist/DaveLLM/pull/86
[pr88]: https://github.com/DaveHomeAssist/DaveLLM/pull/88
[pr90]: https://github.com/DaveHomeAssist/DaveLLM/pull/90
[pr91]: https://github.com/DaveHomeAssist/DaveLLM/pull/91
[pr92]: https://github.com/DaveHomeAssist/DaveLLM/pull/92
[pr94]: https://github.com/DaveHomeAssist/DaveLLM/pull/94
[pr95]: https://github.com/DaveHomeAssist/DaveLLM/pull/95
[pr96]: https://github.com/DaveHomeAssist/DaveLLM/pull/96
[pr97]: https://github.com/DaveHomeAssist/DaveLLM/pull/97
[pr98]: https://github.com/DaveHomeAssist/DaveLLM/pull/98
[pr100]: https://github.com/DaveHomeAssist/DaveLLM/pull/100
[pr102]: https://github.com/DaveHomeAssist/DaveLLM/pull/102
[pr103]: https://github.com/DaveHomeAssist/DaveLLM/pull/103
[pr104]: https://github.com/DaveHomeAssist/DaveLLM/pull/104
[pr105]: https://github.com/DaveHomeAssist/DaveLLM/pull/105
[pr106]: https://github.com/DaveHomeAssist/DaveLLM/pull/106
[pr109]: https://github.com/DaveHomeAssist/DaveLLM/pull/109
[pr110]: https://github.com/DaveHomeAssist/DaveLLM/pull/110
[pr111]: https://github.com/DaveHomeAssist/DaveLLM/pull/111
[pr113]: https://github.com/DaveHomeAssist/DaveLLM/pull/113
[pr114]: https://github.com/DaveHomeAssist/DaveLLM/pull/114
[pr115]: https://github.com/DaveHomeAssist/DaveLLM/pull/115
[pr116]: https://github.com/DaveHomeAssist/DaveLLM/pull/116
[pr117]: https://github.com/DaveHomeAssist/DaveLLM/pull/117
[pr118]: https://github.com/DaveHomeAssist/DaveLLM/pull/118
[pr119]: https://github.com/DaveHomeAssist/DaveLLM/pull/119
[pr120]: https://github.com/DaveHomeAssist/DaveLLM/pull/120
[pr121]: https://github.com/DaveHomeAssist/DaveLLM/pull/121
[pr122]: https://github.com/DaveHomeAssist/DaveLLM/pull/122
[pr123]: https://github.com/DaveHomeAssist/DaveLLM/pull/123
[pr126]: https://github.com/DaveHomeAssist/DaveLLM/pull/126
[pr128]: https://github.com/DaveHomeAssist/DaveLLM/pull/128
[pr129]: https://github.com/DaveHomeAssist/DaveLLM/pull/129
