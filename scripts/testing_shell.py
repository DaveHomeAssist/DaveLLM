"""The testing shell: shows which test is about to run, runs it, then shows its results.

  python scripts/testing_shell.py                      # a menu
  python scripts/testing_shell.py list                 # the tests it knows
  python scripts/testing_shell.py run page             # one of them
  python scripts/testing_shell.py run practice-window --target NODE_ID:MODEL_ID --this-computer-is-free
  python scripts/testing_shell.py run --name "My test" --minutes 5 [--mouse] -- python my_test.py
  python scripts/testing_shell.py results              # earlier runs
  python scripts/testing_shell.py open                 # the results page of the newest run

A test that takes the mouse and keyboard starts only after the warning of mouse_alert.py, and it needs the word of the
person at this computer: a yes in the menu, or --this-computer-is-free. Afterwards a small window gives the result, with a
button for the results page (Mac and Windows).

Every run gets a folder in test-results/ (or in DAVE_TEST_RESULTS), which stays on this computer: result.json, the page
index.html, output.txt with everything the test printed, and the file the test wrote itself, if any.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import mouse_alert

ROOT = Path(__file__).resolve().parents[1]
VERSION = 1
WINDOW_SECONDS = 60  # how long the window with the result stays
PASSED, FAILED, STOPPED, CANCELLED, NOT_STARTED = "passed", "failed", "stopped", "cancelled", "not started"


@dataclass(frozen=True)
class Test:
    id: str
    name: str
    about: str
    minutes: float  # the longest it should take
    command: tuple[str, ...]  # {results}: the file it writes; {target}: NODE_ID:MODEL_ID
    results: str = ""  # what that file is: "junit", "score" (the JSON of the benchmarks) or nothing
    mouse: str = ""  # who warns before the mouse is taken: "shell", the test "itself", or nobody because it is not taken


DESKTOP = ("tests/test_computer_mac_desktop.py", "tests/test_computer_use_windows.py", "tests/test_computer_benchmark_full.py")
PYTEST = (sys.executable, "-m", "pytest", "-q", "--junitxml", "{results}")
TESTS = (
    Test("python", "Python tests", "The whole Python suite without the desktop tests.", 15,
         (*PYTEST, *(f"--ignore={name}" for name in DESKTOP)), "junit"),
    Test("page", "Page tests", "The functions of the page, in Node.", 3,
         ("node", "--test", "--test-reporter=junit", "--test-reporter-destination={results}", "tests/*.mjs"), "junit"),
    Test("desktop", "Desktop tests", "Real clicks and typing in small windows of its own.", 5, (*PYTEST, *DESKTOP), "junit", "itself"),
    Test("model", "Computer Use benchmark, model only", "A model reads saved pictures. Nothing on this screen is touched.", 60,
         (sys.executable, "scripts/benchmark_computer_use.py", "--authorize-live", "--target", "{target}", "--output", "{results}"), "score"),
    Test("practice-window", "Computer Use benchmark, practice window", "A model does eight small tasks with the real mouse and keyboard.", 15,
         (sys.executable, "scripts/benchmark_computer_use_full.py", "--this-computer-is-free", "--target", "{target}", "--output", "{results}"),
         "score", "itself"),
)


def folder() -> Path:
    return Path(os.environ.get("DAVE_TEST_RESULTS") or ROOT / "test-results")


# Results ------------------------------------------------------------------------------------------

def junit_rows(path: Path) -> list[dict[str, Any]]:
    rows = []
    for case in ElementTree.parse(path).getroot().iter("testcase"):
        bad = next((child for child in case if child.tag in ("failure", "error")), None)
        skipped = case.find("skipped")
        why = bad if bad is not None else skipped
        rows.append({"name": " ".join(filter(None, (case.get("classname"), case.get("name")))),
                     "passed": False if bad is not None else None if skipped is not None else True, "seconds": round(float(case.get("time") or 0), 2),
                     "detail": "" if why is None else "\n".join(filter(None, (why.get("message"), why.text)))[:4000]})
    return rows


def read_results(kind: str, path: Path) -> dict[str, Any]:
    """The rows of the file a test wrote, and a note when they are not the whole result."""
    if not kind:
        return {"rows": [], "model": "", "note": ""}
    try:
        if kind == "junit":
            found: dict[str, Any] = {"rows": junit_rows(path), "model": "", "note": ""}
        else:
            score = json.loads(path.read_text(encoding="utf-8"))
            rows = [{"name": row["case"], "passed": row["passed"], "seconds": row.get("seconds") or 0, "detail": str(row.get("result", ""))} for row in score["rows"]]
            found = {"rows": rows, "model": str(score.get("target", {}).get("model", "")),
                     "note": "" if score.get("complete") else f"It ended early: {score.get('ended') or 'not every task ran'}."}
    except FileNotFoundError:
        return {"rows": [], "model": "", "note": "The test wrote no results."}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ElementTree.ParseError):
        return {"rows": [], "model": "", "note": "The results of the test could not be read."}
    if not found["rows"]:
        found["note"] = found["note"] or "The test wrote no results."
    return found


def revision() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def headline(result: Mapping[str, Any]) -> str:
    if not result["rows"]:
        return result["status"].upper()
    text = f"{result['status'].upper()}: {result['passed']} passed, {result['failed']} failed"
    return text + (f", {result['skipped']} skipped" if result["skipped"] else "")


# The run ------------------------------------------------------------------------------------------

def start(command: Sequence[str], log: Path, hold: Sequence[int] = (), limit: float | None = None) -> int | None:
    """Show and keep everything the test prints. None: its time was over, so it was ended."""
    late = threading.Event()
    with log.open("wb") as kept:
        child = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=tuple(hold))

        def end() -> None:
            late.set()
            child.terminate()
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()

        timer = threading.Timer(limit, end) if limit else None
        if timer:
            timer.daemon = True
            timer.start()
        try:
            while True:
                try:
                    while part := child.stdout.read1(65536):  # type: ignore[union-attr]
                        kept.write(part)
                        kept.flush()
                        sys.stdout.write(part.decode("utf-8", "replace"))
                        sys.stdout.flush()
                    code = child.wait()
                    return None if late.is_set() else code
                except KeyboardInterrupt:
                    continue  # Ctrl+C reached the test as well, which cleans up after itself
        finally:
            if timer:
                timer.cancel()
            if child.poll() is None:
                child.kill()
                child.wait()


def about(test: Test, target: str = "") -> str:
    mouse = "It takes the mouse and keyboard. Every screen warns first, with a countdown and Cancel." if test.mouse else "It does not touch the mouse or keyboard."
    lines = ["", "ABOUT TO RUN", f"  {test.name}", f"  {test.about}" if test.about else "", f"  Up to {test.minutes:g} minutes. {mouse}", f"  Model: {target}" if target else ""]
    return "\n".join(line for number, line in enumerate(lines) if line or not number) + "\n"


def run(test: Test, target: str = "", announced: bool = False) -> dict[str, Any]:
    if not announced:
        print(about(test, target), flush=True)
    began = datetime.now().astimezone()
    base = f"{began:%Y-%m-%d_%H%M%S}_{re.sub(r'[^a-z0-9]+', '-', test.id.lower()).strip('-')[:40] or 'test'}"
    folder().mkdir(parents=True, exist_ok=True)
    for number in range(1, 100):
        place = folder() / (base if number == 1 else f"{base}_{number}")
        with contextlib.suppress(FileExistsError):
            place.mkdir()
            break
    wrote, log = place / f"results.{'xml' if test.results == 'junit' else 'json'}", place / "output.txt"
    log.touch()
    command = [word.replace("{results}", str(wrote)).replace("{target}", target) for word in test.command]
    if command[0] == "node":  # not every version of Node reads a pattern
        command = [name for word in command for name in (sorted(str(path.relative_to(ROOT)) for path in ROOT.glob(word)) if "*" in word else [word])]
    clock, note, code = time.monotonic(), "", None
    try:
        if test.mouse == "shell":
            with mouse_alert.taking(test.name, test.minutes) as sign:
                clock = time.monotonic()
                hold = (sign.stdin.fileno(),) if sign and sign.stdin and sys.platform != "win32" else ()  # the sign stays while the test lives
                code = start(command, log, hold, test.minutes * 60)
        else:
            code = start(command, log)
        status = PASSED if code == 0 else STOPPED if code in (130, -2) else FAILED
        note = "Its announced time was over, so it was ended." if code is None else ""
        if test.mouse == "itself" and code in (mouse_alert.CANCELLED, mouse_alert.NOT_SHOWN):
            status = CANCELLED if code == mouse_alert.CANCELLED else NOT_STARTED
    except mouse_alert.NotWarned as exc:
        status, note = CANCELLED if isinstance(exc, mouse_alert.Cancelled) else NOT_STARTED, f"{exc}."
    except OSError as exc:
        status, note = NOT_STARTED, f"The test could not be started: {exc.strerror or type(exc).__name__}."
    found = {"rows": [], "model": "", "note": ""} if status in (CANCELLED, NOT_STARTED) else read_results(test.results, wrote)
    rows, note = found["rows"], " ".join(filter(None, (note, found["note"])))
    count = [sum(row["passed"] is value for row in rows) for value in (True, False, None)]
    if status == PASSED and (count[1] or note):
        status = FAILED
    result = {"version": VERSION, "id": test.id, "name": test.name, "status": status, "note": note, "started": began.isoformat(timespec="seconds"),
              "seconds": round(time.monotonic() - clock, 1), "exit_code": code, "commit": revision(), "model": found["model"] or target.partition(":")[2],
              "computer": f"{platform.system()} {platform.machine()}", "passed": count[0], "failed": count[1], "skipped": count[2], "rows": rows}
    page = place / "index.html"
    page.write_text(results_page(result, log.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
    (place / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n".join(["", headline(result), *([f"  {note}"] if note else []), *[f"  failed: {row['name']}" for row in rows if row["passed"] is False][:20],
                     f"  Results: {page}", ""]), flush=True)
    if status not in (CANCELLED, NOT_STARTED):
        show_result(result, page)
    return result


def show_result(result: Mapping[str, Any], page: Path) -> None:
    """A window with the result and a button for its page. Without a desktop the terminal has already said it."""
    if sys.platform not in ("darwin", "win32"):
        return
    big = f"{result['passed']} of {result['passed'] + result['failed']}" if result["rows"] else result["status"].capitalize()
    body = f"{result['name']}\n{headline(result)}" + (f"\n{result['note']}" if result["note"] else "")
    try:
        with tempfile.TemporaryDirectory(prefix="testing-shell-", ignore_cleanup_errors=True) as name:
            done = subprocess.run([*mouse_alert.window_program(Path(name)), "results", str(WINDOW_SECONDS), "The test is over", body, big,
                                   "good" if result["status"] == PASSED else "bad"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=WINDOW_SECONDS + 30)
        if done.returncode == mouse_alert.CANCELLED:  # its main button
            open_page(page)
    except (mouse_alert.NotWarned, OSError, subprocess.SubprocessError):
        print("  The window with the result could not be shown.", flush=True)


# The page -----------------------------------------------------------------------------------------

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>@title@</title><style>
:root{--bg:#f4f6f8;--box:#fff;--text:#17202b;--soft:#526070;--line:#d5dce3;--good:#0b6b2b;--bad:#b31212;--skip:#6a5200}
:root.dark{--bg:#0f151c;--box:#18212b;--text:#e8eef4;--soft:#a3b1bf;--line:#2c3947;--good:#5fd38a;--bad:#ff8a8a;--skip:#e6c35c}
*{box-sizing:border-box;margin:0}html,body{height:100%;overflow:hidden}body{height:100dvh;display:flex;flex-direction:column;gap:12px;padding:16px;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,sans-serif}
header{display:flex;flex-wrap:wrap;gap:4px 16px;align-items:baseline}h1{font-size:20px;flex:1 1 260px}.verdict{font-size:20px;font-weight:700}.good{color:var(--good)}.bad{color:var(--bad)}.skip{color:var(--skip)}
p{color:var(--soft);overflow-wrap:anywhere}nav{display:flex;flex-wrap:wrap;gap:8px}button{min-height:44px;padding:0 14px;border:1px solid var(--line);border-radius:8px;background:var(--box);color:var(--text);font:inherit;cursor:pointer}
button[aria-pressed=true]{border-color:var(--text);font-weight:700}main{flex:1;min-height:0;overflow:auto;background:var(--box);border:1px solid var(--line);border-radius:8px}
table{width:100%;border-collapse:collapse}th{position:sticky;top:0;background:var(--box);text-align:left;white-space:nowrap}th,td{padding:8px 12px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}
td:first-child{white-space:nowrap;font-weight:700}td pre{margin-top:4px;color:var(--soft)}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.5 ui-monospace,monospace}#output{padding:12px}[hidden]{display:none}
</style></head><body><header><h1>@name@</h1><span class="verdict @tone@">@headline@</span></header><p>@facts@</p>@note@
<nav><button data-show="failed">Failed (@failed@)</button><button data-show="all">All (@count@)</button><button data-show="output">Output</button><button id="theme">Light or dark</button></nav>
<main tabindex="0"><table><thead><tr><th>Result</th><th>Test</th><th>Seconds</th></tr></thead><tbody>@rows@</tbody></table><pre id="output">@output@</pre></main>
<script>
const root=document.documentElement,tabs=[...document.querySelectorAll('[data-show]')];
root.classList.toggle('dark',matchMedia('(prefers-color-scheme: dark)').matches);
document.getElementById('theme').onclick=()=>root.classList.toggle('dark');
function show(what){tabs.forEach(tab=>tab.setAttribute('aria-pressed',tab.dataset.show===what));document.querySelector('table').hidden=what==='output';document.getElementById('output').hidden=what!=='output';
document.querySelectorAll('tbody tr').forEach(row=>{row.hidden=what==='failed'&&row.dataset.result!=='Failed'})}
tabs.forEach(tab=>{tab.onclick=()=>show(tab.dataset.show)});show('@first@');
</script></body></html>"""


