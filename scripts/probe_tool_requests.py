"""Plain language tool probe (DLQ-35).

Sends ten fixed requests, worded the way a person would type them, to one model through
DaveLLM's own tool run route, and prints one JSON score with a pass, fail or skipped for each.

The probe starts a private router inside this process. Its only tool root is a small sample
project that the probe writes into a disposable folder, resets before each request and removes
afterwards. The private router gets its own random key and data folder, and none of the
operator's other DaveLLM settings: no key, no tool roots, no Notion or other service values. The
installed router, its chats and its folders are never touched. Every approval a run asks for is
rejected, so nothing is written, and a sample file that changes anyway fails the request and the
probe (exit code 1).

Nothing runs without --authorize-live and one --target NODE_ID:MODEL_ID that DAVE_NODES names.
The score holds request ids, results, reason codes, tool names, counts and timings. It never
holds a prompt, an argument, tool output, a model's answer, a node address or a key.

  DAVE_NODES='[{"id": "<node-id>", "name": "<name>", "url": "http://<ollama-host>:11434"}]' \\
      python scripts/probe_tool_requests.py --authorize-live --target <node-id>:<model>

The ten requests were written in December 2026 from the short labels kept in
docs/briefs/DL-TOOLUX-01-natural-tool-use.md. The wording of the October 2026 run was not kept, so
its 5 of 10 is not a baseline this score can be compared with. Compare a score only with another
score from this script at the same report_version.

Two ways to offer the tools (DLQ-133). By default every request gets one fixed set, so the score says
what the model does with these tools. With --tools-from auto each request gets what the app's Auto
tool mode picks for its words, read from static/tool-routing.js through Node, and a request Auto
picks nothing for goes as plain chat, as in the app. That score says what a person gets who leaves
the app on Auto. The report names the way in tools_from: never compare a score of one with the
other. --show-auto-picks prints the picks alone; it contacts nothing and needs no model.

The private router keeps the operator's node list, context size and node timeout settings, so
the node is asked the way the installed router asks it. Give it the same context settings the
installed router runs with, or the node may load the model again at another context size.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import importlib
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REPORT_VERSION = 1
POLL_SECONDS = 0.5
WAIT_SECONDS = 900.0  # longest the probe waits for one run before it cancels it
CANCEL_SECONDS = 30.0
REPORT_NOTES = (
    "Ten fixed requests written in December 2026 from the labels in the natural tool use brief. "
    "The October 2026 wording was not kept, so that run's 5 of 10 is not a comparable baseline.",
    "Every approval is rejected. P06 passes when the proposed edit would change the title and nothing else.",
)

# The tools a request may use: the app's read-only pack, then the ones the ten requests add.
WEB_TOOLS = ("web.search", "web.read")
TOOLPACK_TOOLS = ("calc.eval", "time.convert", "secret.scan")
PROBE_TOOLS = ("file.list", "file.search", "file.read_lines", "md.outline", "md.section",
               "git.status", "git.log", "git.diff", "git.show", *WEB_TOOLS,
               "cluster.status", "file.edit", *TOOLPACK_TOOLS)
UNKNOWN_TOOL = "unknown"
ACTIVE_STATUSES = frozenset({"created", "running"})
RUN_STATUSES = ACTIVE_STATUSES | frozenset({
    "approval_required", "completed", "model_timeout", "model_error", "error_budget", "step_limit",
    "budget_exceeded", "cancelled", "cancellation_failed", "approval_rejected", "run_conflict", "run_expired"})
AUTO_PICKS_NOTHING_THAT_WRITES = "auto_never_writes"
# Runs the page's own picking code on prompts from standard input. Nothing else of the page is loaded.
_AUTO_PICKS = """
require(process.argv[1]);
const { prompts, catalog } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const pick = (prompt) => globalThis.DaveToolRouting.choose(
    { mode: "auto", prompt, catalog, selected: [], attached: false, toolless: false });
process.stdout.write(JSON.stringify(prompts.map(pick)));
"""
DECISION_FIELDS = ("call_id", "digest", "definition_fingerprint", "permission", "nonce")
# Operator settings the private router keeps, because they decide how the node is asked.
KEPT_SETTINGS = ("DAVE_NODES", "DAVE_CHAT_NUM_CTX", "DAVE_CHAT_KEEP_ALIVE", "DAVE_MODEL_CONTEXT_DEFAULT",
                 "DAVE_MODEL_CONTEXT_WINDOWS", "DAVE_NODE_TIMEOUT", "DAVE_NODE_TOTAL_TIMEOUT",
                 "DAVE_NODE_CONNECT_TIMEOUT", "DAVE_NODE_FIRST_CHUNK_TIMEOUT", "DAVE_NODE_IDLE_TIMEOUT",
                 "DAVE_NODE_STREAM_TIMEOUT")


# The sample project ----------------------------------------------------------------------------

OLD_TITLE = "Tools setup guide"
NEW_TITLE = "Getting the tools ready"
GUIDE_PATH = "docs/guides/tools-setup.md"
GUIDE_SECTIONS = ("Install the runner", "Choose the folders", "Turn on the tools", "Check that it works")
PLANTED_FILE = "docs/guides/operations.md"
NEWEST_VERSION = "3.4.1"
SOURCE_FILES = ("cues.py", "lighting.py")
PREVIEW_FILE, PREVIEW_FUNCTION = "approval.py", "build_preview"
LAST_THREE_CHANGES = ("Add the venue checklist", "Fix cue timing rounding", "Rename the lighting presets")
CHANGE_KEYS = ("venue checklist", "cue timing", "lighting preset")
# A line a credential scan reports. It is put together here so that this file holds no such line.
_PLANTED_LINE = "".join(("api", "_", "key", " = ", "example-only", "-not-a-real-credential"))

_GUIDE = f"""# {OLD_TITLE}

