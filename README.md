# DaveLLM Desktop

DaveLLM is an Electron desktop client backed by a FastAPI router. The router discovers models from configured Ollama nodes, streams chat responses from Ollama's native chat API, and persists conversations, projects, vector indexes, feedback, performance, and cost data on the router host.

## Documentation

Already installed? Open the [user guide](docs/USER_GUIDE.md) or follow the [journey map](docs/JOURNEYS.md).

| Document | Authority |
|---|---|
| [README.md](README.md) | Primary setup, configuration, feature, and validation guide. |
| [PROJECT_SPEC.md](PROJECT_SPEC.md) | Current product scope, functional requirements, architecture, security, limits, and acceptance criteria. |
| [INTEGRATION.md](INTEGRATION.md) | Authoritative frontend/backend flow, authentication, and API contracts. |
| [CLAUDE.md](CLAUDE.md) | Maintainer architecture, trust boundaries, and repository constraints. |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Placeholder-only launch, health, inventory, persistence, and troubleshooting runbook. |
| [docs/DAVELLM_TOOLS.md](docs/DAVELLM_TOOLS.md) | Tool settings, the qualified tools, and the extended tools' arguments, limits, path rules, and approved edits. |
| [docs/COMPUTER_USE.md](docs/COMPUTER_USE.md) | Opt-in Computer Use, Live modes, approval gates, Stop, and Windows and Mac setup. |
| [docs/TOOLS100.md](docs/TOOLS100.md) | Opt-in 100-tool expansion, named configuration, runner contract, approvals and acceptance boundaries. |
| [docs/DAVELLM_GIT_SECURITY_REVIEW.md](docs/DAVELLM_GIT_SECURITY_REVIEW.md) | Independent security review of the read-only Git tools, its findings, and their fixes. |
| [docs/DAVEHARNESS_CAPABILITIES.md](docs/DAVEHARNESS_CAPABILITIES.md) | Generated capabilities manifest: every tool, flag, run budget, host limit, `/tools` route, and tool-module constant, with a JSON twin for tooling. |
| [DaveHarness boundary and versioning decision](docs/decisions/0001-daveharness-boundary-and-versioning.md) | Implemented product ownership, package seam, SemVer authority, and revisit triggers. |
| [DaveHarness implementation plan](docs/DAVEHARNESS_IMPLEMENTATION_PLAN.md) | Authoritative 60-action roadmap through shipped `0.2.0` execution semantics, `0.3.0` leaf contracts, `0.4.0` policy and budgets, `0.5.0` run state, `0.6.0` cancellation/deadlines, `0.7.0` events, `0.8.0` facade, and `0.9.0` DaveLLM integration toward a qualified `1.0.0` contract. |
| [dave-llm-feature-analysis-2026-03-25.md](dave-llm-feature-analysis-2026-03-25.md) | Dated feature-status analysis with explicit verification boundaries. |
| [docs/EXECUTABLE_PROMPT_SERIES.md](docs/EXECUTABLE_PROMPT_SERIES.md) | P0 through P8 decision, plan, implementation, and review contracts. |
| [Public landing page](https://davehomeassist.github.io/DaveLLM/) | Published product overview and quickstart; not the desktop runtime static root. |
| [CHANGELOG.md](CHANGELOG.md) | Draft of the user visible changes since 2.1.0 as Added, Changed, Fixed and Removed, each with its commit. No version has been cut. |

## Requirements

- Python 3
- Node.js and npm
- One or more reachable Ollama nodes
- `DAVE_API_KEY` set to a non-empty local secret

The repository does not include models, Whisper assets, credentials, or runtime data. On macOS, install the optional local dictation runtime after the normal setup:

```bash
npm run install:whisper:macos
```

This installs Homebrew `whisper-cpp` when needed and downloads the checksum-verified `tiny.en` model to `~/Library/Application Support/DaveLLM/models/`. The model remains app-managed runtime data and is never committed.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
npm ci
```

Configure the process environment before starting. Values below are placeholders, not working cluster inventory:

```bash
export DAVE_API_KEY='<local-secret>'
export DAVE_NODES='[{"id":"<node-id>","name":"<display-name>","url":"http://<ollama-host>:11434"}]'
npm start
```

Electron normally starts uvicorn, waits up to 15 seconds for public `/health`, injects `X-API-Key` only into requests to its exact loopback backend origin, and then loads the UI. The installed macOS launcher instead delegates backend ownership to a per-user LaunchAgent and starts Electron with `DAVE_BACKEND_MANAGED=true`. The default Python is the repository virtual environment (`venv/bin/python` on macOS and Linux, `venv\Scripts\python.exe` on Windows). Override the Python executable with `DAVE_PYTHON`, the port with `DAVE_PORT`, or the readiness timeout with `DAVE_STARTUP_TIMEOUT_MS`.

Apart from that router, the desktop app asks for one other host when it starts, seen on Linux (and possible on a Windows PC, though not on the Windows test machine): the browser engine inside Electron downloads a spelling dictionary from a Google CDN. No DaveLLM code makes that request, and it carries no key and nothing that was typed. [What the desktop shell contacts at start](docs/OPERATIONS.md#what-the-desktop-shell-contacts-at-start) lists it with what it carries and how it could be stopped, and a browser fixture holds the list.

### One-click macOS launcher

Install a Keychain-backed launcher after completing the normal Python and npm setup:

```bash
npm run install:macos
```

The installer creates a strong `DAVE_API_KEY` in macOS Keychain when the `com.davellm.api-key` item does not already exist, preserves an existing item, installs `~/Applications/DaveLLM Launcher.app`, and writes the per-user `~/Library/LaunchAgents/com.davellm.backend.plist`. The plist contains no secret or node address: its service script reads the key from Keychain and resolves live Tailscale peers at each service start. The service requires the peers named `dominic` and `walter`, then adds `duncan` only when that peer is online and its Ollama `/api/tags` endpoint responds within four seconds. An unavailable Duncan is logged and skipped without blocking startup. On the Mac whose local host name is `Mickey`, the service also adds that Mac's own Ollama as the node `mickey` at the loopback address `http://127.0.0.1:11434` when its `/api/tags` endpoint responds within four seconds; an unavailable local Ollama is logged and skipped the same way. On another Mac the optional [Mickey SSH tunnel](docs/OPERATIONS.md#mickey-on-the-macbook-air) provides the same node after the launcher verifies the tunnel listener and Ollama inventory. It constructs `DAVE_NODES` in memory, with a capability profile for each node (DL-ROUTE-01, below), uses `~/Library/Application Support/DaveLLM` for persistence, and enables the existing tool defaults and optional SearXNG discovery. It does not enable `shell.exec` or set `DAVE_TOOL_ROOTS`, so file tools stay contained until you configure roots. It does not write the key, live node addresses, or generated node JSON to the repository or service plist.

Double-click **DaveLLM Launcher** in `~/Applications` for subsequent launches. The launcher loads or wakes `com.davellm.backend`, requires an HTTP 2xx `/health` response whose JSON status is `ok`, and then opens the Electron UI. Startup failures are written to `~/Library/Logs/DaveLLM/launcher.log`; backend output and errors are written to `backend.log` and `backend.error.log` in the same folder. If another process owns TCP port `8000`, startup fails without killing or replacing it.

The launcher hands off startup and exits immediately; it is not a second app you need to keep open. The LaunchAgent owns the backend independently of Electron, so closing or Force Quitting the UI does not stop API service. `KeepAlive` restarts the backend after an unexpected process exit, and `RunAtLoad` starts it in the signed-in user session. A per-user Electron instance lock still prevents duplicate UI processes. Run `npm run stop:macos` from this repository for an intentional backend stop; the next launcher open loads it again. Logout still ends the user service, and the next login starts it again.

The launcher automatically discovers Homebrew `whisper-cli`. Local dictation uses the model under `DAVE_DATA_DIR/models/ggml-tiny.en.bin`; override either path with `DAVE_WHISPER_BIN` or `DAVE_WHISPER_MODEL`.

## Browser mode

```bash
source venv/bin/activate
export DAVE_API_KEY='<local-secret>'
export DAVE_NODES='[...]'
uvicorn app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Browser mode prompts for the key and keeps it in `sessionStorage`; it is not written to persistent `localStorage`. `/health` is public. Protected endpoints fail with `503` when the server key is unset and `401` when the supplied key is missing or wrong.

## Command line inference

`scripts/davellm_ask.py` sends one text prompt through the already running local
router's stateless `/eval/chat` route. It checks the selected node's inventory
first. It sends no tools or project context and saves no conversation.

```bash
python3 scripts/davellm_ask.py --node walter --model llama3:latest --max-tokens 64 'Reply with exactly: DAVELLM_COMMAND_OK'
```

Use a node ID and model that exist in your configured inventory. The client uses
`DAVE_API_KEY`, or the launcher's existing macOS Keychain item when that variable
is unset. `DAVE_KEYCHAIN_ACCOUNT` and `DAVE_KEYCHAIN_SERVICE` have the same meaning
as in the launcher. It never prints the key or creates a credential.

The default router is `http://127.0.0.1:8000`; `--api-base` or `DAVE_API_BASE` may
select another loopback origin. Redirects and environment proxies are disabled.
The default output budget is 128 tokens at temperature 0; `--max-tokens` changes
the budget, and `--timeout` changes the completion timeout (default 180 seconds).
Inventory checks wait at most 15 seconds. `--json` prints the router's reply and
timing metadata instead of only the answer.

Exit 0 means a nonempty reply finished normally; exit 1 means authentication,
inventory, connection, timeout, invalid reply, empty reply or truncation failure;
exit 2 means invalid arguments. Errors go to stderr with no answer on stdout.
The client never retries, downloads a model or starts a service. A client timeout
does not cancel work already accepted by the router. First use can include a
model load, so it can take longer than subsequent calls.

## Plain language tool probe

`scripts/probe_tool_requests.py` sends ten fixed requests, worded without tool names, to one
model through the app's own tool run route and prints a JSON score with a pass, fail or skipped
for each. It runs a private router inside its own process against a sample project in a
disposable folder, rejects every approval, and leaves the installed router, its key and its
chats alone. The score holds ids, results, reason codes, tool names and timings, and no
prompt, answer or node address.

```bash
DAVE_NODES='[{"id":"<node-id>","name":"<name>","url":"http://<ollama-host>:11434"}]' \
  python scripts/probe_tool_requests.py --authorize-live --target <node-id>:<model>
```

It needs `--authorize-live`, because it sends requests to a live model. The requests, the pass
rules and the limits of the score are in [the tool catalog](docs/DAVELLM_TOOLS.md#plain-language-probe).

## Coding task benchmark

`scripts/benchmark_coding_tasks.py` measures whether one model can finish a small change in a
folder of files with the file tools DaveLLM has today: twelve fixed tasks, three tries each.
`run` works on disposable copies, approves writes inside them and starts none of the changed
code. `score` runs the hidden checks on the results and starts only in a throwaway Linux
container, because that is where a model's code is executed.

```bash
python scripts/benchmark_coding_tasks.py list
DAVE_NODES='[{"id":"<node-id>","name":"<name>","url":"http://<ollama-host>:11434"}]' \
  python scripts/benchmark_coding_tasks.py run --authorize-live --target <node-id>:<model> --output results.json
python scripts/benchmark_coding_tasks.py score results.json --throwaway-container
```

The pass rule and the limits are in [the tool catalog](docs/DAVELLM_TOOLS.md#coding-task-benchmark).

## Ollama contract

The UI loads nodes from `GET /nodes`, then loads the selected node's inventory from `GET /nodes/{node_id}/models`. The router queries Ollama `GET /api/tags`. Requests are accepted only when `node_id` is configured and `model` appears in that node's inventory. Streaming chat, prompt sizing, and tool-run routes rebuild a missing process-local inventory from `/api/tags` on first use, so an independently restarted backend still serves an already-open UI; a failed refresh remains a fail-closed `409`. Plain chat (`POST /chat`, `POST /chat/stream`, and conversation-summary generation) uses Ollama's native `POST /api/chat` through the shared helper in `davellm_ollama.py`, which sends the router's own `num_ctx` (the model's window capped at `DAVE_CHAT_NUM_CTX`, default `16384`) and `keep_alive` (`DAVE_CHAT_KEEP_ALIVE`, default `30m`, for chats in a conversation), so a node's own default context no longer decides plain chat. The bounded tool loop (`POST /tools/agent/run` and the lifecycle run routes) also uses native `POST /api/chat` (DL-TRANSPORT-01b): it sends the tool schemas, the same `num_ctx` and `keep_alive`, and a byte-capped read; DaveHarness reads the native reply directly, and only the tool-call arguments and tool-result names it writes back are converted. Ollama's OpenAI-compatible endpoint ignores `num_ctx` and `keep_alive` (verified on Ollama 0.33.3). Sampling is unchanged: `/v1` sent `top_p` 1.0, so the native payload sends `top_p` 1.0 too instead of the model's Modelfile default. Request-field mapping is in [INTEGRATION.md](INTEGRATION.md).

A `DAVE_NODES` entry can carry an optional capability profile (DL-ROUTE-01): `"profile": {"compute": "cpu", "prompt_token_limit": 1300, "model_prompt_token_limits": {"gpt-oss:120b": 2500}}`. `prompt_token_limit` is the prompt size, in estimated tokens for everything sent (system prompt, project context, history and the new message), that the node reads in reasonable time. A per-model entry overrides it. `GET /nodes` returns the profile, and the node picker labels a CPU-only node "(CPU, slower)". When a streamed prompt is over its node's limit, the reply bubble says so while it waits (DL-ROUTE-02). The bubble also says whether the model is loading into memory or already loaded (DL-ROUTE-03, from the node's `/api/ps`), and whether the node is busy with other replies (DL-ROUTE-04). The limits are advisory: the request still goes to the node and model you picked. `compute` matters only with the opt-in Auto node on (the Auto node checkbox in the Cluster view): among the nodes that list the model and answer, a `gpu` profile is taken before a `cpu` profile, then the model already in memory, then fewer replies running (DLQ-38). A node with no `compute` in its profile is not moved by that step. The launcher sets Dominic (CPU) to 1,300 tokens and gpt-oss:120b on Duncan to 2,500, from the 2026-09-25 benchmarks. Every prompt carries the ~900-token default system prompt, so on Dominic most conversations show the warning. A malformed profile is ignored with a startup warning, and the node stays registered. Before you send, the line under the composer shows the draft's estimated prompt size, from the same assembly the stream uses, and turns amber when it is over the node's limit, e.g. `≈13,520 tokens · Duncan reads ~2,500 quickly` (DL-ROUTE-05, `POST /chat/size-check`). Sending is never blocked.

While a streamed reply is still silent, the chat shows what the model is doing: "Waiting for the model (loading it and reading your message)…", then "Thinking…" if it reasons first. When the reply finishes, a small line under it gives the speed, e.g. `58.2 tok/s · first token 1.9 s · 256 tokens · model load 1.5 s`. Model load is shown only when it took at least 1 s. These are the `status` and `stats` stream events (DL-UX-01) in [INTEGRATION.md](INTEGRATION.md). The speed line is not saved with the conversation. While a reply streams, the Send button reads Stop; pressing it ends the reply and keeps what has arrived, and Enter does not start a second reply until it finishes. The Tool run card shows a close button (and closes with Esc) once its run has finished, been stopped or failed to start; a live run keeps the card until Stop run ends it.

A model that lists thinking settings gets a Thinking control under the model picker in the Send to dialog: the model's own levels (for example Low, Medium and High) or On and Off, plus "Model default". The choice is kept for that model in this browser, shown on the Model chip above the composer, and applied to chat replies, Regenerate, Continue and Ask again. Tool runs use the model's own default. The router refuses a setting the model does not list.

A reply that a node cuts off part way is kept and marked incomplete with the reason, whether the node timed out, the connection dropped, the model stopped with an error, or the node closed the reply without finishing it. Continue then asks the model to finish it, and Regenerate asks again. When the question came with an image, both read "without image": attached images are not kept, so the model then gets only the text of the message.

A reply that ends without any text is not saved. The app says so, and Ask again asks the same question once more. When a chat is cleared or deleted in another window while a reply is being written, the text stays on screen with a line that says it was not kept.

The repository intentionally contains no real node addresses or verified model inventory. Cluster reachability and installed models remain runtime-dependent.

## Local image generation

DaveLLM generates images through a separately managed ComfyUI service (SDXL Turbo on Walter). The **Generate** button opens the image dialog, which follows the design record *PLAN | DaveLLM | Image Harness Design Questions*:

- **Draft first, optional quality pass.** A draft runs at the requested size; **Quality pass** reruns the same seed and settings, upscales the latent 1.5x and refines it at 0.45 denoise. Image-to-image and inpaint drafts were made from a source that is not kept, so their quality pass refines the saved draft itself at the larger size.
- **Standard controls** (prompt, negative prompt, size, seed) with **Advanced** (steps, CFG, sampler, scheduler, prompt behavior, approvals).
- **Enhance prompt is opt-in.** It asks a local Ollama model for a rewrite that keeps subject, intent and constraints, and never generates by itself. The model is the one named in `DAVE_IMAGE_ENHANCE_MODEL`. With none set, Enhance says so and asks no model; it never picks one by itself.
- **What is off is said first.** Each time the dialog opens it asks the router once (`GET /image/status`) and shows the router's own reason at its top when image generation is off or Enhance prompt has no model, before anything is pressed. The buttons stay usable, because a press is answered by the router as it is then. A router that cannot be asked leaves no note.
- **Review rules.** Prompt behavior `suggest` | `review` (default) | `auto`; approvals `always` | `material` (default) | `none`. The stricter setting wins: a material rewrite skips review only with `auto` + `none`, and `suggest` never sends a rewrite to the model.
- **Hardware limits.** Requests above the validated envelope return `409 hardware_limit` with a reduced preset and generate nothing until the user accepts it.

Routes (all require `X-API-Key`): `GET /image/status` (carries a `reason` when `available` is false, and under `enhance` whether `DAVE_IMAGE_ENHANCE_MODEL` names a model, with the message a request that names none gets when it does not), `POST /image/enhance`, `POST /image/generate` (waits for the image), `POST /image/jobs` (queues it, or `count` 2-4 variations), `GET /image/jobs`, `GET /image/jobs/{id}`, `POST /image/jobs/{id}/cancel`, `POST /image/{id}/quality`, `GET /image/library` (filters below), `GET /image/collections`, `GET /image/{id}/file`, `GET /image/{id}/thumb`, `GET /image/{id}/manifest`, `GET /image/{id}/export?metadata=embed|strip`, `POST /image/export` (zip), `PATCH /image/{id}` (favorite, collections), `DELETE /image/{id}`, `GET|PUT /image/presets`, `POST /image/presets/reset`, `POST /image/prune` (applies the retention window now), `POST /image/purge` (body `{"confirm": "DELETE ALL IMAGES"}`). Retention (`DAVE_IMAGE_RETENTION_DAYS`) runs when an image is saved, at router startup and on `POST /image/prune`; reading the status or library deletes nothing. "Add to chat" calls `POST /conversations/{id}/images` (body `{"image_id": ...}`), which stores a reference to the library image (`type: "image_ref"`), never its bytes. The chat loads it through `GET /image/{id}/file` after a reload, shows "Image no longer in the library" once it is deleted, and never sends the reference to a model.

**Image tools.**
- **Gallery.** Thumbnails (256 px, rendered by ComfyUI in the same workflow), search by prompt words, filter by UTC date range, model, seed, favorites and collection; click a thumbnail for the detail view. `GET /image/library?q=&since=YYYY-MM-DD&until=&model=&seed=&favorite=true&collection=&stage=&mode=&limit=&offset=`.
- **Remix.** Loads a saved image's prompt, negative prompt, seed, size, steps, CFG, sampler, scheduler, style, mode and strength back into the form. Uploaded sources and masks are not kept, so remixing those asks for them again.
- **Variations ×4.** Four images from one prompt with consecutive seeds (seed, seed+1, ...), queued one after another.
- **Image to image.** From an upload (re-encoded to PNG in the browser) or a gallery image, with a strength slider (`denoise`). Sources go to ComfyUI's temp folder, which ComfyUI clears on restart; only their SHA-256 is recorded.
- **Inpaint.** Paint a mask on the source; the mask is scaled and cropped exactly like the image and applied with `SetLatentNoiseMask`. SDXL Turbo is not an inpainting checkpoint, so expect blending to be rougher than with a dedicated inpaint model.
- **Aspect presets.** 1:1, 4:3, 3:4, 3:2, 2:3, 16:9, 9:16, 21:9, 5:4 and 4:5 at a fast 768²-class budget and at the validated maximum, snapped to multiples of 64 and capped by `DAVE_IMAGE_MAX_PIXELS`.
- **Style and negative presets.** Editable, saved on the serving host in `<DAVE_DATA_DIR>/image_presets.json`. A style preset appends its text to the prompt the model receives; it is your own choice, not a rewrite, so it does not trigger rewrite review, and the manifest records it.
- **Queue.** One worker runs every image job, so only one job is ever on the GPU (the 8 GB envelope assumes this). The queue shows each job's position, step progress (from ComfyUI's websocket) and a Cancel button; cancelling a running job interrupts ComfyUI. At most 16 jobs wait; jobs are kept in memory only.
- **Export.** PNG with DaveLLM's record embedded as `tEXt` chunks (`parameters`, a readable summary, and `davellm`, the manifest as JSON), or with **Strip metadata** for a file with no text chunks at all. ComfyUI writes its own workflow (including the prompt) into the PNGs it returns; both export modes remove it. Select images in the gallery to export them as a zip.
- **Favorites and collections.** Favorites are exempt from the retention purge and stay until you unfavorite or delete them. **Delete all** still removes favorites.

Configuration:

```bash
export DAVE_COMFY_URL='http://127.0.0.1:8188'  # localhost or a loopback IP; any other address turns image generation off
# export DAVE_COMFY_ALLOW_REMOTE=true          # only to send prompts and images to another host on purpose
export DAVE_COMFY_CHECKPOINT='sd_xl_turbo_1.0_fp16.safetensors'
export DAVE_IMAGE_DIR="$DAVE_DATA_DIR/images"   # default; local disk only
export DAVE_IMAGE_RETENTION_DAYS=90             # 0 keeps images until deleted
export DAVE_IMAGE_MAX_PIXELS=1048576            # validated draft envelope
export DAVE_IMAGE_MAX_QUALITY_PIXELS=2359296    # validated quality-pass envelope
export DAVE_IMAGE_ENHANCE_MODEL='llama3:latest' # text model for Enhance prompt; unset = Enhance says it has no model
```

**Storage.** Each saved image is `<id>.png` plus a `<id>.json` manifest (original and structured prompt, negative prompt, seed, settings, checkpoint, workflow and ComfyUI version, UTC time, duration, hash). Nothing is uploaded. Untick **Save to the local image library** to keep nothing. The workflow ends in ComfyUI's `PreviewImage` node, so ComfyUI keeps only a temporary copy that it clears on restart, and DaveLLM's delete and purge are authoritative. Generated images are not written into conversation JSON.

The manifest's `model.workflow_version` names the graph that made the image, and one label names one graph: `sdxl-turbo-draft-v3` and `sdxl-turbo-quality-v3` for text to image on the Turbo noise schedule (the automatic scheduler at ten steps or fewer on the SDXL Turbo checkpoint), `sdxl-turbo-draft-v2` and `sdxl-turbo-quality-v2` for text to image on the regular sampler, and `sdxl-turbo-img2img-v1`, `sdxl-turbo-inpaint-v1` and their `-quality-v1` forms for the editing passes. A graph that changes gets a new label. Routers from 2026-11-24 until 2026-12-23 saved both text to image graphs under the v2 labels; in those manifests `settings.scheduler` `auto` with ten steps or fewer on the SDXL Turbo checkpoint marks the Turbo schedule. Older manifests are read as they are, whatever their label.

**Check.** `python scripts/check_image_generation.py --stub --out /tmp/imagecheck` runs the full contract (draft, determinism, quality pass, limits, review, the ten image tools, delete, retention, purge) against `scripts/fake_comfyui.py`; on the GPU host run it with `--comfy-url http://127.0.0.1:8188 --out benchmarks/imagegen-<date>` instead. Both use a throwaway data directory.

ComfyUI is not started or exposed by DaveLLM. Prompts, source images and results pass through it, so the router accepts only a ComfyUI address on its own machine: `DAVE_COMFY_URL` has to be an `http` or `https` address whose host is `localhost` or a loopback IP, and no name is looked up. With any other address the router still starts. It logs one line, answers `POST /image/generate`, `POST /image/jobs` and `POST /image/{id}/quality` with 503 and a message that names the setting, gives the same reason in `GET /image/status`, and never contacts that address. Chat and the saved image library work as before. When the generator at an accepted address does not answer, `GET /image/status` gives as its reason the message an image job gets, `Local image generator is unavailable`. `DAVE_COMFY_ALLOW_REMOTE=true` allows another host and logs one line that says so. Use it only behind a separately reviewed network boundary: the image client sends no credentials, and its step progress connection is not encrypted. Keep ComfyUI itself bound to loopback.

Walter's local launcher is `scripts/windows/launch-davellm.ps1`. It starts the loopback-only portable ComfyUI service when needed, creates a fresh in-memory API key, points DaveLLM at its repo-local Python environment, stores runtime data under `%LOCALAPPDATA%\DaveLLM\data`, and starts Electron. It does not store the key or create a startup task.

## Computer Use

Computer Use is off by default. On a Windows PC or a Mac, set `DAVE_ENABLE_TOOLS=true` and `DAVE_ENABLE_COMPUTER_USE=true` before launch, open **Live**, and select a model that lists both vision and tools, such as `qwen3.5` or `qwen3-vl`. Tell DaveLLM the routine steps to carry out. Live Auto runs only steps known to be routine and asks before anything else. Emergency Stop, or Ctrl+Alt+Esc from any app, ends the run and blocks any later mouse or keyboard action. See [docs/COMPUTER_USE.md](docs/COMPUTER_USE.md).

### When no models load

`GET /nodes/{node_id}/models` and `GET /nodes/status` both return an `error` field so an empty inventory explains itself instead of looking like an empty cluster:

- `error: null` with an empty `models` list means the node answered `/api/tags` and has nothing pulled. Run `ollama pull <model>` on that node.
- `error` set means the node was not reached. The message names the cause: connection refused, an HTTP status, or a timeout.
- If a node answers locally but refuses the router, keep Ollama on loopback. Check the authenticated SSH forward and match the local port to `DAVE_NODES` using [private node setup](deploy/README.md).
- A malformed `DAVE_NODES` value registers zero nodes. The router now prints the parse error and the expected JSON shape at startup instead of failing silently.

`DAVE_NODE_TIMEOUT` sets the per-node `/api/tags` timeout in seconds and defaults to `10`. Raise it for nodes that are slow to answer while loading a large model.

## Data and tools

`DAVE_DATA_DIR` relocates every persistence file listed below and the project-upload directory. When unset, the current working directory remains the default.

The Cluster view also reads the hourly on-call snapshot from `on_call_status.json` in `DAVE_DATA_DIR`. `scripts/record_monitor_status.py` is the only supported writer: it validates structured target records, writes atomically with owner-only permissions, and retains the latest 168 checks. The installed hourly automation calls it after every check; routine healthy results stay in Cluster, while incidents continue to notify the automation thread. See [DL-OPS-01](docs/briefs/DL-OPS-01-on-call-monitor.md).

- `dave_conversations.json`
- `dave_projects.json`
- `dave_settings.json`
- `dave_router.lock` (empty; it keeps a second router off the same folder)
- `dave_project_context.db`
- `dave_vectors.db`
- `feedback.db`
- `performance.db`
- `cost_log.jsonl`
- `run_journal.jsonl` (and one rotated `run_journal.jsonl.1`)
- `project_uploads/`

None of these files belongs in version control. `.gitignore` covers each of them and the image store, so a checkout that is also its data folder does not offer them to a commit. [`docs/examples/dave_projects.example.json`](docs/examples/dave_projects.example.json) shows the shape of the projects file with made-up records; copy it to `dave_projects.json` in the data folder to start from it.

Tools are disabled by default in the router; the macOS launcher turns them on. To enable them elsewhere, set `DAVE_ENABLE_TOOLS=true` and provide `DAVE_TOOL_ROOTS` as a JSON array of absolute paths. File read, write, and append operations share the same containment check. `shell.exec` remains disabled unless `DAVE_ENABLE_SHELL_TOOL=true` is also set. `DAVE_ENABLE_EXTENDED_TOOLS=true`, honored only when `DAVE_ENABLE_TOOLS=true`, adds the read-only `file.list`, `file.search`, `file.read_lines`, `md.outline`, `md.section`, `git.status`, `git.diff`, `git.log`, `git.show`, the run-scoped native tools `project.notepad.read`, `project.brain.read`, `project.artifacts`, `chat.search`, and `cluster.status`, and `file.edit`, which replaces exact text in an existing file only after you approve a before-and-after preview; the file tools hide protected paths such as `.env` files, keys, and SSH folders, and never follow symlinks out of a root. See [docs/DAVELLM_TOOLS.md](docs/DAVELLM_TOOLS.md) for their arguments and limits. `web.fetch` accepts only bounded public HTTP/HTTPS responses and validates DNS plus each redirect target.

With extended tools on, `web.search` searches the web through a self-hosted [SearXNG](https://docs.searxng.org/) instance named by `DAVE_SEARCH_URL` (its JSON format must be enabled), and `web.read` returns a public page as readable text. Together they let a Run tools request look something up and read the source. See [docs/DAVELLM_TOOLS.md](docs/DAVELLM_TOOLS.md#web-tools) and [docs/OPERATIONS.md](docs/OPERATIONS.md#web-search).

`DAVE_ENABLE_NOTION_TOOLS=true`, also honored only with `DAVE_ENABLE_TOOLS=true`, adds `notion.page.read`, `notion.page.append`, and `notion.block.update` for the pages named in `DAVE_NOTION_PAGES`, using DaveLLM's own internal Notion connection (`DAVE_NOTION_TOKEN`, environment only). Every write needs your approval, is checked against a fresh read before it is sent, and reports `verified`, `failed`, or `unknown`. See [docs/DAVELLM_TOOLS.md](docs/DAVELLM_TOOLS.md#notion-tools).

The tool registry publishes one JSON schema per active tool. `POST /tools/agent/run` sends the current schemas to Ollama on every bounded model step, validates arguments, logs call and result timing, returns the complete transcript, stops after eight steps by default, and pauses before tools marked as requiring approval. The pending response includes a `run_id` plus exact-call metadata. `POST /tools/agent/resume` accepts that run ID, call ID, SHA-256 argument digest, and an `approve` or `deny` decision for up to 300 seconds. Approval executes the stored canonical arguments without replaying the paused model step; denial records an operator-denied tool result and continues.

The generic registry and bounded-loop implementation lives in the in-process `daveharness` package at version `1.0.0-rc.1`. DaveLLM imports that public API and retains concrete tools, authentication, the native Ollama transport (`davellm_ollama.py`), persistence, and HTTP routes in `app.py`, with the native `/api/chat` transport in `davellm_ollama.py`. Root `tool_executor.py` and `daveharness/executor.py` remain compatibility re-exports; new code should import `daveharness`.

DaveHarness `0.3.0` adds `CONTRACT_VERSION = 1` and the separate `encode_contract`/`decode_contract` envelope for `ParsedToolCall`, `PendingCall`, `ToolExecution`, and `ExecutorOutcome`. The envelope has exactly `contract_version`, `contract_type`, and `payload`; canonical JSON uses sorted keys, compact separators, and UTF-8 without ASCII escaping. Unknown versions, types, fields, invalid timestamps, non-finite numbers, and non-JSON nested values are rejected. DaveHarness `0.4.0` adds injected policy decisions, definition fingerprints, and immutable budgets. DaveHarness `0.5.0` adds versioned `RunSnapshot`, exact `ApprovalDecision`, and compare-and-swap `resume_run`/`decide_run` operations; see [H3 state contract](docs/DAVEHARNESS_H3_RUN_STATE.md). DaveHarness `0.6.0` adds [cancellation and deadline contracts](docs/DAVEHARNESS_H4_CANCELLATION.md). DaveHarness `0.7.0` adds [metadata-only lifecycle events](docs/DAVEHARNESS_H5_EVENTS.md). DaveHarness `0.8.0` adds the [bounded run store and instance-owned facade](docs/DAVEHARNESS_H6_FACADE.md). DaveHarness `0.9.0` adds the [DaveLLM lifecycle integration](docs/DAVEHARNESS_H7_INTEGRATION.md). The legacy route retains its original step and error limits. `ExecutorOutcome.to_dict()` and legacy `/tools/agent/*` responses keep their existing fields.

Tool handlers are synchronous by default. Coroutine handlers require both `async_handler=True` and a host-supplied name allowlist; DaveLLM permits `web.fetch`, `web.search`, `web.read`, and the three Notion tools. Definitions declare `cancellation` as `bounded` or `abandon`, and write or approval-required tools cannot use `abandon`. Existing tool status strings are unchanged. The additive `termination` field is `completed`, `deadline_abandoned`, `denied`, or `error`; `deadline_abandoned` means the response deadline elapsed and the underlying synchronous worker may still be running. Pending calls live only in the current process and do not survive restart.

## Instructions, copy, and project notes

The Chat header opens a layered instruction editor. It shows the global default, attached project instructions, session override, precedence, live character and token estimates, and the exact effective system text. Saves apply to the next message without restarting the application. Session overrides and the editable runtime global default each have a one-action reset.

Completed user and assistant messages expose keyboard-reachable Copy and Add to notepad actions. Copy preserves raw message source. The plain-text notepad persists per project, autosaves, stays inside Chat, can accept a selection from either message role, and can send its full contents as one user message.

## Project Homepage and BRAIN

Project Home is the inspectable owner for exactly four request-context components: Project Instructions, File Context Uploads, Artifact History, and BRAIN. Its baseline budget is deterministic: 25 percent instructions, 25 percent BRAIN, 30 percent files, and 20 percent artifacts. Unused capacity rolls forward to BRAIN, then files, then artifacts; instructions and protected BRAIN text are rejected instead of silently truncated. Preview context assembles the exact next-request messages without calling a model.

The menu on the left is the budget: Instructions, BRAIN, Files and Artifacts each show what they hold and their share, and Next request holds the preview. One part shows at a time, with its Save button always in view. A dot marks a part with unsaved text. File and artifact actions, and the other part's Save, leave that text alone, and closing the page asks before it drops any.

BRAIN stores pinned facts, active work, and compactable recent context in `dave_project_context.db`. Threshold and explicit compaction create immutable revisions; duplicate, resolved, superseded, and raw tool-log lines can be removed while pinned and active tiers remain verbatim. Delete is recoverable for `DAVE_BRAIN_RECOVERY_DAYS`, after which the daily worker permanently clears old content and starts a fresh revision history.

The authenticated local CLI uses the running router and `DAVE_API_KEY`:

```bash
python scripts/project_context_cli.py show <project-id>
python scripts/project_context_cli.py pin <project-id> --text 'Decision: verify before release.'
python scripts/project_context_cli.py compact <project-id>
python scripts/project_context_cli.py revisions <project-id>
python scripts/project_context_cli.py restore <project-id> 2
```

Project-context configuration:

- `DAVE_MODEL_CONTEXT_DEFAULT` — fallback model window, default `32768`.
- `DAVE_MODEL_CONTEXT_WINDOWS` — JSON object of model IDs to context-window tokens. Plain chat and tool runs send each window, capped at `DAVE_CHAT_NUM_CTX`, to Ollama as `num_ctx`, and size their project-context budget with the same capped number. Context previews use the same cap.
- `DAVE_CHAT_NUM_CTX` — largest context the router requests for plain chat and tool runs, default `16384`; values below `8192` are raised to `8192`, the smallest window that leaves room for project context after the output and safety reserves. The Mac launcher can persist these limits in an owner-controlled, nonsecret `model-context.json`; see [model context settings](docs/MODEL_CONTEXT_SETUP.md).
- `DAVE_CHAT_KEEP_ALIVE` — how long Ollama keeps a model loaded after a chat in a conversation, default `30m`; empty uses the server default.
- `DAVE_NODE_CONNECT_TIMEOUT` — seconds to connect to a node before giving up, default `10`.
- `DAVE_NODE_FIRST_CHUNK_TIMEOUT` — seconds a streamed chat may wait for its first line (model load plus prompt reading), default `300`.
- `DAVE_NODE_IDLE_TIMEOUT` — seconds a streamed chat may wait between lines once tokens flow, default `120`.
- `DAVE_NODE_STREAM_TIMEOUT` — seconds for a whole streamed reply, also one that keeps sending, default `3600`.
- `DAVE_NODE_TOTAL_TIMEOUT` — seconds for a whole non-streaming reply (`/chat` and each tool-loop model turn), default `600`.
- `DAVE_PROJECT_CONTEXT_TOKENS` — new-project context budget, default `16384`.
- `DAVE_BRAIN_COMPACT_TOKENS` — new-project compaction threshold, default `3072`.
- `DAVE_BRAIN_RECOVERY_DAYS` — soft-delete recovery window, default `30`.

The Project Homepage uses a vendored GSAP 3.15.0 core for its short opening movement and the context preview. It animates transform and opacity only, switches directly to final states under `prefers-reduced-motion: reduce`, and performs no CDN request. The vendored notice is in `static/vendor/gsap/NOTICE.md`.

## Console navigation and local suggestions

The runtime console uses Chat, Projects, Cluster, and Settings in a desktop side rail or mobile bottom rail. Light is the initial theme; the visible theme toggle preserves the chosen light/dark mode. The dark theme is Midnight Signal and the light theme is Arctic. Both use Hanken Grotesk, a font served from `static/vendor/hanken-grotesk/` with its license. Conversation history keeps colored age groups that fade as a chat gets older: the accent color under 24 hours, a paler one for 1–3 days, and two grays for 3–7 days and over 7 days. History and the Context/Run/Notepad inspector can be opened independently on desktop and as alternate panels on narrow screens. Cluster reports real node status and router metrics; unavailable data is explicitly labeled. `monitoring.html` now opens that same Cluster view.

Project attachment uses an explicit dialog and the existing backend update route. Context previews report the actual backend budget, including carried-forward unused capacity. Approval decisions retain the exact pending-call credentials; the composer remains editable while sending is disabled until the run ends. Model output is rendered using text nodes and a small Markdown subset, never raw HTML.

The browser client derives at most three deterministic Suggested next actions from the current composer, attachment type, validated project/node/model selection, and response shape. Prediction generation lives in `static/anticipation.js`; it performs no network, DOM, or storage work, and suggestion chips never submit or change context without a visible user action. Valid last-used selections may be restored only on the empty startup state after inventory and node-health checks, with a visible status and immediate Undo. The legacy `/route/decision` routes were removed (DLQ-17), so the selected model remains under manual control. The only automatic choice is the opt-in Auto node checkbox under the model picker, which sends each reply to whichever node listing the selected model can answer soonest and says which node it used.

Suggestion preferences use the versioned `davellm_anticipation_v1` local-storage record. Its schema is limited to stable IDs, booleans, capped counters, and timestamps; prompt/response text, attachment names or contents, credentials, node URLs, and system prompts are excluded. Unsent composer text remains session-only. The page does not open your last chat again after a restart: the one chat ID it keeps (`dave_last_session`) is only for a suggestion to continue that chat. Reset Suggestions removes only the versioned suggestion record. Every key the page keeps in the browser, with what it holds, is listed in [PROJECT_SPEC.md](PROJECT_SPEC.md) section 8.

## Validation

Install `requirements-dev.txt` in the project virtual environment before running the checks. The maintained command list is in [CLAUDE.md](CLAUDE.md) under "Running and verification": module compilation, DaveHarness strict types, the full pytest suite, `node --check` and `node --test` for the runtime scripts, shell syntax, `npm ci`, `npm ls --depth=0`, `npm audit --audit-level=high` and `git diff --check`. This guide keeps no second copy of those lists.

```bash
source venv/bin/activate
python -m pytest -q
```

`.github/workflows/ci.yml` is the gate. It runs the checks on Python 3.12, 3.13 and 3.14 for each push to `main` and each pull request, and adds the DaveHarness package coverage minimum (85 percent of lines, set in `.coveragerc`), the Notion adapter coverage gate, DaveHarness offline qualification and load, and ten browser fixtures on Python 3.14.

Runtime UI files are under `static/`; only that directory is mounted at `/`, with `Cache-Control: no-cache` so browsers revalidate the bundle on every load, and with a content security policy that keeps the page to its own origin: no inline script or style, and no script, style or connection from another host. The same files carry three more headers: `X-Content-Type-Options: nosniff`, so a browser never guesses the type of a file; `Referrer-Policy: no-referrer`, so no request and no followed link names the router's address; and a `Permissions-Policy` that takes away the device and sensor features the page does not use (camera, screen capture, location, clipboard reading, USB and similar devices) and keeps the microphone for voice input. The separate `docs/` content is published through GitHub Pages and is not used by the desktop runtime.

## Dependency note

`package.json` pins Electron `^44.9.1`, raised from `^44.0.0` on 2026-10-28 (PR #102) to clear the audit findings reproduced then. Keep Electron on a supported major and rerun `npm audit --audit-level=high`, the level CI gates on, after dependency changes.

DaveHarness `1.0.0-rc.1` adds H8 offline qualification, bounded JSON admission, and Python 3.12–3.14 CI. See [H8 qualification](docs/DAVEHARNESS_H8_QUALIFICATION.md). This candidate does not establish live-model qualification or human acceptance. DaveLLM remains `2.1.0`.

An approval-required tool can declare an optional [approval preflight](docs/DAVEHARNESS_PREFLIGHT.md) that refuses a call certain to fail before the run pauses for approval, as an ordinary tool error with termination `denied`. `file.edit` uses it to check `old_text` against the file as it is now. A preflight never authorizes an effect; the handler checks everything again after approval.

H9 action 55 adds the authorized live-evaluation runner `scripts/evaluate_live_daveharness.py`, which runs DaveLLM's Ollama adapter and file/system tools inside disposable roots and reports the action 56 thresholds per model. See [H9 live evaluation](docs/DAVEHARNESS_H9_LIVE_EVALUATION.md). No target model is qualified yet, and DaveHarness remains `1.0.0-rc.1`.

### Console browser acceptance

`tests/browser_console.cjs` exercises seven viewport widths, themes, colored age groups, safe Markdown, runtime selection, cluster state, project creation, approval rejection, streaming, and credential cancellation. It needs Playwright and a local Chrome binary from the developer environment; neither is a runtime dependency. CI runs it on Python 3.14 beside eight other browser fixtures. To run it yourself, use only a disposable router with `DAVE_API_KEY=console-fixture-key`, an empty node list and a temporary `DAVE_DATA_DIR`, as the CI workflow does. Set `CONSOLE_URL` (default `http://127.0.0.1:8769`) and optionally `CHROME_BIN` and `CONSOLE_SCREENSHOTS`, then run `node tests/browser_console.cjs`. Model and run responses are fixtures; project creation uses the disposable backend. These tests do not qualify live model inference or physical phone keyboard behavior.

## Standalone monitor sample

`node_status_monitor.py` is an offline example, separate from the live Cluster
monitor. Running `python node_status_monitor.py` displays fictional sample data
and writes `node_status.json` in the current directory. It makes no network calls.

The parser accepts `All targets healthy:`, semicolon-separated
`name host:port latency ms` entries, and a final `No recovery action needed.`
trailer. Bracketed IPv6 endpoints and `20ms` or `20 ms` are supported.
Malformed, contradictory, and unsupported unhealthy summaries raise `ValueError`;
callers must surface this error rather than treating retained prior data as a
fresh health result. No unhealthy text contract or live backend adapter is wired.

Offline regression check: `python -m pytest --noconftest tests/test_node_status_monitor.py`.