def results_page(result: Mapping[str, Any], output: str) -> str:
    words = {True: ("Passed", "good"), False: ("Failed", "bad"), None: ("Skipped", "skip")}
    rows = [f'<tr data-result="{words[row["passed"]][0]}"><td class="{words[row["passed"]][1]}">{words[row["passed"]][0]}</td><td>{html.escape(row["name"])}'
            + (f"<pre>{html.escape(row['detail'])}</pre>" if row["detail"] else "") + f"</td><td>{row['seconds']:g}</td></tr>" for row in result["rows"]]
    facts = [datetime.fromisoformat(result["started"]).strftime("%B %d, %Y, %H:%M"), f"{result['seconds']:g} seconds", result["computer"],
             f"commit {result['commit']}" if result["commit"] else "", f"model {result['model']}" if result["model"] else "no model"]
    parts = {"title": html.escape(f"{result['name']}: {result['status']}"), "name": html.escape(result["name"]), "headline": html.escape(headline(result)),
             "tone": "good" if result["status"] == PASSED else "bad", "facts": html.escape(" · ".join(filter(None, facts))),
             "note": f"<p>{html.escape(result['note'])}</p>" if result["note"] else "", "failed": str(result["failed"]), "count": str(len(rows)),
             "rows": "".join(rows), "output": html.escape(output[-200_000:]), "first": "failed" if result["failed"] else "all" if rows else "output"}
    return re.sub(r"@([a-z]+)@", lambda match: parts[match[1]], PAGE)