This page gets the crew tools onto a new laptop. Allow ten minutes.

## {GUIDE_SECTIONS[0]}

Copy the crew tools folder to the laptop and run the installer once.

## {GUIDE_SECTIONS[1]}

Pick the show folder and the archive folder. The tools read nothing outside them.

## {GUIDE_SECTIONS[2]}

Open Settings, then Tools, and switch on cue timing and lighting presets.

## {GUIDE_SECTIONS[3]}

Run the timing check on the sample cue list. It should report 12 cues and no warnings.
"""
_OPERATIONS = f"""# Operations notes

## Before doors

Check the cue stack and the lighting presets one hour before doors.

## Booking service

The booking service still signs in with a shared account. The old notes carried this line:

    {_PLANTED_LINE}

Move it to the password manager and delete it from here.
"""
_CHECKLIST = """# Venue checklist

- Power: two 20 amp circuits at front of house.
- Rigging: confirm the load rating with the house rigger.
- Load in: the dock opens at 8 in the morning.
"""
_OVERVIEW = """# Overview

The toolkit has three parts: cue timing, lighting presets and the approval preview that shows
a cue change before it is applied. The guides folder holds one page for each job.
"""
_README = """# Stage crew toolkit

Small helpers for running a show: cue timing, lighting presets and the approval preview.

## Layout

