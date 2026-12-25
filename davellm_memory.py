"""What a long chat sends to the model in place of its older messages (DLQ-91).

A prompt holds the latest messages of a chat word for word and one summary of everything before
them. This module decides where that line runs, whether a saved summary still fits the chat, and
what text a model is asked to summarize. It calls no model, reads no file and knows no route:
``app.py`` owns the model call and the saved chat.

A saved summary is a record ``{"text", "covers", "digest", ...}``. ``covers`` counts the turns it
stands for, from the start of the chat, and ``digest`` is made from those turns. A chat that was
cleared, edited or replaced no longer matches its digest, so an old summary can never describe
messages that are gone.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

RECENT_TURNS = 10  # always sent word for word, the new question included
# A summary is not written again for each message: the few messages that left the last ten since it
# was written are sent word for word too, until there are more of them than this.
HELD_TURNS = 6
HELD_TOKENS = 2000
# A summary request gives each message at least this many characters, and takes more requests otherwise.
MIN_SHARE = 300
_FRAME = 24  # the role, the blank line and the cut mark around one message
_INSTRUCTIONS = 500  # the fixed words of a request


@dataclass(frozen=True)
class HistoryPlan:
    """How one prompt splits a chat. ``start`` is the first turn sent word for word."""

    turns: List[dict]
    start: int  # 0 when the whole chat is sent
    covers: int  # turns the saved summary stands for, 0 when there is none that fits
    summary: str  # that saved summary
    due: bool  # a summary has to be written for this prompt

    @property
    def unread(self) -> List[dict]:
        """The turns before ``start`` that the saved summary does not cover."""
        return self.turns[self.covers:self.start]

    def message(self, note: str = "") -> Optional[dict]:
        """The system message that stands for the older turns, or None when all are sent."""
        if not self.start:
            return None
        parts = [summary_text(self.summary, self.covers)] if self.covers else []
        return {"role": "system", "content": "\n\n".join([*parts, *([note] if note else [])])}


def summary_text(text: str, covers: int) -> str:
    return f"Summary of the first {covers} messages of this conversation:\n{text}"


def pending_note(count: int) -> str:
    """Stands in where no model may be called: the context preview and the size check."""
    return f"[A summary of {count} earlier messages is written here when the message is sent.]"


def missing_note(count: int) -> str:
    """Tells the model what it does not have, so that it does not guess at it."""
    return f"[{count} earlier messages are not included here, because no summary of them could be written.]"


def turns_digest(turns: Sequence[dict]) -> str:
    kept = [[turn.get("role"), turn.get("content")] for turn in turns]
    return hashlib.sha256(json.dumps(kept, ensure_ascii=True).encode("ascii")).hexdigest()


def plan_history(turns: List[dict], saved: Optional[dict], count_tokens: Callable[[str], int]) -> HistoryPlan:
    """Split a chat's turns, the new question included, for one prompt."""
    boundary = len(turns) - RECENT_TURNS
    if boundary <= 0:
        return HistoryPlan(turns, 0, 0, "", False)
    covers, text = 0, ""
    if isinstance(saved, dict):
        count, words = saved.get("covers"), saved.get("text")
        if (isinstance(count, int) and 0 < count <= boundary and isinstance(words, str) and words.strip()
                and saved.get("digest") == turns_digest(turns[:count])):
            covers, text = count, words
    held = turns[covers:boundary]
    if covers and len(held) <= HELD_TURNS and sum(count_tokens(_words(turn)) for turn in held) <= HELD_TOKENS:
        return HistoryPlan(turns, covers, covers, text, False)
    return HistoryPlan(turns, boundary, covers, text, True)


def _words(turn: dict) -> str:
    content = turn.get("content")
    return content if isinstance(content, str) else str(content or "")


def _shortened(text: str, limit: int) -> str:
    """Keep the start and the end of a text that is over its share."""
    if len(text) <= limit:
        return text
    tail = limit // 3
    return f"{text[:limit - tail]} … {text[len(text) - tail:]}" if tail else text[:limit]


def _share(lengths: Sequence[int], budget: int) -> int:
    """The largest length each text may keep so that all of them fit: short texts leave room for long ones."""
    left, waiting = budget, len(lengths)
    for length in sorted(lengths):
        if length * waiting > left:
            return left // waiting
        left -= length
        waiting -= 1
    return max(lengths, default=0)


def _room(previous: str, max_chars: int) -> int:
    return max(0, max_chars - _INSTRUCTIONS - len(previous))


def next_batch(previous: str, turns: List[dict], max_chars: int) -> List[dict]:
    """The first of ``turns`` that fit one request with a readable part of each. At least one."""
    left, count = _room(previous, max_chars), 0
    for turn in turns:
        left -= min(len(_words(turn)), MIN_SHARE) + _FRAME
        if left < 0:
            break
        count += 1
    return turns[:max(1, count)]


def summary_request(previous: str, turns: Sequence[dict], max_chars: int) -> List[dict]:
    """The messages that ask a model to summarize ``turns`` on top of the summary it already has.

    Every turn is in it. When they do not all fit in ``max_chars``, the long ones are cut in the
    middle and none is left out. A list from ``next_batch`` keeps the whole request in that size.
    """
    texts = [_words(turn) for turn in turns]
    limit = _share([len(text) for text in texts], max(0, _room(previous, max_chars) - _FRAME * len(texts)))
    lines = "\n\n".join(f"{turn.get('role', '')}: {_shortened(text, limit)}" for turn, text in zip(turns, texts))
    earlier = f"Summary so far:\n{previous}\n\nMessages after it:\n\n" if previous else ""
    return [
        {"role": "system", "content": "You summarize prior chat turns concisely."},
        {"role": "user", "content": (
            "Summarize the earlier conversation below in at most 200 words, so that it can go on without the "
            "messages themselves. Keep facts, names, numbers, decisions and open questions"
            + (", those of the summary so far included" if previous else "")
            + ". Write only the summary.\n\n" + earlier + lines
        )},
    ]
