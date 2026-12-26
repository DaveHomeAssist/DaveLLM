"""What a chat keeps of the steps of a finished tool run, so that they are still there after a restart.

The full steps live in the router's memory and in the tab that watched the run. This module makes the
copy that goes into the conversations file beside the chat: what each call was asked and what it gave
back, with recognized secrets hidden and long text shortened. The copy is for the reader only. It is kept
apart from the messages, so no model reads it back.
"""
from __future__ import annotations

import json
import re
from typing import Any

from davellm_toolpack import _SENSITIVE

# Characters, not bytes. The app shows at most 4,000 characters of a step, so more would not be seen.
STEP_INPUT_CHARS = 2_000
STEP_OUTPUT_CHARS = 4_000
STEP_ERROR_CHARS = 500
RUN_CHARS = 40_000
CHAT_CHARS = 200_000

HIDDEN = "[hidden]"
DETAIL_KEYS = ("input", "output", "error")

_SECRET_WORD = (
    r"(?:password|passwd|passphrase|(?<=[_-])pass|(?<![a-z])pwd|credentials?|authorization|token|secret|"
    r"(?:api|access|private|secret)[_-]?key)"
)
_SECRET_KEY = re.compile(rf"{_SECRET_WORD}$", re.I)
# A value after a secret's name, as settings files, JSON and code write it. The name stays readable.
# The quotes can be escaped, when such a file is itself a text inside JSON. A quote that is never closed
# hides the rest of its line.
_NAMED_SECRET = re.compile(
    rf"({_SECRET_WORD}(?:\\*[\"'])?\s*[:=]\s*)(?:"
    r"(\\+[\"'])[^\n]*?(?:\2|(?=\n)|\Z)|"
    r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|[\"'][^\n]*|"
    r"(?:Bearer|Basic|Token)\s+\S+|Digest\s[^\n]*|[^\s,;]+)", re.I)
_URL_PASSWORD = re.compile(r"(://[^\s/:@]*:)[^\s/@]+(?=@)")


_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_KEY_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")
_KEY_LINE = re.compile(r"\s*(?:[A-Za-z0-9+/=]*|(?:Proc-Type|DEK-Info):.*)\s*")


def _hide_text(text: str) -> str:
    # Whole keys go first: hiding `PRIVATE_KEY=-----BEGIN` by its name would leave the rest unrecognized.
    text = _KEY_BLOCK.sub(HIDDEN, text)
    text = _NAMED_SECRET.sub(lambda found: found.group(1) + HIDDEN, text)
    return _SENSITIVE.sub(lambda found: found.group() if HIDDEN in found.group() else HIDDEN,
                          _URL_PASSWORD.sub(rf"\g<1>{HIDDEN}", text))


def _hide(value: Any, key: list[bool] | None = None) -> Any:
    """`value` with its secrets hidden. `key` says whether a private key is open.

    A tool that gives a file line by line spreads a key over the entries of a list, so entries share it.
    """
    if isinstance(value, dict):
        return {name: HIDDEN if isinstance(item, (str, list, dict)) and _SECRET_KEY.search(str(name)) else _hide(item, key)
                for name, item in value.items()}
    if isinstance(value, list):
        key = [False]
        return [_hide(item, key) for item in value]
    if not isinstance(value, str):
        return value
    if key is None:
        return _hide_text(value)
    if key[0]:
        if end := _KEY_END.search(value):
            key[0] = False
            return HIDDEN + _hide_text(value[end.end():])
        if _KEY_LINE.fullmatch(value):
            return HIDDEN
    key[0] = any(not _KEY_END.search(found.group()) for found in _KEY_BLOCK.finditer(value))
    return _hide_text(value)


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}… [{len(text) - limit:,} more characters not saved]"


def _shorten(value: Any, limit: int) -> Any:
    if isinstance(value, dict):
        return {key: _shorten(item, limit) for key, item in value.items()}
    if isinstance(value, list):
        return [_shorten(item, limit) for item in value]
    return _cut(value, limit) if isinstance(value, str) else value


def saved_text(value: Any, limit: int) -> str:
    """The text to keep of `value`. Half a character, which no answer can carry, becomes a question mark."""
    return _saved_text(value, limit).encode("utf-8", "replace").decode("utf-8")


def _saved_text(value: Any, limit: int) -> str:
    """`value` as the text to keep: secrets hidden first, then long strings shortened to fit `limit`.

    Shortening the strings inside keeps the JSON whole, so the app can still say how many matches or lines
    a step gave. Only a value with too many parts is cut as plain text.
    """
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
        if not isinstance(parsed, (dict, list)):
            return _cut(_hide_text(value if isinstance(value, str) else json.dumps(value)), limit)
        parsed = _hide(parsed)
        for part in (limit, limit // 2, limit // 4, limit // 20):
            text = json.dumps(_shorten(parsed, part), ensure_ascii=False)
            if len(text) <= limit:
                return text
        return _cut(json.dumps(parsed, ensure_ascii=False), limit)
    except (ValueError, TypeError, RecursionError):
        return _cut(_hide_text(str(value)), limit)


def step_details(arguments: Any, outcome: dict[str, Any]) -> dict[str, str]:
    """The part of a saved step that says what the call was asked and what came back."""
    details = {"input": saved_text(arguments if arguments is not None else {}, STEP_INPUT_CHARS)}
    if outcome.get("result"):
        details["output"] = saved_text(outcome["result"], STEP_OUTPUT_CHARS)
    if outcome.get("error"):
        details["error"] = saved_text(str(outcome["error"]), STEP_ERROR_CHARS)
    return details


def _size(call: dict[str, Any]) -> int:
    return sum(len(call.get(key, "")) for key in DETAIL_KEYS)


def _fit(calls: list[dict[str, Any]], room: int) -> tuple[list[dict[str, Any]], int]:
    """The calls with details for as many of the last ones as `room` holds, and the room that is left."""
    kept = []
    for call in reversed(calls):
        size = _size(call)
        if size > room:
            room = 0  # every earlier step goes too, so what is kept has no gaps
            call = {key: value for key, value in call.items() if key not in DETAIL_KEYS} | {"dropped": True}
        else:
            room -= size
        kept.append(call)
    return kept[::-1], room


def within_limits(activity: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """A chat's saved runs inside the two limits. The newest runs, and their last steps, keep their details.

    A step that loses its details keeps its name, status and duration and is marked `dropped`. The runs
    passed in are not changed. Keys are the places of the questions in the chat.
    """
    room, fitted = CHAT_CHARS, {}
    for place in sorted(activity, key=int, reverse=True):
        run = activity[place]
        allowed = min(room, RUN_CHARS)
        calls, left = _fit(run.get("calls") or [], allowed)
        # Once a run did not fit the chat's room, older ones get none.
        room = 0 if left == 0 and allowed == room else room - sum(map(_size, calls))
        fitted[place] = {**run, "calls": calls}
    return {place: fitted[place] for place in activity}