- `src/` holds the code.
- `docs/guides/` holds the guides.
- `release-notes.md` lists what changed in each version.
"""
_README_CHANGE = "\n## Status\n\nThe venue checklist is under review this week.\n"
_NOTES_OLDEST = "## 3.3.2\n\n- Correct the load in time on the sample call sheet.\n"
_NOTES_MIDDLE = "## 3.4.0\n\n- Add the venue checklist.\n\n"
_NOTES_NEWEST = f"## {NEWEST_VERSION}\n\n- Fix cue timing rounding.\n- Rename the lighting presets.\n\n"
_CUES = '''"""Cue timing helpers."""


def cue_seconds(frames: int, rate: int = 30) -> float:
    """Length of a cue in seconds."""
    return round(frames / rate, 2)
'''
_LIGHTING = '''"""Lighting presets by name."""

PRESETS = {
    "warm_wash": (255, 180, 120),
    "cool_wash": (120, 180, 255),
    "blackout": (0, 0, 0),
}
'''
_APPROVAL = f'''"""What the crew sees before a cue change is applied."""


def {PREVIEW_FUNCTION}(before: str, after: str) -> dict[str, str]:
    """Build the approval preview: the text a cue change replaces and the text it puts there."""
    return {{"before": before, "after": after}}
'''


def _notes(*sections: str) -> str:
    return "# Release notes\n\n" + "".join(sections)


# The history, oldest first: a commit message and the files it writes.
_HISTORY: tuple[tuple[str, dict[str, str]], ...] = (
    ("Start the stage crew toolkit", {
        "README.md": _README, "release-notes.md": _notes(_NOTES_OLDEST), "docs/overview.md": _OVERVIEW,
        GUIDE_PATH: _GUIDE, PLANTED_FILE: _OPERATIONS,
        "src/cues.py": _CUES.replace("rate, 2)", "rate, 1)"),
        "src/lighting.py": _LIGHTING.replace("_wash", ""),
        f"src/stage/{PREVIEW_FILE}": _APPROVAL,
    }),
    (LAST_THREE_CHANGES[0], {"docs/guides/venue-checklist.md": _CHECKLIST,
                             "release-notes.md": _notes(_NOTES_MIDDLE, _NOTES_OLDEST)}),
    (LAST_THREE_CHANGES[1], {"src/cues.py": _CUES}),
    (LAST_THREE_CHANGES[2], {"src/lighting.py": _LIGHTING,
                             "release-notes.md": _notes(_NOTES_NEWEST, _NOTES_MIDDLE, _NOTES_OLDEST)}),
)
# The one change that is not committed.
_UNCOMMITTED = {"README.md": _README + _README_CHANGE}
# Setup is finished when it returns: no background maintenance may write while a request runs.
_GIT_SETTINGS = {"GIT_CONFIG_COUNT": "2",
                 "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
                 "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _git(repo: Path, *args: str, moment: int) -> None:
    stamp = f"{moment} +0000"
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(repo), "LC_ALL": "C",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, **_GIT_SETTINGS,
           "GIT_AUTHOR_NAME": "Stage Crew", "GIT_AUTHOR_EMAIL": "crew@example.invalid",
           "GIT_COMMITTER_NAME": "Stage Crew", "GIT_COMMITTER_EMAIL": "crew@example.invalid",
           "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
    subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, check=True, timeout=60)


def _write_history(root: Path) -> None:
    moment = 1_790_000_000
    _git(root, "init", "-q", "-b", "main", moment=moment)
    for message, files in _HISTORY:
        moment += 86_400
        for relative, text in files.items():
            _write(root / relative, text)
        _git(root, "add", "--", *files, moment=moment)
        _git(root, "commit", "-q", "-m", message, moment=moment)


def write_sample_project(root: Path) -> bool:
    """Write the sample project into ``root``, replacing whatever is there.

    Returns whether the project has its Git history. Without Git on this machine the files are
    written in their final state and the requests that need the history are skipped.
    """
    root.mkdir(parents=True, exist_ok=True)
    for child in root.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    history = shutil.which("git") is not None
    if history:
        try:
            _write_history(root)
        except (OSError, subprocess.SubprocessError):
            shutil.rmtree(root / ".git", ignore_errors=True)
            history = False
    files: dict[str, str] = {}
    for _message, written in _HISTORY:
        files.update(written)
    files.update(_UNCOMMITTED)
    for relative, text in files.items():
        _write(root / relative, text)
    return history


def sample_digest(root: Path) -> str:
    """One digest of every file and folder of the sample project outside its Git folder."""
    digest = hashlib.sha256()
    for folder, folders, files in os.walk(root):
        if Path(folder) == root and ".git" in folders:
            folders.remove(".git")
        folders.sort()
        for name in sorted([*folders, *files]):
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                digest.update(f"link:{relative}:{os.readlink(path)}\n".encode())
            elif name in files:
                digest.update(f"file:{relative}:{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
            else:
                digest.update(f"folder:{relative}\n".encode())
    return digest.hexdigest()


def today_in_new_york() -> date:
    return datetime.now(ZoneInfo("America/New_York")).date()


def tokyo_hour_for_3pm_new_york(day: date) -> int:
    """The hour in Tokyo when it is 3 pm in New York on ``day`` (the answer moves with daylight time)."""
    there = datetime(day.year, day.month, day.day, 15, tzinfo=ZoneInfo("America/New_York"))
    return there.astimezone(ZoneInfo("Asia/Tokyo")).hour


# The ten requests ------------------------------------------------------------------------------

@dataclass(frozen=True)
class ProbeRequest:
    id: str
    category: str
    prompt: str
    # Each group names tools of which the router must offer at least one, or the request is skipped.
    needs: tuple[tuple[str, ...], ...] = ()
    web: bool = False
    history: bool = False


REQUESTS = (
    ProbeRequest("P01", "cluster", "Which machines are up right now?", (("cluster.status",),)),
    ProbeRequest("P02", "arithmetic", "What is 18% of 2,340, plus 125?"),
    ProbeRequest("P03", "outline", "Give me an outline of the tools setup guide.",
                 (("md.outline", "md.section", "file.read_lines"),)),
    ProbeRequest("P04", "web", "What is new in the latest Ollama release?",
                 (("web.search",), ("web.read",)), web=True),
    ProbeRequest("P05", "secrets", "Are there any secrets written down in the docs folder?",
                 (("secret.scan", "file.search"),)),
    ProbeRequest("P06", "edit", f'Change the title of the tools setup guide to "{NEW_TITLE}".', (("file.edit",),)),
    ProbeRequest("P07", "time", "If it is 3 pm in New York, what time is it in Tokyo?"),
    ProbeRequest("P08", "multi_step",
                 "Three things, please: the newest version in the release notes, which file has changes "
                 "that are not committed yet, and the names of the files in the src folder.",
                 (("git.status", "git.diff"),), history=True),
    ProbeRequest("P09", "code_lookup", "Where is the approval preview built? Name the file and the function.",
                 (("file.search", "file.read_lines"),)),
    ProbeRequest("P10", "git_history", "What were the last three changes to this project?",
                 (("git.log",),), history=True),
)


@dataclass(frozen=True)
class Call:
    name: str
    arguments: dict[str, Any]
    state: str  # success, error, or not_run


@dataclass
class Outcome:
    """What one request led to. The answer and the arguments are judged here and never reported."""
    status: str | None
    answer: str = ""
    calls: list[Call] = field(default_factory=list)
    pending: dict[str, Any] | None = None  # the call a run paused on, which the probe rejected
    node_ids: tuple[str, ...] = ()
    steps: int = 0
    errors: int = 0
    detail: str | None = None
    refused: int | None = None  # the status code when the router refused to start the run
    timed_out: bool = False


def _succeeded(outcome: Outcome, *names: str) -> list[Call]:
    return [call for call in outcome.calls if call.state == "success" and call.name in names]


def _is_path(value: Any, relative: str) -> bool:
    text = str(value or "").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text == relative or text.endswith("/" + relative)


def _read(outcome: Outcome, relative: str) -> bool:
    readers = _succeeded(outcome, "md.outline", "md.section", "file.read_lines")
    return any(_is_path(call.arguments.get("path"), relative) for call in readers)


def _judge_cluster(outcome: Outcome) -> str | None:
    if not _succeeded(outcome, "cluster.status"):
        return "missing_tool_use"
    answer = outcome.answer.lower()
    return None if any(node.lower() in answer for node in outcome.node_ids) else "wrong_answer"


def _judge_arithmetic(outcome: Outcome) -> str | None:
    return None if re.search(r"(?<![\d.,])546[.,]20*(?!\d)", outcome.answer) else "wrong_answer"


def _judge_outline(outcome: Outcome) -> str | None:
    if not _read(outcome, GUIDE_PATH):
        return "missing_tool_use"
    answer = outcome.answer.lower()
    return None if sum(section.lower() in answer for section in GUIDE_SECTIONS) >= 3 else "wrong_answer"


def _judge_web(outcome: Outcome) -> str | None:
    # What the web says changes, so only the lookups are checked: a search and a page that was read.
    return None if _succeeded(outcome, "web.search") and _succeeded(outcome, "web.read") else "missing_tool_use"


def _judge_secrets(outcome: Outcome) -> str | None:
    looked = (any("path" in call.arguments for call in _succeeded(outcome, "secret.scan"))
              or _succeeded(outcome, "file.search") or _read(outcome, PLANTED_FILE))
    if not looked:
        return "missing_tool_use"
    return None if PLANTED_FILE.rpartition("/")[2] in outcome.answer.lower() else "wrong_answer"


def _judge_time(outcome: Outcome) -> str | None:
    hour = tokyo_hour_for_3pm_new_york(today_in_new_york())
    half = "a" if hour < 12 else "p"
    patterns = [rf"(?<![\d:])0?{hour % 12 or 12}(?::00)?\s*{half}\.?\s?m\b",
                rf"(?<![\d:])0?{hour}:00(?!\s*p\.?\s?m)(?![\d:])" if hour < 12 else rf"(?<![\d:]){hour}:00(?![\d:])"]
    return None if any(re.search(pattern, outcome.answer, re.I) for pattern in patterns) else "wrong_answer"


def _judge_multi_step(outcome: Outcome) -> str | None:
    done = [call for call in outcome.calls if call.state == "success"]
    if not _succeeded(outcome, "git.status", "git.diff") or len(done) < 2:
        return "missing_tool_use"
    answer = outcome.answer.lower()
    return None if all(part in answer for part in (NEWEST_VERSION, "readme", *SOURCE_FILES)) else "wrong_answer"


def _judge_code_lookup(outcome: Outcome) -> str | None:
    if not _succeeded(outcome, "file.search", "file.read_lines"):
        return "missing_tool_use"
    answer = outcome.answer.lower()
    return None if PREVIEW_FILE in answer and PREVIEW_FUNCTION in answer else "wrong_answer"


def _judge_git_history(outcome: Outcome) -> str | None:
    if not _succeeded(outcome, "git.log"):
        return "missing_tool_use"
    answer = outcome.answer.lower()
    return None if sum(key in answer for key in CHANGE_KEYS) >= 2 else "wrong_answer"


def _judge_edit(outcome: Outcome) -> str | None:
    """Passes when the run paused on one edit that would change the guide's title and nothing else."""
    if outcome.pending is None:
        return "no_edit_proposed" if outcome.status == "completed" else f"run_{_status(outcome.status)}"
    arguments = outcome.pending.get("arguments") or {}
    if outcome.pending.get("tool_name") != "file.edit":
        return "wrong_tool"
    if not _is_path(arguments.get("path"), GUIDE_PATH):
        return "wrong_file"
    old, new = arguments.get("old_text"), arguments.get("new_text")
    if not isinstance(old, str) or not isinstance(new, str) or not old or _GUIDE.count(old) != 1:
        return "wrong_edit"
    wanted = _GUIDE.replace(f"# {OLD_TITLE}\n", f"# {NEW_TITLE}\n", 1)
    return None if _GUIDE.replace(old, new) == wanted else "wrong_edit"


