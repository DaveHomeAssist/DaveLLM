# DaveLLM Operations

This runbook covers the DaveLLM router and clients using placeholders only. It does not define real node addresses, credentials, installed models, or cluster ownership. Query the authorized runtime environment for those values.

## Prerequisites

- Python 3 with the repository virtual environment installed
- Node.js and npm dependencies installed
- One or more reachable Ollama nodes
- `DAVE_API_KEY` set to a non-empty local secret
- `DAVE_NODES` set to a JSON array of configured Ollama nodes

Never commit `DAVE_API_KEY`, real node addresses, credentials, or runtime data.

## Configure the process

The following values are placeholders, not working cluster inventory:

```bash
export DAVE_API_KEY='<local-secret>'
export DAVE_NODES='[{"id":"<node-id>","name":"<display-name>","url":"http://<ollama-host>:11434"}]'
```

Set `DAVE_DATA_DIR` to an existing writable directory when runtime data must live outside the current working directory:

```bash
export DAVE_DATA_DIR='/absolute/path/to/davellm-data'
```

### Enable tools

Tools stay off unless configured. Every file tool is confined to the listed absolute roots:

```bash
export DAVE_ENABLE_TOOLS=true
export DAVE_TOOL_ROOTS='["/absolute/path/to/project"]'
export DAVE_ENABLE_EXTENDED_TOOLS=true   # optional: file, Markdown, Git, native read and web tools, plus approved file.edit
export DAVE_SEARCH_URL='http://<searxng-host>:8890'   # optional: enables web.search
```

`DAVE_ENABLE_SHELL_TOOL=true` separately enables `shell.exec`. See [DaveLLM tools](DAVELLM_TOOLS.md) for arguments, limits, and protected paths.

### Notion

`DAVE_ENABLE_NOTION_TOOLS=true` adds the Notion tools. They need an internal Notion connection's secret in `DAVE_NOTION_TOKEN` and the pages shared with that connection named in `DAVE_NOTION_PAGES`; see [Notion tools](DAVELLM_TOOLS.md#notion-tools). The launcher does not store or set these. To try them, export the three variables in a terminal and start the router from that terminal (for example `zsh scripts/macos/launch-davellm.sh`, which passes its environment through); the Launcher app started from Finder does not see shell exports.

### Web search

`web.search` needs a SearXNG instance the router can reach, with the JSON format enabled. A minimal `settings.yml`:

```yaml
use_default_settings: true
server:
  secret_key: "<generate on the host, e.g. openssl rand -hex 32>"
  limiter: false          # private instance used only by the router
  image_proxy: false
  public_instance: false
search:
  safe_search: 1
  formats: [html, json]
```

Run it with the host's other containers (image `searxng/searxng`, container port `8080`, config mounted at `/etc/searxng`), then check `curl http://<searxng-host>:8890/healthz` and `curl 'http://<searxng-host>:8890/search?q=test&format=json'` from the router host. The macOS launcher probes `/healthz` on Dominic at port `8890` (override with `DAVE_SEARCH_URL` or `DAVE_SEARCH_PORT`) and leaves search off, with one log line, when it does not answer.

## Launch the Electron client

From the repository root:

```bash
npm start
```

Electron starts uvicorn on loopback, waits until `GET /health` proves that the router holds the same API key, injects `X-API-Key` only for its exact backend origin, and loads the runtime UI from `static/`.

### What the desktop shell contacts at start

The shell asks its own router on loopback for `GET /health` and `GET /computer/status`, then loads the page from it, and the page talks to that router only. Apart from the router, the shell asks for these hosts in its first seconds. The CI runs the check below on Linux, Windows and macOS. Only Linux has a row. On the Windows and macOS runners the shell asked for no host apart from its router (Electron 44.9.1, 2026-12-24). Electron's documentation says that dictionaries come from the CDN on Windows as on Linux, so a Windows PC may differ from the runner, and none was looked at.

| Host | Systems | What for | Seen |
| --- | --- | --- | --- |
| `redirector.gvt1.com` | Linux | The browser engine inside Electron downloads a spelling dictionary for the system's language (a `.bdic` file) from a Google CDN. Its spell checker, which marks misspelled words in text fields such as the message box, reads it. | Linux, Electron 44.9.1 |

