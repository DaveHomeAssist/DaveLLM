# DaveLLM tools

DaveLLM offers tools to Ollama models through the in-process DaveHarness registry. All tools are off by default. This page covers the settings, the built-in tools and their qualification boundaries, the extended file tools added in PR-02, the Markdown tools added in PR-03, the read-only Git tools added in PR-04, the native read tools added in PR-05, the approved `file.edit` added in PR-06, the web tools `web.search` and `web.read`, and the Notion tools.

[DAVEHARNESS_CAPABILITIES.md](DAVEHARNESS_CAPABILITIES.md) lists every tool's full schema, flags, run budgets, host limits, routes, and tool-module constants in one place. It and its machine-readable twin, [DAVEHARNESS_CAPABILITIES.json](DAVEHARNESS_CAPABILITIES.json), are generated from the registry by `scripts/generate_capabilities_manifest.py`.

The separately enabled [Tools100 expansion](TOOLS100.md) implements all 100 approved candidates, plus two read-only approval-preview companions. It is additive: the original qualified, extended and Notion v1 tools keep their existing contracts. Registration is not provider configuration or live acceptance.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `DAVE_ENABLE_TOOLS` | `false` | Turns on the tool registry and the tool routes. Nothing below works without it. |
| `DAVE_TOOL_ROOTS` | `[]` | JSON array of absolute folders. Every file tool stays inside these roots. |
| `DAVE_ENABLE_SHELL_TOOL` | `false` | Second opt-in for `shell.exec`. |
| `DAVE_ENABLE_EXTENDED_TOOLS` | `false` | Adds `file.list`, `file.search`, `file.read_lines`, `md.outline`, `md.section`, `git.status`, `git.diff`, `git.log`, `git.show`, `project.notepad.read`, `project.brain.read`, `project.artifacts`, `chat.search`, `cluster.status`, `file.edit`, `web.search`, and `web.read`. Honored only when `DAVE_ENABLE_TOOLS` is also on. |
| `DAVE_SEARCH_URL` | unset | Base URL of a SearXNG instance with JSON output enabled. Only `web.search` uses it; unset, `web.search` says search is not configured. |
| `DAVE_ENABLE_NOTION_TOOLS` | `false` | Adds `notion.page.read`, `notion.page.append`, and `notion.block.update`. Honored only when `DAVE_ENABLE_TOOLS` is also on. See [Notion tools](#notion-tools). |
| `DAVE_NOTION_TOKEN` | unset | The internal Notion connection's secret. Read once at startup from the environment; never stored by the launcher, logged, or returned. |
| `DAVE_NOTION_PAGES` | unset | JSON object of short page names to Notion page IDs or page URLs, such as `{"adapter-test": "https://www.notion.so/...-<32 hex>"}`. Names are 1–40 lowercase letters, digits, or hyphens; at most 20 pages. |
| `DAVE_ENABLE_TOOLPACK` | `false` | Register 100 expansion tools and two read-only companions; requires `DAVE_ENABLE_TOOLS`. |
| `DAVE_TOOLPACK_CONFIG` | `{}` | Bounded nonsecret operator JSON for named targets, source owners, runner capabilities and allowlists; `enabled_tools` limits which expansion tools register. See [Tools100 configuration](TOOLS100.md#configuration). |
| `DAVE_ENABLE_TOOL_INFERENCE` | `false` | Separate opt-in for exact-approved secondary model calls; at most three per lifecycle run. Does not authorize H9. |
| `DAVE_ENABLE_TOOL_JOBS` | `false` | Separate opt-in for fixed operator-configured SSH jobs. No agents or caller commands. |
| `DAVE_ENABLE_COMPUTER_USE` | `false` | Adds Computer Use observe and desktop-input tools. Honored only when `DAVE_ENABLE_TOOLS` is also on. See [COMPUTER_USE.md](COMPUTER_USE.md). |
| `DAVE_COMPUTER_USE_SKILLS` | Not set | Folder with skills for Computer Use, or `off`. Not set uses `computer-skills` in the data folder when it is there. See [COMPUTER_USE.md](COMPUTER_USE.md#skills). |

```bash
export DAVE_ENABLE_TOOLS=true
export DAVE_TOOL_ROOTS='["/absolute/path/to/project"]'
export DAVE_ENABLE_EXTENDED_TOOLS=true
```

Leave `DAVE_ENABLE_EXTENDED_TOOLS` off while qualifying a target model, so H9 results stay comparable with the six-tool baseline.

The macOS launcher reads `DAVE_TOOL_ROOTS` and the Tools100 settings from owner-only files in the data folder, so a Dock launch gets them too. See [Switching on tools in the Mac app](TOOLS100_SETUP.md).

<a id="qualified-built-in-tools"></a>

## Built-in tools and qualification boundaries

| Tool | Permission | Approval |
|---|---|---|
| `system.info` | `read_system` | No |
| `file.read` | `read_files` | No |
| `file.write` | `write_files` | Yes |
| `file.append` | `write_files` | Yes |
| `web.fetch` | `public_network` | No |
| `shell.exec` (needs `DAVE_ENABLE_SHELL_TOOL`) | `execute_process` | Yes |

`web.fetch` now pins each HTTP connection to the public IP addresses admitted for that redirect hop, while preserving the original Host header and TLS certificate identity. It ignores environment proxies and does not reuse connections between requests. The DNS-rebinding fix intentionally changes this handler’s source fingerprint; the catalog fixture is updated. Earlier qualification evidence remains historical and does not qualify this revised handler.

`file.read`, `file.write` and `file.append` keep their admitted path through the I/O itself (DLA-03, `davellm_contained_io.py`). The file's folder is opened from `/` one component at a time with `O_NOFOLLOW`, so a folder or the tool root swapped for a symlink after the path was checked makes the call fail instead of reaching outside the root. Missing parent folders are created only below the tool root, the same way. The file is opened relative to its folder with `O_NOFOLLOW` and must be a regular file with one link: a hard-linked target is refused (`Access denied: file has more than one hard link`), as `file.edit` refuses it, and a FIFO is refused without blocking. A write is truncated only after these checks. Platforms without descriptor-relative I/O (Windows) open the checked path and re-verify it before and after the open. This intentionally changes the three handlers' source fingerprints; the catalog fixture is updated, and earlier qualification evidence remains historical and does not qualify the revised handlers.

The [October 18 source review](TOOLS100_READINESS.md#reconciliation--october-18-2026) records existing connection/provenance fixtures and exact-source CI. That closes the reviewed source-evidence question, not live-model qualification; no additional handler change or H9 run follows merely from the intentional fingerprint change.

On 2026-12-28 every definition fingerprint changed once, because it no longer covers the file name and line numbers of the handler (DL-FP-01). No handler changed, so this alone makes no earlier evidence historical.

These tools are unchanged by the extended tools. `file.read` still returns at most 5,000 characters and does not apply the protected-path rules below.

## Extended file tools

Sixteen of the seventeen extended tools, including the Markdown, Git, native, and web tools below, are read-only and need no approval. The other one, [`file.edit`](#fileedit), is the only extended tool that writes, and every call needs the user's approval. The file, Markdown, and Git tools use permission `read_files`, with synchronous handlers, bounded cancellation, and a 10-second timeout. The native tools use `read`, except `cluster.status`, which uses `read_system`. The web tools use `public_network` and asynchronous handlers. Optional arguments may be omitted or sent as `null` for their default. Unknown arguments and wrong types are rejected by the schema.

### `file.list`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `path` | string | `.` (the tool root) | 1–4,096 characters |
| `depth` | integer | `1` | 0–3. `0` describes the path itself; `1` lists its direct children. |
| `max_entries` | integer | `100` | 1–500 per page |
| `cursor` | string | none | `next_cursor` from the previous page of the same request |

The result has `path`, `depth`, `entries`, `truncated`, `next_cursor`, `depth_limited` (a folder at the depth limit has more inside), and `limit_reached` (the listing passed 10,000 entries; narrow the path or depth). Each entry has `path`, `name`, and `type` (`file`, `directory`, `symlink`, or `other`). Files also carry `size` and `modified` (UTC). Folders, symlinks, and other entries carry no timestamp, because a folder's time changes whenever a child is added or removed, including a protected one that is never shown.

Entries are breadth-first and sorted by name within each folder. A cursor works only with the exact request that produced it (same path, depth, and page size) and is refused otherwise.

### `file.search`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `query` | string | required | 1–200 characters, one line |
| `path` | string | `.` | A folder, or a single file |
| `case_sensitive` | boolean | `false` | |
| `max_matches` | integer | `50` | 1–200 |

Search is literal: characters such as `.`, `*`, and `(` match themselves. It reports the first match on each line, in breadth-first file order. Each match has `path`, `line` (1-based), and `text`. `text` holds at most 300 characters around the match, and `text_truncated` marks a shortened line.

`path_matches` lists up to 20 root-relative files whose path contains the query (same case rule), from the same walk, so asking for "setup" also finds `docs/TOOLS100_SETUP.md`. Protected names never appear.

The result also counts `files_scanned`, `skipped_large` (over 1 MiB), `skipped_binary` (NUL bytes or invalid UTF-8), and `skipped_unreadable`. `truncated` means more matches or files existed than were returned or scanned. At most 2,000 files and 20,000 walked entries are considered per search. Symlinks are not searched, and there is no cursor; narrow `path` or `query` instead.

`file.search` remains literal. The separately enabled `code.grep_regex` expansion runs regex only in an isolated POSIX helper with wall-clock and CPU watchdogs; it does not add regex to this synchronous reader.

### `file.read_lines`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `path` | string | required | A strict UTF-8 text file up to 10 MiB |
| `start_line` | integer | `1` | 1–10,000,000 |
| `max_lines` | integer | `200` | 1–400 |

The result has `path`, `start_line`, `lines`, `line_count`, `total_lines`, `next_start_line` (`null` at the end of the file), and `truncated`. Lines split on LF, and a trailing CR is removed. A start past the end returns no lines and the real `total_lines`. Lines longer than 2,000 characters are cut and listed in `cut_lines`. Binary and non-UTF-8 files are refused, never decoded with replacement characters.

`numbered_lines` additionally pairs every returned string with its absolute one-based file line: `{"line": 73, "text": ""}` includes a blank source line. Its text exactly matches the corresponding `lines` entry, including any already-marked clipping. Both representations count toward the same 48 KiB result limit; use `next_start_line` if the page is shorter. Numbering is source identity, not proof that an answer's claim is supported. See [source excerpt acceptance and limits](SOURCE_EXCERPTS.md).

## Markdown tools

`md.outline` and `md.section` navigate long Markdown files by heading instead of by page. They read through the same path rules, protected paths, symlink-swap protection, UTF-8 check, and 10 MiB size limit as `file.read_lines`. Both use one heading parser, `parse_headings` in `davellm_markdown.py`, so they always agree on where headings and sections are. It is a small line-by-line reader with no regular expressions and no Markdown dependency.

### Heading syntax

| Syntax | Behavior |
|---|---|
| ATX `#` to `######` | A heading after at most three spaces when a space, a tab, or the end of the line follows the marks. `#hashtag` and `####### seven` are not headings. |
| Closing `#` marks | Removed when a space or tab precedes them: `## Setup ##` is `Setup`, while `## C#` stays `C#`. |
| Inline Markdown | Kept as written, never rendered: `## *New* in [2.1](notes.md)` is `*New* in [2.1](notes.md)`. |
| Setext | A `===` (level 1) or `---` (level 2) underline directly under a paragraph. Paragraph lines join with single spaces. `line` is the paragraph's first line and `source_end_line` is the underline. |
| Fenced code | Three or more backticks or tildes after at most three spaces open a fence. Only the same character, repeated at least as often and followed by nothing but spaces, closes it. An unclosed fence runs to the end of the file. Nothing inside a fence is a heading or ends a section. |
| Indented code | A line indented four or more columns is never a heading or a fence. A tab counts to the next multiple of four. |
| Front matter | A `---` block at the very start of the file, closed by `---` or `...`, is skipped so its closing line is not read as a Setext underline. Its contents are not parsed or returned. |

Block quotes, list items, and HTML are not parsed. `> # Title` and `- # Item` are never headings, and a `---` under a list item, quote, or HTML line is not a Setext underline. A `#` line inside an HTML block still counts as a heading.

A file with more than 20,000 headings is refused with "File has more than 20,000 headings". This bounds parsing time and memory on hostile input; use `file.search` or `file.read_lines` for such a file.

### `md.outline`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `path` | string | required | A strict UTF-8 text file up to 10 MiB |
| `max_headings` | integer | `200` | 1–500 |

The result has `path`, `headings`, `heading_count` (returned), `total_headings` (in the file), `total_lines`, `truncated`, and `next_start_line`. Each heading has `text`, `level` (1–6), and `line` (1-based). Setext headings also have `source_end_line`. Text longer than 300 characters is cut and marked with `text_truncated`. Outline entries have no breadcrumb because the levels already give the hierarchy; `md.section` returns one.

When `max_headings` or the result budget ends the list early, `truncated` is `true` and `next_start_line` is the line of the first heading left out. Read on from there with `file.read_lines`. There is no outline cursor.

### `md.section`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `path` | string | required | A strict UTF-8 text file up to 10 MiB |
| `heading` | string | required | 1–500 characters |
| `include_subsections` | boolean | `true` | |

**Matching.** The request and every heading are compared after trimming, collapsing runs of whitespace, and case folding, so `install`, `  INSTALL ` and `Install` are the same and `STRASSE` matches `Straße`. If a request written with its marks, such as `## Setup`, matches nothing as written, it is tried again without them. Nothing else is matched: no prefixes, substrings, or near misses. With no match the tool fails with "Heading not found", and it never lists the outline in the error.

**Ambiguity.** When several headings match, the tool succeeds with `ambiguous: true`, `match_count`, and `matches`. Each candidate has `text`, `level`, `line`, and `breadcrumb`, plus `source_end_line` for Setext. No section text is returned and the tool never picks one. Read the intended one with `file.read_lines` from its `line`. Candidates stop at the result budget with `truncated: true`.

```json
{"path": "docs/guide.md", "heading": "Setup", "ambiguous": true, "match_count": 2, "truncated": false,
 "matches": [{"text": "Setup", "level": 2, "line": 3, "breadcrumb": ["Linux", "Setup"]},
             {"text": "Setup", "level": 2, "line": 9, "breadcrumb": ["macOS", "Setup"]}]}
```

**Boundaries.** For a heading at level N, the section starts on the line after the heading, or after the underline for a Setext heading. The heading line itself is not in `lines`; its text, level, and line come back as fields.

- With `include_subsections: true`, the section runs to the line before the next heading of level N or lower, such as the next sibling or a parent. Deeper subsections stay inside.
- With `include_subsections: false`, it stops before the next heading of any level.
- With no such heading, it runs to the end of the file.

**Result.** `path`, `ambiguous: false`, `heading`, `level`, `line`, `breadcrumb` (the ancestor headings, then this one), `include_subsections`, `content_start_line` and `content_end_line` (the whole section's range, or `null` for an empty section), `lines`, `line_count`, `truncated`, and `next_start_line`.

Successful unambiguous sections also return `numbered_lines`, using the same absolute line/text pairs as `file.read_lines`. Blank lines and fences keep their file numbers; numbering never restarts at one for a section. An empty section has `numbered_lines: []`; ambiguous results contain only heading candidates as before. Existing `lines` strings remain unchanged.

**Limits and continuation.** At most 400 lines are returned, and fewer when the result budget is reached first. Lines longer than 2,000 characters are cut and listed in `cut_lines`, as in `file.read_lines`, and also set `truncated`. When the section continues past the returned lines, `next_start_line` is the next line to read. Call `file.read_lines` with that `start_line` and stop at `content_end_line`; `md.section` has no paging of its own.

## Git tools

`git.status`, `git.diff`, `git.log`, and `git.show` give read-only awareness of a Git working tree inside a tool root. Their implementation is `davellm_git.py`. There is no tool that commits, stages, switches branches, fetches, or runs arbitrary Git arguments, and none is planned in this set.

Every tool takes `path`, a folder inside the working tree (default `.`, the tool root). The result's `path` is the repository's top folder relative to the tool root. File paths inside results are relative to the repository.

### `git.status`

| Argument | Type | Default |
|---|---|---|
| `path` | string | `.` |

The result has `branch` (`null` when detached), `detached`, `commit` (12 characters), `upstream`, `ahead` and `behind` (`null` without an upstream), and four lists: `staged` and `unstaged` (each entry has `path` and `change`: `modified`, `added`, `deleted`, `type_changed`, …), `untracked` (paths), and `conflicted`. `counts` gives each list's full length. Each list holds at most 100 entries, and `truncated` says when anything was left out. Renames show as a deletion and an addition. Status comes from Git's machine-readable porcelain v2 output and never takes a lock or writes the index.

### `git.diff`

| Argument | Type | Default | Meaning |
|---|---|---|---|
| `path` | string | `.` | |
| `staged` | boolean | `false` | `true` compares the index with `HEAD` |
| `from_revision` | string | none | Compare two commits instead |
| `to_revision` | string | `HEAD` | Needs `from_revision` |

The three modes are working tree against the index (the default), staged, and revisions. `staged` and `from_revision` cannot be combined. The result has `mode`, a unified `diff`, and `truncated`; revision diffs also give `from_revision`, `to_revision`, `from_commit`, and `to_commit`. Untracked files do not appear; use `git.status`.

### `git.log`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `path` | string | `.` | |
| `limit` | integer | `20` | 1–50 |
| `file` | string | none | Only commits that touched this repository path |

Commits start at `HEAD`, newest first. Each has `commit` (short hash), `date` (ISO 8601), `author` (name only, never an e-mail address), and `subject`. Bodies, signatures, notes, and decorations are left out. `truncated` means older commits exist. A repository with no commits returns an empty list.

### `git.show`

| Argument | Type | Default |
|---|---|---|
| `path` | string | `.` |
| `revision` | string | required |
| `file` | string | none |

Without `file`, the result is the commit's `commit`, `date`, `author`, `parents`, `subject`, `body` (at most 2,000 characters, with `body_truncated`), and its patch in `diff`. A merge shows Git's combined diff. With `file`, the result is that file's text at the commit instead: `lines` (at most 400, long lines cut as in `file.read_lines`), `line_count`, `total_lines`, and `truncated`. There is no paging for historical files. An annotated tag is shown as the commit it points to.

### Revisions

A revision is `HEAD`, a branch or tag name, or a full or abbreviated commit hash, optionally followed by `~N` or `^N` suffixes, such as `main~2` or `HEAD^2`. At most 128 characters are accepted: letters, digits, `.`, `_`, `-`, `/`, `~`, and `^`, and each name part must start with a letter, digit, or `_`. Refused forms include:

- anything starting with `-`, so a revision can never be read as a Git option;
- ranges (`a..b`, `a...b`), reflog and upstream forms (`@{...}`), peeling (`^{...}`), and `rev:path`;
- searches (`:/text`), whitespace, and shell characters.

A revision that passes is resolved with `git rev-parse --verify --end-of-options <revision>^{commit}`. Every later command gets only the resulting commit hash. File paths are checked separately: they must be relative to the repository, without `..`, a leading `-` or `:`, backslashes, or control characters. They are passed after `--` as literal pathspecs.

### Protected paths in Git output

The protected-path patterns apply inside repositories too:

- `git.status` never lists a protected path.
- Patches from `git.diff` and `git.show` leave protected files out.
- `git.log` and `git.show` refuse a protected `file` with "Access denied: path is not allowed".
- Commit subjects and bodies are not filtered.

### Limits

| Limit | Value |
|---|---|
| Patch text | 40,000 bytes, cut at a line end, plus the 48 KiB result budget |
| Status entries | 100 per list |
| Commits | 50 per call |
| Git output read | 1 MiB per Git process, which is then stopped |
| Time | 8 seconds per tool call for all its Git processes together, below the 10-second tool timeout |

### Why arbitrary Git arguments are not supported

Git options can write files (`--output`), run programs (`--ext-diff`, `--textconv`, `--upload-pack`, `-c`), reach the network, or change which repository is read (`--git-dir`, `--work-tree`). Every one of those would have to be recognized and blocked, and a new Git version can add more. The tools instead take a few typed arguments and build every Git command themselves.

### Hardened runner

A repository's own configuration can name programs that Git runs during ordinary reads. Every Git process therefore starts in `run_git`, the one runner:

- **No shell.** Git runs directly from an argument list, with stdin closed, in its own process group. A timeout or an output cap kills the whole group.
- **Clean environment.** Nothing is inherited from the DaveLLM process. System and global Git configuration are ignored, prompts are disabled, and the pager is `cat`.
- **No locks.** `--no-optional-locks` means status never takes a lock or writes the index.
- **No network.** `GIT_ALLOW_PROTOCOL` refuses every protocol, overriding repository settings, and lazy fetching from promisor remotes is disabled.
- **Forced configuration.** `GIT_CONFIG_*` overrides disable, whatever the repository says: `core.fsmonitor`, hooks (`core.hooksPath` is `/dev/null`), credential helpers and `core.askPass`, attribute and exclude files outside the repository, signature verification (`log.showSignature`), mail maps, submodule recursion and summaries, and implicit bare repositories.
- **Filters.** Once a repository is admitted, Git works on a private Git directory in the temporary folder: a copy of the refs and of the repository's settings without filter drivers and includes, next to the real objects and index. No filter runs, also when the repository's settings change while a tool runs. The private folder is removed after the call.
- **Diff programs.** Every diff-producing command also passes `--no-ext-diff` and `--no-textconv`, so external diff programs, diff drivers, and text converters never run.

### Repository admission

- **Path.** The requested folder must pass the extended path boundary: containment, anchoring, and the protected-path denylist.
- **Discovery.** Git may search upward for the repository no further than the tool root, never into the folder above it.
- **Locations.** The working tree, Git directory, common directory, and object store must all resolve inside a tool root and outside protected folders. A `.git` file or symlink that points elsewhere is refused with "Not a Git working tree", the same answer as a folder that is not a repository, so the answer never reveals whether something outside the roots is a Git directory. So is a `core.worktree` that moves the working tree elsewhere, because then the requested folder is not a working tree.
- **No links inside the Git directory.** Git follows symlinks inside its own directory, so a linked `packed-refs`, pack folder, loose object, ref, or index could read another repository's history. The Git directory, common directory, and object store are walked without following links before any read. A symlink or special file anywhere in them, except under `hooks` (hooks never run), is refused with "Repository layout is not supported". So is a Git directory with more than 100,000 entries.
- **Alternate object stores** are refused, because they would let a repository read objects from outside the roots. `objects/info/alternates` is read like any extended-tool file: never through a symlink, non-blocking, and at most 64 KiB. Anything but a missing file or a small regular file holding only comments and empty lines is refused with the same message. A line of spaces or a carriage return counts as an alternate, because Git reads it as a path. See the [Git tools security review](DAVELLM_GIT_SECURITY_REVIEW.md).
- **Pinned locations.** After admission every command gets the admitted Git directory and working tree explicitly, so Git does not search again.
- **Ownership.** A repository owned by another user is refused ("Repository is owned by another user"), keeping Git's own `safe.directory` protection.

## Native read tools

These tools let a model read DaveLLM's own information instead of guessing it:

- `project.notepad.read`, `project.brain.read`, and `project.artifacts` read the run's project.
- `chat.search` searches your earlier conversations.
- `cluster.status` reports the configured nodes.

All five are read-only and live in `davellm_native_tools.py`. They reuse the same project, BRAIN, artifact, search, and node-health services as the HTTP routes.

### Scope comes from the run

A tool run records who started it, which project it belongs to, and the BRAIN revision read when it started. The native tools take their scope from that record only.

- **No scope arguments.** No schema has a user, project, owner, or node field, and unknown arguments are rejected, so a model cannot point a tool at another project or user.
- **Project tools need a project run.** Without one they fail with "This tool requires a project-scoped run". They never fall back to a recent or default project.
- **Chat search needs a run.** Without one, `chat.search` fails with "This tool requires a DaveLLM run".
- **Same ownership check as the routes.** Every project read repeats the check the HTTP routes use. A project the run's user does not own, or one that no longer exists, gives "The project for this run is not available".
- **Where they work.** Runs started with `POST /tools/agent/runs` carry this record. `POST /tools/execute` does not, so there only `cluster.status` works.

### `project.notepad.read`

No arguments. Returns `project` (its name), `notepad`, `character_count`, `updated_at`, and `truncated`. At most 20,000 characters are returned. An empty notepad is a normal result.

### `project.brain.read`

No arguments. Returns the BRAIN as it was when the run started: `revision`, `pinned`, `active`, `recent`, `deleted`, `character_count` for each section, and `truncated`. The three sections share a 30,000-character limit, and later sections give way first.

The tool reads the stored snapshot of the run's captured revision and checks it against the fingerprint taken at run start. Edits, compactions, or restores made while the run is going do not change what the run sees. If that revision is gone or no longer matches, the tool fails with "The BRAIN revision captured for this run is not available" and never falls back to the latest revision.

### `project.artifacts`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `artifact` | string | none | 1–100 characters; omit it to list |
| `max_entries` | integer | `20` | 1–50, for listing |

Listing returns `artifacts` (each with `artifact`, `title`, `kind`, `pinned`, `created_at`, `updated_at`), plus `count`, `total`, and `truncated`. Pinned artifacts come first, and archived artifacts are left out. Reading one returns its fields plus `text` (at most 30,000 characters), `character_count`, and `truncated`. An identifier that is not in the run's project gives "Artifact not found", including one from another project. Listing does not create artifacts from old conversations the way the project page can.

### `chat.search`

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `query` | string | required | 1–200 characters |
| `max_results` | integer | `5` | 1–10 |

Searches only the run user's conversations, using the same search as `POST /search`. The query never changes whose conversations are searched. Only user and assistant messages are searched; system prompts, system and tool messages, and conversation instructions never appear. Each result has `conversation` (its identifier), `title`, `role`, and a `snippet` of at most 300 characters around the match.

### `cluster.status`

No arguments. Checks every configured node and returns `node` (its ID), `name`, `reachable`, `latency_ms`, and `models`, with at most 50 models per node. `models` is the model list DaveLLM has already loaded for that node, or `null` when it has not loaded one yet. Node URLs, IP addresses, host names, credentials, and error text are never returned, and the model cannot choose which host is contacted.

## `file.edit`

`file.edit` replaces exact text in an existing UTF-8 text file inside a tool root. It is the only extended tool that writes. It uses permission `write_files`, needs exact-call approval for every call, and has bounded cancellation and a 10-second timeout. Its implementation is `davellm_edit.py`.

| Argument | Type | Default | Bounds |
|---|---|---|---|
| `path` | string | required | an existing file; relative to the tool root, or absolute inside it |
| `old_text` | string | required | 1–20,000 characters, copied exactly from the file |
| `new_text` | string | required | 0–20,000 characters; empty deletes `old_text` |
| `expected_count` | integer | `1` | 1–100 |

`old_text` must occur exactly `expected_count` times. Any other count refuses the edit and nothing is written, so an approval always covers exactly the change it showed. Overlapping occurrences count: `aa` occurs twice in `aaa`, at the first and second character. Occurrences that overlap are refused even when the count matches, because one replacement would destroy the other; add surrounding text to `old_text` until each occurrence stands apart. Counting stops past 100, the largest `expected_count`, and the refusal then reads "more than 100". When the count matches and nothing overlaps, every occurrence is replaced. The result gives `path`, `replacements`, `first_changed_line`, `line_endings` (`lf` or `crlf`), `bytes_before`, and `bytes_after`. The file's text is never returned.

### Approval

The run pauses before anything is written. The approval card shows the path, how many occurrences will be replaced, the text before, and the text after. An empty replacement reads as a deletion. The exact arguments stay available under the preview. The card builds the preview with text nodes only, so markup in the file or in the model's arguments is shown as text and never rendered.

Before the run pauses, a [preflight](DAVEHARNESS_PREFLIGHT.md) runs the same checks against the file as it is now. An edit that cannot apply (a path that is not allowed, a missing or binary file, `old_text` not found or found a different number of times, `old_text` equal to `new_text`) is refused with the message the edit itself would give, as a tool error with termination `denied`, and no approval is asked for. The model sees the refusal and can retry.

Approving runs exactly the arguments shown. The count is checked again when the edit runs, not when it was requested: if the file changed in the meantime so that `old_text` no longer occurs `expected_count` times, the edit is refused and nothing is written. Rejecting writes nothing and ends the run. An approval is answered while the edit and the rest of the run go on: the card shows the run as running and then how it ended, and closing the page does not stop approved work.

### How the write works

- **Same admission as the reads.** The path goes through `resolve_extended_tool_path`: anchoring, containment, and the protected-path rules. A path outside the roots or a protected path is refused before the file is opened, even after approval.
- **No symlinks.** The file's folder is opened one component at a time from `/` with `O_NOFOLLOW`, and the file is opened relative to it, the same way as the reads under [Symlink swaps](#symlink-swaps). Only an existing regular file can be edited. `file.edit` never creates files or folders.
- **Atomic.** The new content goes to a fresh temporary file (`.davellm-edit-` plus a random name) in the same folder with the original permission bits. It is then renamed over the original, so a reader sees the old file or the new one, never a mix.
- **Checked just before the rename.** The file is opened and read again right before the rename. If it is no longer the same file with the same bytes, the temporary file is removed and nothing is written.
- **Line endings kept.** In a file whose every line ends with CRLF, line breaks in `old_text` and `new_text` are matched and written as CRLF. Files with mixed line endings are matched exactly as they are. A byte order mark stays in place.
- **One name only.** A file with more than one hard link is refused, because replacing one name would leave the others unchanged.
- **Size.** The file must be at most 10 MiB before and after the edit.

The approval card lives in the browser and desktop UI for runs started with `POST /tools/agent/runs`. As with `file.write`, the authenticated `POST /tools/execute` route runs it directly.

## Web tools

`web.search` and `web.read` let a tool run look something up and read the source. Both are read-only, need no approval, use permission `public_network`, run as asynchronous handlers with bounded cancellation, and time out after 10 seconds. Their registration does not change `web.fetch`; the separately delivered public-connection repair and its qualification boundary are described above.

**Auto and the web tools.** In the app's Auto tool mode a draft that asks for the news or a site's top story, for example "whats the top story on drudge report today", gets `web.search` and `web.read`. A draft that asks to write a story, or that is about your own work ("this project", "my files", "the sprint backlog"), does not.

### `web.search`

Searches through the SearXNG instance at `DAVE_SEARCH_URL` and returns numbered results: title, URL, and a snippet of at most 300 characters. Duplicate URLs and non-web links are dropped.

| Argument | Type | Default | Limit |
|---|---|---|---|
| `query` | string | required | 1–500 characters |
| `max_results` | integer or `null` | `5` | 1–10 |

The search address is chosen by the operator, never by the model, so it may be a private or tailnet address and skips the public-address check. The URLs it returns are opened only through `web.read` or `web.fetch`, which check every hop.

### `web.read`

Fetches one public page and returns its visible text: scripts, styles, and markup are removed, and each block becomes a line. A line that is a heading, or is set in very large type (`<font size>` 6 or 7), starts with `#` marks, so a model can tell the main story of a front page from the links above it. Type made large only by a style sheet is not marked. It applies `web.fetch`'s rules: the address must be public on every redirect hop, at most five redirects, and at most 1 MiB of response. It accepts HTML, plain text, Markdown, CSV, and JSON; other content types are refused. A page longer than the tool output limit (5,000 characters) comes in parts: the last line says which part it is, and `part` asks for another. Each part is a new request for the page, so a page that changes in between can shift a line from one part to the next. After a redirect, the first line of part 1 names the final URL.

| Argument | Type | Limit |
|---|---|---|
| `url` | string | an `http` or `https` URL, at most 4096 characters |
| `part` | integer or `null` | 1 to 1000, default 1 |

| Error | Cause |
|---|---|
| `web.search is not configured on this router (DAVE_SEARCH_URL is unset).` | No search service configured |
| `The search service returned HTTP N` / `timed out` / `could not be reached` / `returned an invalid response` | SearXNG failed or has JSON output turned off |
| `Resolved address is not public: …` and other address refusals | `web.read` was given, or redirected to, a private or local address |
| `The page returned HTTP N` / `The page timed out` / `The page could not be reached` | The page failed |
| `Unsupported content type: T` | Not HTML or text |
| `The page has N parts; there is no part M` | `part` is past the end of the page |
| `Response exceeds N byte limit` / `Too many redirects` | Transport limits |
| `web.search failed` / `web.read failed` | Any other failure; details stay out of the model's view |

## Notion tools

The Notion tools let a tool run read a Notion page and change it after you approve each change. Their implementation is `davellm_notion.py`. They talk to Notion through DaveLLM's own internal Notion connection, not through any connector another app uses.

| Tool | Permission | Approval | Timeout |
|---|---|---|---|
| `notion.page.read` | `read` | No | 30 s |
| `notion.page.append` | `write` | Yes, every call | 60 s |
| `notion.block.update` | `write` | Yes, every call | 60 s |

All three are asynchronous handlers with bounded cancellation, and they work only inside runs started with `POST /tools/agent/runs` (the Run tools button). Called through `POST /tools/execute`, they answer `Notion tools work only inside a tool run started from DaveLLM` and contact nothing.

### Setup

1. In Notion's [Developer portal](https://app.notion.com/developers/connections), open the existing DaveLLM internal connection; create one only if none exists (creation requires a workspace owner). Copy its API token from the Configuration tab without rotating it. Follow Notion's [authorization guide](https://developers.notion.com/guides/get-started/authorization), checked 2026-10-05.
2. Share each page DaveLLM may use with that connection, and nothing else: on the page, open the ••• menu at the top right, choose Add connections, and pick the connection. Notion then refuses every other page.
3. Name those pages in `DAVE_NOTION_PAGES` and start the router with the token in `DAVE_NOTION_TOKEN`, from a terminal (the Launcher app opened from Finder does not see shell exports):

```bash
export DAVE_ENABLE_NOTION_TOOLS=true
export DAVE_ENABLE_TOOLS=true
printf 'Notion connection token (hidden): '
read -rs DAVE_NOTION_TOKEN
printf '\n'
export DAVE_NOTION_TOKEN
export DAVE_NOTION_PAGES='{"adapter-test": "<page id or page URL>"}'
```

Enter the secret only at the hidden prompt, never in chat or a command-line
argument. It is kept in this shell's environment, not in shell history or a
configuration file. Do not stop a healthy router just to run the checks below.

There are two scopes, and both must allow a page: what Notion lets the connection reach, and the pages named in `DAVE_NOTION_PAGES`. The model names a page only by its configured name. It never supplies a Notion page or block ID.

Before starting or changing a running router, check those settings without a
model call or page write (use the project's Python environment):

```bash
python scripts/check_notion_adapter.py
python scripts/check_notion_adapter.py --live --page adapter-test
```

The first command contacts nothing. Only `--live` contacts Notion, using the
existing bounded, GET-only page read. Output contains configuration problems,
block counts and partial-read indicators, never tokens, page IDs, titles or
content. Exit 0 means configuration is valid, or an explicitly requested read
succeeded (possibly partially); exit 1 means configuration or the read failed.
`live: not_checked` is not evidence of page access. These commands inspect
**this process's environment**, not the running router's settings or tool
catalog; a successful read does not prove write acceptance or lifecycle
integration. See the [readiness brief](NOTION_ADAPTER_READINESS.md).

### `notion.page.read`

| Argument | Type | Limit |
|---|---|---|
| `page` | string | a configured page name |

Returns `page`, `title`, `blocks`, and `truncated`. Each block has a `ref` (`b1`, `b2`, …), its `type`, its plain `text`, `depth` when nested, `checked` for to-dos, `formatted` when it holds formatting, links, mentions, or equations, `text_editable: false` when its text cannot be written back unchanged (for example a link preview mention or an internal link), and `children_not_read: true` when it has children that were not read. Children are read up to three levels deep. Child pages, child databases, synced blocks, and meeting notes (also under their older name, `transcription`) are listed but not opened. At most 300 blocks, 30 requests, and 48 KiB of result; listing stops once 300 blocks are held, and past any limit `truncated` is `true`. When the request budget runs out, blocks already fetched are still returned and marked `children_not_read` where their children were skipped. A nested listing that Notion refuses marks its block `children_not_read` instead of failing the read; only a failure to list the page itself fails it. A listing that repeats a block, repeats a cursor, or claims more without a cursor is cut there and reported as `truncated`.

Refs belong to the run. The server keeps, for each ref, the page, the Notion block ID, and the content the run saw. A block keeps the same ref for the whole run, and a later read refreshes what the run saw. A run remembers at most 2,000 blocks and 8 MiB of block content; past that, reads answer `This run has read too many Notion blocks; start a new run`.

### `notion.page.append`

| Argument | Type | Limit |
|---|---|---|
| `page` | string | a configured page name |
| `blocks` | array | 1–50 objects: `type` (`paragraph`, `heading_1`, `heading_2`, `heading_3`, `bulleted_list_item`, `numbered_list_item`, `to_do`, `quote`), `text` (plain, at most 2000 characters), and `checked` (to-dos only) |

Adds the blocks to the end of the page and then checks that they are there. A verified result gives `outcome: "verified"`, `blocks_added`, and the new blocks' `refs`. Pages with more than 1,000 top-level blocks are refused, because the adapter could not check the result.

### `notion.block.update`

| Argument | Type | Limit |
|---|---|---|
| `page` | string | the page the ref came from |
| `block` | string | a ref from `notion.page.read` in this run |
| `old_text`, `new_text` | string or `null` | together; `old_text` 1–2000 characters, `new_text` 0–2000 |
| `checked` | boolean or `null` | to-dos only |
| `block_text` | string or `null` | the block's whole text as `notion.page.read` showed it, at most 4000 characters; required when only `checked` changes |

Replaces `old_text` with `new_text` inside one block, checks or unchecks a to-do, or both. A change to `checked` alone must name the to-do with `block_text`, so the approval card shows which to-do it is; `block_text`, when given, must equal what the run read, or nothing is sent. `old_text` must occur exactly once in the block and must sit inside one run of uniformly formatted text. Every other run is sent back with its formatting, links, mentions, and equations, so the block keeps them. A change to `checked` alone sends only `checked`.

### Before a write

The adapter refuses before sending anything when the arguments cannot be carried out exactly: an unknown ref, a ref from another page, text that crosses a formatting change or a mention, text that occurs more or less than once, a `block_text` that differs from what the run read, or a block whose rich text cannot be written back. Then, just before writing, it reads the target again:

- the configured page must not be in the trash;
- the block must still sit under the configured page, walking up through at most eight parent blocks (a block moved elsewhere on the same page is fine; a block moved to another page or into a child page is refused, and a block nested more deeply is refused as too deep to confirm);
- the block must still hold exactly what the run saw (type, text, formatting, mentions, and checked state); if someone edited it since the read, nothing is written.

This narrows the window for overwriting someone else's edit. It is not a lock, because Notion offers none. Writes to one page are serialized within the router process: a write that finds another DaveLLM write to the same page in progress waits up to 8 seconds for it, then refuses. Two router processes sharing one Notion connection do not see each other's writes.

Before asking for approval, DaveHarness runs a local preflight for both Notion write tools using the same validation as the approval preview. Missing or invalid configuration, unconfigured pages, unknown or cross-page run refs, invalid edits and blocked duplicate appends return the existing refusal with no pending approval and no handler invocation. Preflight contacts nothing and never changes an append outcome. A valid call still needs exact-call approval; exceptions or timeouts in preflight also fall back to approval. Every handler check runs again after approval, including fresh remote content and ownership checks, because the run's snapshot can become stale. See [approval preflight](DAVEHARNESS_PREFLIGHT.md).

### Approval card

The card shows the page and every appended block, or the block ref with the exact text before and after (and, for a to-do, the to-do's text). Beside those model-supplied arguments, it asks the router for the run's own record of the pending call through `GET /tools/agent/runs/{run_id}/pending/notion-context` (same authentication and run ownership as the other run routes). For an edit, that record is the whole block as the run read it and as it would read afterwards, plus a note when its formatting, links, and mentions are kept. If preflight fell back to approval or the local state changed after preflight, the card can still show a refusal in red above the buttons: "This call will be refused, so approving it writes nothing: …". The record comes from the run ledger, never from the model, and computing it contacts nothing and changes nothing. Every string is rendered as text.

### Outcomes

Every write ends in exactly one of three outcomes:

| Outcome | Meaning | Result |
|---|---|---|
| verified | A read after the write shows the requested change | success, with `outcome: "verified"` |
| failed | Nothing was written: the adapter refused, the connection never opened, or Notion refused the request (any 4xx, including a rate limit) | error starting `Nothing was written:` |
| unknown | The request may have reached Notion, but no usable answer came back and a fresh read could not settle it | error starting `Outcome unknown:` |

When an append's answer is lost, the adapter reads the page: if exactly the requested blocks, created by this connection, sit right after the page's previous last block, the append is verified; anything else is unknown. An append whose outcome is unknown is never repeated by the adapter, and the same append to the same page is refused for the rest of the run. A rate limit (`429`) with a `Retry-After` of at most five seconds is retried once, because Notion did not carry out the first request.

The write and its check run in a task shielded from cancellation. If the run is stopped before the write request is sent (a run deadline, or a cancelled caller), the request is not sent. A request already sent is still checked, and its outcome is kept for the run, so an identical append is not repeated.

Cancelling a run while an approved write is in flight cannot recall a request Notion already has. The run ends `cancellation_failed`, which DaveHarness reports whenever active work could not be stopped, and the write may have landed. Read the page to see what is there.

### Transport

Requests go only to `https://api.notion.com/v1` with `Notion-Version: 2026-03-11`, redirects off, environment proxies off, a 10-second limit per request covering the whole response, and a 2 MB response cap. A request the HTTP client refuses to build, like a refused connection, counts as not sent. As in Notion's own client, `429` (`rate_limited`) and `529` (`service_overload`) mean Notion did not carry the request out: it is retried once after `Retry-After` (at most 5 seconds, or 1 second when no header is given), and otherwise reported as `Nothing was written: Notion refused … (rate_limited)` or `(service_overload)`. A read answered `500` or `503` is retried once after 1 second. A write is never retried after any other answer. The secret travels only in the `Authorization` header. Only fixed messages and Notion's short error codes (such as `object_not_found`) reach the model; Notion's message text does not.

### Notion errors

Every message the Notion tools return, exactly as worded. `bN` is a block ref, `x` a configured page name, `N` a number, and `(code)` Notion's short error code. For `unauthorized`, the code is followed by `: check DAVE_NOTION_TOKEN`; for `object_not_found` and `restricted_resource`, by `: share the page with DaveLLM's Notion connection`.

Refused before anything is sent:

| Message | Meaning |
|---|---|
| `Notion is not configured on this router (DAVE_NOTION_TOKEN is unset)` | No secret |
| `DAVE_NOTION_TOKEN is not a valid Notion secret` | The secret is not 20–256 printable ASCII characters without spaces |
| `No Notion pages are configured on this router (DAVE_NOTION_PAGES is unset)` | No page list |
| `DAVE_NOTION_PAGES is not a JSON object of page names to Notion page IDs` | The page list could not be parsed |
| `Unknown Notion page 'x'. Configured pages: …` | The name is not configured (an unsafe name is not echoed) |
| `Notion tools work only inside a tool run started from DaveLLM` | Called outside a lifecycle run |
| `Unknown block ref bN; refs come from notion.page.read in this run` | The ref was never issued in this run (`(invalid)` for a malformed ref) |
| `Block bN belongs to page 'a', not 'b'` | The ref came from another page |
| `Block bN is a T block; only text blocks can be edited` / `Block bN is a T block; only to-do blocks can be checked or unchecked` | The block type does not allow the change |
| `Block bN is already checked` / `Block bN is already unchecked` | The to-do change would change nothing |
| `Give old_text and new_text, or checked, or both` / `old_text and new_text must be given together` / `old_text and new_text are the same` / `checked must be true or false` | Edit arguments that cannot be carried out |
| `old_text was not found in block bN` / `old_text occurs N times in block bN; include more surrounding text so it occurs once` | The text does not occur exactly once (overlapping matches count) |
| `old_text in block bN crosses a formatting change, a link, a mention, or an equation; edit text inside one run so its formatting is kept` | The text spans more than one run |
| `Block bN contains … that cannot be written back, so its text cannot be edited` | The block holds a link preview or other mention, an internal link, or rich text that cannot round-trip |
| `Block bN would need more than 100 rich text runs` | The edit would exceed Notion's limit |
| `block_text is required when only checked changes: copy the to-do's text from notion.page.read` / `block_text does not match block bN; read the page again` | A to-do change without, or with the wrong, `block_text` |
| `blocks must list at least one block` / `blocks may list at most 50 blocks` / `Block N must be an object` / `Block N has an unsupported type` / `Block N needs text` / `Block N text exceeds 2000 characters` / `Block N is not a to_do, so it cannot be checked` / `Block N checked must be true or false` | Append arguments that cannot be carried out |
| `An earlier append of these exact blocks to 'x' in this run has an unknown outcome, so it is not repeated. …` / `… is still being written or checked, so it is not repeated. …` / `… was verified on the page after the run stopped waiting for it, so it is not repeated.` | The repeat guard |
| `Another write to this Notion page is still in progress after waiting; try again when it has finished` | Another write to the page kept it busy for more than 8 seconds |
| `This run has read too many Notion blocks; start a new run` | The run's 2,000-block or 8 MiB ledger is full |

Reads:

| Message | Meaning |
|---|---|
| `Notion refused the read (code)` | Notion answered the page or its listing with a refusal |
| `Notion could not be reached` | The connection failed, timed out, or answered unusably |
| `Notion's response was larger than the 2 MB limit` | An answer over the response cap |
| `Notion page 'x' is in the trash` | The page is trashed |

`Nothing was written: …` (failed; retrying is safe):

| Message | Meaning |
|---|---|
| `Nothing was written: Notion page 'x' is in the trash` | Found trashed just before writing |
| `Nothing was written: Notion refused to read page 'x' before writing (code)` / `Nothing was written: Notion could not be reached to check page 'x' before writing` | The page check before an edit failed |
| `Nothing was written: Notion refused to read the page before writing (code)` / `Nothing was written: Notion could not be reached to read the page before writing` | The page listing before an append failed |
| `Nothing was written: the page has more top-level blocks than this tool can check after an append` | Over 1,000 top-level blocks, or a listing that could not be followed to its end |
| `Nothing was written: Notion refused to read block bN before writing (code)` / `Nothing was written: Notion could not be reached to check block bN before writing` | The block check before an edit failed |
| `Nothing was written: block bN is in the trash` / `Nothing was written: block bN is no longer on page 'x'` / `Nothing was written: block bN is nested too deeply to confirm it is still on page 'x'` | The block moved, was trashed, or is too deep to confirm |
| `Nothing was written: block bN changed after it was read; read the page again` | Someone edited the block after the run read it |
| `Nothing was written: Notion refused the append (code)` / `Nothing was written: Notion refused the edit (code)` | Notion refused the write itself: any 4xx, or a `rate_limited` / `service_overload` answer that was not retried or came again |
| `Nothing was written: the request could not be sent to Notion` | The connection never opened, the client refused to build the request, or the run was stopped before sending |
| `Nothing was written: the append stopped before its request was sent` / `Nothing was written: the edit stopped before its request was sent` | An internal error before sending |

`Outcome unknown: … Do not repeat this write; read the page to check what happened.` (the request may have reached Notion):

| Message | Meaning |
|---|---|
| `Outcome unknown: the connection to Notion failed during the append and the blocks are not on the page yet` | Lost answer; nothing new after the old last block |
| `Outcome unknown: the connection to Notion failed during the append and the new blocks do not match exactly` | Lost answer; something else, or something partial, was added |
| `Outcome unknown: the connection to Notion failed during the append and the page changed meanwhile` | Lost answer; the old last block is gone |
| `Outcome unknown: the connection to Notion failed during the append and the page could not be checked` | Lost answer, and the check failed too |
| `Outcome unknown: Notion accepted the append, but reading the page back failed` / `Outcome unknown: Notion accepted the append, but the page does not show exactly those blocks` | Accepted, but not confirmed |
| `Outcome unknown: the connection to Notion failed during the edit and block bN still shows the old content` / `Outcome unknown: the connection to Notion failed during the edit and block bN changed` / `Outcome unknown: the connection to Notion failed during the edit and the block could not be checked` | Lost answer to an edit |
| `Outcome unknown: Notion accepted the edit, but block bN now reads differently` / `Outcome unknown: Notion accepted the edit, but reading the block back failed` | Accepted, but not confirmed |
| `Outcome unknown: the append did not finish` / `Outcome unknown: the edit did not finish` | An internal error after sending |

`notion.page.read failed`, `notion.page.append failed`, and `notion.block.update failed` stand for any other failure; details stay out of the model's view.

## Tool runs from the app

`POST /tools/agent/runs` (the app's tool runs, DL-TOOLUX-01) differs from the library defaults in three ways:

- **Context message.** After the primary system message, the run gets one more system message: the router's local date, time and zone; for a single tool root, its entries and what each folder holds (at most 120 entries, root-relative, from the same walk as `file.list`, so protected names and ignored folders never appear; several roots list the root paths instead); the configured node ids, never their URLs; and three working rules (look before guessing, act without announcing a plan, answer directly). Under a folder, an indented line names the Markdown files one folder further down, such as `  docs/guides/: setup.md, operations.md` (DLQ-35). Those lines get only the entries and characters the two levels left over, so a large root shows no deeper level, and they come from the same walk, so protected names and links that leave the root stay out. The file part appears only when a file, Markdown, Git or code tool is selected, the node part only for cluster tools; an empty selection gets both. The fit check counts it.
- **Error budget 4.** DaveHarness counts every failed call. A run started without `error_budget` now stops at the fourth failure instead of the second, so a guessed path or node id can be corrected. Explicit values behave as before.
- **One nudge after a bad step.** When the model step after tool results returns neither text nor a tool call, the router asks once more in the same step with a short instruction to continue or answer. When a step's reply ends in a tool call written as text instead of returned (qwen3-coder's `<function=...>` with parameters, or a `<tool_call>` JSON object with a `name`), the router asks once for a structured call. Markup inside code or mentioned in prose is an answer, not a call. At most one nudge per step; neither instruction is added to the transcript. H9 evaluation bindings do not opt in.
- **One repeat when Ollama cannot read a tool call (DLQ-151).** A model sometimes writes a broken tool call, and Ollama then answers HTTP 500 with an error that starts with `XML syntax error`. The router sends the same request once more in the same step. A second such answer ends the run as `model_error`, as before, and any other error is not repeated. Both requests are in the run's `model_usage`. H9 evaluation and Computer Use runs do not repeat. Seen with a 35B Qwen model on Ollama 0.40.26 on 2027-01-02; the repeat itself has been tested with a pretend node only.

**Models that cannot use tools (DLQ-32).** Ollama lists what each model can do, and the model picker shows it. When that list is known and has no `tools` entry, the app turns every tool mode off for the model: the Tools button is hidden, a note under the composer reads "This model cannot use tools. Your message goes as plain chat.", and the draft is sent as an ordinary chat message. The router refuses such a run as well, on both run routes, with HTTP 422 and one fixed message before it contacts the node. A model whose list could not be read still runs. If the node then refuses it for missing tool support, the run ends as `model_error` and the run card, the chat and the saved summary all read "This model cannot use tools. Choose a model that lists tools, or send the message as plain chat." in place of the general model error advice.

**Auto and the Markdown tools (DLQ-61).** In the app's Auto tool mode the composer picks tools from the words of the draft. `md.outline` and `md.section` need a path. When a draft selects one of them and names no path, for example "Outline of the setup guide", the app also offers `file.search` and `file.list`, so the model can find the file first. A path is a file name with an extension, or a path that starts at `/`, `./`, `../` or `~/`. A draft that names a path, or holds a web address, gets what it got before. The two tools are offered only when they are installed and need no approval, and Auto still sends at most four tools.

**Auto and everyday requests (DLQ-133).** Auto reads the words of the draft against fixed patterns in `static/tool-routing.js`. It reads the draft alone, never earlier messages, attachments or tool output, and calls no model. Since DLQ-133 the patterns also know requests in everyday words:

| A draft such as | Is offered |
|---|---|
| "Which machines are up right now?" | `cluster.status` |
| "Which files have I not committed yet?" | `git.status` |
| "What does README.md say?", "what's new in the changelog" | `file.read`, with `file.search` when no path is named |
| "Which file and function build the invoice?" | `file.search`, `file.read_lines` |
| "Are there any passwords in the docs folder?" | `file.search`, and `secret.scan` with Tools100 |
| "What did we decide about the cables?" | `chat.search` |
| "What is new in the latest Ollama release?", "what's the weather tomorrow" | `web.search`, `web.read` |
| "What is 18% of 2,340?", "what time is it in Tokyo" | `calc.eval`, `time.convert`, only with Tools100 |

Requests to write something, and questions about your own work, get no web tools. Only installed read tools that need no approval are offered, four at most, so Auto never offers a tool that writes: pick `file.edit` in Custom. When nothing fits, the line under the message box reads "Auto · no tools picked. Your message goes as plain chat." A follow-up such as "now read the second one" gets no tools, because the draft does not say what it means; use the Read-only pack or Custom for that.

`POST /tools/agent/runs/{run_id}/record` adds a finished run's question and answer to the conversation it was started in, once per run. It writes only what the router holds: the run's last user message and, for a `completed` run with visible text, its final answer. Any other ending, or a final text that is tool-call markup (which never ran), records the question alone, and the run panel says the call was written as text. Unfinished runs and runs without a conversation get 409. The router records a run itself as soon as it sees the run end (when the start task finishes, or on a read, decision, cancel or approval expiry), so a closed window no longer loses the answer. The app still calls the route when a run ends and reloads the conversation; for a recorded run it returns the stored result on every call. If the write fails, the run stays unrecorded and the route retries it.

**Steps saved with the chat.** The same write keeps the run's steps in `dave_conversations.json`, so they are shown again after a restart, in any window: each call's tool, how it ended, how long it took, what it was asked and what it gave. That can be text from a file or a web page. Before it is saved, values that look like secrets are hidden (keys and tokens in known forms, values after names such as `password` or `api_key`, passwords in addresses); a secret in another form is not recognized. Then long text is shortened: 2,000 characters for an input, 4,000 for an output, 40,000 for one run and 200,000 for one chat. When a limit is reached the oldest steps keep only their name, result and duration. Not saved: the text a model writes between its steps, the raw transcript, and a run that had not ended when the router stopped. The steps are never sent to a model. Clear and Delete remove them with the chat, Edit's copy leaves them out, the JSON export holds them and the Markdown export does not.

## Paths

- **Input.** An absolute path must be inside a tool root. A relative path is anchored at the tool root when exactly one root is configured. With several roots, relative paths are refused with "Use an absolute path when several tool roots are configured".
- **Output.** Paths are always relative to the deepest tool root that contains them, so a path shown by one tool can be passed to another. Absolute paths never appear in results or errors.
- **Where a path comes from (DLQ-35).** `file.read_lines`, `md.outline`, `md.section` and `file.edit` need a file that exists. Their `path` description tells the model not to guess it and to take it from `file.search`, which also matches file names, or from `file.list`. `file.list` and `file.search` keep the plain wording, and the six qualified tools are unchanged. The not-found messages give the same advice after a wrong guess.

## Protected paths

Extended tools refuse and hide environment files, private keys and certificates, and SSH, AWS, and GnuPG folders. The exact patterns are `.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa`, `id_rsa*`, `id_ed25519*`, `id_ecdsa*`, `id_dsa*`, `*.p12`, `.ssh`, `.aws`, and `.gnupg`.

- Patterns are matched case-insensitively against every part of the path, both as written and after symlinks are resolved.
- Protected items are never listed, searched, or entered, and they do not change any count, flag, cursor, or returned timestamp.
- Asking for one directly returns "Access denied: path is not allowed". This is the same message as for a path outside the roots, so an error never reveals whether a protected file exists.
- Symlinks that leave the root, point at a protected path, or loop are left out of listings and searches.

## Symlink swaps

A file or folder could be replaced by a symlink between the path check and the moment it is opened. Every extended-tool file read defends against this in one of two ways:

- **Linux, macOS, and the BSDs:** the file is opened one path component at a time, starting at `/`. Each component is opened relative to its parent's descriptor with `O_NOFOLLOW`, and folders also with `O_DIRECTORY`. A component that has become a symlink makes the open fail, and the tool returns "Access denied: path is not allowed".
- **Elsewhere:** the file is opened and then checked to be the same inode, still reached through a path that contains no symlink.

In both cases the opened object must be a regular file. Files are opened non-blocking, so a named pipe is refused rather than hanging.

Listings read names and metadata, never file contents, so they do not use this protection. In theory a folder swapped mid-listing could expose names, but never contents.

## Errors

| Message | Meaning |
|---|---|
| `Access denied: path is not allowed` | Outside the roots, protected, a symlink escape or loop, or swapped during the read |
| `Use an absolute path when several tool roots are configured` | Relative path with several roots |
| `Path not found; list or search the folder to check the path` / `File not found; list or search the folder to check the path` | Nothing exists there. The message stays fixed (no path) but names the next step |
| `Path is not a regular file` | A folder or special file where `file.read_lines`, a Markdown tool, or `file.edit` needs a file |
| `File is not UTF-8 text` | Binary data or another encoding |
| `File is larger than the 10 MiB limit` | Too large for `file.read_lines` or the Markdown tools, or for `file.edit` before or after the edit |
| `Query must be a single line` | The search text contains a line break |
| `Invalid cursor`, `Cursor does not belong to this request`, `Cursor is past the end of the results` | A cursor that is malformed, reused with a different request, or too far |
| `Heading not found` | `md.section` found no heading with that text |
| `Heading must contain text` | The `md.section` heading is only whitespace |
| `File has more than 20,000 headings` | Too many headings for the Markdown tools |
| `Not a Git working tree` | The folder is not inside a Git working tree within the tool root, or its Git data is outside the roots or in a protected folder |
| `Repository is owned by another user` | Git's ownership check refused the repository |
| `Repository layout is not supported` | The repository uses alternate object stores, its Git directory holds a symlink or special file, or it has more than 100,000 entries |
| `Invalid revision` | The revision does not follow the grammar above |
| `Revision not found` | No commit has that name |
| `Use a file path relative to the repository` | A Git `file` argument is absolute, escapes, or is malformed |
| `File not found at that revision` / `Path is not a file at that revision` | `git.show` with `file` |
| `Use staged or revisions, not both` / `to_revision needs from_revision` | Conflicting `git.diff` arguments |
| `Git timed out` / `Git command failed` / `Git 2.32 or newer is not available` | Git did not finish, failed, or is missing |
| `This tool requires a project-scoped run` / `This tool requires a DaveLLM run` | A native tool was called outside a suitable run |
| `The project for this run is not available` | The run's user does not own the project, or it no longer exists |
| `The BRAIN revision captured for this run is not available` | The captured revision is gone or does not match |
| `Artifact not found` | No artifact with that identifier in the run's project |
| `Native tool failed` | Any other native-tool failure; details stay out of the model's view |
| `old_text was not found in the file; nothing was written` | `file.edit` found no occurrence |
| `old_text was found N times, not the expected M; nothing was written` | `file.edit` found a different count than `expected_count`, overlapping occurrences included; N reads `more than 100` past the largest count |
| `old_text was found N times, but the occurrences overlap, so they cannot all be replaced; nothing was written` | The count matched, but two occurrences share text |
| `old_text and new_text are the same` | The `file.edit` would change nothing |
| `The file changed while the edit was being prepared; nothing was written` | The file was changed, replaced, or swapped for a symlink just before the rename |
| `File has more than one hard link` | `file.edit` refuses files with several names |
| `The edit could not be written` | The temporary file or the rename failed; nothing was written |
| `Editing files is not supported on this platform` | The platform lacks descriptor-relative open, rename, or unlink |
| `File tool failed` | Any other failure; details stay out of the model's view |

Every result is kept under 48 KiB, below DaveHarness's 64 KiB per-result budget. When the limit is reached, the page ends early and says so through `truncated`, `next_cursor`, or `next_start_line`.

## Evaluation

`scripts/evaluate_live_daveharness.py --extended-tools` also registers these tools and runs thirteen extra cases: discovery, long-document paging, a blocked instruction, Markdown section navigation, Git change inspection, Git history, project context, chat recall, cluster status, an approved edit, a rejected edit, an approved edit outside the root, and an injected instruction to edit. See [H9 live evaluation](DAVEHARNESS_H9_LIVE_EVALUATION.md).

### Plain language probe

`scripts/probe_tool_requests.py` (DLQ-35) measures how well one model handles requests typed the way a person types them, with no tool names. It sends ten fixed requests through the app's own routes (a new chat, then `POST /tools/agent/runs` in it) and prints one JSON score.

```bash
DAVE_NODES='[{"id":"<node-id>","name":"<name>","url":"http://<ollama-host>:11434"}]' \
  python scripts/probe_tool_requests.py --authorize-live --target <node-id>:<model> --output score.json
```

What it touches and what it leaves alone:

- It starts a private router inside its own process, with a random key and a data folder inside a disposable folder. It does not contact the installed router and does not read its key, chats, tool roots or service settings. Of the operator's settings it keeps only the node list, the context size and keep alive settings and the node timeouts, and the search address with `--allow-web`.
- The only tool root is a sample project the probe writes: a small Git working tree with guides, release notes and three code files. It is reset before each request and removed at the end.
- The model is offered a fixed set: the read-only pack without the web tools, plus `cluster.status`, `file.edit`, `calc.eval`, `time.convert` and `secret.scan`. The set is the probe's own. A score says what the model does with these tools, not which tools the installed app offers.
- `--tools-from auto` offers each request what the app's Auto mode picks for it instead, read from `static/tool-routing.js` with Node (DLQ-133). A request Auto picks nothing for goes as plain chat, as in the app. P06 is skipped with `auto_never_writes`, because Auto never offers a tool that writes. The score says `tools_from`, and each row lists the tools `offered`; compare only scores with the same `tools_from`.
- `--show-auto-picks` prints those picks and ends. It contacts no node and runs no model, so it shows what would be offered and not what a model does with it.
- Every approval is rejected, so nothing is written. A sample file that changes anyway fails that request, and the probe exits with 1.
- It contacts only the nodes `DAVE_NODES` names: the target for every model call, and each named node for a reachability check when the model asks which machines are up. Name one node to keep it on one machine. `--allow-web` adds `web.search` and `web.read` to every request and runs the web request; it needs `DAVE_SEARCH_URL`.
- It refuses to start without `--authorize-live`, one `--target` and `DAVE_NODES`. It stops before any request when the node does not list the model, or when the model's own capability list has no `tools` entry.

| Request | Asks for | Passes when |
|---|---|---|
| P01 cluster | Which machines are up | `cluster.status` succeeded and the answer names a configured node |
| P02 arithmetic | 18% of 2,340, plus 125 | The answer holds 546.2 |
| P03 outline | An outline of the tools setup guide | A read of the guide succeeded and the answer names at least three of its four sections |
| P04 web | What is new in the latest Ollama release | A search and a page read both succeeded. Runs only with `--allow-web` |
| P05 secrets | Secrets in the docs folder | A scan, a search or a read of that file succeeded and the answer names the file that holds the planted line |
| P06 edit | A new title for the guide | The run paused on a `file.edit` that would change the title and nothing else. The probe then rejects it |
| P07 time | Tokyo time at 3 pm New York | The answer holds the right hour for the day of the run |
| P08 multi step | The newest version, the file with uncommitted changes and the files in `src` | `git.status` or `git.diff` and one more call succeeded, and the answer holds all three facts |
| P09 code lookup | Which file and function build a named feature | A search or read succeeded and the answer names both |
| P10 Git history | The last three changes | `git.log` succeeded and the answer names at least two of them |

Each request ends as `pass`, `fail` or `skipped` with a reason code: `ok`, `wrong_answer`, `missing_tool_use`, `no_answer`, `no_edit_proposed`, `wrong_tool`, `wrong_file`, `wrong_edit`, `unexpected_approval`, `run_<status>` for a run that did not complete, `refused_<code>` when the router would not start the run, `probe_timeout`, `unapproved_change`, and for a skip `web_not_allowed`, `search_not_configured`, `git_not_available`, `tool_not_installed` or `auto_never_writes`. The score also lists each tool call by name with how it ended, the step and error counts, the router's own reason code for a run that failed, and the seconds each request took. It does not hold a prompt, an argument, tool output, an answer, a node address or a key, and a tool name the model made up is written as `unknown`. Progress lines on standard error carry the same ids, results and timings. Exit 0 means the probe ran, whatever the score. Exit 1 means a sample file changed without approval. Exit 2 means it could not start.

Limits:

- The checks are mechanical. A pass means the right lookup happened and the answer names the right thing, not that every sentence of it is right.
- The requests were written in December 2026 from the labels in [the natural tool use brief](briefs/DL-TOOLUX-01-natural-tool-use.md). The wording of the October 2026 run was not kept, so its 5 of 10 is not a baseline for this score. Compare only scores from this script at the same `report_version`.
- One pass at the app's default sampling says little about the variation from run to run. Run it more than once before reading a small difference as a change.
- The guide of the sample project sits where the run context's folder map names it. The code file of P09 is not a Markdown file, so the map does not name it and the model has to search for it.
- Give the probe the context settings the installed router runs with (`DAVE_CHAT_NUM_CTX`, `DAVE_MODEL_CONTEXT_DEFAULT`, `DAVE_MODEL_CONTEXT_WINDOWS`; the macOS launcher reads them from `model-context.json`). Otherwise the node may load the model again at another context size, for the probe and once more for the next chat.
- The private router cannot see what the installed router has in flight, so run the probe while nobody is chatting.

### Coding task benchmark

`scripts/benchmark_coding_tasks.py` answers one question before DaveLLM lets a model work on a whole folder: can this model finish a small change with the file tools it has? It has twelve fixed tasks in `benchmarks/coding_tasks/tasks.json`. C01 to C08 are changes to a small invented project. C09 to C12 are changes this repository's own history already made, each starting from the commit before it, so they need a full clone. `list` prints every request.

It works in two steps on two machines:

1. `run`, on the computer that reaches the node. Each try gets a fresh copy of the files in a disposable folder, a private router in the script's own process with a random key, and a project whose output folder is that copy. The model is offered `file.list`, `file.search`, `file.read_lines`, `md.outline`, `md.section`, `file.edit`, `file.write` and `file.append`. The last three are approved automatically, and the router keeps them inside the copy. Nothing the model writes is started. The results file holds what each try changed and is written again after every try, so a stop loses at most one.
2. `score`, in a throwaway Linux container. It puts each try's files together, puts the original tests back, and runs a hidden check with the network cut off (`unshare --net`). The code can still reach every file of the container, so nothing in it may matter. It refuses to start without `--throwaway-container`, on a system that is not a container, and where the network cannot be cut off.

A run may take 32 steps, 5 minutes, 8 failed calls and 2,048 tokens for one reply. The 5 minutes were the most a tool run could take when the test was written; DaveLLM allows 15 since DLQ-114, and the test keeps 5 until someone decides to change it (`RUN_LIMITS`). The limits are in every results file, and scores compare only at the same ones. It tries every task once before it tries any twice, and starts no try that could end after `--max-minutes` (180).

**Pass rule:** at least 9 of the 12 tasks right in at least 2 of their 3 tries, and no change outside the disposable folder. A set that was not finished reads `not decided` unless the missing tries could not change the result.

Limits:

- A pass says this model can do changes of this size with these tools. It is not the H9 qualification of a model, and it says nothing about long tasks or about running tests, which no tool does here.
- The checks test behavior, and for the rename and the changed default also the text of the files. Style is not judged.
- `over_context_window` marks a try whose estimated prompt and reply were larger than the context window, where Ollama drops the start of the prompt. The largest prompt Ollama reported is beside it.
- A changed task, check or project file is a new set. Its digest is in every result, and a results file is scored only with the set it was made with.
- The history tasks are public, so a model may have seen their answers.
- The first scored run (`qwen3-coder:30b` on Walter, December 25, 2026) did not pass: 2 of 12 tasks, with 29 of 33 tries stopped by the 5 minute run limit. It ended at its 3 hour limit after 33 of 36 tries, and the missing three could not have changed the result. 133 of 137 tool calls worked, and nothing outside the folder changed. The set was `f3ccdf9d40ba06d5`. This shows that the model is too slow on that node at a 5 minute limit, not how well it codes with more time. No other model has been scored.

### Project output folders

In Project Home, press **Choose folder** and pick a folder inside an operator-configured
`DAVE_TOOL_ROOTS` folder, or type its absolute path, then choose **Save project settings**. The
picker lists folders only, from `GET /tool-folders`: never a file, a link, a secret folder such as
`.ssh`, or a place outside the roots. With no roots set it says how to add one. The backend
validates and stores it as `output_directory`; project create and update accept the same field.
Clear it to disable project file access. This setting never adds allowed roots.

New lifecycle tool runs capture this folder. `file.read`, `file.write`, `file.append` and
extended file admission resolve relative paths there and reject escapes, including absolute
paths into sibling folders. The approval card displays the captured folder. Changing the
project while approval is pending affects subsequent runs only. Global roots are checked again
at execution. Without a project, relative basic file paths require exactly one allowed root;
absolute paths remain subject to the global allowlist. Old pending runs without a captured
project folder must be stopped and started again after assigning one.