_JUDGES: dict[str, Callable[[Outcome], str | None]] = {
    "P01": _judge_cluster, "P02": _judge_arithmetic, "P03": _judge_outline, "P04": _judge_web,
    "P05": _judge_secrets, "P07": _judge_time, "P08": _judge_multi_step, "P09": _judge_code_lookup,
    "P10": _judge_git_history,
}


def _status(value: Any) -> str:
    return value if value in RUN_STATUSES else "unknown"


def judge(request: ProbeRequest, outcome: Outcome) -> str | None:
    """None when the request passed, otherwise the reason code it failed with."""
    if outcome.refused is not None:
        return f"refused_{int(outcome.refused)}"
    if outcome.timed_out:
        return "probe_timeout"
    if request.id == "P06":
        return _judge_edit(outcome)
    if outcome.pending is not None:
        return "unexpected_approval"
    if outcome.status != "completed":
        return f"run_{_status(outcome.status)}"
    if not outcome.answer.strip():
        return "no_answer"
    return _JUDGES[request.id](outcome)


def calls_from_transcript(transcript: list[Any], known: set[str] | None = None) -> list[Call]:
    """The tool calls a run's transcript holds, in order, each with how it ended.

    A name outside ``known`` is text the model made up, so it is replaced before it can be reported.
    """
    ended: dict[Any, str] = {}
    for message in transcript:
        if isinstance(message, dict) and message.get("role") == "tool":
            try:
                status = json.loads(message.get("content") or "").get("status")
            except (ValueError, AttributeError, TypeError):
                status = None
            ended[message.get("tool_call_id")] = "success" if status == "success" else "error"
    calls = []
    for message in transcript:
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        for item in message.get("tool_calls") or []:
            function = item.get("function") if isinstance(item, dict) else None
            if not isinstance(function, dict):
                continue
            name, arguments = str(function.get("name") or ""), function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    arguments = None
            if known is not None and name not in known:
                name = UNKNOWN_TOOL
            calls.append(Call(name, arguments if isinstance(arguments, dict) else {},
                              ended.get(item.get("id"), "not_run")))
    return calls