def open_page(page: Path) -> None:
    webbrowser.open(page.resolve().as_uri())


# The menu and the commands ------------------------------------------------------------------------

def earlier() -> list[tuple[Path, dict[str, Any]]]:
    found = []
    for path in sorted(folder().glob("*/result.json"), reverse=True):
        with contextlib.suppress(OSError, ValueError):
            found.append((path.parent / "index.html", json.loads(path.read_text(encoding="utf-8"))))
    return found


def listed() -> str:
    lines = []
    for number, test in enumerate(TESTS, 1):
        lines.append(f"{number:>3}  {test.name:<42} up to {test.minutes:g} min{', takes the mouse' if test.mouse else ''}")
        lines.append(f"     {test.id}: {test.about}")
    return "\n".join(lines)


def past() -> str:
    return "\n".join(f"{result['started'][:16].replace('T', ' ')}  {result['name']:<42} {headline(result)}" for _, result in earlier()[:20]) or "No results yet."


def menu() -> int:
    while True:
        print(f"\nTESTING SHELL\n\n{listed()}\n\n  r  earlier results\n  o  open the newest results\n  q  leave\n")
        try:
            answer = input("Which one? ").strip().lower()
            if answer == "q":
                return 0
            if answer == "r":
                print(f"\n{past()}")
            elif answer == "o":
                if newest := earlier()[:1]:
                    open_page(newest[0][0])
                else:
                    print("No results yet.")
            elif answer.isdigit() and 0 < int(answer) <= len(TESTS):
                test, target = TESTS[int(answer) - 1], ""
                if any("{target}" in word for word in test.command) and ":" not in (target := input("Which model (NODE_ID:MODEL_ID)? ").strip()):
                    print("That is not a node and a model, so nothing was started.")
                    continue
                print(about(test, target))
                said = input("Is this computer free, and may it take the mouse now (yes)? " if test.mouse else "Press Return to start, or n to go back. ").strip().lower()
                if said == "yes" or not (said or test.mouse):
                    run(test, target, announced=True)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parts = parser.add_subparsers(dest="part")
    parts.add_parser("list", help="the tests it knows")
    parts.add_parser("results", help="earlier runs")
    parts.add_parser("open", help="the results page of the newest run")
    one = parts.add_parser("run", help="run one test")
    one.add_argument("test", nargs="?", help="its id in the list")
    one.add_argument("--target", default="", help="NODE_ID:MODEL_ID, for a test with a model")
    one.add_argument("--this-computer-is-free", action="store_true", help="its person has said so, for this run")
    one.add_argument("--name", help="for a command of your own: what it is, in a few words")
    one.add_argument("--minutes", type=float, default=5, help="for a command of your own: the longest it may take")
    one.add_argument("--mouse", action="store_true", help="for a command of your own: it takes the mouse and keyboard")
    words = list(sys.argv[1:] if argv is None else argv)
    own = words[words.index("--") + 1:] if "--" in words else []
    args = parser.parse_args(words[:words.index("--")] if "--" in words else words)
    if args.part is None:
        return menu()
    if args.part == "list":
        print(listed())
        return 0
    if args.part == "results":
        print(past())
        return 0
    if args.part == "open":
        newest = earlier()[:1]
        if newest:
            open_page(newest[0][0])
        else:
            print("No results yet.")
        return 0 if newest else 1
    if own:
        if args.test or not args.name or args.minutes <= 0:
            one.error("a command of your own needs --name, and --minutes above 0")
        test = Test(args.name, args.name, "", args.minutes, tuple(own), mouse="shell" if args.mouse else "")
    else:
        test = next((item for item in TESTS if item.id == args.test), None) or one.error(f"which test? {', '.join(item.id for item in TESTS)}")
    if test.mouse and not args.this_computer_is_free:
        one.error("nothing was started: this test takes the mouse, so it needs --this-computer-is-free")
    if any("{target}" in word for word in test.command) and ":" not in args.target:
        one.error("nothing was started: this test needs --target NODE_ID:MODEL_ID")
    return {PASSED: 0, STOPPED: 130, CANCELLED: mouse_alert.CANCELLED, NOT_STARTED: mouse_alert.NOT_SHOWN}.get(run(test, args.target)["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
