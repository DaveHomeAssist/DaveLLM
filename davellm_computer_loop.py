"""Live Computer Use runs: look, choose one action, do it, look again.

One coroutine drives each run from its click check to its end, over a DaveHarness of its own, so a
long run is never dropped by the shared run store. Screenshots stay out of the transcript and only
the newest one goes to the model. A pause ends with a fresh look at the screen. Stop latches the
action gate before anything else, so no later mouse or keyboard event can be sent.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, MutableMapping

import numpy as np

import davellm_computer_use as computer_use
from davellm_computer_use import (
    ACTION_TOOLS, ALL_COMPUTER_TOOLS, GRID, OBSERVE_TOOLS, ActionRecord, ComputerUseError, Frame, Look, RunLog,
    classify_action, encode_png, frame_point,
)
from davellm_computer_skills import SkillSet
from davellm_run_context import CONTINUE_NUDGE, TEXT_CALL_NUDGE, wrote_tool_call_as_text
from daveharness import ApprovalDecision, Harness, InMemoryRunStore, RunBudget, RunRequest

SESSION_EVENT_LIMIT = 400
KEPT_SESSIONS = 32  # finished runs whose record the Live view can still open
MODES = ("observe", "step", "live")
UNLIMITED = sys.maxsize
TEN_YEARS = 315_360_000.0
CONTROL_LOOKUP_SECONDS = 2.0
NO_PROGRESS_LIMIT = 5  # actions in a row that lead to nothing new on the screen
SETTLE_SECONDS = 1.0  # how long an app gets to show what an action did before the screen counts as unchanged
SETTLE_LOOK_SECONDS = 0.2
STILL_SECONDS = 1.0  # how long a screen that did change gets to finish changing
EXPECT_SECONDS = 5.0  # how long the result an action was meant to have gets to appear
EMPTY_REPLIES_KEPT = 20
MISS_LIMIT = 2  # clicks in a row that landed beside their control before the person is asked instead
CLICKING_TOOLS = frozenset({"computer.click", "computer.drag"})

SYSTEM_PROMPT = (
    "You are DaveLLM Computer Use. You operate this PC from screenshots, one action per reply. "
    f"Give every point on a scale from 0 to {GRID}: x is 0 at the left edge of the screenshot and {GRID} at the "
    f"right edge, y is 0 at the top edge and {GRID} at the bottom edge. x and y are two separate numbers. "
    "Aim for the middle of the control. For every click, drag and typed text, set target to the visible name "
    "of the control and set intent to what this one action does by itself: routine or navigate for ordinary steps, "
    "which includes typing into a field and ticking a box, and send, submit, delete, close, purchase or admin for an "
    "action that itself sends, submits, deletes, closes, buys or changes settings. When a step should open, close or bring up a window, name that window in expect_window or expect_gone; "
    "the next screenshot then waits for it. Typed text is added to what a field already holds. When a field still shows "
    "text that should not stay, select all of it first with the select all shortcut, and type in the next action. "
    "When something is too small to read, look at that part with computer.zoom. "
    "After each action, read the next screenshot and check that it worked before going on. Never say an "
    "action ran unless its result says so. When the task is done, or you cannot do it, answer in one or two plain "
    "sentences without a tool call."
)


def system_prompt() -> str:
    """The instructions for a run, with what the model must know about the desktop it is on."""
    return SYSTEM_PROMPT + computer_use.RUNTIME.driver.prompt_note


NEXT_STEP = (
    f"Points run from 0 to {GRID} across and 0 to {GRID} down. Reply with the next action, or a short final summary."
)
FIRST_ACTION_ONLY = "Only the first action in your last reply was carried out. Choose the next one from this screenshot. "
OUTCOME_NOTES = {
    "met": "What you expected happened: {text}. ",
    "timed_out": "What you expected did not happen within {seconds:g} seconds: {text}. Work out why before going on. ",
    "already": "What you expected was already true before your last action ({text}), so check this screenshot instead. ",
}
CLOSE_UP = (
    "It is a close-up of part of the screen, and points run across this close-up only. "
    "For a point from the whole screen, set screenshot to {whole}. "
)
NOTHING_CHANGED = (
    "Nothing on the screen changed after your last action. Copying, saving and moving the pointer can look like that. "
    "Otherwise it had no effect: do not repeat it. Try another control or another way, or say that you cannot go on. "
)
FIELD_LOOKS_THE_SAME = (
    "Nothing on the screen changed after your last action. It clicked a text field, and a field that was already active "
    "looks the same after a click. Do not click it again. If you meant to type there, use computer.type now. "
)

PAUSED_NOTE = "Not sent: the user paused the run first. Look at the new screenshot before choosing again."
OPEN_CALL_NOTES = {
    "approval_rejected": "Not sent: the user said no to this action. Do not repeat it; choose another way or stop.",
    "approval_expired": "Not sent: nobody approved it in time. Look at the new screenshot before choosing again.",
}
MISSED_NOTE = (
    "Not sent: your point is beside the control you named. The desktop finds “{target}” with its middle at x {x}, y {y} "
    "on {picture}. Look at the new screenshot, then aim there if that is the control you want."
)
INTERRUPTED_NOTE = "Interrupted before it finished. Look at the new screenshot to see what happened."


class SessionEnded(Exception):
    """Ends a run with a status and a sentence the person can act on."""

    def __init__(self, status: str, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason


@dataclass(frozen=True)
class ClickCheck:
    """How well a model hit the practice targets, and the scale its points are read on."""

    space: str
    hits: int
    targets: int

    @property
    def asks(self) -> bool:
        return self.hits < self.targets

    def to_dict(self) -> dict[str, Any]:
        return {"space": self.space, "hits": self.hits, "targets": self.targets, "asks": self.asks}


@dataclass
class ComputerEvent:
    sequence: int
    kind: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"sequence": self.sequence, "kind": self.kind, **self.payload}


@dataclass
class ComputerSession:
    run_id: str
    user_id: str
    mode: str
    prompt: str
    node_id: str
    model: str
    started_at: float
    log: RunLog = field(default_factory=RunLog)
    step_limit: int | None = None
    time_limit: float | None = None
    failure_limit: int = 5
    carried: int = 0  # messages from before the last Continue, whose failures no longer count
    history_chars: int = 24_000
    skills: SkillSet | None = None
    status: str = "running"
    reason: str = ""
    finished: bool = False
    paused: bool = False
    step: int = 0
    steps_used: int = 0  # since the start or the last Continue, which is what a step limit counts
    thought: str = ""
    summary: str = ""
    click_check: ClickCheck | None = None
    pending: dict[str, Any] | None = None
    decision: str | None = None
    dropped_calls: bool = False
    looks: list[Look] = field(default_factory=list)  # the last two different screens
    looked_at: int = 0  # how much of the history had happened at the last look
    unchanged: int = 0  # actions in a row that led to nothing new on the screen
    misses: int = 0  # clicks in a row that landed beside the control they named
    empty_replies: list[dict[str, Any]] = field(default_factory=list)  # why the model's last answers held no action
    ending: SessionEnded | None = None
    task: asyncio.Task | None = None
    harness: Harness | None = None
    harness_run_id: str = ""
    events: list[ComputerEvent] = field(default_factory=list)
    waiters: list[asyncio.Queue] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    sequence: int = 0
    _worked: float = 0.0
    _working_since: float | None = None

    @property
    def stopped(self) -> bool:
        return self.status == "stopped"

    @property
    def worked(self) -> float:
        """Seconds spent working. Pauses and waiting for an approval do not count."""
        running = 0.0 if self._working_since is None else time.monotonic() - self._working_since
        return self._worked + running

    def update(self, **values: Any) -> None:
        """Change what the run is doing, keep its working clock right, and wake whoever waits on it."""
        for name, value in values.items():
            setattr(self, name, value)
        self._worked, self._working_since = self.worked, None
        if not self.finished and not self.paused and self.status in {"checking", "running"}:
            self._working_since = time.monotonic()
        self.changed.set()

    def restart_clock(self) -> None:
        self._worked, self._working_since, self.steps_used = 0.0, None, 0

    def restart_progress(self) -> None:
        self.looks, self.unchanged = [], 0

    def snapshot(self) -> dict[str, Any]:
        frame = self.log.frame
        history = list(self.log.history)
        return {
            "run_id": self.run_id,
            "mode": self.mode,
            "status": "paused" if self.paused and not self.finished else self.status,
            "reason": self.reason,
            "finished": self.finished,
            "can_continue": self.finished and self.status != "completed",
            "step": self.step,
            "elapsed_s": round(self.worked, 3),
            "thought": self.thought,
            "summary": self.summary,
            "prompt": self.prompt,
            "node_id": self.node_id,
            "model": self.model,
            "step_limit": self.step_limit,
            "time_limit": self.time_limit,
            "skills": None if self.skills is None else self.skills.to_dict(),
            "click_check": None if self.click_check is None else self.click_check.to_dict(),
            "empty_replies": list(self.empty_replies),
            "pending": self.pending,
            "frame": None if frame is None else {**frame.metadata(), "number": self.log.frame_number},
            "overlay": _overlay(history, frame),
            "history": [
                {
                    "action": item.name, "preview": item.preview, "result": item.result, "window": item.window,
                    "status": item.status, "screen_x": item.screen_x, "screen_y": item.screen_y,
                    "consequential": item.consequential,
                    "expected": None if item.expected is None else asdict(item.expected),
                }
                for item in history
            ],
        }


def _overlay(history: list[Any], frame: Frame | None) -> dict[str, Any] | None:
    action = next((item for item in reversed(history) if item.name in ACTION_TOOLS), None)
    if action is None:
        return None
    overlay = {
        "action": action.name, "preview": action.preview, "result": action.result, "status": action.status,
        "window": action.window, "screen_x": action.screen_x, "screen_y": action.screen_y,
        "screen_x2": action.screen_x2, "screen_y2": action.screen_y2, "consequential": action.consequential,
    }
    if (frame is not None and action.screen_x is not None and action.screen_y is not None
            and frame.shows(action.screen_x, action.screen_y)):  # a close-up may show another part
        overlay["frame_x"], overlay["frame_y"] = frame_point(action.screen_x, action.screen_y, frame)
    return overlay


# Registry ----------------------------------------------------------------------------------------

SESSIONS: dict[str, ComputerSession] = {}
STOP_COUNT = 0  # a run that is still being checked starts only if nobody pressed Stop meanwhile


def get_session(run_id: str) -> ComputerSession | None:
    return SESSIONS.get(run_id)


def active_session() -> ComputerSession | None:
    """The run that holds the desktop. There is never more than one."""
    return next((session for session in SESSIONS.values() if not session.finished), None)


def add_session(session: ComputerSession) -> None:
    SESSIONS[session.run_id] = session
    finished = [run_id for run_id, item in SESSIONS.items() if item.finished]
    for run_id in finished[:max(0, len(finished) - KEPT_SESSIONS)]:
        SESSIONS.pop(run_id)


def selected_tools_for_mode(mode: str) -> tuple[str, ...]:
    return OBSERVE_TOOLS if mode == "observe" else ALL_COMPUTER_TOOLS


def emit(session: ComputerSession, kind: str, **payload: Any) -> ComputerEvent:
    session.sequence += 1
    event = ComputerEvent(session.sequence, kind, payload)
    session.events.append(event)
    if len(session.events) > SESSION_EVENT_LIMIT:
        session.events = session.events[-SESSION_EVENT_LIMIT:]
    for queue in list(session.waiters):
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass
    return event


# What the person can do to a run -------------------------------------------------------------------

def pause_session(session: ComputerSession) -> None:
    """Hold before the next action. A waiting approval is withdrawn: Resume looks at the screen again."""
    if session.finished or session.paused:
        return
    session.update(paused=True, pending=None, status="running")
    emit(session, "paused", status="paused", step=session.step)


def resume_session(session: ComputerSession) -> None:
    if session.finished or not session.paused:
        return
    session.restart_progress()  # you may have used the PC meanwhile
    session.log.zoom = None
    session.update(paused=False)
    emit(session, "resumed", status="running")


def end_session(session: ComputerSession, status: str, reason: str = "", summary: str = "") -> None:
    if session.finished:
        return
    session.update(status=status, reason=reason, summary=summary[:4000], finished=True, paused=False, pending=None)
    emit(session, "terminal", status=status, reason=reason, summary=session.summary, step=session.step)


def halt_session(session: ComputerSession, status: str, reason: str) -> None:
    """End a run from outside it: block input first, then stop the work."""
    computer_use.RUNTIME.stop()
    end_session(session, status, reason)
    if session.task is not None:
        session.task.cancel()


def stop_active_session() -> list[str]:
    """Emergency Stop. The gate closes even when no run is known, and the runs that ended are named."""
    global STOP_COUNT
    STOP_COUNT += 1
    computer_use.RUNTIME.stop()
    session = active_session()
    if session is None:
        return []
    halt_session(session, "stopped", "You stopped it. Nothing more will be sent.")
    return [session.run_id]


async def wait_if_paused(session: ComputerSession) -> None:
    while session.paused:
        session.changed.clear()
        await session.changed.wait()


# Messages -------------------------------------------------------------------------------------------

def trim_history(messages: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Keep the instructions, the task and the newest steps that fit in `limit` characters."""
    first_user = next((index for index, item in enumerate(messages) if item.get("role") == "user"), len(messages) - 1)
    head, steps = messages[:first_user + 1], []
    for message in messages[first_user + 1:]:
        if message.get("role") == "tool" and steps:
            steps[-1].append(message)  # a result stays with the call it answers
        else:
            steps.append([message])
    kept: list[list[dict[str, Any]]] = []
    room = limit - len(json.dumps(head))
    for step in reversed(steps):
        room -= len(json.dumps(step))
        if room < 0 and kept:
            break
        kept.append(step)
    return head + [message for step in reversed(kept) for message in step]


