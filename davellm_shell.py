"""DaveLLM-owned, root-contained shell command and process cancellation adapter."""

from __future__ import annotations

import asyncio
import codecs
import heapq
import inspect
import json
import os
import shlex
import signal
import stat
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

# The isolated reader has no working directory or site packages on its import path.
if __name__ == "__main__":
    sys.path.append(os.path.dirname(__file__))

from davellm_files import (
    PathNotAllowed, directory_stat, has_secret_component, is_secret_name, open_admitted_file,
    pinned_directory, stat_admitted_path,
)
from daveharness import CancellableToolRunner, ExecutionContext, ToolDefinition


SAFE_COMMANDS = frozenset({"echo", "date", "pwd", "ls", "wc", "head", "tail"})
SHELL_OUTPUT_LIMIT = 2_000
_PROC = Path("/proc")
_EXITED_STATES = frozenset("ZX")


def prepare_shell_command(command: str, roots: list[Path]) -> tuple[list[str], Path]:
    """Parse one non-shell command, allowing file operands only inside a root."""
    if not command:
        raise ValueError("Missing command")
    try:
        words = shlex.split(command)
    except ValueError as exc:
        raise ValueError("Invalid command quoting") from exc
    if not words:
        raise ValueError("Missing command")
    name = words[0]
    if name not in SAFE_COMMANDS:
        raise ValueError(f"Command not whitelisted: {name}")
    if not roots:
        raise PermissionError("Shell commands require DAVE_TOOL_ROOTS")
    cwd = roots[0]
    if not cwd.is_dir():
        raise PermissionError("Shell root is unavailable")
    if name in {"echo", "date", "pwd"}:
        if name != "echo" and len(words) != 1:
            raise ValueError("Command does not accept arguments")
        return words, cwd

    options = []
    paths = []
    number_next = False
    for word in words[1:]:
        if number_next:
            if not word.isdecimal():
                raise ValueError("Invalid count argument")
            options.append(word)
            number_next = False
        elif name in {"head", "tail"} and word in {"-n", "-c"}:
            options.append(word)
            number_next = True
        elif name == "ls" and word in {"-a", "-l", "-h", "-la", "-al", "-lh"}:
            options.append(word)
        elif name == "wc" and word in {"-l", "-w", "-c"}:
            options.append(word)
        elif word.startswith("-"):
            raise ValueError("Unsupported command option")
        else:
            if has_secret_component(word):
                raise PathNotAllowed()
            try:
                candidate = (cwd / word).resolve()
            except (OSError, RuntimeError, ValueError):
                raise PathNotAllowed() from None
            if not any(candidate == root or candidate.is_relative_to(root) for root in roots):
                raise PermissionError("Access denied: path is outside DAVE_TOOL_ROOTS")
            paths.append(candidate)
    if number_next:
        raise ValueError("Missing count argument")
    if name == "ls" and not paths:
        paths.append(cwd)

    # Both shell handlers launch this argv. Neither passes descriptors through
    # exec, so bind each operand to its identity and check it on the actual open.
    argv = [sys.executable, "-I", "-S", "-B", __file__, name, json.dumps(options)]
    for path in paths:
        if has_secret_component(path):
            raise PathNotAllowed()
        try:
            info = stat_admitted_path(path)
        except OSError:
            raise PathNotAllowed() from None
        regular = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        if not regular and not (name == "ls" and stat.S_ISDIR(info.st_mode)):
            raise PathNotAllowed()
        argv.append(json.dumps([str(path), info.st_dev, info.st_ino]))
    return argv, cwd


def _tail_start(stream: BinaryIO, size: int, count: int) -> int:
    """Find the last lines in fixed blocks, even for a single very long line."""
    offset = size
    while offset:
        length = min(offset, 65_536)
        offset -= length
        stream.seek(offset)
        block = stream.read(length)
        if offset + length == size:
            block = block.removesuffix(b"\n")
        lines = block.count(b"\n")
        if lines >= count:
            return offset + len(block.rsplit(b"\n", count)[0]) + 1
        count -= lines
    return 0


