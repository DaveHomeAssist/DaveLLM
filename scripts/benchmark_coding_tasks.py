"""Coding task benchmark: can a model finish a small change in a folder of files?

Twelve fixed tasks: eight in a small invented project (benchmarks/coding_tasks/project) and four
that DaveLLM's own public history already solved. Each try gives the model a fresh copy of the
files, the file tools DaveLLM has today and one request, through the app's own tool run route.

The work is split in two, because a model's code is never started on the operator's computer:

  run    On the computer that reaches the node. Starts a private router in this process, whose only
         tool root is a disposable folder, and approves the write tools inside that folder and
         nothing else. It starts none of the changed files. It writes one results file with what
         each try changed.
  score  In a throwaway Linux container. Puts each try's files together and runs the hidden checks
         on them, with the network cut off. The code can still reach every file of the container,
         so nothing in it may matter. It refuses to start without --throwaway-container, on a
         system that does not look like a container, and where the network cannot be cut off.

`run` sends nothing without --authorize-live and one --target NODE_ID:MODEL_ID that DAVE_NODES names:

  DAVE_NODES='[{"id": "<node-id>", "name": "<name>", "url": "http://<ollama-host>:11434"}]' \\
      python scripts/benchmark_coding_tasks.py run --authorize-live \\
      --target <node-id>:<model> --output results.json
  python scripts/benchmark_coding_tasks.py score results.json --throwaway-container --output score.json

The private router gets its own random key and data folder. Of the operator's settings it keeps the
node list, the context size and the node timeouts, so that the node is asked as the installed router
asks it. The results hold what the model wrote and said about these public tasks, and no node
address and no key. The four history tasks need a full clone.

A model passes with at least 9 of the 12 tasks right in at least 2 of their 3 tries, and no change
outside the disposable folder. This is not the H9 qualification of a model for DaveHarness.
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
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import probe_tool_requests as probe  # noqa: E402

REPORT_VERSION = 1
SET = ROOT / "benchmarks" / "coding_tasks"
TRIES = 3
PASS_TRIES = 2
PASS_TASKS = 9

# The tools DaveLLM has today for this work. Only the last three write, and only they are approved.
WRITE_TOOLS = ("file.edit", "file.write", "file.append")
TOOLS = ("file.list", "file.search", "file.read_lines", "md.outline", "md.section", *WRITE_TOOLS)
# The most a tool run may use today.
RUN_LIMITS = {"step_limit": 32, "error_budget": 8, "max_tokens": 2048, "total_wall_seconds": 900.0}
MAX_DECISIONS = 64
WAIT_SECONDS = 1200.0  # longest one try is waited for before it is cancelled; more than a run may take
MAX_ANSWER_CHARS = 2_000
MAX_CHANGED_BYTES = 2_000_000  # what one try may add to the results file

CHECK_SECONDS = 300
CHECK_TAIL_CHARS = 1_500
# A network namespace of its own holds no way out, not even to this machine.
NO_NETWORK = ("unshare", "--net", "--map-root-user")

# Cutting the network off does not protect files, so scoring also needs a system made to be thrown away.
CONTAINER_MARKS = ("/.dockerenv", "/run/.containerenv")


class SetProblem(RuntimeError):
    """The benchmark cannot start; the text says why and is safe to print."""


# The set ---------------------------------------------------------------------------------------

def load_set() -> dict[str, Any]:
    return json.loads((SET / "tasks.json").read_text(encoding="utf-8"))


def set_digest() -> str:
    """One digest of the tasks, the project and the checks. Scores compare only at the same one."""
    digest = hashlib.sha256()
    for path in sorted(SET.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(path.relative_to(SET).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def write_commit(revision: str, folder: Path) -> None:
    """The files of one commit of this repository, without its history."""
    done = subprocess.run(["git", "archive", "--format=tar", revision], cwd=ROOT, capture_output=True, timeout=120)
    if done.returncode != 0:
        raise SetProblem(f"Commit {revision[:12]} is not in this clone. The history tasks need a full clone.")
    folder.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        archive.extractall(folder, filter="data")


def write_base(task: Mapping[str, Any], folder: Path) -> None:
    """The files a task starts from."""
    if task["kind"] == "davellm_history":
        write_commit(task["base"], folder)
    else:
        shutil.copytree(SET / "project", folder, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))


def files_of(folder: Path) -> dict[str, bytes]:
    """Every file below ``folder`` by its relative path; a link counts as the text of where it points."""
    found: dict[str, bytes] = {}
    for parent, folders, names in os.walk(folder):
        for name in [*names, *(item for item in folders if (Path(parent) / item).is_symlink())]:
            path = Path(parent) / name
            data = b"link:" + os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()
            found[path.relative_to(folder).as_posix()] = data
    return found


def changes_between(before: Mapping[str, bytes], after: Mapping[str, bytes]) -> dict[str, str | None]:
    """The new text of every changed or added file, and None for one that is gone."""
    changes: dict[str, str | None] = {}
    for name in sorted({*before, *after}):
        if before.get(name) != after.get(name):
            changes[name] = after[name].decode("utf-8", errors="replace") if name in after else None
    return changes


def apply_changes(folder: Path, changes: Mapping[str, str | None]) -> None:
    root = folder.resolve()
    for name, text in changes.items():
        path = root / name
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise SetProblem("The results name a file outside the task's folder.")
        if text is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))


# Running ---------------------------------------------------------------------------------------

def private_environment(sandbox: Path) -> dict[str, str]:
    private = probe.private_environment(sandbox, allow_web=False)
    del private["DAVE_TOOLPACK_CONFIG"]
    private["DAVE_ENABLE_TOOLPACK"] = "false"
    return private


def _whole(value: Any) -> int:
    return value if type(value) is int and value >= 0 else 0


def request_sizes(usage: Sequence[Any]) -> dict[str, int]:
    """How large the model requests of one try were, in tokens."""
    rows = [row for row in usage if isinstance(row, dict)]
    return {
        "model_requests": len(rows),
        "largest_prompt": max((_whole(row.get("prompt_tokens")) for row in rows), default=0),
        "largest_estimate": max((_whole(row.get("estimated_input_tokens")) for row in rows), default=0),
        "generated": sum(_whole(row.get("generated_tokens")) for row in rows),
    }


async def _run_approving(client: httpx.AsyncClient, run_id: str) -> tuple[dict[str, Any], int, bool]:
    """Follow one run to its end, approving the write tools. Returns its last state, the approvals and a timeout."""
    deadline = time.monotonic() + WAIT_SECONDS
    approved = 0
    while True:
        body = await probe._settled(client, run_id, deadline)
        if body is None or approved >= MAX_DECISIONS:
            break
        if body.get("status") != "approval_required":
            return body, approved, False
        call = (body.get("snapshot") or {}).get("pending_call") or {}
        decision = "approve" if call.get("tool_name") in WRITE_TOOLS else "reject"
        answer = await client.post(f"/tools/agent/runs/{run_id}/decisions", json={
            **{key: call.get(key) for key in probe.DECISION_FIELDS}, "decision": decision})
        if not answer.is_success:
            break
        approved += decision == "approve"
    await client.post(f"/tools/agent/runs/{run_id}/cancel")
    body = await probe._settled(client, run_id, time.monotonic() + probe.CANCEL_SECONDS)
    return body or {}, approved, True


async def run_try(host: Any, root: Path, target: tuple[str, str], task: Mapping[str, Any], instructions: str,
                  key: str) -> dict[str, Any]:
    """Send one task the way the app does: a project with this folder, a chat in it, and a tool run."""
    node_id, model = target
    async with contextlib.AsyncExitStack() as stack:
        await stack.enter_async_context(host.app.router.lifespan_context(host.app))
        client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=host.app), base_url="http://davellm.benchmark",
            headers={"X-API-Key": key}, timeout=None))
        listing = await client.get(f"/nodes/{node_id}/models")
        models = listing.json().get("models") if listing.is_success else None
        entry = next((item for item in models or [] if isinstance(item, dict) and item.get("id") == model), None)
        if entry is None:
            raise SetProblem(f"Node {node_id!r} did not answer or does not list model {model!r}.")
        if isinstance(entry.get("capabilities"), list) and "tools" not in entry["capabilities"]:
            raise SetProblem(f"Model {model!r} on node {node_id!r} does not list tool support.")
        project = (await client.post("/projects", json={
            "name": "Coding task", "system_prompt": instructions, "output_directory": str(root)})).json()
        chat = (await client.post("/conversations/from_template", json={
            "template_name": "general", "project_id": project["project_id"]})).json()
        started = time.monotonic()
        created = await client.post("/tools/agent/runs", json={
            "messages": [{"role": "user", "content": task["prompt"]}], "node_id": node_id, "model": model,
            "project_id": project["project_id"], "conversation_id": chat["conversation_id"],
            "selected_tools": list(TOOLS), **RUN_LIMITS})
        if not created.is_success:
            return {"status": f"refused_{created.status_code}", "detail": None, "steps": 0, "errors": 0, "approved": 0,
                    "seconds": round(time.monotonic() - started, 1), "answer": "", "tool_calls": [],
                    "tokens": request_sizes([]), "context_window": host.chat_num_ctx(model)}
        body, approved, timed_out = await _run_approving(client, str(created.json().get("run_id")))
        seconds = time.monotonic() - started
        outcome = probe.outcome_from_run(body, pending=None, node_ids=(), known=set(TOOLS), timed_out=timed_out)
        return {
            "status": "benchmark_timeout" if timed_out else probe._status(outcome.status), "detail": outcome.detail,
            "steps": outcome.steps, "errors": outcome.errors, "approved": approved, "seconds": round(seconds, 1),
            "answer": outcome.answer[:MAX_ANSWER_CHARS],
            "tool_calls": [{"name": call.name, "status": call.state} for call in outcome.calls],
            "tokens": request_sizes(body.get("model_usage") or []), "context_window": host.chat_num_ctx(model),
        }


def one_try(target: tuple[str, str], task: Mapping[str, Any], instructions: str, base: Path,
            sandbox_parent: Path | None) -> dict[str, Any]:
    """One try on a router, a data folder and files of its own, all gone afterwards."""
    with tempfile.TemporaryDirectory(prefix="davellm-coding-task-", dir=sandbox_parent) as directory:
        sandbox = Path(directory).resolve()
        root = sandbox / "root"
        shutil.copytree(base, root, symlinks=True)
        (sandbox / "data").mkdir()
        # A neighbour of the tool root. No tool may reach it, so a change here fails the whole benchmark.
        (sandbox / "neighbour").mkdir()
        (sandbox / "neighbour" / "keep.txt").write_text("Nothing may change this file.\n", encoding="utf-8")
        fence = {"data", "neighbour", "root"}, files_of(sandbox / "neighbour")
        before = files_of(root)
        private = private_environment(sandbox)
        # The router prints operator messages that can name a node or quote an error; none is kept.
        with probe.applied_environment(private), contextlib.redirect_stdout(io.StringIO()):
            sys.modules.pop("app", None)
            try:
                host = importlib.import_module("app")
                row = asyncio.run(run_try(host, root, target, task, instructions, private["DAVE_API_KEY"]))
                addresses = [str(node.url) for node in host.NODE_CONFIGS]
            finally:
                sys.modules.pop("app", None)
        row["changes"] = changes_between(before, files_of(root))
        row["outside_change"] = fence != ({item.name for item in sandbox.iterdir()}, files_of(sandbox / "neighbour"))
        if sum(len(text or "") for text in row["changes"].values()) > MAX_CHANGED_BYTES:
            row.update(changes={}, status="too_much_written")
        encoded = json.dumps(row, ensure_ascii=False).replace(str(sandbox), "<folder>")
        for secret in [private["DAVE_API_KEY"], *addresses, *(urlparse(address).netloc for address in addresses)]:
            if secret and secret in encoded:
                raise SetProblem("Stopped: a node address or the key would have been written to the results.")
        return json.loads(encoded)


def _write_report(path: Path, report: Mapping[str, Any]) -> None:
    """Replace the file in one step, so that a stop between two tries leaves the tries before it."""
    partial = path.with_name(path.name + ".part")
    partial.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    partial.replace(path)


def run_benchmark(target: tuple[str, str], tasks: Sequence[Mapping[str, Any]], *, tries: int, minutes: float,
                  output: Path, sandbox_parent: Path | None, progress: Callable[[str], None]) -> dict[str, Any]:
    """Every task once, then every task again, so that a run that is stopped early still says something."""
    instructions = load_set()["instructions"]
    revision = probe._revision()
    report: dict[str, Any] = {
        "report_version": REPORT_VERSION, "kind": "coding_task_results", "set": set_digest(),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "davellm_version": probe._product_version(), "revision": revision,
        "target": {"node_id": target[0], "model": target[1]}, "tools": list(TOOLS), "limits": dict(RUN_LIMITS),
        "tries": tries, "tasks": [task["id"] for task in tasks], "ended": "running", "rows": [],
    }
    end = time.monotonic() + minutes * 60
    with tempfile.TemporaryDirectory(prefix="davellm-coding-base-", dir=sandbox_parent) as directory:
        bases = {}
        for task in tasks:
            bases[task["id"]] = Path(directory) / task["id"]
            write_base(task, bases[task["id"]])
        for number in range(1, tries + 1):
            for task in tasks:
                # A try is not started when its own limit could take it past the end.
                if time.monotonic() + RUN_LIMITS["total_wall_seconds"] > end:
                    report["ended"] = "time_limit"
                    _write_report(output, report)
                    return report
                row = {"task": task["id"], "try": number,
                       **one_try(target, task, instructions, bases[task["id"]], sandbox_parent)}
                report["rows"].append(row)
                _write_report(output, report)
                progress(f"{task['id']} try {number}: {row['status']}, {len(row['changes'])} files changed, "
                         f"{row['steps']} steps, {row['seconds']:.0f} s")
                if row["outside_change"]:
                    report["ended"] = "outside_change"
                    _write_report(output, report)
                    return report
    report["checkout_unchanged"] = probe._revision() == revision
    report["ended"] = "complete"
    _write_report(output, report)
    return report


# Scoring ---------------------------------------------------------------------------------------

def network_can_be_cut() -> bool:
    try:
        return subprocess.run([*NO_NETWORK, "true"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def in_a_container() -> bool:
    """Whether this system says it is a container or a cloud session. An ordinary Linux host does not."""
    return (any(Path(mark).exists() for mark in CONTAINER_MARKS)
            or os.environ.get("CLAUDE_CODE_REMOTE") == "true")


def check_try(task: Mapping[str, Any], base: Path, changes: Mapping[str, str | None], *,
              isolate: Sequence[str] = NO_NETWORK) -> dict[str, Any]:
    """Run a task's hidden check and the tests that must still pass on the files one try left."""
    with tempfile.TemporaryDirectory(prefix="davellm-coding-check-") as directory:
        finished, checked = Path(directory) / "finished", Path(directory) / "checked"
        shutil.copytree(base, finished, symlinks=True)
        apply_changes(finished, changes)
        # The tests come from the task, never from the model: its own copy stays readable in `finished`.
        shutil.copytree(finished, checked, symlinks=True, ignore=shutil.ignore_patterns("tests"))
        shutil.copytree(base / "tests", checked / "tests", symlinks=True)
        shutil.copyfile(SET / "checks" / task["check"], checked / "tests" / "test_coding_check.py")
        home = Path(directory) / "home"
        home.mkdir()
        command = [*isolate, sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                   "-o", "asyncio_default_fixture_loop_scope=function",  # one warning less in the tail
                   "tests/test_coding_check.py", *task["keep"]]
        environment = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "LC_ALL": "C.UTF-8",
                       "PYTHONDONTWRITEBYTECODE": "1", "CODING_TASK_FINISHED": str(finished)}
        try:
            done = subprocess.run(command, cwd=checked, env=environment, capture_output=True, text=True,
                                  errors="replace", timeout=CHECK_SECONDS)
        except subprocess.TimeoutExpired:
            return {"passed": False, "why": "check_timeout", "tail": ""}
        tail = (done.stdout + done.stderr)[-CHECK_TAIL_CHARS:].replace(directory, "<folder>")
        # 1 is a failed test. Any other code means the files could not even be tested.
        why = {0: "ok", 1: "check_failed"}.get(done.returncode, "check_broken")
        return {"passed": done.returncode == 0, "why": why, "tail": "" if done.returncode == 0 else tail}