def close_open_calls(messages: list[dict[str, Any]], note: str) -> list[dict[str, Any]]:
    """Answer any call that never got a result, so the model learns what became of it."""
    answered = {item.get("tool_call_id") for item in messages if item.get("role") == "tool"}
    closed: list[dict[str, Any]] = []
    for message in messages:
        closed.append(message)
        for call in message.get("tool_calls") or []:
            if call.get("id") not in answered:
                closed.append({
                    "role": "tool", "tool_call_id": call.get("id"), "name": call["function"]["name"],
                    "content": json.dumps({"status": "error", "result": "", "error": note}),
                })
    return closed


def failures_in_a_row(messages: list[dict[str, Any]]) -> int:
    count = 0
    for message in reversed(messages):
        if message.get("role") != "tool":
            continue
        try:
            failed = bool(json.loads(message.get("content") or "{}").get("error"))
        except (AttributeError, ValueError):
            failed = False
        if not failed:
            break
        count += 1
    return count


def _numbers(value: Any) -> list[float]:
    """The numbers in what a model wrote for one coordinate: 512, "512", "[915, 887]" or [915, 887]."""
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, (int, float)) and not isinstance(item, bool)]
    if isinstance(value, str) and re.fullmatch(r"[\s\[\](),;\d.+-]+", value):
        return [float(item) if "." in item else int(item) for item in re.findall(r"-?\d+(?:\.\d+)?", value)]
    return []