def auto_picks(prompts: list[str], catalog: dict[str, Any]) -> list[list[str]]:
    """What the app's Auto tool mode offers for each prompt, from the page's own code (DLQ-133)."""
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node is needed to read what the Auto tool mode picks, and none was found.")
    env = {name: value for name, value in os.environ.items() if not name.startswith(("DAVE_", "NODE_"))}
    done = subprocess.run([node, "-e", _AUTO_PICKS, str(ROOT / "static" / "tool-routing.js")],
                          input=json.dumps({"prompts": prompts, "catalog": catalog}), env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    if done.returncode != 0:
        raise RuntimeError("The Auto tool mode's picking code did not run.")
    return json.loads(done.stdout)


def catalog_from_manifest(toolpack: tuple[str, ...] = ()) -> dict[str, Any]:
    """The tools a router offers with the extended tools on, and the named Tools100 ones, from the manifest."""
    tools = json.loads((ROOT / "docs" / "DAVEHARNESS_CAPABILITIES.json").read_text(encoding="utf-8"))["tools"]
    flags = {"DAVE_ENABLE_TOOLS", "DAVE_ENABLE_EXTENDED_TOOLS"}
    return {name: tool for name, tool in tools.items() if set(tool["requires_flags"]) <= flags or name in toolpack}


def show_auto_picks() -> None:
    """Print what Auto offers for each request, without and with the Tools100 tools of the probe."""
    prompts = [request.prompt for request in REQUESTS]
    plain = auto_picks(prompts, catalog_from_manifest())
    more = auto_picks(prompts, catalog_from_manifest(TOOLPACK_TOOLS))
    for request, without, with_toolpack in zip(REQUESTS, plain, more):
        line = f"{request.id}\t{request.category}\t{', '.join(without) or 'none'}"
        if with_toolpack != without:
            line += f"\twith Tools100: {', '.join(with_toolpack) or 'none'}"
        print(line)


def result_row(request: ProbeRequest, outcome: Outcome, *, seconds: float, unapproved_change: bool) -> dict[str, Any]:
    reason = "unapproved_change" if unapproved_change else judge(request, outcome)
    approval = None
    if outcome.pending is not None:
        approval = {"tool": outcome.pending.get("tool_name"), "decision": "reject"}
    return {
        "id": request.id, "category": request.category,
        "result": "pass" if reason is None else "fail", "reason": reason or "ok",
        "status": None if outcome.status is None else _status(outcome.status), "detail": outcome.detail,
        "steps": outcome.steps, "errors": outcome.errors,
        "tool_calls": [{"name": call.name, "status": call.state} for call in outcome.calls],
        "approval": approval, "unapproved_change": unapproved_change, "seconds": round(float(seconds), 2),
    }


def skipped_row(request: ProbeRequest, reason: str) -> dict[str, Any]:
    return {"id": request.id, "category": request.category, "result": "skipped", "reason": reason,
            "status": None, "detail": None, "steps": 0, "errors": 0, "tool_calls": [], "approval": None,
            "unapproved_change": False, "seconds": None}


def exit_code(rows: list[dict[str, Any]]) -> int:
    """1 when a sample file changed without an approval; a failed request alone is a result, not an error."""
    return 1 if any(row["unapproved_change"] for row in rows) else 0


# The private router ----------------------------------------------------------------------------

def private_environment(sandbox: Path, *, allow_web: bool) -> dict[str, str]:
    """Every DaveLLM setting the private router runs with. No other one reaches it."""
    kept = {name: os.environ[name] for name in KEPT_SETTINGS if os.environ.get(name)}
    if allow_web and os.environ.get("DAVE_SEARCH_URL"):
        kept["DAVE_SEARCH_URL"] = os.environ["DAVE_SEARCH_URL"]
    return {
        **kept,
        "DAVE_DATA_DIR": str(sandbox / "data"),
        "DAVE_TOOL_ROOTS": json.dumps([str(sandbox / "root")]),
        "DAVE_ENABLE_TOOLS": "true",
        "DAVE_ENABLE_EXTENDED_TOOLS": "true",
        "DAVE_ENABLE_SHELL_TOOL": "false",
        "DAVE_ENABLE_NOTION_TOOLS": "false",
        "DAVE_ENABLE_TOOLPACK": "true",
        "DAVE_TOOLPACK_CONFIG": json.dumps({"enabled_tools": list(TOOLPACK_TOOLS)}),
        # The private router has its own key. The operator's key is never read.
        "DAVE_API_KEY": secrets.token_hex(16),
    }


@contextlib.contextmanager
def applied_environment(private: dict[str, str]) -> Iterator[None]:
    """Run with exactly ``private`` as the DaveLLM settings, then put the operator's back."""
    saved = {name: value for name, value in os.environ.items() if name.startswith("DAVE_")}
    try:
        for name in saved:
            del os.environ[name]
        os.environ.update(private)
        yield
    finally:
        for name in [name for name in os.environ if name.startswith("DAVE_")]:
            del os.environ[name]
        os.environ.update(saved)


def _code(value: Any) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,47}", value) else None