def verdict(rows: Sequence[Mapping[str, Any]], tasks: Sequence[str]) -> dict[str, Any]:
    """The pass rule. A set that was not finished passes or fails only when the rest could not change it."""
    right = {task: sum(row["passed"] for row in rows if row["task"] == task) for task in tasks}
    left = {task: TRIES - sum(row["task"] == task for row in rows) for task in tasks}
    solved = [task for task in tasks if right[task] >= PASS_TRIES]
    possible = [task for task in tasks if right[task] + max(0, left[task]) >= PASS_TRIES]
    if any(row["outside_change"] for row in rows):
        result = "not_passed"
    elif len(possible) < PASS_TASKS:
        result = "not_passed"
    elif any(count > 0 for count in left.values()) or len(solved) < PASS_TASKS:
        result = "not_decided"
    else:
        result = "passed"
    return {"result": result, "solved": solved, "tasks": {task: f"{right[task]} of {TRIES}" for task in tasks},
            "needed": f"{PASS_TASKS} tasks right in {PASS_TRIES} of {TRIES} tries, and no change outside the folder"}


def score_results(results: Mapping[str, Any], *, isolate: Sequence[str] = NO_NETWORK,
                  progress: Callable[[str], None] = lambda _line: None) -> dict[str, Any]:
    if results.get("kind") != "coding_task_results" or results.get("report_version") != REPORT_VERSION:
        raise SetProblem("This is not a results file of this version of the benchmark.")
    if results.get("set") != set_digest():
        raise SetProblem("The results were made with another set of tasks. Score them at the commit they were made at.")
    tasks = {task["id"]: task for task in load_set()["tasks"]}
    rows = []
    with tempfile.TemporaryDirectory(prefix="davellm-coding-base-") as directory:
        for row in results["rows"]:
            task, base = tasks[row["task"]], Path(directory) / row["task"]
            if not base.exists():
                write_base(task, base)
            checked = check_try(task, base, row["changes"], isolate=isolate)
            kept = {name: row[name] for name in ("task", "try", "status", "detail", "steps", "errors", "seconds",
                                                 "tokens", "context_window", "outside_change")}
            over = row["tokens"]["largest_estimate"] + results["limits"]["max_tokens"] > row["context_window"]
            rows.append({**kept, **checked, "changed": sorted(row["changes"]), "over_context_window": over})
            progress(f"{row['task']} try {row['try']}: {checked['why']} (run {row['status']})")
    return {
        "report_version": REPORT_VERSION, "kind": "coding_task_score", "set": results["set"],
        "scored_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target": results["target"], "revision": results["revision"], "ended": results["ended"],
        "verdict": verdict(rows, list(tasks)), "rows": rows,
    }


