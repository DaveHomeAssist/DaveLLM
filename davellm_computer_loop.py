"""Live Computer Use sessions: observe, reason, act, verify.

Each session owns one DaveHarness run. Screenshots stay out of the harness
transcript and are attached only for the next model call. Pause waits at
the next model step. Stop latches the action gate first so no later mouse
or keyboard event can commit.
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import davellm_computer_use as computer_use
from davellm_computer_use import (
    ACTION_TOOLS,
    ALL_COMPUTER_TOOLS,
    OBSERVE_TOOLS,
    classify_action,
    thumbnail_png,
)

SESSION_EVENT_LIMIT = 400
KEEP_RECENT_IMAGES = 1
MODES = ("observe", "step", "live")
HIGH_RISK_TOOLS = frozenset({"computer.type", "computer.key", "computer.drag"})


SYSTEM_PROMPT = (
    "You are DaveLLM Computer Use. You operate the local desktop from screenshots. "
    "Coordinates are pixels of the latest scaled screenshot unless you set space to "
    "normalized (0-1) or screen (physical pixels). After each action, read the next "
    "screenshot and verify the result. Routine navigation, reading, clicking, and typing "
    "may proceed in Live Auto. Any action that sends a message, submits a form, deletes, "
    "closes unsaved work, changes system settings, or uses a risky hotkey must set intent "
    "to send, submit, delete, close, or admin and name the target so the user can approve "
    "it. Never claim an action ran unless the tool result says it did. Stop when the task "
    "is done."
)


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
    status: str = "running"
    paused: bool = False
    stopped: bool = False
    step: int = 0
    thought: str = ""
    summary: str = ""
    error: str = ""
    events: list[ComputerEvent] = field(default_factory=list)
    waiters: list[asyncio.Queue] = field(default_factory=list)
    resume_event: asyncio.Event = field(default_factory=asyncio.Event)
    sequence: int = 0

    def snapshot(self) -> dict[str, Any]:
        frame = computer_use.RUNTIME.frame
        action = computer_use.RUNTIME.last_action
        elapsed = round(time.time() - self.started_at, 3)
        overlay = None
        if action is not None:
            overlay = {
                "action": action.name,
                "screen_x": action.screen_x,
                "screen_y": action.screen_y,
                "screen_x2": action.screen_x2,
                "screen_y2": action.screen_y2,
                "window": action.window,
                "result": action.result,
                "preview": action.preview,
                "consequential": action.consequential,
            }
            if frame is not None and action.screen_x is not None and action.screen_y is not None:
                from davellm_computer_use import frame_point
                fx, fy = frame_point(action.screen_x, action.screen_y, frame)
                overlay["frame_x"] = fx
                overlay["frame_y"] = fy
        return {
            "run_id": self.run_id,
            "mode": self.mode,
            "status": self.ui_status(),
            "paused": self.paused,
            "stopped": self.stopped,
            "step": self.step,
            "elapsed_s": elapsed,
            "thought": self.thought,
            "summary": self.summary,
            "error": self.error,
            "prompt": self.prompt,
            "node_id": self.node_id,
            "model": self.model,
            "frame": None if frame is None else frame.metadata(),
            "overlay": overlay,
            "history": [
                {
                    "action": item.name,
                    "preview": item.preview,
                    "result": item.result,
                    "window": item.window,
                    "screen_x": item.screen_x,
                    "screen_y": item.screen_y,
                    "consequential": item.consequential,
                }
                for item in computer_use.RUNTIME.history
            ],
        }

    def ui_status(self) -> str:
        if self.stopped:
            return "stopped"
        if self.status in {"completed", "cancelled", "error", "step_limit", "error_budget",
                           "budget_exceeded", "approval_rejected", "run_expired",
                           "model_timeout", "model_error", "cancellation_failed", "run_conflict"}:
            if self.status == "completed":
                return "completed"
            if self.status == "cancelled":
                return "stopped"
            return "stopped" if self.stopped else self.status
        if self.paused:
            return "paused"
        if self.status == "approval_required":
            return "waiting_approval"
        if self.status in {"created", "running", "cancelling"}:
            return "running"
        return self.status or "idle"


SESSIONS: dict[str, ComputerSession] = {}


def selected_tools_for_mode(mode: str) -> tuple[str, ...]:
    if mode == "observe":
        return OBSERVE_TOOLS
    return ALL_COMPUTER_TOOLS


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


def get_session(run_id: str) -> ComputerSession | None:
    return SESSIONS.get(run_id)


def drop_session(run_id: str) -> None:
    SESSIONS.pop(run_id, None)


async def wait_if_paused(session: ComputerSession) -> None:
    while session.paused and not session.stopped:
        session.resume_event.clear()
        emit(session, "paused", status="paused", step=session.step)
        await session.resume_event.wait()
    if session.stopped:
        raise asyncio.CancelledError()


def prepare_messages(messages: list[dict[str, Any]], session: ComputerSession) -> list[dict[str, Any]]:
    """Attach only the latest screenshot and drop older image payloads."""
    frame = computer_use.RUNTIME.capture()
    session.step += 1
    image_b64 = base64.b64encode(frame.png).decode("ascii")
    cleaned: list[dict[str, Any]] = []
    for message in messages:
        item = {key: value for key, value in message.items() if key != "images"}
        cleaned.append(item)
    observation = {
        "role": "user",
        "content": (
            f"Screenshot {session.step}: {frame.scaled_width}x{frame.scaled_height} scaled from "
            f"{frame.physical_width}x{frame.physical_height} physical pixels on monitor "
            f"{frame.monitor.id} at {frame.monitor.scale:.2f}x DPI scale. "
            "Reply with the next tool call or a short final summary."
        ),
        "images": [image_b64],
    }
    cleaned.append(observation)
    emit(
        session, "frame",
        step=session.step,
        scaled_width=frame.scaled_width,
        scaled_height=frame.scaled_height,
        physical_width=frame.physical_width,
        physical_height=frame.physical_height,
        dpi=frame.monitor.dpi,
        scale=frame.monitor.scale,
        monitor=frame.monitor.id,
    )
    return cleaned


def note_model_result(session: ComputerSession, result: dict[str, Any]) -> None:
    message = result.get("message") if isinstance(result, dict) else None
    if not isinstance(message, dict):
        return
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        session.thought = content.strip()[:2000]
        emit(session, "thought", step=session.step, thought=session.thought)
    calls = message.get("tool_calls") or []
    for call in calls:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict):
            continue
        name = str(function.get("name") or "")
        arguments = function.get("arguments") or {}
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {}
        classification = classify_action(name, arguments if isinstance(arguments, dict) else {})
        emit(
            session, "action",
            step=session.step,
            tool=name,
            preview=classification["preview"],
            consequential=classification["consequential"],
            arguments={key: arguments[key] for key in arguments if key in {
                "x", "y", "x2", "y2", "text", "keys", "key", "intent", "target", "button", "title",
            }} if isinstance(arguments, dict) else {},
        )


def should_auto_approve(session: ComputerSession, tool_name: str, arguments: dict[str, Any]) -> bool:
    if session.mode != "live" or session.stopped or session.paused:
        return False
    if tool_name not in ACTION_TOOLS:
        return False
    return not classify_action(tool_name, arguments)["consequential"]


def pause_session(session: ComputerSession) -> None:
    if session.stopped:
        return
    session.paused = True
    session.resume_event.clear()
    emit(session, "paused", status="paused")


def resume_session(session: ComputerSession) -> None:
    if session.stopped:
        return
    session.paused = False
    session.resume_event.set()
    emit(session, "resumed", status="running")


def stop_session(session: ComputerSession) -> None:
    session.stopped = True
    session.paused = False
    computer_use.RUNTIME.stop()
    session.resume_event.set()
    session.status = "stopped"
    emit(session, "stopped", status="stopped")


def finish_session(session: ComputerSession, status: str, summary: str = "") -> None:
    session.status = status
    if summary:
        session.summary = summary[:4000]
    emit(session, "terminal", status=session.ui_status(), summary=session.summary, step=session.step)


def frame_png() -> bytes | None:
    frame = computer_use.RUNTIME.frame
    if frame is None:
        return None
    return frame.png


def frame_thumb() -> bytes | None:
    frame = computer_use.RUNTIME.frame
    if frame is None:
        return None
    return thumbnail_png(frame)