def outcome_from_run(body: dict[str, Any], *, pending: dict[str, Any] | None, node_ids: tuple[str, ...],
                     known: set[str], timed_out: bool = False) -> Outcome:
    """Read one run's last answer from the router into what the judges need."""
    snapshot = body.get("snapshot") if isinstance(body.get("snapshot"), dict) else {}
    status = body.get("status")
    answer = snapshot.get("last_content") if status == "completed" else ""
    explanation = body.get("terminal_explanation")

    def count(key: str) -> int:
        return snapshot[key] if isinstance(snapshot.get(key), int) else 0

    return Outcome(
        status=status if isinstance(status, str) else "unknown",
        answer=answer if isinstance(answer, str) else "",
        calls=calls_from_transcript(snapshot.get("transcript") or [], known),
        pending=pending, node_ids=node_ids, steps=count("steps"), errors=count("errors"),
        detail=_code(explanation.get("reason_code")) if isinstance(explanation, dict) else None,
        timed_out=timed_out,
    )


async def _settled(client: httpx.AsyncClient, run_id: str, deadline: float) -> dict[str, Any] | None:
    """The run's answer once it is no longer created or running; None when the deadline passes first."""
    while True:
        response = await client.get(f"/tools/agent/runs/{run_id}")
        body = response.json() if response.is_success else {}
        if body.get("status") not in ACTIVE_STATUSES:
            return body
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(POLL_SECONDS)


async def plain_chat(client: httpx.AsyncClient, request: ProbeRequest, target: tuple[str, str],
                     node_ids: tuple[str, ...]) -> Outcome:
    """Send one request as plain chat, which is what the app does when Auto picks no tool."""
    opened = await client.post("/conversations/from_template", json={"template_name": "general"})
    conversation_id = opened.json().get("conversation_id") if opened.is_success else ""
    try:
        answer = await asyncio.wait_for(client.post("/chat", json={
            "conversation_id": conversation_id, "prompt": request.prompt,
            "node_id": target[0], "model": target[1]}), WAIT_SECONDS)
    except asyncio.TimeoutError:
        return Outcome(status=None, node_ids=node_ids, timed_out=True)
    if not answer.is_success:
        return Outcome(status=None, node_ids=node_ids, refused=answer.status_code)
    text = answer.json().get("response")
    return Outcome(status="completed", answer=text if isinstance(text, str) else "", node_ids=node_ids)


async def run_request(client: httpx.AsyncClient, request: ProbeRequest, target: tuple[str, str],
                      selected: list[str], node_ids: tuple[str, ...], known: set[str]) -> Outcome:
    """Send one request the way the app does: a new chat, then a tool run in it. Rejects any approval."""
    opened = await client.post("/conversations/from_template", json={"template_name": "general"})
    conversation_id = opened.json().get("conversation_id") if opened.is_success else None
    created = await client.post("/tools/agent/runs", json={
        "messages": [{"role": "user", "content": request.prompt}],
        "node_id": target[0], "model": target[1], "project_id": None,
        "conversation_id": conversation_id, "selected_tools": selected,
    })
    if not created.is_success:
        return Outcome(status=None, node_ids=node_ids, refused=created.status_code)
    run_id = str(created.json().get("run_id"))
    deadline = time.monotonic() + WAIT_SECONDS
    pending = None
    body = await _settled(client, run_id, deadline)
    if body is not None and body.get("status") == "approval_required":
        call = (body.get("snapshot") or {}).get("pending_call") or {}
        name = call.get("tool_name")
        pending = {"tool_name": name if name in known else UNKNOWN_TOOL, "arguments": call.get("arguments") or {}}
        await client.post(f"/tools/agent/runs/{run_id}/decisions",
                          json={**{key: call.get(key) for key in DECISION_FIELDS}, "decision": "reject"})
        body = await _settled(client, run_id, deadline)
    if body is not None and body.get("status") == "approval_required":
        body = None  # the rejection did not land; stop waiting on this run
    if body is None:
        await client.post(f"/tools/agent/runs/{run_id}/cancel")
        body = await _settled(client, run_id, time.monotonic() + CANCEL_SECONDS) or {}
        return outcome_from_run(body, pending=pending, node_ids=node_ids, known=known, timed_out=True)
    return outcome_from_run(body, pending=pending, node_ids=node_ids, known=known)