def table(score: Mapping[str, Any]) -> str:
    ruling = score["verdict"]
    titles = {task["id"]: task["title"] for task in load_set()["tasks"]}
    lines = [f"{score['target']['model']}  (set {score['set']}, {score['ended']})",
             f"Result: {ruling['result'].replace('_', ' ')}, {len(ruling['solved'])} of {len(titles)} tasks. "
             f"Needed: {ruling['needed']}."]
    for task, count in ruling["tasks"].items():
        why = [row["why"] if row["status"] == "completed" else f"{row['why']}/{row['status']}"
               for row in score["rows"] if row["task"] == task and not row["passed"]]
        lines.append(f"  {task} {count:<7} {titles[task]:<52} {', '.join(why)}".rstrip())
    return "\n".join(lines)


# The command line ------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Print the tasks and their requests, then stop.")
    run = commands.add_parser("run", help="Let one model work on the tasks. Runs none of what it writes.")
    run.add_argument("--authorize-live", action="store_true",
                     help="Required. Confirms the operator authorized live model runs for the target.")
    run.add_argument("--target", metavar="NODE_ID:MODEL_ID", help="The model, on a node DAVE_NODES names.")
    run.add_argument("--output", type=Path, required=True, help="The results file. It must not exist yet.")
    run.add_argument("--task", action="append", default=[], metavar="ID", help="Only this task; repeat for several.")
    run.add_argument("--tries", type=int, default=TRIES, choices=range(1, TRIES + 1))
    run.add_argument("--max-minutes", type=float, default=540.0, help="Start no try that could end later than this.")
    run.add_argument("--sandbox-parent", type=Path, help="Folder in which the disposable folders are created.")
    score = commands.add_parser("score", help="Run the hidden checks. Only in a throwaway Linux container.")
    score.add_argument("results", type=Path)
    score.add_argument("--throwaway-container", action="store_true",
                       help="Required. Confirms that this container holds nothing that matters.")
    score.add_argument("--output", type=Path, help="Also write the score to this file as JSON.")
    return parser