def _excerpt(stream: BinaryIO, size: int, name: str, options: list[str]) -> bytes:
    unit, count = (options[-2], int(options[-1])) if options else ("-n", 10)
    if not count:
        return b""
    if unit == "-c":
        if name == "tail":
            stream.seek(max(0, size - count))
        return stream.read(min(count, size, SHELL_OUTPUT_LIMIT))
    if name == "tail":
        stream.seek(_tail_start(stream, size, count))
        return stream.read(SHELL_OUTPUT_LIMIT)
    data = stream.read(SHELL_OUTPUT_LIMIT)
    if data.count(b"\n") < count:
        return data
    return b"".join(part + b"\n" for part in data.split(b"\n")[:count])


def _counts(stream: BinaryIO, size: int, options: list[str]) -> list[int]:
    if options and set(options) == {"-c"}:
        return [size]
    lines = words = 0
    remaining = size
    in_word = False
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    while remaining:
        block = stream.read(min(remaining, 65_536))
        if not block:
            break
        remaining -= len(block)
        lines += block.count(b"\n")
        if not options or "-w" in options:
            text = decoder.decode(block, final=not remaining)
            if text:
                words += len(text.split()) - int(in_word and not text[0].isspace())
                in_word = not text[-1].isspace()
    return [value for flag, value in (("-l", lines), ("-w", words), ("-c", size - remaining))
            if not options or flag in options]


def _listing_line(name: str, info: os.stat_result, flags: str) -> bytes:
    if "l" not in flags:
        return os.fsencode(name + "\n")
    size = str(info.st_size)
    if "h" in flags:
        amount = float(info.st_size)
        for unit in "BKMGTPE":
            if amount < 1024:
                break
            amount /= 1024
        size = f"{amount:g}{unit}"
    modified = datetime.fromtimestamp(info.st_mtime).strftime("%b %d %H:%M")
    return os.fsencode(f"{stat.filemode(info.st_mode)} {info.st_nlink} {info.st_uid} {info.st_gid} "
                       f"{size} {modified} {name}\n")


def _list_operand(path: Path, info: os.stat_result, flags: str, multiple: bool) -> bytes:
    if not stat.S_ISDIR(info.st_mode):
        return _listing_line(str(path), info, flags)
    result = bytearray(os.fsencode(f"{path}:\n") if multiple else b"")
    with pinned_directory(path, info) as directory, os.scandir(directory) as scan:
        # Even the shortest entry uses a byte. Keep only names that could fit.
        names = heapq.nsmallest(SHELL_OUTPUT_LIMIT, (
            item.name for item in scan if ("a" in flags or not item.name.startswith("."))
            and not is_secret_name(item.name)
        ))
        if "a" in flags:
            result.extend(b".\n..\n")  # never stat a parent outside the admitted folder
        for name in names:
            if len(result) >= SHELL_OUTPUT_LIMIT:
                break
            try:
                child = directory_stat(directory, name)
            except FileNotFoundError:
                continue
            result.extend(_listing_line(name, child, flags))
    return bytes(result[:SHELL_OUTPUT_LIMIT])


def _reader_output(name: str, options: list[str], operands: list[str]) -> bytes:
    output = bytearray()
    totals: list[int] = []
    multiple = len(operands) > 1
    for operand in operands:
        filename, device, inode = json.loads(operand)
        path = Path(filename)
        if name == "ls":
            info = stat_admitted_path(path)
            if (info.st_dev, info.st_ino) != (device, inode):
                raise PathNotAllowed()
            data = _list_operand(path, info, "".join(options), multiple)
        else:
            with os.fdopen(open_admitted_file(path), "rb") as stream:
                info = os.fstat(stream.fileno())
                if (info.st_dev, info.st_ino) != (device, inode) or info.st_nlink != 1:
                    raise PathNotAllowed()
                if name == "wc":
                    counts = _counts(stream, info.st_size, options)
                    totals = [a + b for a, b in zip(totals, counts)] if totals else counts
                    data = os.fsencode(" ".join(map(str, counts)) + f" {filename}\n")
                else:
                    data = _excerpt(stream, info.st_size, name, options)
                    if multiple:
                        data = os.fsencode(f"==> {filename} <==\n") + data
        if output and (name in {"head", "tail"} or (name == "ls" and stat.S_ISDIR(info.st_mode))):
            output.extend(b"\n")
        output.extend(data[:SHELL_OUTPUT_LIMIT - len(output)])
        if len(output) >= SHELL_OUTPUT_LIMIT:
            break
    if name == "wc" and multiple:
        output.extend((" ".join(map(str, totals)) + " total\n").encode())
    if name == "wc" and not operands:
        output.extend((" ".join("0" for _ in set(options or ["-l", "-w", "-c"])) + "\n").encode())
    return bytes(output[:SHELL_OUTPUT_LIMIT])