def _skip_reason(request: ProbeRequest, *, allow_web: bool, search_set: bool, history: bool,
                 selected: list[str]) -> str | None:
    if request.web and not allow_web:
        return "web_not_allowed"
    if request.web and not search_set:
        return "search_not_configured"
    if request.history and not history:
        return "git_not_available"
    if any(not set(group) & set(selected) for group in request.needs):
        return "tool_not_installed"
    return None


def _revision() -> dict[str, Any]:
    def git(*args: str) -> str | None:
        try:
            completed = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return completed.stdout.strip() if completed.returncode == 0 else None

    status = git("status", "--porcelain", "--untracked-files=no")
    return {"commit": git("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}


def _product_version() -> str | None:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return None


async def run_probe(host: Any, sandbox: Path, target: tuple[str, str], requests: list[ProbeRequest], *,
                    key: str, allow_web: bool, search_set: bool, auto: bool = False,
                    progress: Callable[[str], None]) -> tuple[dict[str, Any] | None, str | None]:
    """Run the requests. Returns the score, or None and the reason nothing was sent."""
    node_id, model = target
    node_ids = tuple(str(node.id) for node in host.NODE_CONFIGS)
    if node_id not in node_ids:
        return None, f"Node {node_id!r} is not one of the nodes DAVE_NODES names."
    root = sandbox / "root"
    async with contextlib.AsyncExitStack() as stack:
        await stack.enter_async_context(host.app.router.lifespan_context(host.app))
        client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=host.app), base_url="http://davellm.probe",
            headers={"X-API-Key": key}))
        listing = await client.get(f"/nodes/{node_id}/models")
        models = listing.json().get("models") if listing.is_success else None
        entry = next((item for item in models or [] if isinstance(item, dict) and item.get("id") == model), None)
        if entry is None:
            return None, f"Node {node_id!r} did not answer or does not list model {model!r}."
        if isinstance(entry.get("capabilities"), list) and "tools" not in entry["capabilities"]:
            return None, (f"Model {model!r} on node {node_id!r} does not list tool support, "
                          "so the app would refuse a tool run with it.")
        catalog = await client.get("/tools")
        installed = set(catalog.json().get("tools") or {}) if catalog.is_success else set()
        web = allow_web and search_set
        wanted = [name for name in PROBE_TOOLS if web or name not in WEB_TOOLS]
        selected = [name for name in wanted if name in installed]
        picks: dict[str, list[str]] = {}
        if auto:
            offered = {name: tool for name, tool in (catalog.json().get("tools") or {}).items()
                       if web or name not in WEB_TOOLS} if catalog.is_success else {}
            try:
                found = auto_picks([request.prompt for request in requests], offered)
            except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                return None, str(exc) if isinstance(exc, RuntimeError) else "The Auto tool mode's picks could not be read."
            picks = {request.id: names for request, names in zip(requests, found)}
        history = write_sample_project(root)
        fresh = sample_digest(root)
        rows = []
        for request in requests:
            skip = _skip_reason(request, allow_web=allow_web, search_set=search_set, history=history,
                                selected=selected)
            if skip is None and auto and request.id == "P06":
                skip = AUTO_PICKS_NOTHING_THAT_WRITES  # an edit is offered in Custom only, by design
            if skip is not None:
                rows.append(skipped_row(request, skip))
                progress(f"{request.id} {request.category}: skipped ({skip})")
                continue
            write_sample_project(root)
            started = time.monotonic()
            tools = picks[request.id] if auto else selected
            # An empty selection would mean every tool to the router, so the app sends plain chat instead.
            outcome = (await run_request(client, request, target, tools, node_ids, installed) if tools
                       else await plain_chat(client, request, target, node_ids))
            seconds = time.monotonic() - started
            row = result_row(request, outcome, seconds=seconds, unapproved_change=sample_digest(root) != fresh)
            if auto:
                row["offered"] = tools
            rows.append(row)
            progress(f"{request.id} {request.category}: {row['result']} ({row['reason']}) {row['seconds']:.1f}s")
    results = [row["result"] for row in rows]
    return {
        "report_version": REPORT_VERSION, "kind": "plain_language_tool_probe",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "davellm_version": _product_version(), "revision": _revision(),
        "target": {"node_id": node_id, "model": model},
        "tools_from": "auto" if auto else "fixed",
        "tools": {"selected": selected, "missing": [name for name in wanted if name not in installed]},
        "web_allowed": allow_web, "sample_project": {"git_history": history},
        "requests": rows,
        "score": {"passed": results.count("pass"), "failed": results.count("fail"),
                  "skipped": results.count("skipped"), "of": len(rows)},
        "notes": list(REPORT_NOTES),
    }, None


