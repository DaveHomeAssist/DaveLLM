"""DL-TOOLUX-01: what a tool run knows before its first step, and the nudges after a bad step.

The context names the date, the tool root's layout and the node ids so the model can look things
up instead of guessing them. It never carries node URLs, file contents or protected names: the
folder map comes from ``walk_tree``, which skips secrets, ignored folders and escaping symlinks.

DLQ-35: the map also names the Markdown files one folder further down, because the guides a
request asks for by title usually sit there. That level only takes the room the first two leave
inside the same entry and size limits.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from davellm_files import WalkEntry, walk_tree

RUN_CONTEXT_MAX_ENTRIES = 120
RUN_CONTEXT_MAX_MAP_CHARS = 3_000
RUN_CONTEXT_DEEPER_SCAN_ENTRIES = 2_000  # entries the look one folder further down may visit in all
MARKDOWN_SUFFIXES = (".md", ".markdown")
MORE_ENTRIES = "(more entries not shown)"
FILE_TOOL_PREFIXES = ("file.", "md.", "git.", "code.", "secret.", "agent.claim.")
NODE_TOOL_PREFIXES = ("cluster.", "ollama.", "node.", "model.", "route.")
WORKING_RULES = (
    "Look before you guess: list or search for a file, node or name you have not seen in this run.",
    "Make the tool calls the request needs without announcing a plan first.",
    "When you have what you need, answer the user directly and briefly, and say what you could not find.",
)
CONTINUE_NUDGE = (
    "You have the tool results above. Continue: make the next tool call the request still needs, "
    "or answer the user directly."
)
TEXT_CALL_NUDGE = (
    "Your last reply wrote a tool call as text, so it did not run. Make it as a structured tool call, "
    "or answer the user directly."
)
# DLQ-114: how long a slow node needs to read the results and write an answer. The one measured reply
# of gpt-oss:20b on such a node took 142 s; a full 2,048 token answer takes it about 200 s.
ANSWER_RESERVE_SECONDS = 240.0
ANSWER_RESERVE_SHARE = 0.4  # the most of a shorter limit that is kept back
ANSWER_NOW = (
    "Time for this run is almost up, so no more tools can be used. Answer the user now from the tool "
    "results above. Say plainly what you did not get to check or finish. Do not write a tool call."
)
# A tool call some models (qwen3-coder) leave at the end of the reply text instead of returning one.
# Only a call-shaped ending counts: markup quoted in code or mentioned in prose is an answer.
_CODE = re.compile(r"```.*?```|~~~.*?~~~|`[^`\n]*`", re.S)
_TRAILING_CLOSERS = re.compile(r"(?:\s*</(?:function|tool_call)>)+\s*\Z")
_XML_CALL = re.compile(r"<function=[A-Za-z0-9_.\-]+>(?:\s*<parameter=[A-Za-z0-9_.\-]+>[\s\S]*?</parameter>)*\s*")
_JSON_CALL = re.compile(r"<tool_call>\s*(\{[\s\S]*\})\s*(?:</tool_call>)?\s*")


def _deeper_markdown(
    root: Path, folders: Sequence[WalkEntry], entries_left: int, chars_left: int,
) -> tuple[dict[str, str], bool]:
    """One line per second-level folder that holds Markdown files, and whether any were left out.

    ``folders`` are the second-level folder entries in map order. Names are added while the entry
    and size limits of the map allow, and the scan itself stops at its own entry budget.
    """
    lines: dict[str, str] = {}
    scan_left = RUN_CONTEXT_DEEPER_SCAN_ENTRIES
    for folder in folders:
        if scan_left <= 0:
            return lines, True
        try:
            walk = walk_tree(folder.path, root, max_depth=1, max_entries=scan_left, include_dirs=False)
        except (OSError, ValueError):  # removed or replaced while the map was built
            continue
        scan_left -= len(walk.entries)
        names = [entry.display.rpartition("/")[2] for entry in walk.entries
                 if entry.kind == "file" and entry.display.lower().endswith(MARKDOWN_SUFFIXES)]
        line = ""
        for name in names:
            grown = f"{line}, {name}" if line else f"  {folder.display}/: {name}"
            cost = len(grown) - len(line) + (0 if line else 1)  # a new line also costs its line break
            if entries_left <= 0 or cost > chars_left:
                if line:
                    lines[folder.display] = line
                return lines, True
            line, entries_left, chars_left = grown, entries_left - 1, chars_left - cost
        if line:
            lines[folder.display] = line
        if walk.truncated:
            return lines, True
    return lines, False


def folder_map(root: Path) -> str:
    """Top-level entries of ``root`` with the names inside each folder, root-relative and bounded.

    An indented line under a folder names the Markdown files one folder further down (DLQ-35).
    """
    walk = walk_tree(root, root, max_depth=2, max_entries=RUN_CONTEXT_MAX_ENTRIES)
    children: dict[str, list[str]] = {}
    second_level: dict[str, list[WalkEntry]] = {}
    for entry in walk.entries:
        if entry.depth == 2:
            parent, _, name = entry.display.rpartition("/")
            children.setdefault(parent, []).append(name + ("/" if entry.kind == "dir" else ""))
            if entry.kind == "dir":
                second_level.setdefault(parent, []).append(entry)
    top = [entry for entry in walk.entries if entry.depth == 1]
    lines = []
    for entry in top:
        if entry.kind == "dir":
            inside = children.get(entry.display, [])
            lines.append(f"{entry.display}/" + (f" ({', '.join(inside)})" if inside else ""))
        else:
            lines.append(entry.display)
    text = "\n".join(lines)
    if len(text) > RUN_CONTEXT_MAX_MAP_CHARS:
        text = text[:RUN_CONTEXT_MAX_MAP_CHARS].rsplit("\n", 1)[0]
        return text + "\n" + MORE_ENTRIES
    if walk.truncated:
        return text + "\n" + MORE_ENTRIES
    deeper, left_out = _deeper_markdown(
        root, [folder for entry in top for folder in second_level.get(entry.display, [])],
        RUN_CONTEXT_MAX_ENTRIES - len(walk.entries), RUN_CONTEXT_MAX_MAP_CHARS - len(text),
    )
    if deeper:
        lines = []
        for entry, line in zip(top, text.split("\n")):
            lines.append(line)
            lines.extend(deeper[folder.display] for folder in second_level.get(entry.display, [])
                         if folder.display in deeper)
        text = "\n".join(lines)
    return text + "\n" + MORE_ENTRIES if left_out else text


def _wants(selected: set[str], prefixes: Sequence[str]) -> bool:
    return not selected or any(name.startswith(prefixes) for name in selected)


def tool_run_context(
    *, now: datetime, roots: Sequence[Path], node_ids: Sequence[str], selected_tools: Iterable[str],
) -> str:
    """The system message a lifecycle run starts with. An empty selection means every tool."""
    selected = set(selected_tools)
    offset = now.strftime("%z")
    zone = f"UTC{offset[:3]}:{offset[3:]}" if offset else "local time"
    parts = [
        "Tool run context from DaveLLM, not from the user.",
        f"Now: {now:%A %Y-%m-%d %H:%M} {now.tzname() or ''} ({zone}).".replace("  ", " "),
    ]
    if roots and _wants(selected, FILE_TOOL_PREFIXES):
        if len(roots) == 1:
            parts.append("Files: give paths relative to the tool root. Its entries, with what each folder holds; "
                         "an indented line names the Markdown files one folder further down:\n"
                         + (folder_map(roots[0]) or "(empty)"))
        else:
            parts.append("Files: several tool roots are configured, so give absolute paths inside one of: "
                         + ", ".join(str(root) for root in roots))
    if node_ids and _wants(selected, NODE_TOOL_PREFIXES):
        parts.append("Cluster node ids: " + ", ".join(node_ids) + ".")
    parts.append("Working rules:\n" + "\n".join(f"- {rule}" for rule in WORKING_RULES))
    return "\n\n".join(parts)


def with_run_context(messages: Sequence[Mapping[str, Any]], context: str) -> list[dict[str, Any]]:
    """Insert the context after the leading system messages, so the primary one stays first."""
    items = [dict(message) for message in messages]
    index = next((i for i, message in enumerate(items) if message.get("role") != "system"), len(items))
    return [*items[:index], {"role": "system", "content": context}, *items[index:]]


def answer_reserve(run_seconds: float, step_seconds: float) -> float:
    """The last seconds of a run that are kept for its answer (DLQ-114)."""
    return min(ANSWER_RESERVE_SECONDS, ANSWER_RESERVE_SHARE * run_seconds, ANSWER_RESERVE_SHARE * step_seconds)


def has_tool_results(messages: Sequence[Mapping[str, Any]]) -> bool:
    """True when a tool has answered since the user's last message."""
    for message in reversed(messages):
        if message.get("role") in ("tool", "user"):
            return message["role"] == "tool"
    return False