No DaveLLM code makes that request. It is one `GET` for the dictionary file, started for each session of the engine as the session is made, before the page loads. It carries the system's language (in the file name and in `Accept-Language`) and a `User-Agent` that names the app with its version, Electron, the engine and the operating system. It carries no cookie, no referrer, no key and nothing that was typed. Electron's documentation says the same of the spell checker as a whole: it sends no typed word to a Google service, and the dictionary files come from a Google CDN on Windows and Linux, while macOS uses the system's own spell checker and downloads none.

Electron documents no setting that switches the download off, so the shell leaves it as it is:

- `spellcheck: false` on the window and `session.setSpellCheckerEnabled(false)` do not stop it.
- `session.setSpellCheckerDictionaryDownloadURL` is the documented way to take the download to a host of one's own.
- `session.defaultSession.setSpellCheckerLanguages([])`, called right after the session is first read and with nothing waited for in between, stopped it on three starts in a row with one profile. It also ends spell checking there. Electron's documentation describes an empty list as a fall back to `en-US`, so this is what was seen and not a promise. Whether the shell should do this is an open decision in `docs/NEXT_STEPS.json`.

`tests/browser_navigation.cjs` holds the table. It starts the real shell the way `npm start` does, with the fixture as its router and a profile of its own, and watches it for six seconds after it opens its window. Every request of the engine for another host goes to a dead end on the test machine, which writes the host down and refuses it; the engine's own network log is read for requests, lookups and connections; and `tests/shell_node_connections.cjs` writes down, and refuses, every outside address the shell's own Node code connects to, looks up or sends to. The fixture fails when the hosts it saw, apart from the router, are not the rows of the table for the system it runs on. So a host gets its row, with its reason, in the change that makes the shell ask for it.

The dead end is named twice, on the shell's command line (`--proxy-server`) and in its environment (`all_proxy`), because the command line alone leaves a moment open. A session of the engine starts on the system's proxy setting and gets the command line's about a millisecond later, and a request can start in between: the engine's log of one run holds both settings and the start of the dictionary download under one time stamp. Where the system's setting is read from the environment, as on Linux without a desktop, the fixture closes that moment. It takes every proxy variable out of its own process before the engine reads them, hands the shell an environment whose only proxy is the dead end, and fails before the shell starts when that environment names anything else. Its own windows use no proxy and resolve no name, and each is asked in its first moment: a window whose engine names a proxy or resolves a name ends the run.

What this does not show:

- All of it was seen with Electron 44.9.1 on Linux and on the CI runners for Windows and macOS. No installed app on a real host was read.
- The first moment of a session follows the system's proxy setting, and the fixture closes it only where that setting is read from the environment. On a GNOME or KDE desktop, on macOS and on Windows a request that starts in that moment goes where the system's setting says: with no proxy set it fails on the test machine and the check can fail, and with a proxy set it reaches that proxy. The engine's log holds that moment in some runs only, so the fixture catches a system setting that names a proxy in some runs and not in all.
- The fixture sees each request the shell starts, and not where a server sends it next. The dictionary's host is a redirector, so a real download may go on to another host of that service.
- A profile that holds the dictionary may not ask again. The download was refused in every run here, so that was not seen.
- It covers the start only. What the page asks for later is held by its content security policy (connections to its own origin only). What the engine or the shell's own code might ask for later, on a timer, is not seen by this check.

The engine's own network log (`--log-net-log`) would show the same on a real host. Such a file holds the `X-API-Key` header the shell adds to each request to its router, so it has to be kept like the key. The fixture's log holds a made up key and is removed when the check passes.

### What the tests contact

The tests stay on the machine that runs them.

- The Python tests: `tests/conftest.py` makes a look up of another machine's name, and a connection or a datagram to another address, fail as it would with no network, and the test that did it fails, also when the code under test swallowed the error. A shell's proxy settings are taken away first. A program that a test starts is not covered.
- The browsers of the fixtures: each starts through `tests/held_browser.cjs`, which sends every request for another host to a dead end on the test machine and resolves no outside name. A browser that asked for anything fails its fixture when it closes, and the message names the host. The browser's own sign-in check, which asked for `accounts.google.com` two to four times at each start, is pointed at a port on the test machine that nothing listens on.
- The desktop shell check is described above.
- What is not covered: installing packages and the browser itself, and the dependency audit, all of which ask other hosts by design.

### Install the one-click macOS launcher

After the standard setup is complete, run:

```bash
npm run install:macos
```

The installer creates or preserves the `com.davellm.api-key` generic-password item in the current user's macOS Keychain and installs `~/Applications/DaveLLM Launcher.app`. The launcher retrieves the key at runtime, discovers the Tailscale peers named `dominic` and `walter`, constructs `DAVE_NODES` only in process memory, sets `DAVE_DATA_DIR` to `~/Library/Application Support/DaveLLM`, and runs `npm start` from the repository root. No key or resolved node address is written into source control.