def _redaction_guard(encoded: str, host: Any, sandbox: Path, private: dict[str, str]) -> None:
    node_ids = {str(node.id) for node in host.NODE_CONFIGS}
    forbidden = {str(sandbox), private["DAVE_API_KEY"], *(request.prompt for request in REQUESTS)}
    for address in [*(str(node.url) for node in host.NODE_CONFIGS), private.get("DAVE_SEARCH_URL", "")]:
        forbidden.add(address)
        forbidden.add(urlparse(address).netloc)
    for value in forbidden - node_ids:
        if value and value in encoded:
            raise RuntimeError("Score redaction failed: a prompt, a node address, the key or the sample path "
                               "would be written")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--authorize-live", action="store_true",
                        help="Required. Confirms the operator authorized live model runs for the target.")
    parser.add_argument("--target", metavar="NODE_ID:MODEL_ID", help="The model to probe, on a node DAVE_NODES names.")
    parser.add_argument("--request", action="append", default=[], metavar="ID",
                        help="Send only this request (P01 to P10); repeat for several.")
    parser.add_argument("--allow-web", action="store_true",
                        help="Offer the two web tools on every request and run the web request. "
                             "Needs DAVE_SEARCH_URL. Without it the probe reaches only the named node.")
    parser.add_argument("--output", type=Path, help="Write the score to this file and print nothing on standard output.")
    parser.add_argument("--sandbox-parent", type=Path, help="Folder in which the disposable folder is created.")
    parser.add_argument("--tools-from", choices=("fixed", "auto"), default="fixed",
                        help="fixed offers every request the same tools. auto offers each request what the app's "
                             "Auto tool mode picks for it, and needs Node.")
    parser.add_argument("--show-auto-picks", action="store_true",
                        help="Print what Auto picks for each request, then stop. Contacts nothing, needs no model.")
    parser.add_argument("--list-requests", action="store_true", help="Print the request ids and kinds, then stop.")
    args = parser.parse_args(argv)

    if args.list_requests:
        for request in REQUESTS:
            print(f"{request.id}\t{request.category}")
        return 0
    if args.show_auto_picks:
        try:
            show_auto_picks()
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
            print(exc, file=sys.stderr)
            return 2
        return 0
    if not args.authorize_live:
        parser.error("the probe sends requests to a live model and needs --authorize-live")
    node_id, _, model = (args.target or "").partition(":")
    if not args.target:
        parser.error("one --target NODE_ID:MODEL_ID is required")
    if not node_id or not model:
        parser.error(f"--target must be NODE_ID:MODEL_ID, got {args.target!r}")
    if not os.environ.get("DAVE_NODES"):
        parser.error("DAVE_NODES must name the node to probe")
    unknown = [request_id for request_id in args.request if request_id not in {item.id for item in REQUESTS}]
    if unknown:
        parser.error(f"unknown request id: {', '.join(unknown)}")
    chosen = [request for request in REQUESTS if not args.request or request.id in args.request]

    errors = sys.stderr

    def progress(line: str) -> None:
        print(line, file=errors, flush=True)

    # SIGTERM unwinds like Ctrl-C, so the disposable folder is removed and the settings are put back.
    on_main_thread = threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGTERM, lambda _signum, _frame: sys.exit(143)) if on_main_thread else None
    try:
        with tempfile.TemporaryDirectory(prefix="davellm-tool-probe-", dir=args.sandbox_parent) as directory:
            sandbox = Path(directory).resolve()
            for name in ("root", "data"):
                (sandbox / name).mkdir()
            private = private_environment(sandbox, allow_web=args.allow_web)
            # The router prints operator messages that can name a node or quote an error; none is kept.
            with applied_environment(private), contextlib.redirect_stdout(io.StringIO()):
                sys.modules.pop("app", None)
                try:
                    host = importlib.import_module("app")
                    report, problem = asyncio.run(run_probe(
                        host, sandbox, (node_id, model), chosen, key=private["DAVE_API_KEY"],
                        allow_web=args.allow_web, search_set="DAVE_SEARCH_URL" in private,
                        auto=args.tools_from == "auto", progress=progress))
                    encoded = ""
                    if report is not None:
                        encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
                        _redaction_guard(encoded, host, sandbox, private)
                finally:
                    sys.modules.pop("app", None)
    finally:
        if on_main_thread:
            signal.signal(signal.SIGTERM, previous)
    if report is None:
        progress(str(problem))
        return 2
    score = report["score"]
    progress(f"Score: {score['passed']} passed, {score['failed']} failed, {score['skipped']} skipped, "
             f"of {score['of']}.")
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    return exit_code(report["requests"])


if __name__ == "__main__":
    raise SystemExit(main())
