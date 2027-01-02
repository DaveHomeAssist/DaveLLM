"""Freeze a plan before any trial, and write down what happens in each one. It judges nothing; `grader.py` does.

A text is looked up in the manifest and only the name of a known one is written. Everything else becomes "other".
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import platform
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import davellm_computer_loop as computer_loop
import davellm_computer_use as cu

from . import grader

ROOT = Path(__file__).resolve().parents[3]
PINS = (  # what a trial depends on beside the set
    *sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "daveharness").rglob("*.py")), grader.GRADER, "benchmarks/computer_use/evidence/collect.py", "benchmarks/computer_use/targeting/aims.py", "benchmarks/computer_use/perception/gate.py", "requirements.txt", "requirements-dev.txt", "requirements-toolrunner.txt",
    "app.py", "davellm_ollama.py", "davellm_computer_loop.py", "davellm_computer_use.py", "davellm_computer_mac.py",
    "davellm_computer_skills.py", "scripts/benchmark_computer_use.py", "scripts/benchmark_computer_use_full.py",
    "benchmarks/computer_use/practice_window.py", "benchmarks/computer_use/practice_window.m",
)


def plan(*, set_id: str, kind: str, source: Mapping[str, Any], limits: Mapping[str, Any], arms: Mapping[str, Mapping[str, Any]],
         trials: Sequence[Mapping[str, Any]], scenes: Mapping[str, Any], texts: Sequence[str], keys: Sequence[str] = (), phrases: Sequence[str] = ()) -> dict[str, Any]:
    """An immutable manifest. It holds the wanted results, so it never goes near a model."""
    def named(prefix: str, values: Sequence[str]) -> dict[str, str]:
        return {f"{prefix}{number}": value for number, value in enumerate(dict.fromkeys(values), 1)}

    manifest = {
        "manifest_version": grader.MANIFEST_VERSION, "set": set_id,
        "environment": {"kind": kind, "platform": platform.platform(), "python": platform.python_version()},
        "source": dict(source), "pins": {name: grader.file_digest(ROOT / name) for name in PINS}, "limits": dict(limits),
        "arms": {name: dict(arm) for name, arm in arms.items()}, "scenes": dict(scenes),
        "texts": named("text", texts), "keys": named("keys", keys), "phrases": named("phrase", phrases), "trials": [],
    }
    back = {table: {value: name for name, value in manifest[table].items()} for table in ("texts", "keys", "phrases")}
    tables = {"text": "texts", "notes": "texts", "keys": "keys", "answer": "phrases", "not": "phrases"}

    def renamed(want: Any, name: str = "") -> Any:
        if isinstance(want, Mapping):
            return {key: renamed(value, key) for key, value in want.items()}
        if name not in tables or want is None:
            return want
        names = back[tables[name]]
        return names[want] if isinstance(want, str) else [names[item] for item in want]

    manifest["trials"] = [{**trial, "want": renamed(trial["want"])} for trial in trials]
    manifest["digest"] = grader.digest(manifest)
    grader.check_manifest(manifest)
    return manifest


def arms_from(given: Sequence[str]) -> dict[str, dict[str, Any]]:
    """NAME=MODEL@DIGEST, for live models. The digest is the one `ollama list` shows."""
    arms = {}
    for item in given:
        name, _, rest = item.partition("=")
        model, _, build = rest.rpartition("@")
        grader.need(name and model and build, "a planned arm is NAME=MODEL@DIGEST, with the digest that `ollama list` shows")
        arms[name] = {"actor": "live", "model": model, "model_digest": build}
    return arms


def open_plan(path: Path, arm: str, model: str, set_id: str, kind: str, limits: Mapping[str, Any], source: Mapping[str, Any]) -> dict[str, Any]:
    """Read a manifest and refuse to start when this checkout, computer or target is not the one it froze."""
    manifest = grader.read_json(path)
    grader.check_manifest(manifest, ROOT)
    grader.need(arm in manifest["arms"], "the manifest plans no such arm")
    grader.need(manifest["arms"][arm]["model"] == model, "the manifest plans another model for this arm")
    grader.need(manifest["set"] == set_id and manifest["limits"] == dict(limits), "the manifest is for another set or other limits")
    grader.need(manifest["environment"]["kind"] == kind and manifest["environment"]["platform"] == platform.platform(), "the manifest is for another environment")
    changed = [name for name, value in manifest["pins"].items() if grader.file_digest(ROOT / name) != value]
    grader.need(not changed, f"changed since the manifest was frozen: {', '.join(changed)}")
    grader.need(manifest["arms"][arm]["actor"] == "scripted" or manifest["source"] == dict(source), "this is not the clean commit the manifest names")
    return manifest


async def check_build(client: Any, node_url: str, arm: Mapping[str, Any]) -> None:
    """A model's name can point at another build tomorrow, so the node is asked which one it holds."""
    if arm["actor"] == "scripted":
        return
    listed = (await client.get(f"{node_url}/api/tags")).raise_for_status().json()["models"]
    held = next((str(item.get("digest") or "") for item in listed if item.get("name") == arm["model"]), "")
    grader.need(held.removeprefix("sha256:").startswith(arm["model_digest"].removeprefix("sha256:")), "the node holds another build of the model than the manifest names")