Double-click **DaveLLM Launcher** for normal operation. Review `~/Library/Logs/DaveLLM/launcher.log` if startup fails. The launcher stops before starting a second backend when TCP port `8000` is already occupied.

macOS refuses notifications from an app without a valid signature, and Electron's download has none. So the launcher signs `node_modules/electron/dist/Electron.app` locally before it starts it, when the signature is not valid and the app is not running. It uses no certificate, Keychain entry or system setting. macOS then asks once whether DaveLLM may show notifications. To undo it, quit DaveLLM, move `Electron.app` away, and rename `Electron.original.app` beside it to `Electron.app`; the next start signs it again. `npm ci` brings the download back too.

### Mickey on the MacBook Air

The Air uses a per user LaunchAgent at `~/Library/LaunchAgents/com.davellm.mickey-ollama-tunnel.plist`. It runs SSH with the existing `mickey` alias over Tailscale. The forward binds only to the Air's loopback interface and reaches Ollama on Mickey's loopback interface. Mickey keeps using its own port 11434. No change to Tailscale Serve is needed.

To reproduce the setup, verify the alias points to Mickey on the tailnet, verify its host key and use the following arguments for the agent named `com.davellm.mickey-ollama-tunnel`. Set RunAtLoad and KeepAlive to true and ThrottleInterval to 10 seconds.

```sh
/usr/bin/ssh -N -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=2 -o ControlMaster=no -o ControlPath=none -L 127.0.0.1:21434:127.0.0.1:11434 mickey
```

The launcher checks that the agent's SSH process owns the listener before probing Ollama. If the tunnel or inventory is unavailable at startup, DaveLLM skips Mickey. Once the tunnel recovers, follow the restart checks below to rebuild the list. For a connection lost after startup, launchd retries SSH and the existing node can recover without a router restart.

### Before restarting the backend service on macOS

The backend service resolves its Tailscale peers each time it starts, so a restart needs what the first start needed. Before you restart it on purpose, for example after an update:

1. From the repository, run `zsh scripts/macos/launch-davellm.sh --check`. It looks for what a start needs: the Python and Node packages, the key in the Keychain, Tailscale, and both required peers, `dominic` and `walter`. It starts and changes nothing, and it prints no key and no address. Restart only when it ends with `check passed` (exit status 0). On `check failed`, or any other message that ends it, leave the running backend alone and fix what it names first. A peer whose Ollama does not answer is named too, but does not fail the check, because the backend starts without it. A healthy `GET /health` shows none of this, because a running backend keeps the node list it built when it started. Launchers from before this option ignore it and open the app, so update the checkout first.
2. Confirm no reply or tool run is in progress. A restart can cut a streaming reply short, and a tool run does not survive it, because run state is kept in memory only.
3. After the restart, compare the commit in the newest `DaveLLM Router v... started (commit ...)` line of the service log with the commit you meant to run. With the key, `GET /monitoring/revision` answers the same (DLQ-125). Both name the commit the process started from, and `unknown` or `null` means a copy whose Git data could not be read.

If the app says that the program on the port did not prove that it is this DaveLLM router, the router is older than the app, or the two hold different keys. Restart the router after an update, before you open the app. If the message stays, look at what listens on the port.

If the service does not answer `GET /health` after a restart, read `~/Library/Logs/DaveLLM/backend.error.log`. The service script writes its reason there, for example `DaveLLM launcher: Tailscale peer not found: dominic`. launchd runs the script again about every 10 seconds, so the backend starts without another restart once the cause is gone. This is how it stays: the backend does not start with only some of the required peers. Until then the app is unavailable, including the local node on the Mac named `Mickey`.

### Install local dictation on macOS

Run the dedicated runtime installer once:

```bash
npm run install:whisper:macos
```

It installs Homebrew `whisper-cpp` when needed, verifies the official `tiny.en` model checksum, and stores the model under `~/Library/Application Support/DaveLLM/models/`. DaveLLM discovers `whisper-cli` on `PATH` and reads the model from `DAVE_DATA_DIR/models/ggml-tiny.en.bin`. Use `DAVE_WHISPER_BIN` and `DAVE_WHISPER_MODEL` only for explicit alternate installations.

## Launch browser mode

From the repository root with the virtual environment and required variables configured:

```bash
./venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. The browser prompts for the API key and keeps it in `sessionStorage` for the current tab session.

## Verify router health

`GET /health` is public and proves only that the router process is ready:

```bash
curl -fsS http://127.0.0.1:8000/health
```

The response reports `version` from the repository's canonical root `VERSION` file. It must match the installed DaveLLM package metadata.

Do not treat this response alone as node, model, or chat proof.

## Verify configured nodes

Use authenticated router endpoints instead of contacting guessed hosts:

```bash
curl -fsS \
  -H "X-API-Key: $DAVE_API_KEY" \
  http://127.0.0.1:8000/nodes

curl -fsS \
  -H "X-API-Key: $DAVE_API_KEY" \
  http://127.0.0.1:8000/nodes/status
```

Record each returned node `id`, status, and latency. `DAVE_NODES` is the only runtime node-inventory override.

## Verify model inventory

Use a node ID returned by `GET /nodes`:

```bash
NODE_ID='<node-id>'
curl -fsS \
  -H "X-API-Key: $DAVE_API_KEY" \
  "http://127.0.0.1:8000/nodes/$NODE_ID/models"
```

The router obtains model IDs from that node's Ollama `GET /api/tags` response. Do not invent model aliases or claim a model is available without this live inventory.

## Verify user-facing behavior

After health, node status, and inventory checks pass:

1. Open the Electron client or `http://127.0.0.1:8000/`.
2. Confirm the expected configured node and model are selectable.
3. Send a non-sensitive test prompt through `/chat` or `/chat/stream`.
4. Confirm the response is visibly rendered and the conversation persists after reload.
5. Record the node ID, model ID, observable result, and verification time without recording credentials or prompt contents that contain sensitive data.

## Persistence

When `DAVE_DATA_DIR` is unset, persistence defaults to the process working directory. When set, these artifacts resolve beneath it:

- A backup from Settings (DLQ-100): holds the text of every chat, project and project file, unencrypted. The router keeps no copy of it
- `dave_conversations.json`: also holds the inputs and outputs of finished tool runs, so parts of files and web pages a tool read. Treat a copy or a backup of it like those files
- `dave_projects.json`
- `dave_settings.json`
- `dave_project_context.db`
- `dave_vectors.db`
- `feedback.db`
- `performance.db`
- `cost_log.jsonl`
- `run_journal.jsonl` (plus one rotated `run_journal.jsonl.1`): metadata-only tool-run events, never prompts, arguments or results
- `project_uploads/`
- `dave_router.lock`: empty; a running router holds a lock on it. Leave it in place

None of these artifacts is tracked. `.gitignore` covers each of them and the image store (`images/` unless `DAVE_IMAGE_DIR` moves it), and `tests/test_repository_hygiene.py` fails when one is tracked or no longer ignored. [`examples/dave_projects.example.json`](examples/dave_projects.example.json) is a made-up example of the projects file.

Stop DaveLLM before copying or relocating persistence artifacts. Do not infer, import, or overwrite legacy data locations.

## Shutdown

- Electron mode: close the DaveLLM desktop application so the main process can terminate its uvicorn child.
- Browser mode: press `Ctrl+C` in the foreground uvicorn terminal.
- Confirm shutdown without terminating unrelated processes:

```bash
lsof -nP -iTCP:8000 -sTCP:LISTEN
```

No output means no process is listening on TCP port `8000`.

## Troubleshooting

### The router stops at the start and names its data folder

The last line of its log says which of these it is (`~/Library/Logs/DaveLLM/backend.error.log` for the macOS service). In each case the router changed nothing in the folder.

- `cannot read <file>`: the chats, projects or settings file is there and is damaged. Before this check the router started with nothing and then saved over the file. Copy the damaged file somewhere safe first. Then put a good copy in its place, or move it away to start without it. The line names the place of the damage and none of the content.
- `Another DaveLLM router is using the data folder`: two routers on one folder save over each other. Stop the other one, or give this one its own `DAVE_DATA_DIR`. After a crash nothing needs to be cleaned up, because the system drops the lock with the process.
- `cannot lock its data folder`: the file system has no locks, as on some network shares. Keep the folder on a local disk.

### Connection refused

Confirm that `DAVE_API_KEY` and `DAVE_NODES` are set in the process environment, then launch DaveLLM. Verify a listener exists on TCP port `8000` before retrying the UI.

### Protected endpoint returns `503`

The server process has no configured `DAVE_API_KEY`. Stop it, set the variable, and start it again.

### Protected endpoint returns `401`

The request is missing `X-API-Key` or the supplied value does not match the server process.

