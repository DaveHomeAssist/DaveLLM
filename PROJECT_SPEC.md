# DaveLLM Project Specification

| Field | Current value |
|---|---|
| Product | DaveLLM |
| Status | Implemented local application with in-process DaveHarness `1.0.0-rc.1` boundary |
| Owner and primary operator | Dave Robertson |
| Canonical repository | `DaveHomeAssist/DaveLLM` |
| Application version | DaveLLM `2.1.0`, sourced from root `VERSION` |
| Specification date | 2026-09-02 |
| Decision baseline reviewed | `3511410` (`main`, before boundary and version adoption) |
| Primary platforms | macOS Electron desktop; loopback browser mode |
| Inference provider | Operator-configured Ollama nodes |

This document is the current product and engineering contract for the shipped DaveLLM repository. It describes implemented behavior, required boundaries, and known limits. Dated analyses and the P0-P8 prompt ledger remain historical evidence; when they disagree with this specification or the current source, current source wins and this document must be updated.

## 1. Product definition

DaveLLM is Dave's private, local-first AI workbench. It combines an Electron chat client with a FastAPI control plane that discovers models on configured Ollama nodes, assembles inspectable project context, streams responses, preserves working history, and optionally brokers bounded tools.

The product is intended for one high-bandwidth technical operator moving between software, local AI, networking, AV, lighting, home automation, and business work. The core experience must make model choice, instructions, project context, generated artifacts, and failures visible instead of hiding them behind automatic behavior.

### Product goals

1. Provide a dependable desktop entry point to local models across multiple nodes.
2. Keep the operator in control of node, model, prompt, instructions, context, and tool approval.
3. Preserve useful project knowledge across conversations without replaying an entire transcript.
4. Keep credentials, node addresses, prompts, uploads, and runtime data local and out of source control.
5. Fail explicitly when authentication, inventory, models, dictation assets, tools, or nodes are unavailable.
6. Remain operable in browser mode for diagnosis while treating Electron as the primary client.

### Non-goals

- Hosting a public or multi-tenant AI service.
- Bundling Ollama models, Whisper assets, live node addresses, or credentials.
- Replacing Ollama's model lifecycle or cluster administration.
- Automatically overriding the operator's selected model during normal chat.
- Providing unrestricted filesystem or shell access.
- Treating the GitHub Pages documentation site as the application runtime.
- Providing rich-text, collaborative, or versioned notepad editing.

## 2. Product boundary

**Decision:** DaveLLM and DaveHarness are separate product concepts with one-way dependency: DaveLLM consumes DaveHarness through the headless, independently versioned `daveharness` library in-process. The package remains in this repository. A separate service or repository is deferred until a second production consumer, independent deployment cadence, incompatible dependency set, or required remote execution boundary justifies it.

DaveLLM owns the Electron/browser experience, FastAPI HTTP and authentication boundary, Ollama node/model integration, projects and BRAIN, persistence, dictation, and product-specific tool implementations. DaveHarness owns the tool registry, schemas, validation, permissions, approvals, bounded execution loop, timing, terminal states, and transcripts. It receives model and tool implementations through interfaces and must not read DaveLLM persistence, environment, HTTP, or UI state directly.

The generic implementation lives in `daveharness/contracts.py`, `registry.py`, `schema.py`, `parser.py`, and `engine.py`, and is exposed through an explicit package API. `daveharness/executor.py` and root `tool_executor.py` remain compatibility re-exports for legacy callers. Duplicate tool registration is rejected, and the registry snapshots security-relevant definition data so caller-owned schema mutation cannot alter registered behavior. First-party handlers are synchronous except for explicitly opted-in, allowlisted `web.fetch`; every definition declares whether a missed deadline is bounded by its handler or must be treated as abandoned.

The complete options, tradeoffs, version policy, consequences, and revisit triggers are recorded in [`docs/decisions/0001-daveharness-boundary-and-versioning.md`](docs/decisions/0001-daveharness-boundary-and-versioning.md).

The authoritative path from the original `0.1.0` extraction through the shipped `0.2.0` execution-semantics and `0.3.0` leaf-contract milestones to an in-process, qualified `1.0.0` contract is recorded in [`docs/DAVEHARNESS_IMPLEMENTATION_PLAN.md`](docs/DAVEHARNESS_IMPLEMENTATION_PLAN.md). It defines the component boundaries, proposed interfaces, sixty implementation actions, compatibility and security invariants, version milestones, failure modes, and release gates.

The application is standalone. It is not an Open WebUI fork, wrapper, or plugin.

## 3. Primary user journeys

The [journey map](docs/JOURNEYS.md) links each workflow to its implementation and test. The [user guide](docs/USER_GUIDE.md) gives the operating steps. J01 through J03 cover connection and model choice, J04 through J08 conversation handling, J09 through J16 project context, J17 and J18 attachments, and J19 and J20 tools and approvals.