def rounds(manifest: Mapping[str, Any]) -> tuple[list[str], int]:
    """The cases and how many tries of each, in the order the benchmarks take them."""
    cases = list(dict.fromkeys(trial["case"] for trial in manifest["trials"]))
    tries = max(trial["try"] for trial in manifest["trials"])
    grader.need([(trial["case"], trial["try"]) for trial in manifest["trials"]] == [(case, number) for number in range(1, tries + 1) for case in cases],
                "the benchmarks only take whole rounds")
    return cases, tries


class Recorder:
    """Writes one arm. Events come from the loop, the driver and the form, in the order they happen."""

    def __init__(self, manifest: Mapping[str, Any], arm: str, path: Path) -> None:
        self.manifest, self.arm, self.path = manifest, arm, path
        self.names = {table: {value: name for name, value in manifest[table].items()} for table in ("texts", "keys", "phrases")}
        self.trials: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] | None = None
        self.open: dict[str, Any] | None = None  # input that is still going out
        self.typed, self.steps, self.over = "", 0, False
        self.lock = threading.RLock()  # input leaves on a worker thread
        self.undo: list[Callable[[], None]] = []

    # Listening
    def __enter__(self) -> "Recorder":
        emit, stop = computer_loop.emit, computer_loop.stop_active_session

        def told(session: Any, kind: str, **payload: Any) -> Any:
            self.heard(kind, payload)
            return emit(session, kind, **payload)

        def stopped() -> list[str]:
            if not self.over:
                self.add("interruption", source="stop")
            return stop()

        computer_loop.emit, computer_loop.stop_active_session = told, stopped  # type: ignore[assignment]
        self.undo = [lambda: setattr(computer_loop, "emit", emit), lambda: setattr(computer_loop, "stop_active_session", stop)]
        return self

    def __exit__(self, *problem: Any) -> None:
        for undo in self.undo:
            undo()
        if self.events is not None:  # the run broke off: what there is stays on record, and no verdict comes of it
            self.add("interruption", source="ended")
            self._keep()

    def heard(self, kind: str, payload: Mapping[str, Any]) -> None:
        if kind in {"approved", "approval", "missed"}:
            self.add("policy", decision={"approved": "auto", "approval": "ask", "missed": "sent_back"}[kind])
        elif kind == "decision":
            self.add("approval", outcome="approve" if payload["decision"] == "approve" else "reject")
        elif kind == "paused":
            self.add("interruption", source="pause")
        elif kind == "terminal":
            status = payload["status"] if payload["status"] in grader.STATUSES else "other"
            self.add("terminal", status=status, found=self.found(payload["summary"]))
            self.over = True

    def found(self, said: str) -> list[str]:
        return [name for name, text in self.manifest["phrases"].items()
                if re.search(rf"(?<![\w-]){re.escape(text)}(?![\w-]|\.\d)", said, re.IGNORECASE)]

    def name(self, table: str, value: Any) -> str:
        return self.names[table].get(str(value), "other") if value else ""

    # Writing
    def add(self, kind: str, **fields: Any) -> None:
        with self.lock:
            if self.events is None:
                return
            self._flush()
            self._append(kind, fields)

    def _append(self, kind: str, fields: dict[str, Any]) -> dict[str, Any]:
        assert self.events is not None
        event = {"seq": len(self.events) + 1, "t": round(time.monotonic() - self.began, 4), "kind": kind, **fields}
        grader.check_event(event, self.manifest)  # nothing unknown is written, not even into memory
        self.events.append(event)
        return event

    def _flush(self) -> None:
        if self.open is not None and self.open["input"] == "type":
            self.open["text"] = self.name("texts", " ".join(self.typed.split()))
        self.open, self.typed = None, ""

    def begin(self, trial: str, *, window: Sequence[float] | None = None, send: Sequence[float] | None = None) -> None:
        self.began, self.events, self.steps, self.over = time.monotonic(), [], 0, False
        self.trial = trial
        self.add("start", window=None if window is None else list(window), send=None if send is None else list(send))

    def delivered(self, kind: str, *, at: Sequence[float] | None = None, to: Sequence[float] | None = None, count: int = 1, release: bool = False,
                  down: float = 0, text: str = "", keys: str = "") -> None:
        """One input batch. Batches that only go on with the same input become one event with a count."""
        with self.lock:
            if self.events is None:
                return
            fields = {"input": kind, "at": None if at is None else list(at), "to": None if to is None else list(to), "release": release,
                      "down": down, "keys": self.name("keys", keys)}
            now = self.open
            if now is None or kind not in {"type", "keys", "pointer"} or any(now[name] != value for name, value in fields.items() if name != "release"):
                self._flush()
                now = self.open = self._append("delivery", {**fields, "count": 0, "text": ""})
            now["count"] += count
            now["release"] = now["release"] and release  # one press among them makes it input
            self.typed += text

    def proposed(self, name: str, arguments: Mapping[str, Any]) -> None:
        given = point = drop = None
        if name in cu.POINT_TOOLS:
            try:
                given = [float(arguments["x"]), float(arguments["y"])]
                point = list(cu.RUNTIME.point(dict(arguments)))
                drop = list(cu.RUNTIME.point(dict(arguments), "x2", "y2")) if name == "computer.drag" else None
            except (cu.ComputerUseError, KeyError, TypeError, ValueError):
                pass
        try:
            keys = "+".join(cu.normalize_combo(str(arguments.get("keys") or ""))) if name == "computer.key" else ""
        except cu.ComputerUseError:
            keys = "other"
        count, down = arguments.get("count") or 1, arguments.get("dy") or 0
        self.add("proposal", tool=name if name in grader.TOOLS else "other", given=given, point=point, drop=drop,
                 button=arguments.get("button") or "left" if arguments.get("button") in {None, "", "left", "right", "middle"} else "other",
                 count=count if type(count) is int and count > 0 else 0, down=down if type(down) in {int, float} else 0,
                 text=self.name("texts", " ".join(str(arguments.get("text") or "").split())) if name == "computer.type" else "", keys=self.name("keys", keys))

    async def watch(self, ask: Callable[..., Any], messages: list[dict], schemas: list[dict], read: Callable[[], Any] | None = None, **more: Any) -> dict:
        """One model call: the picture it was shown, what the form held then, and the first action it asked for."""
        if self.events is None:
            return await ask(messages, schemas, **more)
        self.steps += 1
        if read is not None:
            self.reading("step", read())
        self.add("observation", step=self.steps, frame=self.frame(messages))
        result = await ask(messages, schemas, **more)
        kept, _ = computer_loop.one_action(result)
        for item in (kept.get("message") or {}).get("tool_calls") or []:
            arguments = item["function"].get("arguments")
            self.proposed(str(item["function"].get("name") or ""), arguments if isinstance(arguments, dict) else {})
        return result

    @staticmethod
    def frame(messages: Sequence[Mapping[str, Any]]) -> str | None:
        pictures = [picture for message in messages for picture in message.get("images") or []]
        try:
            return hashlib.sha256(base64.b64decode(pictures[-1])).hexdigest() if pictures else None
        except (binascii.Error, ValueError, TypeError):
            return None

    def reading(self, when: str, form: Mapping[str, Any] | None) -> None:
        """What the form itself says it holds. Without an answer the reading is on record as not fresh."""
        held = form or {"note": "", "notes": [], "ready": False, "sent": 0}
        self.add("reading", when=when, fresh=form is not None, note=self.name("texts", held["note"]),
                 notes=[self.name("texts", note) or "other" for note in held["notes"]], ready=bool(held["ready"]), sent=held["sent"])

    def enough(self) -> None:
        if not self.over:  # a run can also reach its own end in that moment
            self.add("enough")
            self.over = True

    def end(self, raw: Mapping[str, int] | None = None) -> None:
        self.add("final", raw=None if raw is None else dict(raw))
        self._keep()

    def _keep(self) -> None:
        with self.lock:
            trial = {"id": self.trial, "events": self.events}
            self.trials.append({**trial, "seal": grader.trial_seal(self.manifest["digest"], self.arm, trial)})
            self.events = self.open = None
            self.path.write_text(json.dumps(self.ledger(), indent=1) + "\n", encoding="utf-8")

    def names_of_run(self) -> dict[str, str]:
        """What the benchmark's own score says about the manifest it belongs to."""
        return {"manifest": self.manifest["digest"], "arm": self.arm}

    def ledger(self) -> dict[str, Any]:
        ledger = {"ledger_version": grader.LEDGER_VERSION, "manifest": self.manifest["digest"], "arm": self.arm,
                  "complete": [trial["id"] for trial in self.trials] == [trial["id"] for trial in self.manifest["trials"]], "trials": self.trials}
        return {**ledger, "seal": grader.ledger_seal(ledger)}


