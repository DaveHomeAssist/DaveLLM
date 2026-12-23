# DaveLLM console implementation

The runtime in `static/` implements the supplied DaveLLM Redesign handoff with the existing FastAPI and Electron contracts. `docs/` remains the documentation site, not the application deployment.

## Sidebar projects that open: December 22, 2026 (DLQ-50)

The compact workspace brief of October 7, 2026 left project navigation in the sidebar as an open
choice. Dave chose expandable projects that hold their chats on December 22, 2026 (decision D13,
option A). With every chat shown, the chat list now starts with one row for each project and goes
on with the chats in no project.

| Part | What it does |
| --- | --- |
| A project row | A button that opens and closes the project's chats. It says whether it is open (`aria-expanded` and the direction of its arrow), how many chats it holds, whether a reply inside it is unread and, while it is closed, whether a reply is being written inside it |
| The chats of an open row | The same chat rows as before, in the sort the list uses, in the compact view when that is on, with their unread marks |
| The chats in no project | Listed after the projects as before, under their age headings. A sort that draws no age headings puts the heading No project above them |
| The menu above the list | Still the filter of DLQ-36. With one project chosen, the list is that project's chats as a plain list with no rows |

A press on a row changes what the list shows and nothing else. It opens no chat, moves none, and
leaves the list filter and the project of the next chat as they were. Which rows are open is kept
in this browser as project IDs (`dave_open_project_rows`), and a project that no longer exists is
dropped from it when the project list loads.

A chat that opens has its row opened, so it shows in the list when it opens: from the search box,
from a notification, when a new chat starts in a project, and when Project beside the message box
moves the open chat to another project. The reader can close that row again, and the chat stays
open. A chat whose project is not in the project list is listed with the chats in no project, so no
chat can drop out of the list.

The row is a button: Tab reaches it, Enter and Space press it, and on a touch screen it is as tall
as every other control. The list is built again each time it is drawn, so the row that has the
keyboard focus gets it back afterwards, without scrolling the list.

Rows are closed until they are opened. On the first load after this change the chats of a project
are behind their row until the row is pressed or one of its chats opens.

Not built: a way to start a chat or to open Project Home from a row, an order of the rows other
than the order of the project list, and the age of the newest chat on a row. One limit is older
than this change and still there: a chat row that has the keyboard focus loses it when the list is
drawn again.

Evidence: `tests/test_sidebar_projects.mjs` holds the functions. `tests/browser_sidebar.cjs` holds
the real page on a loopback router: pointer and keyboard, sort, compact view, unread marks, a
search result that opens a chat in a closed row, a reload, the list scrolling inside its panel, and
both themes at three widths. `tests/browser_console.cjs` holds the row to 44 px on a touch screen.
All of it ran against synthetic data on loopback. No installed host has shown it yet.

## Unused controls removed: December 22, 2026 (DLQ-37)

Dave chose to remove the four controls that did nothing (decision D5, option A). Each was rechecked
against `main` first, and all four were still in the page. Three of them could not be seen: the
console redesign of October 1, 2026 hid them and left their code running.

| Control | State on `main` before | What changed |
| --- | --- | --- |
| Max cost and Min quality inputs | Hidden. They wrote two values to browser storage, and nothing sent those values to the router | Gone, with their code |
| Router Stats box | Hidden. Its decision count, confidence and last route never changed, and its token numbers were estimates made in the browser | Gone, with the counters the message box kept for it |
| Monitoring link and its badge in the top bar | Hidden, yet the badge asked the router for `/monitoring/health` at startup and once a minute | Gone. The page asks for monitoring data only for the Cluster view: when it opens, on Refresh, and each minute while it is open and visible |
| Hugging Face download form | Shown at the bottom of the Cluster view. It posted to `POST /models/download`, which saves into a `models/` folder under the router's working directory that no Ollama node reads | Gone. The route itself is unchanged and is a separate decision |

What the first two kept in this browser (`dave_route_max_cost`, `dave_route_min_quality` and
`dave_routing_stats`) is cleared at startup. `monitoring.html` is still served at its own address,
and nothing in the app links to it.

One message became visible. When the API key dialog is cancelled in a browser, the notice line now
says that a key is required. That sentence used to be written to a line inside the hidden routing
controls.

Not built: the design manifest proposed an alert mark on the Cluster nav item in place of the badge
(SH-06). Nothing marks the Cluster item when a model has failures. The Cluster view shows them when
it is open.