def _stat_fields(path: Path) -> list[str]:
    """Return /proc stat fields after the parenthesized command name."""
    text = path.read_text(errors="replace")
    return text[text.rindex(")") + 1:].split()


def _proc_shows_every_process() -> bool:
    """Trust /proc only when it is this PID namespace's and hides no process."""
    try:
        if os.readlink(_PROC / "self") != str(os.getpid()):
            return False
        mounts = (_PROC / "self" / "mounts").read_text().splitlines()
    except OSError:
        return False
    restricted: bool | None = None
    for line in mounts:
        fields = line.split()
        if len(fields) > 3 and fields[1] == "/proc" and fields[2] == "proc":
            restricted = any(
                option.startswith("hidepid=") and option not in {"hidepid=0", "hidepid=off"}
                for option in fields[3].split(",")
            )
    return restricted is False


def _only_zombies_remain(pgid: int) -> bool:
    """Return whether every thread still in the process group has exited.

    Signal 0 succeeds for zombies, which can never run again but keep their
    group alive until their parent reaps them. A killed orphan waits for PID 1,
    and some container init processes reap slowly. Linux /proc shows each
    thread's state; anything other than zombie or dead, including
    uninterruptible sleep, still counts as running. Without a complete /proc,
    as on macOS, answer False so signal 0 stays authoritative.
    """
    if not _proc_shows_every_process():
        return False
    states: set[str] = set()
    try:
        for name in os.listdir(_PROC):
            if not name.isdecimal():
                continue
            member = _PROC / name
            try:
                fields = _stat_fields(member / "stat")
                if fields[2] != str(pgid):
                    continue
                states.add(fields[0])
                tids = os.listdir(member / "task")
            except (FileNotFoundError, ProcessLookupError):
                continue  # reaped during the scan
            for tid in tids:
                try:
                    states.add(_stat_fields(member / "task" / tid / "stat")[0])
                except (FileNotFoundError, ProcessLookupError):
                    continue  # thread exited during the scan
    except (OSError, ValueError, IndexError):
        return False
    return bool(states) and states <= _EXITED_STATES