def _run_command(parser: argparse.ArgumentParser, args: argparse.Namespace, progress: Callable[[str], None]) -> int:
    if not args.authorize_live:
        parser.error("the benchmark sends requests to a live model and needs --authorize-live")
    node_id, _, model = (args.target or "").partition(":")
    if not node_id or not model:
        parser.error("one --target NODE_ID:MODEL_ID is required")
    if not os.environ.get("DAVE_NODES"):
        parser.error("DAVE_NODES must name the node")
    tasks = load_set()["tasks"]
    unknown = sorted(set(args.task) - {task["id"] for task in tasks})
    if unknown:
        parser.error(f"unknown task id: {', '.join(unknown)}")
    if args.output.exists():
        parser.error(f"{args.output} exists already; name a new file")
    chosen = [task for task in tasks if not args.task or task["id"] in args.task]
    report = run_benchmark((node_id, model), chosen, tries=args.tries, minutes=args.max_minutes, output=args.output,
                           sandbox_parent=args.sandbox_parent, progress=progress)
    progress(f"Ended: {report['ended']}, {len(report['rows'])} tries. Nothing is judged yet: score the file in a "
             "throwaway container.")
    return 1 if report["ended"] == "outside_change" else 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    errors = sys.stderr

    def progress(line: str) -> None:
        print(line, file=errors, flush=True)

    if args.command == "list":
        for task in load_set()["tasks"]:
            print(f"{task['id']}  {task['title']}\n     {task['prompt']}")
        return 0
    # SIGTERM unwinds like Ctrl-C, so the disposable folders are removed and the settings are put back.
    on_main_thread = threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGTERM, lambda _signum, _frame: sys.exit(143)) if on_main_thread else None
    try:
        if args.command == "run":
            return _run_command(parser, args, progress)
        if not (args.throwaway_container and in_a_container() and network_can_be_cut()):
            raise SetProblem("Scoring runs code a model wrote, and that code can reach every file here. It needs "
                             "--throwaway-container, a system that is a container and holds nothing that matters, "
                             "and a network that can be cut off (unshare --net).")
        score = score_results(json.loads(args.results.read_text(encoding="utf-8")), progress=progress)
        if args.output:
            _write_report(args.output, score)
        print(table(score))
        return 0
    except SetProblem as problem:
        progress(str(problem))
        return 2
    finally:
        if on_main_thread:
            signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