## Interface review fixes: December 22, 2026 (DLQ-36)

The first interface review of the chat screen (October 16, 2026) named five first fixes. Each was
rechecked against `main` before any change, and each choice below sits in its own commit so that
one can be taken back without the others. They were made under the review's default option;
Dave can overrule any of them.

| Review item | State on `main` before | What changed | Commit |
| --- | --- | --- | --- |
| The action that applies project instructions again was an icon that read as refresh | Still true | A labeled button, Re-apply instructions. It acts on the open chat's own project and is off when that chat has none | `30df4c4` |
| The project menu above the chat list filtered the list, set the project for new chats and left the open chat | Still true | The menu filters the list and does nothing else. The project a new chat starts in is set at the Project chip beside the message box, in the Projects view, by the palette's Open project and by Start chat in Project Home. A chat that opens outside the filter clears it | `30df4c4` |
| The tool mode was not shown | Already fixed: the tool mode menu sits beside Tools since `72cf557` | Nothing | none |
| Chats three to seven days old used the red that errors use | Still true | A neutral slate (`#3b4754` light, `#b4bcc6` dark), at least 4.5 to 1 against the panel and apart from the gray of the oldest band | `97d4193` |
| Routing was shown three times, search had three controls, the template was set in two places | Still true | One home each. Search: the box above the chat list (`bdb2761`). Routing: the Node and Model chips beside the message box, where the Node chip carries the node's state (`2190d19`). Starting mode: the cards of an empty chat, with the Mode chip only in a short window that hides the cards (`da7966d`) | three |

Also in this slice (`7f0e55a`): the five dialogs that had no accessible name take it from their
own heading, the New project form starts with empty fields and saves trimmed text, and the page
title names the open view.

The October 7 brief below left sidebar project navigation as an open choice. Dave answered it on
December 22, 2026: projects in the sidebar expand to show their chats. That is DLQ-50, described
above. The menu above the list is still the filter described here.

### Phone and ultrawide pass (`2c7c7f6`)

Measured on a loopback router with a stand-in node, in both themes, with and without touch.

| What was measured | Before | After |
| --- | --- | --- |
| Controls under 44 px tall on a 390 px touch screen | Context chips 28 px, the Detailed and Compact switch 28 px, message actions 28 px, feedback buttons 32 px, the Connection details line 19 px | None. A control whose own rule sets a smaller height is named in the touch rule |
| Page overflow in the four views | None at 1440x900, 390x844, 5120x1440, 844x390, 375x300 and 320x256. A wide window under 362 px tall overflowed in every view because of the side rail | None at any of them. The side rail keeps its four views and scrolls inside itself |
| Actions under a question at 390 px | Each label broke inside a word | Whole buttons that wrap |
| Jump to latest | A fixed distance from the panel edge: it covered Send in an empty chat at 375x667 and 360x640 and the Node chip in a long chat at 375 px and below | On the bottom edge of the message list at every measured size, and hidden in an empty chat |
| The message box under 390 px wide | Its three buttons wrapped onto two rows | One row. The tool mode menu gives way first |
| An empty chat at 320x568 | Slid under the top bar: the Node chip sat under Instructions | The chips and the message box are whole. The starting mode cards run past the panel edge and show their titles |
| Chat column at 5120x1440 | 1,120 px in a 4,642 px chat panel, with a 360 px chat list and the context inspector closed | Unchanged |

Still true after this pass, and left alone because none is a one rule fix:

- At 5120x1440 the chat column uses 1,120 px of a 4,642 px panel while the inspector is closed.
  What an ultrawide chat screen should show beside the column is a product choice.
- On a 320 px wide touch screen the starting mode cards of an empty chat are cut by the panel edge.
- A console notice has no timeout and can cover the message box at phone width. That was seen once on an installed router and was not part of this pass.
- The skip link is 38 px tall. It shows only on keyboard focus.

Evidence: `tests/browser_sidebar.cjs`, `tests/browser_console.cjs` and
`tests/browser_workspace.cjs` hold the real page to the changes, and
`tests/test_interface_review.mjs` holds the functions behind them. All of it ran against synthetic
data on loopback. No installed host has shown these changes yet.

## Concurrent send preparation repair: October 27, 2026