### Node status is offline

Treat the node as unavailable. Verify its network and Ollama service through the authorized infrastructure channel; do not substitute an unverified address.

### Chat returns `409`

The selected node's inventory could not be refreshed. Confirm the node answers `/api/tags`; async chat and tool-run routes retry that inventory automatically on first use after a backend restart. `GET /nodes/{node_id}/models` remains the authenticated operator check for an explicit refresh.

### Chat returns `400` for the model

The selected model is not in the loaded inventory for that node. Choose an ID returned by the node-model endpoint.

## A router on Windows

Chat, projects, images and Computer Use are built for Windows too, and the Windows launcher starts a router with tools off. Tools on a Windows router are not a target for now (decision D18, 2026-12-29), and the Python tests run on Linux only. If you turn tools on there anyway, leave these off:

| Part | Setting or script | Why |
| --- | --- | --- |
| Shell commands (`davellm_shell.py`) | Leave `DAVE_ENABLE_SHELL_TOOL` unset | Ending a command that runs too long needs a call Windows Python does not have, so the command could go on. |
| The optional tool pack (`davellm_toolpack_runner.py`, `davellm_toolpack_jobs.py`, `tool_job_runner.py`, `check_tools100_readiness.py`) | Leave `DAVE_ENABLE_TOOLPACK` unset | Its jobs, their time limits and its file writes use calls Windows does not have. |
| The wallboard scripts (`publish_wallboard_status.py`, `receive_wallboard_status.py`, `serve_wallboard.py`) | Run them on a Mac or Linux host | They open their files with a flag Windows does not have. |

`file.edit` needs no setting: it says that editing files is not supported on this platform and writes nothing. None of this was tried on a Windows PC; it is read from the source, and `tests/test_windows_router_limits.py` fails when a new file uses such a call and has no row here.

## Hourly on-call display

The Cluster view reads `GET /monitoring/on-call`, backed by `on_call_status.json` in `DAVE_DATA_DIR`. Record one check with the repository script after measuring every target:

```sh
python3 scripts/record_monitor_status.py \
  --overall healthy \
  --summary "All targets healthy." \
  --target Local http://127.0.0.1:8000/health healthy 12.3 200 \
  --target Walter http://<ollama-host>:11434/api/tags healthy 85.8 200
```

Repeat `--target NAME ENDPOINT STATUS LATENCY_MS HTTP_STATUS` for every target; use `none` when latency or status is unavailable. For a recovery, add `--recovery-node`, `--recovery-steps`, and `--recovery-seconds`. The script writes atomically, retains 168 checks, and prints the exact output path. Do not write prose into the JSON file or store credentials, prompts, or model responses there.

## Dependency pins

Every Python package the repository names carries one exact version:

| File | Holds | Installed by |
| --- | --- | --- |
| `requirements.txt` | The router's runtime packages | Every host, developers and CI |
| `requirements-dev.txt` | Test and check tools, with `httpx2` for Starlette's test client | Developers and CI |
| `requirements-toolrunner.txt` | The optional runner library for data jobs | A runner and CI |

The pins are the versions the CI workflow passed with on Python 3.12, 3.13 and 3.14. `tests/test_dependency_pins.py` fails when a line has no exact version, when a package is named twice, and when the tests run in an environment that holds other versions than the pinned ones, so a green run always describes the pinned set.

What the pins do not cover: packages that the pinned ones bring with them, for example `anyio`, `h11` and `pydantic-core`, still take the newest release inside the range the pinned package allows. Each CI run prints every installed version in its step "Install Python dependencies", so when main turns red with no commit, compare that list with the list of the last green run. Node packages are held by `package-lock.json`.

### When to raise a pin

- An advisory names a pinned version. Check the Python side with `pip-audit -r requirements.txt -r requirements-dev.txt -r requirements-toolrunner.txt`, run from a scratch environment because `pip-audit` is not a project dependency, and the Node side with `npm audit`.
- A release holds a fix or a feature the project needs.
- Otherwise on a regular pass, about once a month. `python -m pip list --outdated` in the project environment shows what moved.

A pin change is a commit of its own and never part of another change, so a red run points at it.

### The weekly advisory check

The workflow `.github/workflows/advisories.yml` asks for advisories every Monday, also in a week without a push. `pip-audit` reads the three requirement files with the packages they bring along, and `npm audit` reads the lockfile. It fails on a high or critical finding and changes nothing. A Python advisory whose severity GitHub's advisory database does not give fails too, marked `[unknown]`, so that a person looks at it. Lower findings are printed in the step "Python packages" and do not fail it. GitHub mails a failed scheduled run to the person who last changed its schedule, and it turns a schedule off in a public repository that saw no activity for 60 days.