def needs_continue_nudge(messages: Sequence[Mapping[str, Any]], reply: Mapping[str, Any]) -> bool:
    """True when the step after tool results came back with neither text nor a tool call."""
    message = reply.get("message") if isinstance(reply.get("message"), Mapping) else {}
    content = message.get("content")
    return (bool(messages) and messages[-1].get("role") == "tool"
            and not message.get("tool_calls")
            and not (isinstance(content, str) and content.strip()))


def looks_like_text_tool_call(content: Any) -> bool:
    """True when the reply ends in a tool call written as text, which never ran and is not an answer.

    The XML form (``<function=name>`` with ``<parameter=...>`` parts) must run to the end of the
    reply and have a parameter or a closing ``</function>``; the JSON form must be a ``<tool_call>``
    object with a string ``name``. Code blocks and inline code are ignored first.
    """
    if not isinstance(content, str):
        return False
    text = _CODE.sub("", content).rstrip()
    start = text.rfind("<function=")
    if start >= 0:
        tail = text[start:]
        call = _TRAILING_CLOSERS.sub("", tail)
        if _XML_CALL.fullmatch(call) and ("<parameter=" in call or "</function>" in tail):
            return True
    start = text.rfind("<tool_call>")
    if start >= 0 and (match := _JSON_CALL.fullmatch(text[start:])):
        try:
            payload = json.loads(match.group(1))
        except ValueError:
            return False
        return isinstance(payload, dict) and isinstance(payload.get("name"), str)
    return False


def wrote_tool_call_as_text(reply: Mapping[str, Any]) -> bool:
    """True when the model put a tool call in its text and returned no structured call."""
    message = reply.get("message") if isinstance(reply.get("message"), Mapping) else {}
    return not message.get("tool_calls") and looks_like_text_tool_call(message.get("content"))