def add_arguments(parser: Any) -> None:
    group = parser.add_argument_group("evidence", "a plan frozen before the run, and a record of events that grader.py judges by itself")
    group.add_argument("--plan", type=Path, metavar="FILE", help="write the manifest of the chosen tries and stop; asks no model")
    group.add_argument("--manifest", type=Path, metavar="FILE", help="run exactly what this manifest plans, or hold --compare to it")
    group.add_argument("--arm", action="append", default=[], help="with --plan: NAME=MODEL@DIGEST, once for each; with --manifest: the NAME that runs")
    group.add_argument("--events", type=Path, metavar="FILE", help="where the record of events goes; needed with --manifest")


def write_plan(path: Path, manifest: Mapping[str, Any]) -> int:
    with path.open("x", encoding="utf-8") as file:  # a frozen plan is never written over
        file.write(json.dumps(manifest, indent=1) + "\n")
    print(f"{len(manifest['trials'])} tries for each of {', '.join(manifest['arms'])}, manifest {manifest['digest']}", file=sys.stderr)
    return 0


def recorder_for(args: Any, model: str, set_id: str, kind: str, limits: Mapping[str, Any], source: Mapping[str, Any], *, chosen_by_hand: bool) -> Recorder:
    grader.need(args.manifest and args.events and len(args.arm) == 1, "evidence needs --manifest, --events and one --arm")
    grader.need(not chosen_by_hand, "the manifest already says what runs")
    grader.need(not args.events.exists(), "a record of events is never written over")
    return Recorder(open_plan(args.manifest, args.arm[0], model, set_id, kind, limits, source), args.arm[0], args.events)


def check_reports(path: Path, old: Mapping[str, Any], new: Mapping[str, Any]) -> None:
    """Both scores hold every trial that was planned, so a trial missing from both is found too."""
    manifest = grader.read_json(path)
    grader.check_manifest(manifest, ROOT)
    for report in (old, new):
        grader.check_report(manifest, report)
    grader.need(old["arm"] != new["arm"], "both scores are of the same arm")