The [December 24 audit](docs/JOURNEYS.md#december-24-audit) uses its own numbers. The guide covers audit 1 (connection and capabilities), 3 (stream and title), 7 (inline text or CSV), 11 (project sources) and 15 (manually chosen file edit and approval).

### 3.1 Launch and select a model

1. The macOS launcher retrieves the local API key from Keychain.
2. It resolves required Tailscale peers and constructs `DAVE_NODES` in process memory.
3. Electron starts FastAPI on loopback and waits until `GET /health` answers with the proof that the router holds the same API key ([Integration](INTEGRATION.md)).
4. The UI loads configured nodes, node health, and each selected node's live Ollama inventory.
5. Dave explicitly selects a node and one model returned for that node.

### 3.2 Start or continue a conversation

1. Dave creates a General conversation or attaches it to a project.
2. He enters text, adds a supported attachment, or records local dictation.
3. The UI shows the active project, node, and model before send.
4. FastAPI validates the selected node and model, assembles the effective request, and streams the response.
5. The conversation, performance metadata, and eligible project artifact are persisted locally.

### 3.3 Work with project context

1. Dave opens Project Home.
2. He manages Project Instructions, File Context Uploads, Artifact History, and BRAIN independently.
3. He can preview the exact next-request message assembly without sending or calling a model.
4. Context is bounded deterministically to the configured project and model budgets.
5. Reattaching an existing conversation changes future requests only and records a visible context event.

### 3.4 Inspect and change instructions

1. Dave opens the Instructions dialog from Chat.
2. The dialog exposes global, project, and session layers, their precedence, size estimates, and the exact effective system text.
3. Saving affects the next message without restarting DaveLLM.
4. Global and session reset actions restore their defined defaults.

### 3.5 Use local tools

1. The operator explicitly enables tools in the server environment.
2. The agent receives only schemas for the current runtime registry.
3. FastAPI validates every tool name and argument set.
4. File mutations and shell execution pause unless approved for that run.
5. Each approval covers one stored call. The operator can choose Approve once or Reject in Tool activity. Rejection stops the app run without executing the pending call.
6. The loop ends with an answer, approval request, model/tool failure, error budget, or step ceiling and always returns its partial transcript.

### 3.6 Monitor and configure

J21 through J24 cover Cluster status, image generation, supervised desktop actions in Live and notification preferences in Settings. These features depend on their own configured services and permissions.

## 4. Functional requirements

| ID | Requirement | Current contract |
|---|---|---|
| FR-01 | Local runtime | Electron starts uvicorn on `127.0.0.1`; browser mode may start the same router manually. |
| FR-02 | Authentication | `GET /health` is public. Every operational route requires `X-API-Key`; an unset server key returns `503`, and a missing or wrong caller key returns `401`. |
| FR-03 | Node configuration | `DAVE_NODES` is the only live inventory override. Malformed JSON registers zero nodes and emits a startup explanation. Without `DAVE_NODES` the router lists no nodes and says so at startup. An optional `profile` per node (DL-ROUTE-01) is listed by `GET /nodes`. A streamed prompt over that node's prompt limit gets the estimate and the limit in its `waiting` status (DL-ROUTE-02). The same status says whether the model is in memory (`model_loaded`, from `/api/ps`, DL-ROUTE-03) and how many other requests from this router the node is busy with (`others_in_flight`, DL-ROUTE-04; a count, not a queue position). Before sending, `POST /chat/size-check` sizes the draft with the stream's own assembly and warm-cache rule and returns the estimate, the node's limit and whether it is over, without creating a conversation or calling a model (DL-ROUTE-05); the composer shows it as an advisory line. Nothing is rerouted, and a malformed profile is dropped with a warning while the node stays. |
| FR-04 | Model discovery | The router reads Ollama `GET /api/tags`, publishes the exact model IDs returned, and retains the last good inventory across a transient refresh failure. |
| FR-05 | Model validation | Chat rejects an unknown node or a model absent from that node's loaded inventory. Async chat, prompt-size, and tool-run routes rebuild missing process-local inventory from the node and fail closed if that refresh fails. |
| FR-06 | Chat transport | The router supports complete and server-sent-event streaming chat through Ollama's native `POST /api/chat`: `max_tokens` and `temperature` travel as `options`, extra `options` and `keep_alive` are sent only when the `app.py` policy hooks set them, and image attachments become per-message base64 `images`. The bounded tool loop uses the same native endpoint with `tools`, `num_ctx`, `keep_alive`, and a response byte cap (DL-TRANSPORT-01b). |
| FR-07 | Manual control | Normal chat uses the visible node and model selection. Local suggestions may propose actions but cannot silently send or change context. |
| FR-08 | Conversation lifecycle | The app lists, loads, creates, renames, clears, deletes, searches, exports, and project-attaches conversations. |
| FR-09 | Templates | New conversations may use `general`, `code_review`, or `brainstorm`; template CRUD is not provided. |
| FR-10 | Layered instructions | Global, project, and session layers resolve into one exact primary system message in global-to-project-to-session order, with later layers taking precedence. |
| FR-11 | Instruction inspection | The UI shows editable available layers, precedence, character/token estimates, and a scrollable exact-effective preview. |
| FR-12 | Project Home | Each project owns Instructions, File Context Uploads, Artifact History, and BRAIN as separate components with independent lifecycle controls. Unsaved text in one is never changed by an action on another, and closing asks before it is lost. A project can be renamed there, and deleted after a question; its chats stay, with no project. |
| FR-13 | Context preview | An authenticated preview returns exact next-request messages and budget use without calling a model or mutating the conversation. |
| FR-14 | File context | Project files are bounded to 10 MB. Only attached, successfully indexed text chunks are eligible for request context. The router reads UTF-8 text files and the text of PDF and Word files (`.pdf`, `.docx`, `.docm`), with the page numbers of a PDF, for a project reference and for a chat attachment (DLQ-97). A document that gives no text says why: a scan, a damaged file, a password, or too much text. Old Word files (`.doc`) are refused before they are read. |
| FR-15 | Artifacts | Eligible assistant outputs from attached chats are captured; artifacts may be inspected, pinned, archived, edited, or deleted. |
| FR-16 | BRAIN | BRAIN stores pinned, active, and compactable recent text with optimistic revisions, explicit/threshold compaction, immutable snapshots, restore, and recoverable delete. |
| FR-17 | Notepad | Every project has a bounded plain-text notepad with autosave, message-to-notepad, and send-full-note behavior. |
| FR-18 | Attachments | Chat accepts bounded text and image inputs; image payloads are limited to 5 MB of base64 data. Images are forwarded to Ollama as per-message base64 `images`. |
| FR-19 | Dictation | Audio uploads and recorded microphone blobs are sent as multipart audio to local Whisper; the request must carry the same authenticated transport as other protected routes. |
| FR-20 | Copy actions | Completed user and assistant messages provide keyboard-reachable raw-source Copy and Add to notepad actions. |
| FR-21 | Suggestions | The client shows no more than three deterministic next actions. Prediction performs no network, DOM, or storage work. |
| FR-22 | Monitoring | The app exposes authenticated health, cost analytics, feedback, and recent operational error data. |
| FR-23 | Tool catalog | Tools default off. When enabled, active schemas and permission metadata come from the runtime registry. |
| FR-24 | Agent execution | Model-selected tools run through schema validation, per-tool deadlines, an error budget, an eight-step default ceiling, approval boundaries, and a complete partial transcript. Tool results add an honest `termination` classification without changing existing status values. |
| FR-25 | Exact-call approval | An approval-required call is stored in process with canonical arguments, SHA-256 digest, transcript revision, single-use nonce, and a 300-second expiry. Resume accepts only the matching run, call, digest, and unmodified transcript; approval executes those exact arguments without replaying the paused model step, and denial appends an operator-denied tool result before continuing. |
| FR-26 | Responsive access | Chat, Projects, Cluster, Live and Settings remain usable at mobile widths. Motion respects `prefers-reduced-motion`. |
| FR-27 | On-call monitor | The authenticated Cluster view reads a bounded, structured hourly status history from `DAVE_DATA_DIR/on_call_status.json`, shows freshness and recovery evidence, and never presents missing, malformed, or stale data as healthy. |

## 5. Context and prompt contract

### Instruction precedence

The primary system message is assembled in this order:

1. Runtime global default.
2. Attached project instructions.
3. Conversation session override.

The exact merged result must be available in the Instructions dialog and must match the next model request. Legacy conversation snapshots stay in replace mode until the operator saves or resets them.

### Project request assembly

After reserving output, a five-percent safety margin, the current user input, and bounded conversation history, the remaining project budget is allocated as follows:

| Component | Baseline share | Overflow behavior |
|---|---:|---|
| Project Instructions | 25% | Protected; reject overflow rather than silently truncate. |
| BRAIN | 25% | Protected pinned/active content; compact eligible recent content. |
| File Context Uploads | 30% | Rank and bound eligible text chunks. |
| Artifact History | 20% | Rank and bound eligible artifacts, favoring pinned content. |

Unused capacity rolls forward to BRAIN, then files, then artifacts. It never borrows the model output reserve or safety margin.

The request order is: exact primary system message, BRAIN, file context, artifact history, bounded conversation history, then the current user message. Evidence layers cannot override instructions.

### BRAIN retention

- **Pinned:** facts and decisions that survive verbatim.
- **Active:** current goals, constraints, open work, and open risks.
- **Recent:** working context eligible for deterministic compaction.
- **Discardable during compaction:** duplicates and lines marked resolved, superseded, or as raw tool traffic.

Compaction writes a recoverable immutable revision before promotion. Soft-deleted BRAIN content remains recoverable for the configured retention window, 30 days by default.

## 6. User interface surfaces

| Surface | Responsibility |
|---|---|
| Chat | Composer, streaming transcript, attachments, dictation, instruction access, copy/notepad actions, and visible node/model/project state. |
| Projects | Create projects, browse project cards and open Project Home, where a project is renamed or deleted. |
| Cluster | Node health, monitoring, on-call history, model scorecard and cost estimates. |
| Live | Supervise Computer Use runs, review actions and stop input. |
| Settings | Theme, browser session key, background notifications, and backup and restore. |
| Conversations sidebar | Search titles and messages, sort and filter chats. |
| Send to dialog | Select a node and a model from its live inventory. |
| Project Home | Project metadata and the four request-context components. |
| Instructions dialog | Layer editing, reset actions, precedence explanation, counts, and exact-effective preview. |
| Notepad panel | Project-scoped plain-text scratchpad and send action. |
| Image dialog | Show generator availability, describe a draft, inspect the gallery and export an image. |
| Command palette | Open commands with Cmd K on macOS or Ctrl K elsewhere. |

The visual system uses local assets, including vendored Lucide icons and GSAP. The runtime must not depend on a CDN. Controls must remain keyboard reachable, labelled, responsive, and compatible with reduced-motion preference.

## 7. System architecture

```text
Dave
  |
  v
Electron renderer or loopback browser
  |  X-API-Key on protected requests
  v
FastAPI router on 127.0.0.1
  |-- JSON and SQLite persistence under DAVE_DATA_DIR
  |-- Project context allocator and BRAIN revision store
  |-- Optional schema-validated tool executor
  |-- Local ffmpeg + whisper-cli transcription
  |
  +---- Ollama /api/tags              (inventory)
  +---- Ollama /api/chat              (chat, stream, summary, tool loop)
           on DAVE_NODES
```

### Runtime components

| Component | Source | Responsibility |
|---|---|---|
| FastAPI router | `app.py` | Auth, routes, chat and tool-loop policy hooks (`num_ctx`, `keep_alive`), persistence integration, dictation, monitoring, the opt-in Auto node pick, and tool registration. |
| Ollama chat transport | `davellm_ollama.py` | Native `/api/chat` payload, per-message images, NDJSON parsing, metrics, and the sync/stream executors behind `ollama_chat`. |
| Project context store | `project_context.py` | Normalized project components, quotas, retrieval, BRAIN revisions, and exact request assembly. |
| DaveHarness | `daveharness/` | Versioned public API, registry, schemas, validation, approvals, timing, error handling, and bounded model/tool loop. |
| Legacy executor import | `tool_executor.py` | Compatibility re-export only; contains no executor implementation. |
| Runtime client | `static/` | Chat and project UI served by FastAPI. |
| Desktop shell | `desktop/` | Backend lifecycle, exact-origin API-key injection, and isolated preload bridge. |
| macOS launcher | `scripts/macos/` | Keychain, Tailscale node discovery, data-root selection, optional Duncan check, optional local or tunneled Mickey check, and application launch. |
| Operations CLI | `scripts/project_context_cli.py` | Authenticated BRAIN inspection, pinning, compaction, revisions, and restore. |
| Public documentation | `docs/` | GitHub Pages artifact only; never the runtime static root. |

### API families

There is no `/api` prefix.

- Readiness and inventory: `/health`, `/nodes`, `/nodes/status`, `/nodes/{node_id}/models`, `/nodes/{node_id}/models/warm`, `/nodes/{node_id}/loaded`
- Chat and routing: `/chat`, `/chat/stream` (`node_policy: "auto"` opts into the Auto node, DLQ-17; the legacy `/route/decision` routes were removed), `/chat/redo` (Regenerate, Continue and Ask again); all three take an optional `think` that must be a value the model lists (DLQ-33), `/chat/size-check`, and the stateless `/eval/chat`
- Conversations and instructions: `/conversations/...` (including `fork`, `images`, `memories` and `export`), `/instructions/global`
- Projects and context: `/projects/...`, including homepage, preview, files, artifacts, BRAIN, and notepad; `/tool-folders` lists the folders an output folder can be
- Text of an attached PDF or Word file: `/documents/text`
- Backup: `GET /backup` and `POST /backup/restore`
- Local transcription: `/audio/transcribe`
- Image generation: `/image/...` (status, generate, jobs, library, presets, export, prune and purge) against a loopback ComfyUI; an address on another host is refused at start unless `DAVE_COMFY_ALLOW_REMOTE` is set
- Tools and agent loop: `/tools`, `/tools/execute`, the lifecycle routes under `/tools/agent/runs` (start, read, events, decisions, cancel and record)
- Operations: `/feedback`, `/analytics/costs`, `/monitoring/health`, `/monitoring/models`, `/monitoring/runs`, `/monitoring/on-call`, `/monitoring/revision`, and `/search`

There is no routing-decision endpoint. The normal chat send path uses the visible node and model selection. The only automatic choice is the opt-in Auto node, which may send a reply to another node that lists the selected model and never changes the model. Its order (DLQ-38): a node that answered the memory check before one that did not, a `gpu` profile before a `cpu` profile, the model in memory, fewer of this router's replies in flight, a prompt within the node's profile limit, and last the selected node.

## 8. Data and persistence

All runtime paths resolve beneath `DAVE_DATA_DIR`; when unset, they resolve beneath the process working directory.

| Artifact | Purpose |
|---|---|
| `dave_conversations.json` | Conversation messages and metadata, and the steps of finished tool runs: what each call was asked and gave, shortened, with recognized secrets hidden. |
| `dave_projects.json` | Core project metadata and plain-text notepads. |
| `dave_router.lock` | Empty. The running router holds a lock on it, so a second one on the same folder stops at its start. |
| `dave_settings.json` | Editable runtime settings, including the global instruction layer. |
| `dave_project_context.db` | Project profiles, files/chunks, artifacts, and BRAIN state/revisions. |
| `dave_vectors.db` | Conversation embedding index. |
| `feedback.db` | Model feedback records. |
| `performance.db` | Cost, token, latency, and model performance records. |
| `cost_log.jsonl` | Append-only cost events. |
| `run_journal.jsonl` | Metadata-only tool-run events (DLQ-16), rotated once at 2 MiB; history only, never used to resume a run. |
| `project_uploads/` | Project-owned uploaded file bodies. |

Conversation JSON and core project metadata remain compatibility stores. A full conversation migration to SQLite is not part of the current implementation.

### Browser storage

The page keeps settings of the interface in the browser's `localStorage`, which outlives the tab and the browser session. These are all the keys its scripts write there:

| Key in `localStorage` | Holds | Written by |
|---|---|---|
| `dave_theme` | The theme, `light` or `dark`. | `static/app.js` |
| `davellm_anticipation_v1` | The suggestion preferences: one versioned record that is normalized on every read and write and holds only stable IDs, booleans, capped counters and timestamps. | `static/app.js`, schema in `static/anticipation.js` |
| `dave_project_id` | The ID of the project the next new chat starts in, or nothing. | `static/app.js` |
| `dave_last_session` | The ID of the chat that was open last. | `static/app.js` |
| `dave_thinking_by_model` | The Thinking choice for each model: model IDs, each with a switch or a level name. | `static/app.js` |
| `dave_convo_project_filter` | The ID of the one project the chat list is narrowed to, or nothing. | `static/app.js` |
| `dave_open_project_rows` | The IDs of the projects whose rows are open in the chat list. | `static/app.js` |
| `dave_unread_conversations` | The IDs of the chats that hold an unread reply. | `static/app.js` |
| `dave_convo_sort` | The name of the chat list's sort order. | `static/app.js` |
| `dave_convo_density` | The chat list's view, `compact` or `detailed`. | `static/app.js` |
| `dave_node_auto` | Whether Auto node is on. | `static/composer.js` |
| `dave_panel_widths` | The widths of the conversations panel and of the context inspector, in pixels. | `static/console.js` |
| `dave_image_modes` | The image dialog's two choices, prompt behavior and approvals. | `static/image-dialog.js` |
| `dave_notify_background` | Whether background notifications are on. | `static/notifications.js` |
| `davellm.toolMode` | The tool mode: `chat`, `auto`, `pack` or `custom`. | `static/run-ledger.js` |
| `davellm-wallboard-theme` | The wallboard's theme, `light` or `dark`. | `static/wallboard.js` |

No key in `localStorage` holds message text (a prompt, a reply or a draft), the name or the body of an attachment, the address of a node or of another host, the API key or another credential, or a system prompt. A key holds a setting, or the IDs of projects, chats, nodes and models, and nothing else. A change that adds a write adds its row here and is checked against that rule.

Two values last no longer than the browser tab. They are in `sessionStorage`:

| Key in `sessionStorage` | Holds | Written by |
|---|---|---|
| `dave_api_key_session` | The API key that the page asked for (section 9). | `static/app.js` |
| `davellm_draft_session` | The unsent draft in the message box. | `static/app.js` |

The mobile tab and other session state are in neither store. They stay in the page's memory, and the open view is named by the address (`#chat`, `#projects`, `#cluster` or `#settings`).

At startup the page removes the keys that earlier versions wrote and that it no longer writes: `dave_convos` and `dave_feedback`, which held browser copies of conversations and of feedback text, and the retired settings `dave_route_max_cost`, `dave_route_min_quality` and `dave_routing_stats`.

`tests/test_documentation_contracts.py` reads every write to the two stores out of `static/*.js` and fails when a key is written and not listed here, listed and not written, or removed at startup and not named here.

In the desktop app the two stores are kept in the app's own user data folder, not in the repository and not in any browser's profile. `desktop/main.js` sets no other place and clears neither store. The folder carries the package name, `davellm-desktop`: `~/.config/davellm-desktop` on Linux, `%APPDATA%\davellm-desktop` on Windows and `~/Library/Application Support/davellm-desktop` on macOS (Electron's documentation of `app.getPath("userData")`).

| What happens | `localStorage` | `sessionStorage` | How this is known |
|---|---|---|---|
| The page reloads in the same window | kept | kept | seen |
| A new window of the same app | kept | empty | seen |
| The app is closed and started again | kept | empty | seen |
| The app is updated (new code, `npm ci`) | kept, the folder is outside the checkout | empty, as at every start | taken from Electron's documentation |
| The app is removed and installed again | kept as long as the user data folder is left in place | empty | taken from Electron's documentation |
| The user data folder is deleted | empty | empty | taken from Electron's documentation |

"Seen" means seen on Linux on 2026-12-24, in a throwaway Electron window with a profile of its own and made up values, not in the DaveLLM shell and not on Windows or macOS. A `Session Storage` folder stays on disk after the app closes, and the next start still reads nothing from it. So the store for the tab does not outlive the window. Reset Suggestions and the startup removals above work the same in the desktop app as in a browser.

## 9. Security and privacy requirements

1. FastAPI must bind to loopback in the supported desktop and browser launch paths.
2. Protected routes must fail closed when `DAVE_API_KEY` is absent.
3. Electron may read the key only in the main process and inject it only for the exact configured backend origin.
4. The preload bridge may expose the API base and desktop marker, never the key or Node.js primitives.
5. Browser mode may keep the key only in `sessionStorage`.
6. Only `static/` may be mounted at `/`; repository source, Git metadata, logs, JSON, databases, and uploads must not become static files.
7. Real node addresses and generated `DAVE_NODES` JSON must not be written to the repository.
8. The macOS launcher must keep the API key in the `com.davellm.api-key` Keychain item.
9. File tools must resolve within explicit absolute `DAVE_TOOL_ROOTS`.
10. `web.fetch` must accept only credential-free public HTTP/HTTPS targets, validate DNS and every redirect target, stop after five redirects, and read no more than 1 MB.
11. `shell.exec` requires the tools flag, a second shell flag, per-run approval, no shell interpolation, and the fixed command allowlist: `echo`, `date`, `pwd`, `ls`, `wc`, `head`, and `tail`.
12. Runtime data, secrets, prompts, and user files must not be committed or published through GitHub Pages.
13. Every file served from `static/`, including a 304, must carry the content security policy held in `app.py` (`STATIC_CONTENT_SECURITY_POLICY`): scripts, styles and connections from the page's own origin only, images from that origin, `data:` and `blob:`, and no frames, plugins, base changes or framing by another page. The pages and scripts must stay inside it. API routes keep their own headers.
14. The desktop window must be sandboxed and context isolated, without Node integration, and its preload must load nothing but `electron`.
15. Every file served from `static/`, including a 304, must also carry `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and the `Permissions-Policy` held in `app.py` (`STATIC_PERMISSIONS_POLICY`), which takes away the device and sensor features the page does not use and keeps the microphone for the page's own origin. The type of each page, script, style sheet and SVG image of the bundle is fixed in `app.py` (`STATIC_CONTENT_TYPES`) and must not depend on the host's own table. API routes keep their own headers.

## 10. Configuration contract

| Variable | Required | Default or purpose |
|---|---:|---|
| `DAVE_API_KEY` | Yes | Shared local secret for all protected routes. |
| `DAVE_NODES` | Yes for real use | JSON array of `{id,name,url}` Ollama nodes, each with an optional advisory `profile` (`compute`, `prompt_token_limit`, `model_prompt_token_limits`; DL-ROUTE-01). Without it the router lists no nodes. |
| `DAVE_DATA_DIR` | Recommended | Runtime data root; process working directory when unset. |
| `DAVE_PORT` | No | Loopback router port; `8000`. |
| `DAVE_PYTHON` | No | Python executable Electron uses; repository venv by default. |
| `DAVE_STARTUP_TIMEOUT_MS` | No | Electron readiness deadline; 15 seconds. |
| `DAVE_NODE_TIMEOUT` | No | Ollama inventory timeout; 10 seconds. |
| `DAVE_CORS_ORIGINS` | No | Comma-separated allowed browser origins. |
| `DAVE_RATE_WINDOW` | No | Rate-limit window; 60 seconds. |
| `DAVE_RATE_MAX` | No | Requests permitted per window; 30. |
| `DAVE_BUDGET_DEFAULT` | No | Default synthetic cost budget; `100`. |
| `DAVE_USER_BUDGETS` | No | JSON map of per-user synthetic budgets. |
| `DAVE_MODEL_CONTEXT_DEFAULT` | No | Fallback model window; 32,768 tokens. |
| `DAVE_CHAT_NUM_CTX` | No | Largest context the router requests for plain chat (`options.num_ctx`); the model window is capped at it; values below 8,192 are raised to 8,192; 16,384. Plain chat and the context preview budget with this window; agent runs keep the uncapped model window. |
| `DAVE_CHAT_KEEP_ALIVE` | No | `keep_alive` sent for plain chats in a conversation; empty uses the Ollama server default; `30m`. |
| `DAVE_NODE_STREAM_TIMEOUT` | No | Wall clock in seconds for a whole streamed reply, also one that keeps sending. Default 3600 |
| `DAVE_NODE_CONNECT_TIMEOUT`, `DAVE_NODE_FIRST_CHUNK_TIMEOUT`, `DAVE_NODE_IDLE_TIMEOUT`, `DAVE_NODE_TOTAL_TIMEOUT` | No | Node deadlines in seconds (DL-TIME-01): connect 10, first streamed line 300, gap between streamed lines 120, whole non-streaming reply 600; non-numeric, non-positive or infinite values use the default. The total is a wall clock for `/chat` and each tool-loop model turn. |
| `DAVE_MODEL_CONTEXT_WINDOWS` | No | JSON map of model IDs to windows of at least 4,096 tokens. Sizes the project-context budget only; not sent to Ollama as `num_ctx`. |
| `DAVE_PROJECT_CONTEXT_TOKENS` | No | New-project context budget; 16,384 tokens. |
| `DAVE_BRAIN_COMPACT_TOKENS` | No | New-project compaction threshold; 3,072 tokens. |
| `DAVE_BRAIN_RECOVERY_DAYS` | No | Soft-delete recovery window; 30 days. |
| `DAVE_ENABLE_TOOLS` | No | Enables the bounded tool registry; false. |
| `DAVE_TOOL_ROOTS` | With file tools | JSON array of explicit absolute roots. |
| `DAVE_ENABLE_SHELL_TOOL` | No | Second opt-in for `shell.exec`; false. |
| `DAVE_ENABLE_EXTENDED_TOOLS` | No | Opt-in for the read-only `file.list`, `file.search`, `file.read_lines`, `md.outline`, `md.section`, `git.status`, `git.diff`, `git.log`, `git.show`, `project.notepad.read`, `project.brain.read`, `project.artifacts`, `chat.search`, `cluster.status`, `web.search`, and `web.read`, plus `file.edit`, which needs exact-call approval for every call; honored only with `DAVE_ENABLE_TOOLS`; false. See `docs/DAVELLM_TOOLS.md`. |
| `DAVE_SEARCH_URL` | No | Base URL of a SearXNG instance with JSON output enabled, used only by `web.search`; operator-set and not subject to the public-address check. Unset means `web.search` reports that search is not configured. |
| `DAVE_WHISPER_BIN` | No | Alternate `whisper-cli` path. |
| `DAVE_WHISPER_MODEL` | No | Alternate Whisper model path. |
| `FFMPEG_BIN` | No | Alternate ffmpeg path. |

## 11. Operational limits

| Boundary | Current limit |
|---|---:|
| User prompt | 100,000 characters |
| Project context budget | 1,024 to 262,144 tokens |
| Project file upload | 10 MB |
| Base64 image payload | 5 MB |
| Audio upload | 20 MB |
| Notepad | 200,000 characters |
| Each BRAIN text tier | 1,000,000 characters |
| Context-preview query | 1,000,000 characters |
| Tool output returned to model/UI | 5,000 characters |
| Public web fetch | 1 MB and 5 redirects |
| Agent input messages | 1 to 200; serialized request up to 1 MB |
| Agent loop | 8 steps and 2 errors by default; configurable request bounds are 1-32 steps and 1-8 errors |
| Tool timeout | 10 seconds by default |
| Request body | 32 MiB, and 512 MiB for a backup that is restored; more answers `413`. A request without the key is answered without taking in its body |
| Images in one chat message | 8, each at most 5 MiB as base64, 20 MiB together; more answers `400` |
| Reply of a node | 16 MiB for a complete reply; 4 MiB for one line and 64 MiB in all for a streamed one |
| Answer of the image generator | 8 MiB, 64 MiB for a picture and 4 MiB for its thumbnail. A redirect is refused |
| Model turn timeout in agent loop | `DAVE_NODE_TOTAL_TIMEOUT` (600 seconds) for the whole reply; connect within `DAVE_NODE_CONNECT_TIMEOUT` (10 seconds) |
| Chat request to a node | `/chat`: 600 seconds total, 10 seconds to connect. `/chat/stream`: 10 seconds to connect, 300 seconds to the first streamed line (`DAVE_NODE_FIRST_CHUNK_TIMEOUT`, covers model load and prompt reading), then 120 seconds between lines (`DAVE_NODE_IDLE_TIMEOUT`). Summary generation: 10 seconds. A timeout still reports `Node timed out`. |
| Pending exact-call approval | 300 seconds, stored only in the current process |

## 12. Installation and launch

### Repository setup

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dev.txt
npm ci
```

### Standard desktop launch

```bash
export DAVE_API_KEY='<local-secret>'
export DAVE_NODES='[{"id":"<node-id>","name":"<display-name>","url":"http://<ollama-host>:11434"}]'
npm start
```

### macOS operator installation

```bash
npm run install:macos
npm run install:whisper:macos   # optional local dictation runtime
```

The launcher is installed at `~/Applications/DaveLLM Launcher.app`, persists data under `~/Library/Application Support/DaveLLM`, and logs startup failures to `~/Library/Logs/DaveLLM/launcher.log`. Dominic and Walter are required launcher peers. Duncan is included only when online and its Ollama inventory responds within four seconds; Duncan unavailability must not block startup. On the Mac whose local host name is `Mickey`, its own Ollama is included as the loopback node `mickey` under the same four second check, and its unavailability must not block startup either. Other Macs can add Mickey through the dedicated SSH tunnel on loopback port 21434 after verifying the listener and Ollama inventory. Every node the launcher lists says in its profile whether it is a `cpu` or a `gpu` node (Dominic is the only `cpu` node), which the Auto node order uses (DLQ-38).

The optional dictation installer adds `whisper-cpp` and a checksum-verified English `tiny.en` model outside the repository. ffmpeg is also required at runtime.

### Release versioning

Root `VERSION` is the canonical DaveLLM Semantic Version. FastAPI metadata, startup output, `GET /health`, `package.json`, and the root `package-lock.json` entry must match it. Release tags use `vMAJOR.MINOR.PATCH`. Documentation-only changes do not require a version increment.

The in-repository `daveharness` package is versioned independently at `1.0.0-rc.1`. It is an internal importable package, not a published distribution, service, repository, CLI, or remote protocol. Future package changes follow independent SemVer while DaveLLM retains its own root `VERSION`.

## 13. Quality and acceptance criteria

A DaveLLM release is acceptable only when all applicable checks below pass:

1. Python modules compile and the complete pytest suite passes.
2. Runtime JavaScript and Electron entry points pass `node --check`.
3. Maintained shell scripts pass syntax checks.
4. `npm ci`, the dependency tree check, and the repository whitespace check pass.
5. Authentication, static isolation, node/model validation, streaming errors, tool default-off behavior, context ordering, BRAIN recovery, and renderer contracts remain covered by automated tests.
6. For UI changes, the actual Electron or browser surface is exercised at the relevant desktop/mobile width and with keyboard access and reduced motion when applicable.
7. For cluster claims, live node status, live model inventory, a visible model response, and persistence reload are verified separately from router health.
8. The exact commit is pushed, required GitHub Actions complete, and the Pages artifact is verified when documentation changes.

Repository verification commands: the maintained list is in [CLAUDE.md](CLAUDE.md) under "Running and verification"; a test keeps its compile list equal to the one in `.github/workflows/ci.yml`. CI is the gate: it runs the checks on Python 3.12, 3.13 and 3.14 and adds the DaveHarness package line coverage minimum (`.coveragerc`), the Notion adapter branch coverage gate, the DaveHarness offline qualification and load reports, and eleven browser fixtures on Python 3.14. This specification keeps no second copy of the commands.

## 14. Current implementation snapshot

Updated 2026-12-22 from `main` (plan items DLQ-49 and DLQ-31 to DLQ-35). These are repository facts. DLQ-49 was also seen working once on the installed router on 2026-12-22; DLQ-31 to DLQ-35 have no live result yet:

- While a run waits for approval, the `file.edit` calls behind the pending one are listed from the pending call itself (DLQ-49).
- `GET /nodes/{node_id}/models` publishes what Ollama lists for each model (capabilities, thinking values, context length, quantization), each `null` when unknown; the model picker, the Send to dialog and the Cluster view show the same marks (DLQ-31).
- Both tool run routes refuse a model whose own list has no `tools` entry with one fixed message before any node call, a node's own refusal ends a run with the same message, and the app sends the draft as plain chat for such a model (DLQ-32).
- `think` on `/chat`, `/chat/stream` and `/chat/redo` is a switch or one of the model's own named levels, checked against the list the router holds before any node call. The Thinking control in the Send to dialog offers exactly those values plus "Model default" and keeps the choice per model in this browser (DLQ-33). A reply that uses its whole output limit before any answer is a failure whose sentence gives only advice the model allows, and on a stream its error event lists the thinking settings below the one in use. The app names its Thinking control for those settings and never a request field, and states the plain fact when there is none (DLQ-58).
- A streamed reply whose node stream closes without Ollama's final `done` line is kept marked incomplete with one fixed reason, so Continue is offered; with no visible text nothing is saved. A redo that ends that way keeps the earlier reply. The scorecard counts it as its own failure kind, `ended_early` (DLQ-34).
- A tool run's folder map also names the Markdown files one folder further down, inside its existing size limits, and four file tools tell the model to take a path from `file.search` or `file.list`. `scripts/probe_tool_requests.py` sends ten fixed plain language requests through the tool run route on a private router against a sample project and prints a score without message text. No model has been scored with it yet, and the October 2026 result of 5 of 10 used wording that was not kept, so it is not a baseline (DLQ-35).

Updated 2026-12-22 from `main` (queue items DLQ-13 to DLQ-25; last product change `7e47d41`). These are repository facts. Twelve of the 23 first-queue items were also seen working once on the installed router with real nodes on 2026-12-22; `docs/NEXT_STEPS_ARCHIVE_2026-12-28.json` lists them under `evidence.liveAcceptance20261222`. DLQ-24 and DLQ-25 have no live result yet:

- A notification appears for a pending approval, a finished tool run or a finished streamed reply only while the app is hidden or unfocused, with a Settings toggle that is on by default; it carries a fixed phrase and the chat title, never message text (DLQ-13). A notification the system refuses is named in a notice and in Settings, which can send a test one (DLQ-130).
- A run's wall budget stops while an approval waits, so only the pending call's 300-second expiry ends a paused run (DLQ-14, run-state contract version 2). The work that follows an approval counts toward the four runs that may work at once, and the approval is answered while that work goes on (DLQ-42). A run whose task fails with an error of the router's own is ended by the router with the reason code `run_task_failed` and one fixed message, and is recorded like any other ended run; only the error's type name is kept (DLQ-56).
- The Read-only pack tool mode sends a fixed set of installed read tools that need no approval with every message (DLQ-15). In the Auto tool mode a draft that selects `md.outline` or `md.section` and names no path also gets `file.search` and `file.list`, so the model can look for the file first; a draft that names a path gets what it got before (DLQ-61). Auto also knows requests in everyday words, never offers a tool that writes or asks, and says under the message box when it picked nothing (DLQ-133).
- Tool-run events are appended, metadata only, to `run_journal.jsonl`. The Cluster view lists recent runs from `GET /monitoring/runs` and counts calls requested and calls run separately (DLQ-16, DLQ-25).
- The opt-in Auto node picks among nodes that list the selected model and never changes the model; manual stays the default, and the legacy `/route/decision` routes are gone (DLQ-17). Among those nodes one that answers comes first and a `gpu` profile comes before a `cpu` profile (DLQ-38).
- `static/app.js` is split into classic scripts that share globals and load in a fixed order (DLQ-18).
- Edit on a past user message forks the conversation up to that message and puts the message in the composer; the original conversation is never changed (DLQ-19). Edit names the message by its place in the saved conversation and by its text, never by its place on the screen, so an attached image or an error line above it cannot move the cut; when the saved conversation no longer holds that text at that place, nothing is copied and the chat is loaded again (DLQ-55). The copy of a chat with no title of its own is named from the turns it keeps, or by the edited message once it is sent, never "New Conversation (edited)" (DLQ-59).
- Ctrl K (Cmd K on a Mac) opens a command palette, and each view has a hash route that Back and Forward follow (DLQ-20). Ctrl or Cmd N starts a chat in the desktop app; a browser keeps those keys. No shortcut acts behind an open dialog, and Settings lists them all.
- A right click, the menu key or Shift F10 opens a menu on a chat, a project, a message, a project file, an artifact or a node. Its entries press the item's own visible buttons, which stay. Text fields, links and selected text keep the system's menu, which the desktop window supplies.
- Every instruction field shows its characters and the router's own token estimate, with the project's limit where there is one.
- Each plain-chat ending except a Stop adds one row without text to the model scorecard behind `GET /monitoring/models` (DLQ-21). The Warm model button loads a listed model with plain chat's settings (DLQ-22).
- Several `file.edit` calls from one model step are listed together for review; each still pauses for its own exact-call approval (DLQ-23).
- Saved replies carry their model and node (`origin`), and Regenerate and Continue reuse them while that node still lists the model.
- A reply stopped before its first visible word leaves no empty bubble, and Ask again (`POST /chat/redo`, mode `answer`) replies to a last question that has no reply without saving it twice (DLQ-24). A reply the model ends without a word is not saved either: the error names it, the question stays, and an empty reply an older router saved reaches no model (DLQ-112).
- A question sent with images is saved with their number (`image_count`), because the images are not kept. Regenerate and Continue then read "without image" before the press and say why, and Ask again is not offered there. A redo whose reply is saved is counted in the cost log and the performance rows like a first send, and a redo whose chat was cleared or deleted meanwhile saves nothing (DLQ-59). Ask again ends there as a first send does, with a `reason`, so the app keeps the text on screen and offers nothing the router would refuse (DLQ-113).
- A chat still called "New Conversation" is titled from its first user message wherever a chat path saves, so every ending leaves the same title a complete reply does (DLQ-25).
- CI runs seven browser fixtures on Python 3.14: workspace, wallboard, wallboard service, console, tool picker, project files and the Electron navigation fixture.

Updated 2026-12-20 from `main` (agent task queue waves 1 and 2, DLQ-01 to DLQ-12). These are repository facts; live nodes, models and installed hosts were not checked:

- Streamed replies keep the user turn on disk before the node is asked, and every ending (timeout, dropped connection, unexpected error, Stop) keeps the partial text marked incomplete (DLQ-01).
- Tool runs are recorded into their conversation by the router when it sees them end; `/record` is a retry and readback (DLQ-02). A run whose approval expired reads as `run_expired` (DLQ-03).
- The hourly summarizer works over a snapshot of conversation ids without holding the event loop (DLQ-04). Since DLQ-91 it writes only a summary that is missing, with the model of the chat's last reply, and only while that model is already in memory on an idle node.
- A long chat sends its latest messages word for word and one summary of all earlier ones, written by the model that answers. The chat view marks where the word for word part starts, and says so when the summary could not be written (DLQ-91).
- Refused sends show plain sentences instead of raw JSON (DLQ-05); `/chat` and `/eval/chat` rebuild a node inventory lost to a restart (DLQ-06).
- The last reply offers Regenerate, and Continue when it is incomplete, through `POST /chat/redo`; the saved reply changes only when the new one completes (DLQ-07).
- CI runs five browser fixtures on Python 3.14 (navigation, workspace, console, tool picker, project files) (DLQ-08).
- Reading the image status or library deletes nothing; retention runs on save, at startup and on `POST /image/prune` (DLQ-09). Images added to a chat are stored as library references and survive a reload (DLQ-10).
- Project replies name the BRAIN revision, files and artifacts they used, in a collapsed Sources row; the names never reach a model (DLQ-11).
- The router uses a FastAPI lifespan handler (`_router_lifespan`); the startup and shutdown event deprecation is gone.

Updated 2026-09-23; the 2026-09-02 observations below remain historical:

- The prior `2.1.0` stabilization at commit `845e7db` included the Instructions exact-effective scroll repair and authenticated local microphone dictation repair; CI and GitHub Pages passed for that commit.
- The public documentation artifact is `https://davehomeassist.github.io/DaveLLM/`.
- The local DaveLLM process was stopped during this specification review; no claim of live node, inventory, model, or dictation availability is made by this snapshot.
- The product version is unified at `2.1.0` through root `VERSION`; runtime and package mirrors are regression-tested.
- The DaveHarness library boundary is implemented in-process at `1.0.0-rc.1`, with the legacy root import preserved as a compatibility shim.
- DaveHarness `0.2.0` adds enforced sync-first handler registration, explicit cancellation declarations, honest termination metadata, and single-use exact-call approval/resume while DaveLLM remains `2.1.0`.
- DaveHarness `0.3.0` splits the internal modules and adds version-one serialization for four existing leaf contracts while keeping DaveLLM `2.1.0` and its endpoint response fields unchanged.
- DaveHarness `0.4.0` adds policy decisions, definition fingerprints, and immutable lifecycle budgets.
- DaveHarness `0.5.0` adds serializable run snapshots, exact approval decisions, and compare-and-swap resume operations. H7 adds the lifecycle routes, the only ones since DLQ-45 retired `/tools/agent/run` and `/tools/agent/resume`.
- DaveHarness `0.6.0` adds opt-in cooperative cancellation, injected stoppable runners, and absolute run/model/tool deadlines. DaveHarness `0.7.0` adds metadata-only ordered lifecycle events. DaveHarness `0.8.0` adds a bounded run store and instance-owned facade. DaveHarness `0.9.0` adds DaveLLM lifecycle integration and a frozen BRAIN context snapshot. Legacy synchronous handlers retain response-deadline behavior.

## 15. Known limits and open decisions

The [user guide](docs/USER_GUIDE.md#limits-to-know) covers current workarounds. The text in the pictures of a scanned document is not read. One-time attachments use chat. The composer accepts up to three photos. Tool runs with a project need an assigned output folder for file access. Auto does not grant permission to edit.

1. **Runtime proof:** repository tests cannot prove current node reachability, installed model inventory, inference quality, Whisper accuracy, or hardware performance.
2. **Harness distribution:** `daveharness` is intentionally importable only inside this repository; no publishable distribution, separate service, repository, CLI, or remote protocol exists.
3. **Timeout semantics:** `termination: "deadline_abandoned"` means the harness stopped waiting; it does not guarantee that an underlying synchronous worker thread stopped. The `bounded` declaration means the handler owns an independent operation bound, not that DaveHarness can hard-kill it.
4. **Lifecycle API:** resolved. The router moved to a lifespan handler (`_router_lifespan` in `app.py`, TA-05).
5. **Persistence evolution:** conversations and core project metadata remain JSON while normalized project context is SQLite; full migration is deferred.
6. **Dictation quality:** the installed default `tiny.en` model is English-only and favors a small local footprint over maximum accuracy.
7. **Tools UI:** the interface has a run ledger with exact-call approval cards (`approvalPreview`) for app tool runs. Background notifications (DLQ-13, option A of DL-UI-02) and a joint review list for queued `file.edit` calls (DLQ-23) are built; each call still needs its own approval, and neither has a live result on an installed host yet.
8. **Approval persistence:** the default pending-call store is intentionally in-memory and single-process. Pending approvals do not survive an application restart and are not migrated into DaveLLM persistence.
9. **No built-in inventory:** the source names no nodes. Normal macOS operation depends on launcher-resolved Tailscale peers or an explicitly supplied `DAVE_NODES` value.
10. **Open decisions and plan:** the dated list of decisions that wait on Dave, the findings and the current plan phases are in [docs/NEXT_STEPS.json](docs/NEXT_STEPS.json) (`decisionsForDave`, `findings`, `phases`). This section lists standing limits only.

## 16. Change control

Update this specification in the same change whenever a release materially changes the product boundary, user journeys, API families, instruction/context order, persistence layout, security model, configuration, operational limits, or acceptance gates. Keep volatile node addresses, installed model lists, credentials, personal content, and runtime data out of this document.

DaveHarness `1.0.0-rc.1` adds H8 offline qualification, bounded JSON admission, and Python 3.12–3.14 CI. See [H8 qualification](docs/DAVEHARNESS_H8_QUALIFICATION.md). This candidate does not establish live-model qualification or human acceptance. DaveLLM remains `2.1.0`.

H9 action 55 adds the authorized live-evaluation runner `scripts/evaluate_live_daveharness.py`, which runs DaveLLM's Ollama adapter and file/system tools inside disposable roots and reports the action 56 thresholds per model. See [H9 live evaluation](docs/DAVEHARNESS_H9_LIVE_EVALUATION.md). No target model is qualified yet, and DaveHarness remains `1.0.0-rc.1`.