Claim one Send operation before attachment reads, conversation creation or budget requests yield. Previously a second press could pass the streaming guard while the first was awaiting preparation, producing duplicate requests and competing replies. The claim releases in `finally`, including rejected attachments and read failures, while the existing streaming and tool-approval guards remain. Focused Node regression tests reproduce two concurrent attachment reads before the repair and one afterward. No model invocation, tool activation, service change or inference qualification is part of this repair. Next: review the scoped PR; installed application acceptance remains separate.

## Compact workspace brief — October 7, 2026

The operator has accepted the Tools menu entry point. The remaining layout problem
is tall tool cards and fixed-width panels that waste ultrawide working space.
Preserve the current visual system and all chat, tool selection, approval, project,
and credential contracts. No backend or inference change belongs to this slice.

- One row per tool, with a single-line name and a single-line description. Keep
  the full accessible label and a tooltip; preserve filtering, selected chips,
  slash/at shortcuts and exact selected-tool submission.
- Desktop history and inspector dividers support pointer and keyboard resizing,
  bounded so the chat remains usable. Save only numeric width preferences locally;
  double-click or Enter restores the responsive default. Narrow screens retain
  the existing overlay navigation without resize handles.
- Ultrawide defaults provide more useful inspector space and a wider working
  area while preserving readable prose. No document-level overflow in either
  theme; messages, tool lists and long panels retain their own scrolling.
- Project navigation in the sidebar remains an open choice: expandable projects
  containing conversations (recommended) versus links opening Project Home.
  Do not change project attachment or conversation filtering on an unanswered
  interpretation of this choice.

Acceptance: isolated browser fixtures cover tool filtering/selection, pointer
and keyboard resizing, reset/persistence/clamping, hidden panels, both themes,
and 1440×900, 375×812, 844×390, 320×256 and 3840×1080 layouts. Fixtures use
synthetic API data, never live conversations, credentials, inference or Notion.
Source, fixture, installed-browser and human acceptance remain separate evidence.

Verification on Dominic: six console unit tests and the full synthetic Chromium
matrix pass, including exact selected-tool submission, slash selection, opaque
menu overlays and the ultrawide three-panel layout. Initial checks exposed the
old landscape page-scroll exception and a short-window summary hitbox overlap;
both are repaired and covered. Screenshots were inspected at desktop, minimum
short-window and 32:9 sizes. Playwright 1.61.1 is a dev-only dependency so this
fixture can gate protected CI; it adds nothing to the application runtime.
The installed browser and protected delivery are verified separately at closeout.
The first PR CI run found one legacy source test explicitly requiring the removed
landscape page-scroll escape hatch (1,368 other tests passed on Python 3.12).
That test now enforces the locked shell, compact disclosure and opaque tool
overlay; actual geometry is covered by the new browser gate.
PR review also identified long labels overflowing the compact context panel.
It now has a bottom bound and internal scrolling; the browser fixture wraps all
context labels and verifies that the model control and Done remain reachable.

## Preserved requirements

- Conversation age groups remain color coded: green under 24 hours, amber 1 to 3 days, a neutral slate 3 to 7 days, gray over 7 days. Labels and elapsed times accompany the colors. The 3 to 7 day band was red until December 22, 2026, when DLQ-36 changed that one color because red also marks errors; the other three are as first built.
- Light and dark themes share layout and semantic tokens. Light is the first-run default.
- Chat, Projects, Cluster, and Settings use a side rail on desktop and bottom navigation on phones. History and the Context/Run/Notepad inspector open on demand.
- The chosen node and model remain explicit. Project attachment uses a separate confirmation action for the selected chat.
- Tool approvals preserve exact arguments, digest, nonce, fingerprint, and call ID. Before/after text, expiry, Approve once, Reject, and draft preservation remain available on narrow screens.
- Existing attachments, dictation, export, project instructions, files, artifacts, BRAIN, and notepad continue through their existing handlers.

## Live data and deliberate adaptations

Cluster uses node health, per-node model inventory, model failures, recent errors, and estimated costs from existing authenticated endpoints. It does not reproduce the mockups' example hardware, fake latency history, or invented usage values. API round-trip time is labeled separately from inference speed. The old monitoring URL redirects into Cluster.

Context preview uses the router's actual sequential budget with unused capacity carried forward; it does not imply independent fixed quotas. It is a preview snapshot, not measured usage from an earlier reply.

Model text is rendered with text nodes. Headings, bold text, inline code, and fenced code with Copy are supported; arbitrary model HTML is displayed as text. No frontend framework or runtime dependency was added.