def repair_arguments(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Read points written as a pair or a box in one field. Anything unclear is left for the schema to refuse."""
    fixed = {key: value for key, value in arguments.items() if key != "space"}
    for x_key, y_key in (("x", "y"), ("x2", "y2")):
        if x_key not in fixed:
            continue
        across, down = _numbers(fixed[x_key]), _numbers(fixed.get(y_key))
        if len(across) == 4 and name == "computer.click":
            fixed[x_key], fixed[y_key] = (across[0] + across[2]) / 2, (across[1] + across[3]) / 2
        elif len(across) == 4 and name == "computer.zoom" and x_key == "x":
            fixed.update(zip(("x", "y", "x2", "y2"), across))
        elif len(across) == 2:
            fixed[x_key], fixed[y_key] = across
        elif len(across) == 1 and len(down) == 1:
            fixed[x_key], fixed[y_key] = across[0], down[0]
    for key in ("dx", "dy", "count", "monitor", "screenshot"):
        if isinstance(fixed.get(key), str) and re.fullmatch(r"\s*-?\d+\s*", fixed[key]):
            fixed[key] = int(fixed[key])
    return fixed


def one_action(result: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Keep the first call only, with readable arguments and an id of its own. True when others were dropped."""
    message = result.get("message") if isinstance(result.get("message"), dict) else {}
    calls = message.get("tool_calls") or []
    if not calls:
        return result, False
    call = dict(calls[0]) if isinstance(calls[0], dict) else {}
    function = dict(call.get("function") or {})
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            pass
    if isinstance(arguments, dict):
        function["arguments"] = repair_arguments(str(function.get("name") or ""), arguments)
    call.update(id=f"call_{uuid.uuid4().hex}", function=function)
    return {**result, "message": {**message, "tool_calls": [call]}}, len(calls) > 1


def _picture(png: bytes, text: str) -> dict[str, Any]:
    return {"role": "user", "content": text, "images": [base64.b64encode(png).decode("ascii")]}


# Click check ------------------------------------------------------------------------------------------

PRACTICE_SIZE = (1280, 720)
PRACTICE_TARGETS = {
    "the red square": (1100, 110), "the blue square": (180, 610),
    "the green square": (900, 560), "the black square": (420, 250),
}
PRACTICE_COLORS = {
    "the red square": (214, 40, 40), "the blue square": (36, 84, 214),
    "the green square": (24, 140, 60), "the black square": (20, 20, 20),
}
PRACTICE_REACH = 12  # half the side of a target, about half a small toolbar button
PRACTICE_HIT = PRACTICE_REACH + 4  # good models land a pixel or two past the edge; weak ones nearly always miss by 28 or more


def practice_png() -> bytes:
    """A plain window with a sidebar, a toolbar and lines of text. On an empty page, weak models look better than they are."""
    width, height = PRACTICE_SIZE
    image = np.full((height, width, 3), 240, dtype=np.uint8)
    image[:44], image[14:30, 20:200] = (44, 54, 80), (190, 198, 215)  # title bar
    image[44:150, 240:], image[150:152, 240:] = (226, 230, 238), (170, 176, 188)  # toolbar
    image[44:, :238], image[44:, 238:240] = (250, 250, 252), (170, 176, 188)  # sidebar
    image[180:690, 280:1240] = 255  # page
    for y in range(80, 700, 48):
        image[y:y + 12, 30:140] = (176, 182, 194)
    for y in range(210, 670, 34):
        image[y:y + 10, 480:680 + (y * 7) % 330] = (196, 200, 208)
    for name, (x, y) in PRACTICE_TARGETS.items():
        image[y - PRACTICE_REACH:y + PRACTICE_REACH, x - PRACTICE_REACH:x + PRACTICE_REACH] = PRACTICE_COLORS[name]
    return encode_png(image.tobytes(), width, height)


async def check_clicks(session: ComputerSession, ask: "AskModel", schemas: list[dict[str, Any]]) -> ClickCheck:
    """Ask the model to click known squares, and find the scale its answers are on."""
    width, height = PRACTICE_SIZE
    picture = practice_png()
    click = [schema for schema in schemas if schema["function"]["name"] == "computer.click"]
    hits = {"grid": 0, "scaled": 0}
    for name, (x, y) in PRACTICE_TARGETS.items():
        await wait_if_paused(session)
        result, _ = one_action(await ask([
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": f"Click {name}."},
            _picture(picture, NEXT_STEP),
        ], click))
        calls = (result.get("message") or {}).get("tool_calls") or [{}]
        arguments = (calls[0].get("function") or {}).get("arguments")
        across, down = (_numbers(arguments.get(key)) for key in ("x", "y")) if isinstance(arguments, dict) else ([], [])
        if len(across) != 1 or len(down) != 1:
            continue
        for space, scale_x, scale_y in (("grid", width / GRID, height / GRID), ("scaled", 1, 1)):
            if abs(across[0] * scale_x - x) <= PRACTICE_HIT and abs(down[0] * scale_y - y) <= PRACTICE_HIT:
                hits[space] += 1
    space = "scaled" if hits["scaled"] > hits["grid"] else "grid"
    return ClickCheck(space, hits[space], len(PRACTICE_TARGETS))


# Driving a run ------------------------------------------------------------------------------------------

AskModel = Callable[..., Awaitable[dict[str, Any]]]  # messages, schemas, less_thinking=False


def approval_seconds_left(pending: Any) -> float:
    return (datetime.fromisoformat(pending.expires_at) - datetime.now(timezone.utc)).total_seconds()


async def _look(session: ComputerSession) -> str:
    """Take the next screenshot once the last action has had its effect, and say what became of that action.

    A result the model named decides when to look. Only without one does the screen itself: wait for a first
    change, then for it to stop. A still screen alone proves little, because an app is still before it reacts.
    """
    runtime = computer_use.RUNTIME
    done = session.log.history[session.looked_at:]
    session.looked_at = len(session.log.history)
    acted = next((item for item in reversed(done)
                  if item.name in ACTION_TOOLS and item.status in {"done", "partial"}), None)
    named = False
    if acted is not None and acted.status == "done" and acted.expectation is not None and acted.expected is None:
        acted.expected = await asyncio.to_thread(
            runtime.await_result, acted.expectation, EXPECT_SECONDS, runtime.gate.token(), lambda: session.paused,
        )
        named = True
    look = await asyncio.to_thread(runtime.look)
    before = session.looks[-1] if session.looks else None
    same = before is not None and await asyncio.to_thread(runtime.same_screen, before, look)
    began, changed_at, still = time.monotonic(), None, False
    while acted is not None and not session.paused:
        now = time.monotonic()
        if same:  # an app may need a moment to show what happened, unless it was already given time
            left = 0.0 if named else began + SETTLE_SECONDS - now
        else:
            changed_at = changed_at or now
            left = 0.0 if still else changed_at + STILL_SECONDS - now
        if left <= 0:
            break
        await asyncio.sleep(min(SETTLE_LOOK_SECONDS, left))
        last, look = look, await asyncio.to_thread(runtime.look)
        still = await asyncio.to_thread(runtime.same_screen, last, look)
        if not still:  # a screen like the last one compares with `before` as that one did
            same = before is not None and await asyncio.to_thread(runtime.same_screen, before, look)
    # Going back to the screen before that is no progress either: a menu that opens and closes, a blinking text cursor.
    seen = same or any([await asyncio.to_thread(runtime.same_screen, item, look) for item in session.looks[:-1]])
    if not seen:
        session.unchanged = 0
    elif acted is not None:
        session.unchanged += 1
    if not same:
        session.looks = [*session.looks[-1:], look]
    if acted is None:
        return ""
    outcome = acted.expected
    note = OUTCOME_NOTES.get(outcome.status, "").format(text=outcome.text, seconds=round(outcome.seconds, 1)) if outcome else ""
    return note + (_nothing_changed(acted) if same else "")


def _nothing_changed(acted: ActionRecord) -> str:
    """What to say about an action that left the screen as it was. A plain click on a text field may well have worked."""
    clicked = acted.name == "computer.click" and acted.arguments.get("button") in {None, "left"} and (
        acted.arguments.get("count") in {None, 1})
    return FIELD_LOOKS_THE_SAME if clicked and acted.role == "text field" else NOTHING_CHANGED


def _is_empty(result: dict[str, Any]) -> bool:
    message = result.get("message") if isinstance(result.get("message"), dict) else {}
    return not message.get("tool_calls") and not str(message.get("content") or "").strip()


def _keep_empty(session: ComputerSession, result: dict[str, Any], wrote_call: bool) -> None:
    """Note why an answer held no action: how it ended and how long it was, never what the model wrote or thought."""
    message = result.get("message") if isinstance(result.get("message"), dict) else {}
    reason = result.get("done_reason")
    counts = {name: value if type(value := result.get(source)) is int and value >= 0 else None
              for name, source in (("prompt_tokens", "prompt_eval_count"), ("generated_tokens", "eval_count"))}
    session.empty_replies = [*session.empty_replies, {
        "step": session.step, "wrote_call": wrote_call, "done_reason": reason[:40] if isinstance(reason, str) else None,
        **counts, "thinking_chars": len(str(message.get("thinking") or "")),
    }][-EMPTY_REPLIES_KEPT:]


def _tell_skills(session: ComputerSession) -> None:
    emit(session, "skills", **session.skills.to_dict())


async def _choose_skills(session: ComputerSession, ask: AskModel) -> None:
    """Ask the model once which skills the task needs. A run that continues keeps the ones it has."""
    skills = session.skills
    if skills is None or skills.chosen is not None:
        return
    answer = "none"
    if skills.choices:
        await wait_if_paused(session)
        try:
            result = await ask(skills.question(session.prompt), [])
        except SessionEnded as exc:
            if exc.status != "model_error":
                raise
            result = {}  # no use as an answer, which takes every skill
        message = result.get("message") if isinstance(result.get("message"), dict) else {}
        answer = str(message.get("content") or "")
    skills.choose(answer)
    _tell_skills(session)


def _with_skills(session: ComputerSession, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The transcript with the skills added to its instructions. They are never stored in it, so they can change."""
    skills = session.skills
    if skills is None:
        return messages
    if not skills.recovering and (session.unchanged or failures_in_a_row(messages[session.carried:])):
        skills.recovering = True  # for the rest of the run
        _tell_skills(session)
    first, *rest = messages
    return [{**first, "content": first["content"] + skills.prompt()}, *rest]


async def _choose(session: ComputerSession, ask: AskModel, messages: list[dict], schemas: list[dict]) -> dict:
    """One look at the screen and one reply from the model."""
    if session.log.review_failure:
        raise SessionEnded("error", session.log.review_failure)
    await wait_if_paused(session)
    if failures_in_a_row(messages[session.carried:]) >= session.failure_limit:
        raise SessionEnded("error_budget", f"{session.failure_limit} actions in a row failed, so it stopped trying.")
    try:
        note = await _look(session)
        while session.paused:  # paused during that look, so it may be out of date
            await wait_if_paused(session)
            note = await _look(session)
        whole = min(session.log.pictures, default=session.step)
        if session.log.zoom is not None:
            await asyncio.to_thread(computer_use.RUNTIME.zoomed)
    except ComputerUseError as exc:
        raise SessionEnded("error", str(exc)) from exc
    if session.unchanged >= NO_PROGRESS_LIMIT:
        raise SessionEnded(
            "no_progress", f"{NO_PROGRESS_LIMIT} actions in a row led to nothing new on the screen, so it stopped trying.",
        )
    frame = session.log.frame
    session.step += 1
    session.steps_used += 1
    computer_use.RUNTIME.shown(session.step)
    emit(session, "frame", step=session.step, number=session.log.frame_number, **frame.metadata())
    text = (
        f"{FIRST_ACTION_ONLY if session.dropped_calls else ''}"
        f"{note}Screenshot {session.step}, monitor {frame.monitor.id}. "
        f"{CLOSE_UP.format(whole=whole) if frame.region else ''}{NEXT_STEP}"
    )
    sent = [*trim_history(_with_skills(session, messages), session.history_chars), _picture(await asyncio.to_thread(lambda: frame.png), text)]
    result = await ask(sent, schemas)
    wrote_call = wrote_tool_call_as_text(result)
    if wrote_call or _is_empty(result):
        _keep_empty(session, result, wrote_call)
        nudge = TEXT_CALL_NUDGE if wrote_call else CONTINUE_NUDGE
        # Out of room while thinking: the same question again would likely end the same way.
        too_long = result.get("done_reason") == "length" and session.empty_replies[-1]["thinking_chars"] > 0
        result = await ask([*sent, {"role": "system", "content": nudge}], schemas, less_thinking=too_long)
        wrote_again = wrote_tool_call_as_text(result)
        if wrote_again or _is_empty(result):
            _keep_empty(session, result, wrote_again)
            if wrote_again:
                raise SessionEnded("model_error", "The model described an action instead of doing it, twice.")
            if result.get("done_reason") == "length":
                raise SessionEnded("model_error", "The model reached its output limit before it chose an action.")
            raise SessionEnded("model_error", "The model answered with nothing, twice.")
    message = result.get("message") if isinstance(result.get("message"), dict) else {}
    result, session.dropped_calls = one_action(result)
    content = str(message.get("content") or "").strip()
    if content:
        session.thought = content[:2000]
        emit(session, "thought", step=session.step, thought=session.thought)
    return result


async def _describe(session: ComputerSession, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """What an action would do and whether it must ask, judged with the real control under its point."""
    reasons: list[str] = []
    control: dict[str, str] | None = None
    try:
        control = await asyncio.to_thread(computer_use.RUNTIME.expect, name, arguments, CONTROL_LOOKUP_SECONDS)
    except asyncio.TimeoutError:
        reasons.append("the app under the pointer is not answering")
    if session.log.review_required:
        reasons.append("the previous target could not be verified and needs a fresh review")
    check = session.click_check
    if name in CLICKING_TOOLS and check is not None and check.asks:
        reasons.append(f"this model missed {check.targets - check.hits} of {check.targets} practice clicks")
    view = classify_action(name, arguments, control, reasons, computer_use.RUNTIME.driver.keys)
    session.log.described = view
    return {**view, "control": control}


class Missed(str):
    """An answer that sends a click back to the model, with where its control really is."""


async def _missed(session: ComputerSession, arguments: dict[str, Any], control: dict[str, str] | None) -> str:
    """What to tell the model when its click is beside the control it names, or nothing to go on as usual.

    Only a control with that very name close by proves a slip. Without one, the person is asked as before.
    """
    target = str(arguments.get("target") or "").strip()
    if session.misses >= MISS_LIMIT or not target or not control or not computer_use.missed_its_target(target, control):
        return ""
    try:
        place = await asyncio.wait_for(asyncio.to_thread(computer_use.RUNTIME.nearby, arguments), CONTROL_LOOKUP_SECONDS)
    except asyncio.TimeoutError:
        return ""
    if not place:
        return ""
    close_up = computer_use.RUNTIME.frame_for(arguments).region
    return MISSED_NOTE.format(target=target[:80], x=place[0], y=place[1],
                              picture="the screenshot of the whole screen" if close_up else "that screenshot")


async def _answer(session: ComputerSession, pending: Any) -> str:
    """approve, reject, expired, look_again when the run was paused in between, or what to tell a click that missed."""
    arguments = pending.arguments if isinstance(pending.arguments, dict) else {}
    view = await _describe(session, pending.tool_name, arguments)
    if pending.tool_name == "computer.click" and not session.paused:
        note = await _missed(session, arguments, view["control"])
        if note:
            session.misses += 1
            emit(session, "missed", tool=pending.tool_name, preview=view["summary"])
            return Missed(note)
    session.misses = 0
    deadline = time.monotonic() + approval_seconds_left(pending)
    if not session.paused:
        if session.mode == "live" and not view["consequential"]:
            emit(session, "approved", tool=pending.tool_name, preview=view["summary"], auto=True)
            return "approve"
        session.update(status="waiting_approval", decision=None, pending={
            "call_id": pending.call_id, "tool_name": pending.tool_name, "arguments": arguments,
            "digest": pending.digest, "definition_fingerprint": pending.definition_fingerprint,
            "permission": pending.permission, "nonce": pending.nonce, "expires_at": pending.expires_at,
            "preview": view["preview"], "consequential": view["consequential"],
        })
        emit(session, "approval", tool=pending.tool_name, preview=view["preview"], consequential=view["consequential"])
    while True:
        if session.paused:
            await wait_if_paused(session)
            return "look_again"
        if session.decision:
            if session.decision == "approve":
                session.log.review_required = False
            return session.decision
        if session.pending is None:
            return "look_again"  # paused and resumed before this woke
        left = deadline - time.monotonic()
        if left <= 0:
            return "expired"
        session.changed.clear()
        try:
            await asyncio.wait_for(session.changed.wait(), left)
        except asyncio.TimeoutError:
            pass


def decide_session(session: ComputerSession, decision: str) -> None:
    """Record the person's answer. The run acts on it, so the request does not wait for the next model call."""
    tool = (session.pending or {}).get("tool_name")
    session.update(decision=decision, pending=None, status="running")
    emit(session, "decision", decision=decision, tool=tool)


def _end_from(session: ComputerSession, result: Any) -> None:
    snapshot = result.snapshot
    if result.status == "completed":
        end_session(session, "completed", summary=str(snapshot.last_content or ""))
    elif result.status == "step_limit":
        end_session(session, "step_limit", f"It reached the step limit you set ({session.step_limit}).")
    elif result.status == "approval_rejected":
        end_session(session, "approval_rejected", "You said no to the last action, so it was not sent.")
    elif result.status == "run_expired":
        end_session(session, "approval_expired", APPROVAL_EXPIRED)
    elif result.status in {"model_error", "model_timeout"}:
        end_session(session, result.status, "The model call failed.")
    else:
        end_session(session, "error", f"The run ended unexpectedly ({result.reason_code}).")


APPROVAL_EXPIRED = "Nobody answered the approval within 5 minutes, so the action was not sent."


async def _run_from(session: ComputerSession, messages: list[dict], registry: Any, ask: AskModel) -> list[dict] | None:
    """Run until the end, or return the transcript to start again from after a pause."""
    steps = UNLIMITED
    if session.step_limit is not None:
        steps = session.step_limit - session.steps_used
        if steps < 1:
            raise SessionEnded("step_limit", f"It reached the step limit you set ({session.step_limit}).")

    async def invoke(transcript: list[dict], schemas: list[dict]) -> dict:
        try:
            return await _choose(session, ask, transcript, schemas)
        except SessionEnded as exc:
            session.ending = exc  # the harness reports every failure here as model_error
            raise

    harness = Harness(
        registry=registry, invoke_model=invoke, model_timeout_seconds=TEN_YEARS,
        store=InMemoryRunStore(max_runs=1, max_bytes=UNLIMITED, ttl_seconds=TEN_YEARS),
    )
    run_id = f"{session.run_id}_{uuid.uuid4().hex[:8]}"
    session.harness, session.harness_run_id, session.ending = harness, run_id, None
    catalog = registry.public_catalog()
    result = await harness.start(RunRequest.create(
        messages, run_id=run_id, model_id=session.model,
        budget=RunBudget(model_steps=steps, errors=UNLIMITED, tool_calls=None, total_wall_seconds=None,
                         tool_output_bytes=None, transcript_bytes=None),
        allowed_permissions=tuple(sorted({
            catalog[name]["permission"] for name in selected_tools_for_mode(session.mode)
        })),
    ))
    while result.status == "approval_required" and result.snapshot is not None:
        pending = result.snapshot.pending_call
        answer = await _answer(session, pending)
        if answer == "look_again":
            return close_open_calls(result.snapshot.transcript, PAUSED_NOTE)
        if isinstance(answer, Missed):
            return close_open_calls(result.snapshot.transcript, answer)
        if answer == "expired":
            raise SessionEnded("approval_expired", APPROVAL_EXPIRED)
        result = await harness.decide(ApprovalDecision(
            run_id=run_id, call_id=pending.call_id, digest=pending.digest,
            definition_fingerprint=pending.definition_fingerprint, permission=pending.permission,
            nonce=pending.nonce, decision_id=f"decision_{uuid.uuid4().hex}", decision=answer,
            issued_at=datetime.now(timezone.utc).isoformat(), expires_at=pending.expires_at,
        ))
    if session.log.review_failure:  # the last allowed step may end without another model call
        raise SessionEnded("error", session.log.review_failure)
    if session.ending is not None:
        raise session.ending
    _end_from(session, result)
    return None


def transcript(session: ComputerSession) -> list[dict[str, Any]]:
    """What Continue starts from: everything so far, with any unfinished call explained."""
    saved = session.harness.snapshot(session.harness_run_id).snapshot if session.harness is not None else None
    if saved is None:
        return [{"role": "system", "content": system_prompt()}, {"role": "user", "content": session.prompt}]
    return close_open_calls(saved.transcript, OPEN_CALL_NOTES.get(session.status, INTERRUPTED_NOTE))


async def _keep_time(session: ComputerSession) -> None:
    while not session.finished:
        left = (session.time_limit or 0) - session.worked
        if left <= 0:
            halt_session(session, "time_limit", f"It reached the time limit you set ({session.time_limit:g} seconds).")
            return
        await asyncio.sleep(min(left, 0.2))


async def run_session(
    session: ComputerSession, messages: list[dict[str, Any]], *, registry: Any, ask: AskModel,
    checks: MutableMapping[Any, ClickCheck], check_key: Any,
) -> None:
    """Drive one run to its end. Every way out leaves a status and a reason."""
    session.log.mode = session.mode
    timer = asyncio.create_task(_keep_time(session)) if session.time_limit is not None else None
    try:
        if session.mode != "observe":
            session.click_check = checks.get(check_key)
            if session.click_check is None:
                session.update(status="checking")
                emit(session, "checking", status="checking")
                session.click_check = await check_clicks(session, ask, registry.model_schemas())
                if not session.click_check.asks:
                    checks[check_key] = session.click_check  # a poor result is measured again next time
            session.log.space = session.click_check.space
            emit(session, "click_check", **session.click_check.to_dict())
        session.update(status="running")
        await _choose_skills(session, ask)
        remaining: list[dict[str, Any]] | None = messages
        while remaining is not None:
            remaining = await _run_from(session, remaining, registry, ask)
    except SessionEnded as exc:
        end_session(session, exc.status, exc.reason)
    except asyncio.CancelledError:
        end_session(session, "stopped", "DaveLLM closed while it was running.")
        raise
    except Exception:
        end_session(session, "error", "Something went wrong inside DaveLLM, so the run stopped.")
    finally:
        session.restart_progress()
        session.log.pictures = {}
        session.log.focused = computer_use.UNREAD_WINDOW
        session.log.expected = session.log.drop = None
        if timer is not None:
            timer.cancel()