class ShellProcessRunner(CancellableToolRunner):
    """Acknowledge stop only after the entire process group has exited."""

    def __init__(self, roots: list[Path]) -> None:
        self.roots = roots
        self._active: dict[tuple[str, str], asyncio.subprocess.Process] = {}
        self._spawning: dict[tuple[str, str], asyncio.Event] = {}
        self._stop_locks: dict[tuple[str, str], asyncio.Lock] = {}

    async def invoke(
        self, definition: ToolDefinition, arguments: dict[str, Any],
        context: ExecutionContext,
    ) -> Any:
        value = definition.handler(arguments, context)
        return await value if inspect.isawaitable(value) else value

    async def execute(self, arguments: dict[str, Any], context: ExecutionContext) -> dict[str, str]:
        try:
            argv, cwd = prepare_shell_command(str(arguments.get("command", "")), self.roots)
            return await self._run(argv, cwd, context)
        except (ValueError, PermissionError) as exc:
            return {"tool": "shell.exec", "status": "error", "result": "", "error": str(exc)}

    async def _run(
        self, argv: list[str], cwd: Path, context: ExecutionContext,
    ) -> dict[str, str]:
        key = (context.run_id, context.call_id)
        spawned = asyncio.Event()
        self._spawning[key] = spawned
        self._stop_locks[key] = asyncio.Lock()
        process: asyncio.subprocess.Process | None = None
        spawn_task: asyncio.Task[asyncio.subprocess.Process] | None = None

        async def read_bounded(stream: asyncio.StreamReader | None) -> bytes:
            if stream is None:
                return b""
            chunks = bytearray()
            while True:
                chunk = await stream.read(4096)
                if not chunk:
                    break
                if len(chunks) < SHELL_OUTPUT_LIMIT:
                    chunks.extend(chunk[:SHELL_OUTPUT_LIMIT - len(chunks)])
            return bytes(chunks)

        try:
            if context.cancellation.is_requested:
                return {"tool": "shell.exec", "status": "error", "result": "", "error": "Command cancelled"}
            spawn_task = asyncio.create_task(asyncio.create_subprocess_exec(
                *argv, cwd=str(cwd), stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, start_new_session=True,
            ))
            process = await asyncio.shield(spawn_task)
            self._active[key] = process
            spawned.set()
            if context.cancellation.is_requested:
                if not await self.stop(context):
                    raise asyncio.TimeoutError("Shell process stop unacknowledged")
                return {"tool": "shell.exec", "status": "error", "result": "", "error": "Command cancelled"}
            remaining = context.remaining("tool")
            stdout, stderr, _ = await asyncio.wait_for(
                asyncio.gather(
                    read_bounded(process.stdout), read_bounded(process.stderr), process.wait(),
                ), timeout=min(5.0, remaining) if remaining is not None else 5.0,
            )
            output = stdout if process.returncode == 0 else stderr
            return {
                "tool": "shell.exec", "status": "success" if process.returncode == 0 else "error",
                "result": output.decode("utf-8", errors="replace")[:SHELL_OUTPUT_LIMIT],
            }
        except asyncio.TimeoutError:
            if not await self.stop(context):
                raise
            return {"tool": "shell.exec", "status": "error", "result": "", "error": "Command timeout"}
        except asyncio.CancelledError:
            context.cancellation.request_cancel()
            if process is None and spawn_task is not None:
                try:
                    process = await asyncio.shield(spawn_task)
                    self._active[key] = process
                    spawned.set()
                except Exception:
                    pass
            await asyncio.shield(self.stop(context))
            raise
        finally:
            spawned.set()
            self._spawning.pop(key, None)
            if process is not None and process.returncode is not None:
                self._active.pop(key, None)
            if key not in self._active:
                self._stop_locks.pop(key, None)

    async def stop(self, context: ExecutionContext) -> bool:
        context.cancellation.request_cancel()
        key = (context.run_id, context.call_id)
        lock = self._stop_locks.get(key)
        if lock is None:
            return key not in self._active
        async with lock:
            return await self._stop_locked(key)

    async def _stop_locked(self, key: tuple[str, str]) -> bool:
        spawned = self._spawning.get(key)
        if spawned is not None and not spawned.is_set():
            try:
                await asyncio.wait_for(spawned.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                return False
        process = self._active.get(key)
        if process is None:
            return True
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            return False
        for _ in range(20):
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                break
            if await asyncio.to_thread(_only_zombies_remain, process.pid):
                break
            await asyncio.sleep(0.02)
        else:
            return False
        self._active.pop(key, None)
        return process.returncode is not None


if __name__ == "__main__":
    try:
        result = _reader_output(sys.argv[1], json.loads(sys.argv[2]), sys.argv[3:])
    except (OSError, ValueError, OverflowError):
        sys.exit("Cannot read command input")
    # The legacy handler captures text. Discard any partial final UTF-8 sequence.
    encoded = result.decode("utf-8", errors="replace").encode("utf-8")[:SHELL_OUTPUT_LIMIT]
    sys.stdout.buffer.write(encoded.decode("utf-8", errors="ignore").encode("utf-8"))