## Original redesign verification (historical)

- Python regression suite: 757 passed, one skipped.
- Node tests cover approval preview, stale run event isolation, and age boundaries.
- Browser acceptance covers widths 390, 820, 1024, 1280, 1440, 1920, and 5120; both themes; inventory; project creation; streamed replies; exact approval rejection; an approval answered while the run goes on (answered first, answered late, and after the watch gave up); draft retention; and credential cancellation. See `tests/browser_console.cjs` and the README instructions. Inference and approval responses are fixtures; project creation uses a disposable real backend.
- Native Electron startup verified the new shell, authenticated inventory, navigation, and credential isolation using disposable storage.
- Physical phone keyboard behavior and live-model inference are not established by these checks.

The transitive Electron download dependency `undici` was patched from 7.29.0 to 7.30.0 because the required dependency audit rejected the older lockfile. Electron remains 44.0.0.

## DL-05 navigation repair — October 5, 2026

Current main `179a79c0459a77976249bbf1f7a3672496726dcc` still had the recorded defects: Chat's main was nested in a region; the other views had no main; the skip link pointed into hidden Chat content; switching views left focus on the rail. Implementation `792b75e8ffc85544c822da7fc044d31044de1281` in [PR #62](https://github.com/DaveHomeAssist/DaveLLM/pull/62) repairs only that bounded scope.

Each view now supplies a named, top-level main, with inactive views hidden. The skip link follows the active view and focuses it without changing URL fragments or scroll position. View changes focus the new main; startup and same-view updates leave existing focus alone. Chat's inner panel remains a named section with all existing IDs and handlers intact. Hash/Back/title routing, streaming announcements and dialog behavior are not changed.

This follows the [W3C main landmark pattern](https://www.w3.org/WAI/ARIA/apg/patterns/landmarks/examples/main/) and [skip-link focus guidance](https://www.w3.org/WAI/WCAG21/Techniques/general/G1). The targeted checks do not establish full WCAG AA conformance.

`tests/browser_navigation.cjs` runs only as an isolated fixture with the existing Electron runtime and Xvfb. It first loads the pinned baseline and asserts the four recorded defects, then checks Chat, Projects, Cluster and Settings in light/dark at 1440×900, 375×812 and 3840×1080 (24 combinations). Real Enter and Tab input checks rail activation, visible skip-link activation and focus entering content. The Chromium accessibility tree must expose exactly one correctly named main. DOM checks also require a top-level landmark, a valid heading and skip target, one current navigation item and no page overflow. Startup and same-view updates must preserve focus.

All API responses are synthetic; unknown or mutating requests fail, and outside network attempts are blocked and fail the fixture. The fixture creates its own temporary Electron profile and never imports the production launcher/backend or reads operator credentials/data. It does not perform Notion calls, inference or H9 qualification. The existing Python 3.14 CI job gates this renderer fixture; all three required Python jobs remain required for protected merge. Five bounded console VM tests passed locally. Required CI run 37418633159 passed on exact head 685d478, including the Electron renderer fixture; PR #62 merged at 92dc458.

The first fixture run ([37398025121](https://github.com/DaveHomeAssist/DaveLLM/actions/runs/37398025121)) failed while activating Projects on the pinned baseline, before candidate checks. It made no unexpected/external requests. The fixture originally sent only keydown/keyup; [Electron's keyboard tests](https://github.com/electron/electron/blob/v44.0.0/spec/api-web-contents-spec.ts#L1770) send keypress as a separate char event. The final correction delivers Enter and Tab through awaitable Chromium input events and explicitly brings the page to the front before input. The follow-up fixture disables background throttling and retries native input only when the renderer records no events. Native/DOM focus and trusted keypress delivery remain asserted. Failed CI runs 37398623096, 37418008233 and 37419336747 remain recorded; post-merge CI 37420745328 passed all candidate cases but timed out during fixture server teardown, so the follow-up closes open fixture connections; no application assertion, viewport or gate was weakened.

The canonical owner checkout, installed desktop/backend, configuration and healthy processes remain unchanged. GitHub Pages publishes these records, not the `static/` application. VoiceOver, physical phone keyboard behavior, installed-app navigation and the native approval card require separate acceptance; no restart or installation is authorized by this slice. DL-06 live-region behavior is the next independently eligible source revalidation. D-006 stays Open, and no proposed diagnostic or qualification grant is activated.