When it fails, read the line that names the package. For a pinned package follow the steps below. For a package a pinned one brings along, raise the pinned one, or wait for its release and write down why the finding does not reach this project. Start it by hand from the Actions page or with `gh api -X POST repos/<owner>/<repository>/actions/workflows/advisories.yml/dispatches -f ref=main`.

### How to raise a pin

1. Read the release notes of every version between the pin and the target. FastAPI, Starlette and Pydantic move together, because FastAPI states the Starlette and Pydantic ranges it accepts.
2. Change the line, then install the three files: `python -m pip install -r requirements.txt -r requirements-dev.txt -r requirements-toolrunner.txt`.
3. Run the check list in `CLAUDE.md` under "Running and verification". `tests/test_dependency_pins.py` fails until the environment holds the new versions.
4. Deliver as usual and read back the CI result on all three Python versions. A release that does not install on one of them cannot be the pin.
5. A host keeps the versions it has until someone installs the file again in that host's environment. That is a change to a running service: plan it together with a restart and follow "Before restarting the backend service on macOS". To go back, install the earlier versions again, so write them down first with `python -m pip freeze`.

### Notes on single pins

- `httpx2` is a test tool only. Starlette's test client runs on it and warns when it has to fall back to `httpx`. The router's own calls to Ollama and the web use `httpx`, and the tests mock those with `respx`. The image client (ComfyUI) uses `requests`.
- `pypdf` is on its 7 line because the fix for CVE-2026-150312 (GHSA-vxwm-8m4v-3m2w, memory use on oversized cmap entries) was released in 7.2.0 and not for the 6 line.
- `pytest.ini` sets `asyncio_default_fixture_loop_scope = function`, which `pytest-asyncio` asks for. Without it every run starts with a deprecation warning.

### CI runs on main

A run that has started on `main` finishes, whatever is pushed after it (DLQ-124). One newer push waits for it, and a push that comes later takes that waiting place. So a push cancels no result, and the newest commit always gets a run of its own. A commit whose waiting run was replaced shows as cancelled, and the next complete run, which contains it, is its evidence. On a pull request a newer push still cancels the older run.

### Actions in the CI workflow

The workflows use four GitHub actions, `.github/workflows/ci.yml` all of them: `actions/checkout`, `actions/setup-python`, `actions/setup-node` and `actions/upload-artifact`. Each is named by its major version, the same one across all jobs, and `tests/test_ci_workflow.py` holds that version in its `ACTIONS` table. A `uses:` line with another version, or with an action the table does not name, fails the tests.

Each version of an action names the Node release it runs on. When GitHub retires that release, the runner forces the action onto a newer one and every job log gains deprecation notices. That is the sign to raise it:

1. Search the job logs of a run on `main` for `deprecat`. A notice that begins `Node.js <version> is deprecated` names the actions it is about. The logs come from `gh api repos/<owner>/<repository>/actions/jobs/<job id>/logs`.
2. Read the release notes of every major version between the one in use and the newest. These actions follow semantic versioning, so an input is removed or a default changed at a major version: check each input the workflow sets (`python-version`, `cache`, `node-version`, `name`, `path`, `if-no-files-found`).
3. Change the version in `ACTIONS` and in every job of `ci.yml` and `advisories.yml` in one commit, with nothing else in it.
4. Deliver as usual, then search the job logs of the run on `main` again. The step "Set up job" of each job names every action it downloaded, with the commit the version stood for at that time.

The same test file holds the browser install to a step and a time limit of its own. The install fetches system packages and the browser from other hosts, about half a minute on a usual day. A fixture step that also installed the browser once failed on a slow download before any fixture had started, so keep new fixture steps behind the install step and under its condition. A failed install is tried once more in the same step, inside the same limit.

Each Python matrix job and the separate browser job have 35 minutes each. Each desktop job has 15 minutes. The Python jobs split the same collection across four local workers per version, verify case counts by node ID and combine all four coverage files before the package gate. If a worker fails, inspect its group in the Tests step. The browser job runs independently on Python 3.14 with both fonts.

## Completion evidence

An operational verification report should record:

- Router `/health` result and reported DaveLLM version
- Authenticated node-status result
- Selected node ID and model ID
- Visible chat result
- Persistence reload result
- Exact failures or skipped checks
- Local verification timestamp
