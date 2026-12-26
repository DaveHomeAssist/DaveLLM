"""Hardened read-only Git tools: git.status, git.diff, git.log, and git.show.

A repository's own configuration can name programs that Git runs during
ordinary reads: fsmonitor hooks, clean and smudge filters, textconv and diff
drivers, external diff commands, pagers, credential helpers, signature
verifiers, and lazy fetches from promisor remotes. These tools must stay read
only even for a hostile repository, so every Git process goes through
``run_git``, the one runner in this module:

- Git runs directly from an argument list, never through a shell, with stdin
  closed, in its own process group, under a deadline, and with capped output.
- The environment is built from scratch. System and global configuration are
  ignored, prompts are disabled, optional locks are off (so status never
  writes the index), and every network protocol is refused.
- Fixed ``GIT_CONFIG_*`` overrides disable fsmonitor, hooks, the pager,
  credential helpers, attribute files, signature checks, submodule recursion,
  and implicit bare repositories.
- Discovery walks up to the tool root without Git. Git parses snapshots of
  the settings in isolation with includes disabled. The private Git directory
  holds the copied refs and checked settings without filters or includes,
  next to the real objects and index.
- Diff-producing commands also pass ``--no-ext-diff`` and ``--no-textconv``.

Repositories are admitted only when the requested folder passes the extended
path boundary, Git's working tree, Git directory, common directory, and object
store all resolve inside a tool root, and no alternate object store is used.
Revisions follow a strict grammar and are resolved to a commit hash with
``--end-of-options`` before any other command sees them. File paths are
repository relative, follow the secret denylist, and are passed after ``--``
as literal pathspecs. Protected paths are also left out of status and patches.
"""

from __future__ import annotations

import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from davellm_files import (
    FILE_NOT_FOUND, NOT_TEXT, OUTPUT_BUDGET_BYTES, READ_MAX_LINE_CHARS, READ_MAX_LINES, SECRET_DIR_NAMES,
    SECRET_NAME_PATTERNS, FileToolError, PathNotAllowed, _fitting, _option, decode_text,
    deepest_root, encode_result, has_secret_component, read_admitted_bytes, relative_display, split_lines,
)


GIT_TIMEOUT_SECONDS = 8.0  # per tool call, below DaveHarness's 10-second tool timeout
GIT_CAPTURE_BYTES = 1_048_576  # stdout kept per Git process before it is stopped
GIT_STDERR_BYTES = 65_536
PATCH_MAX_BYTES = 40_000
STATUS_MAX_ENTRIES = 100  # per list
LOG_DEFAULT_COMMITS = 20
LOG_MAX_COMMITS = 50
REVISION_MAX_CHARS = 128
FILE_MAX_CHARS = 1_024
TEXT_FIELD_CHARS = 300
SHOW_BODY_CHARS = 2_000
ALTERNATES_MAX_BYTES = 65_536  # a real alternates file is a few lines
GITFILE_MAX_BYTES = 4_096  # a .git file or commondir holds one path
GIT_DIR_MAX_ENTRIES = 100_000  # entries checked for links in the Git directory before it is refused
MIN_GIT_VERSION = (2, 32)

NOT_A_WORK_TREE = "Not a Git working tree"
UNTRUSTED_REPOSITORY = "Repository is owned by another user"
UNSUPPORTED_REPOSITORY = "Repository layout is not supported"
INVALID_REVISION = "Invalid revision"
REVISION_NOT_FOUND = "Revision not found"
INVALID_FILE = "Use a file path relative to the repository"
FILE_NOT_AT_REVISION = "File not found at that revision"
NOT_A_FILE_AT_REVISION = "Path is not a file at that revision"
MODE_CONFLICT = "Use staged or revisions, not both"
TO_WITHOUT_FROM = "to_revision needs from_revision"
GIT_TIMED_OUT = "Git timed out"
GIT_FAILED = "Git command failed"
GIT_UNAVAILABLE = "Git 2.32 or newer is not available"

# Options placed before every Git subcommand.
GLOBAL_OPTIONS = ("--no-pager", "--no-optional-locks", "--no-replace-objects")
# Configuration forced on every Git process, over anything the repository sets.
FIXED_CONFIG = (
    ("core.fsmonitor", "false"),
    ("core.hooksPath", os.devnull),
    ("core.pager", "cat"),
    ("core.askPass", ""),
    ("credential.helper", ""),
    ("core.attributesFile", os.devnull),
    ("core.excludesFile", os.devnull),
    ("core.untrackedCache", "false"),
    ("core.quotePath", "false"),
    ("log.showSignature", "false"),
    ("log.mailmap", "false"),
    ("status.submoduleSummary", "false"),
    ("diff.submodule", "short"),
    ("submodule.recurse", "false"),
    ("safe.bareRepository", "explicit"),
    ("protocol.allow", "never"),
    ("color.ui", "false"),
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
)
# Settings that never reach the private copy of a repository's configuration: filters name programs,
# includes name other files, and the rest is settled by the environment.
DROPPED_SECTIONS = (b"filter", b"include", b"includeif")
DROPPED_SETTINGS = (b"core.worktree", b"core.bare", b"extensions.worktreeconfig")
_CONFIG_NAME = re.compile(rb"[A-Za-z0-9-]+")
# What the private Git directory holds of the repository's own.
COPIED_FILES = ("HEAD", "packed-refs", "shallow")
COPIED_FOLDERS = ("refs", "reftable", "info")
METADATA_MAX_BYTES = 64 * 1_048_576
# Diff-producing commands never run external diff programs or text converters.
DIFF_SAFETY = ("--no-color", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all")

_REVISION = re.compile(
    r"[A-Za-z0-9_][A-Za-z0-9._-]*(?:/[A-Za-z0-9_][A-Za-z0-9._-]*)*(?:~[0-9]{0,4}|\^[0-9]?)*"
)
_OBJECT_ID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_CHANGES = {"M": "modified", "A": "added", "D": "deleted", "R": "renamed", "C": "copied",
            "T": "type_changed", "U": "unmerged"}


# The runner -----------------------------------------------------------------------------------

_git_cache: dict[str, str] = {}


def git_executable() -> str:
    """The absolute path of a Git that is new enough, checked once per process."""
    if "path" not in _git_cache:
        found = shutil.which("git")
        if found is None:
            raise FileToolError(GIT_UNAVAILABLE)
        path = os.path.realpath(found)
        result = run_git(("--version",), cwd=Path(os.sep), executable=path,
                         deadline=time.monotonic() + GIT_TIMEOUT_SECONDS)
        numbers = re.findall(r"\d+", result.stdout.decode("ascii", "replace"))
        if result.returncode != 0 or tuple(int(item) for item in numbers[:2]) < MIN_GIT_VERSION:
            raise FileToolError(GIT_UNAVAILABLE)
        _git_cache["path"] = path
    return _git_cache["path"]


def git_environment(executable: str, extra: Mapping[str, str] = {}) -> dict[str, str]:
    """A from-scratch environment: nothing is inherited from the DaveLLM process."""
    env = {
        "PATH": os.pathsep.join([os.path.dirname(executable), "/usr/bin", "/bin"]),
        "HOME": os.devnull,
        "LC_ALL": "C",
        "LANG": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_PAGER": "cat",
        "PAGER": "cat",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
        # Behave as if protocol.allow=never, overriding any per-protocol repository setting.
        "GIT_ALLOW_PROTOCOL": "davellm-no-network",
        **extra,
    }
    env["GIT_CONFIG_COUNT"] = str(len(FIXED_CONFIG))
    for index, (key, value) in enumerate(FIXED_CONFIG):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


@dataclass(frozen=True)
class GitResult:
    returncode: int
    stdout: bytes
    stderr: bytes
    truncated: bool


def _stop(process: subprocess.Popen[bytes]) -> None:
    """Stop Git, including the Git for Windows launcher’s child process."""
    try:
        if os.name == "nt":
            if process.poll() is None:
                try:
                    subprocess.run(
                        [str(Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"),
                         "/PID", str(process.pid), "/T", "/F"],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=1, creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass
                finally:
                    process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()


def _windows_capture(process: subprocess.Popen[bytes], deadline: float, limit: int) -> GitResult:
    """Windows select accepts sockets only. Drain both pipes fairly without blocking."""
    import _winapi
    import msvcrt

    assert process.stdout and process.stderr
    out, err = bytearray(), bytearray()
    pipes = {process.stdout: (out, limit), process.stderr: (err, GIT_STDERR_BYTES)}
    try:
        while pipes:
            if time.monotonic() >= deadline:
                raise FileToolError(GIT_TIMED_OUT)
            idle = True
            for pipe, (buffer, capacity) in list(pipes.items()):
                try:
                    available, _ = _winapi.PeekNamedPipe(msvcrt.get_osfhandle(pipe.fileno()), 0)
                except BrokenPipeError:
                    del pipes[pipe]
                    continue
                if not available:
                    continue
                idle = False
                chunk = os.read(pipe.fileno(), min(available, 65536))
                room = capacity - len(buffer)
                buffer.extend(chunk[:room])
                if buffer is out and len(chunk) > room:
                    _stop(process)
                    return GitResult(process.returncode, bytes(out), bytes(err), True)
            if idle:
                time.sleep(0.005)
        code = process.wait(timeout=max(0, deadline - time.monotonic()))
        return GitResult(code, bytes(out), bytes(err), False)
    except subprocess.TimeoutExpired:
        raise FileToolError(GIT_TIMED_OUT) from None
    finally:
        if process.poll() is None:
            _stop(process)
        process.stdout.close()
        process.stderr.close()


def run_git(args: Sequence[str], *, cwd: Path, deadline: float, env: Mapping[str, str] | None = None,
            executable: str | None = None, limit: int = GIT_CAPTURE_BYTES) -> GitResult:
    """Run one Git command. This is the only place a Git process is started."""
    git = executable or git_executable()
    argv = [git, *GLOBAL_OPTIONS, *args]
    if time.monotonic() >= deadline:
        raise FileToolError(GIT_TIMED_OUT)
    try:
        process = subprocess.Popen(
            argv, cwd=cwd, env=dict(env) if env is not None else git_environment(git),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            shell=False, close_fds=True, start_new_session=True,
        )
    except OSError:
        raise FileToolError(GIT_UNAVAILABLE) from None
    if os.name == "nt":
        return _windows_capture(process, deadline, limit)
    out, err, truncated = bytearray(), bytearray(), False
    assert process.stdout is not None and process.stderr is not None
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, out)
        selector.register(process.stderr, selectors.EVENT_READ, err)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _stop(process)
                raise FileToolError(GIT_TIMED_OUT)
            for key, _ in selector.select(remaining):
                chunk = os.read(key.fd, 65_536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                buffer = key.data
                room = (limit if buffer is out else GIT_STDERR_BYTES) - len(buffer)
                buffer += chunk[:max(0, room)]
                if buffer is out and len(chunk) > room:
                    truncated = True
                    break
            if truncated:
                _stop(process)
                break
    try:
        returncode = process.wait(timeout=max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        _stop(process)
        raise FileToolError(GIT_TIMED_OUT) from None
    finally:
        process.stdout.close()
        process.stderr.close()
    return GitResult(returncode, bytes(out), bytes(err), truncated)


# Repository admission -------------------------------------------------------------------------

@dataclass(frozen=True)
class Repository:
    top: Path
    display: str
    env: dict[str, str]  # names the private Git directory
    deadline: float
    git_dir: Path  # the repository's own
    common_dir: Path
    live_env: dict[str, str]

    def live(self, *args: str) -> GitResult:
        """Only the approved update-ref needs to run against the original Git directory."""
        if args == ("worktree", "list", "--porcelain"):
            common = Path(self.env["GIT_DIR"]).parent / "common"
            _copy_worktrees(self.common_dir, common, self.deadline)
            result = self.output(*args)
            # Git derives the main worktree's path from the common directory.
            main = self.common_dir.parent if self.common_dir.name == ".git" else self.common_dir
            first, newline, rest = result.stdout.partition(b"\n")
            if not first.startswith(b"worktree ") or not newline:
                raise FileToolError(GIT_FAILED)
            stdout = b"worktree " + os.fsencode(main.as_posix()) + newline + rest
            return GitResult(result.returncode, stdout, result.stderr, result.truncated)
        if args[:1] != ("update-ref",):
            return self.output(*args)
        result = run_git(args, cwd=self.top, env=self.live_env, deadline=self.deadline)
        if result.returncode != 0 and not result.truncated:
            raise FileToolError(GIT_FAILED)
        return result

    def git(self, *args: str, limit: int = GIT_CAPTURE_BYTES) -> GitResult:
        return run_git(args, cwd=self.top, env=self.env, deadline=self.deadline, limit=limit)

    def output(self, *args: str, limit: int = GIT_CAPTURE_BYTES) -> GitResult:
        result = self.git(*args, limit=limit)
        if result.returncode != 0 and not result.truncated:
            raise FileToolError(GIT_FAILED)
        return result


def _inside(path: Path, roots: Sequence[Path]) -> bool:
    return any(path == root or path.is_relative_to(root) for root in (Path(item).resolve() for item in roots))


def _real(value: str) -> Path:
    return Path(os.path.realpath(value))


def open_repository(arguments: Mapping[str, Any], resolve: Callable[[str], Path],
                    roots: Sequence[Path]) -> Repository:
    """Admit the repository named by ``path``; every refusal is a fixed message."""
    deadline = time.monotonic() + GIT_TIMEOUT_SECONDS
    target = resolve(_option(arguments, "path", "."))
    if not _inside(target, roots) or has_secret_component(target) or not target.is_dir():
        raise FileToolError(NOT_A_WORK_TREE)

    try:
        top, git_dir, common_dir = _discover(target, roots)
    except (OSError, UnicodeError):
        raise FileToolError(NOT_A_WORK_TREE) from None
    objects = common_dir / "objects"
    if not _free_of_links(git_dir, common_dir, objects) or _names_alternates(objects):
        raise FileToolError(UNSUPPORTED_REPOSITORY)
    git = git_executable()
    private, private_git = _private_git_dir(top, git_dir, common_dir, git, deadline)
    env = git_environment(git, {
        "GIT_DIR": str(private_git), "GIT_WORK_TREE": str(top), "GIT_OBJECT_DIRECTORY": str(objects),
        "GIT_INDEX_FILE": str(git_dir / "index"),
    })
    display = relative_display(top, deepest_root(top, roots))
    located = {"GIT_DIR": str(git_dir), "GIT_WORK_TREE": str(top)}
    repository = Repository(top, display, env, deadline, git_dir, common_dir, git_environment(git, located))
    weakref.finalize(repository, shutil.rmtree, private, ignore_errors=True)
    # Git can now validate the format and HEAD without opening the source config.
    probe = repository.git("rev-parse", "--path-format=absolute", "--is-inside-work-tree",
                           "--show-toplevel", "--absolute-git-dir", "--git-common-dir")
    if probe.returncode != 0 and b"dubious ownership" in probe.stderr:
        raise FileToolError(UNTRUSTED_REPOSITORY)
    fields = os.fsdecode(probe.stdout).rstrip("\n").split("\n")
    if (probe.returncode != 0 or probe.truncated or len(fields) != 4 or fields[0] != "true"
            or tuple(map(_real, fields[1:])) != (top, private_git, private / "common")):
        raise FileToolError(NOT_A_WORK_TREE)
    return repository


# Files checked before resolving a common directory or copying metadata.
DISCOVERY_METADATA = ("HEAD", "config", "commondir", "gitdir")


def _special_metadata(git_dir: Path) -> bool:
    """Whether a discovery file in ``git_dir`` is a link or special file Git could block on.

    Checked with lstat only, so nothing is opened and nothing outside is followed.
    """
    for name in DISCOVERY_METADATA:
        try:
            mode = (git_dir / name).lstat().st_mode
        except FileNotFoundError:
            continue
        except OSError:
            return True
        if not stat.S_ISREG(mode):
            return True
    return False


def _optional_metadata(path: Path, limit: int = METADATA_MAX_BYTES) -> bytes | None:
    """Only a missing file is optional. Never skip unreadable or unsafe settings."""
    try:
        return read_admitted_bytes(path, limit)
    except FileToolError as exc:
        if str(exc) == FILE_NOT_FOUND:
            return None
        raise


def _pointer(path: Path, prefix: str = "") -> Path:
    """A Git file requires a gitdir line. An absent commondir means the Git directory itself."""
    try:
        raw = _optional_metadata(path, GITFILE_MAX_BYTES)
    except FileToolError:
        raise FileToolError(NOT_A_WORK_TREE) from None
    if raw is None:
        if not prefix:
            return path.parent
        raise FileToolError(NOT_A_WORK_TREE)
    line = os.fsdecode(raw).rstrip("\r\n")
    if not line.startswith(prefix) or line == prefix or any(c in line for c in "\0\r\n"):
        raise FileToolError(NOT_A_WORK_TREE)
    return path.parent / line[len(prefix):]


def _discover(target: Path, roots: Sequence[Path]) -> tuple[Path, Path, Path]:
    """Find the nearest working tree without letting Git discover a config file."""
    def admitted(path: Path) -> Path:
        real = _real(str(path))
        if not _inside(real, roots) or has_secret_component(real):
            raise FileToolError(NOT_A_WORK_TREE)
        return real

    root = deepest_root(target, roots)
    top = target
    while True:
        dotgit = top / ".git"
        try:
            dotgit.lstat()
            break
        except FileNotFoundError:
            # Stop inside Git metadata and at bare repositories, even inside another checkout.
            if top == root or ((top / "HEAD").is_file() and (top / "objects").is_dir()
                               and (top / "refs").is_dir()):
                raise FileToolError(NOT_A_WORK_TREE) from None
            top = top.parent

    git_dir = admitted(dotgit)
    if git_dir.is_file():
        git_dir = admitted(_pointer(git_dir, "gitdir: "))
    if not git_dir.is_dir() or target.is_relative_to(git_dir):
        raise FileToolError(NOT_A_WORK_TREE)
    if _special_metadata(git_dir):
        raise FileToolError(UNSUPPORTED_REPOSITORY)
    common = admitted(_pointer(git_dir / "commondir"))
    if not common.is_dir() or target.is_relative_to(common):
        raise FileToolError(NOT_A_WORK_TREE)
    if common != git_dir and _special_metadata(common):
        raise FileToolError(UNSUPPORTED_REPOSITORY)
    objects = admitted(common / "objects")
    if not (git_dir / "HEAD").is_file() or not objects.is_dir() or not (common / "refs").is_dir():
        raise FileToolError(NOT_A_WORK_TREE)
    # An explicit private GIT_DIR cannot check ownership of the original paths.
    if hasattr(os, "geteuid"):
        owner = os.geteuid()
        if any(path.lstat().st_uid != owner for path in (top, dotgit, git_dir, common)):
            raise FileToolError(UNTRUSTED_REPOSITORY)
    return top, git_dir, common


def _names_alternates(objects: Path) -> bool:
    """Whether the object store borrows objects from elsewhere.

    ``info/alternates`` is read like any extended-tool file: without following a
    symlink, non-blocking, and bounded. Anything other than a missing file or a
    small regular file counts as borrowing, so a symlink, a special file, or an
    oversized file is refused with the same message whatever it points at.
    """
    info = objects / "info"
    try:
        # Checked without following first, so no platform's fallback read can tell
        # a dangling symlink from a missing file.
        if info.is_symlink() or (info / "alternates").is_symlink():
            return True
        data = read_admitted_bytes(info / "alternates", ALTERNATES_MAX_BYTES)
    except FileToolError as exc:
        return str(exc) != FILE_NOT_FOUND
    except OSError:  # includes PathNotAllowed
        return True
    # Git splits on LF only and skips just empty and comment lines; a line of
    # spaces or a carriage return is a relative path to Git, so it counts here too.
    return any(line and not line.startswith(b"#") for line in data.split(b"\n"))


def _free_of_links(*directories: Path) -> bool:
    """Whether the Git directories hold only plain folders and regular files.

    Git follows symlinks inside its own directory (refs, packed-refs, packs,
    loose objects, the index), so a link planted there could read another
    repository from outside the roots. The walk never follows a link, skips
    ``hooks`` (hooks never run), and gives up after GIT_DIR_MAX_ENTRIES entries.
    """
    tops = {folder for folder in directories
            if not any(folder != other and folder.is_relative_to(other) for other in directories)}
    pending, seen = sorted(tops), 0
    try:
        while pending:
            folder = pending.pop()
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if seen > GIT_DIR_MAX_ENTRIES or entry.is_symlink():
                        return False
                    if entry.is_dir(follow_symlinks=False):
                        if not (folder in tops and entry.name == "hooks"):
                            pending.append(Path(entry.path))
                    elif not entry.is_file(follow_symlinks=False):
                        return False
    except OSError:
        return False
    return True


def _config_entries(source: Path, private: Path, git: str, deadline: float) -> list[tuple[bytes, bytes | None]]:
    """Parse only the bytes admitted here. The raw file is never a repository config."""
    data = _optional_metadata(source)
    if data is None:
        return []
    snapshot = private / "settings"
    snapshot.write_bytes(data)
    env = git_environment(git, {"GIT_DIR": str(private / "common"), "GIT_WORK_TREE": str(private)})
    result = run_git(("config", "--no-includes", "--file", str(snapshot), "--list", "-z"),
                     cwd=private, env=env, deadline=deadline)
    snapshot.unlink()
    if result.returncode != 0 or result.truncated:
        raise FileToolError(NOT_A_WORK_TREE)
    entries = []
    for entry in result.stdout.split(b"\0"):
        if entry:
            key, separator, value = entry.partition(b"\n")
            entries.append((key, value if separator else None))
    return entries


def _config_bool(value: bytes | None) -> bool:
    if value is None or value.lower() in (b"true", b"on", b"yes"):
        return True
    if value.lower() in (b"", b"false", b"off", b"no"):
        return False
    if re.fullmatch(rb"[+-]?[0-9]+[kKmMgG]?", value):
        return re.search(rb"[1-9]", value) is not None
    raise FileToolError(NOT_A_WORK_TREE)


def _private_config(top: Path, git_dir: Path, common_dir: Path, private: Path, git: str, deadline: float) -> bytes:
    """Flatten the checked settings in Git's order, omitting filters, includes and layout overrides."""
    entries = _config_entries(common_dir / "config", private, git, deadline)
    layout = dict(entries)
    if _config_bool(layout.get(b"extensions.worktreeconfig", b"false")):
        local = _config_entries(git_dir / "config.worktree", private, git, deadline)
        entries.extend(local)
        layout.update(local)
    elif git_dir != common_dir:
        # Without worktreeConfig, core.bare and core.worktree apply only to the main checkout.
        layout = {}
    if _config_bool(layout.get(b"core.bare", b"false")):
        raise FileToolError(NOT_A_WORK_TREE)
    if b"core.worktree" in layout:
        worktree = layout[b"core.worktree"]
        if not worktree or _real(str(git_dir / os.fsdecode(worktree))) != top:
            raise FileToolError(NOT_A_WORK_TREE)

    lines = []
    for key, value in entries:
        section, _, rest = key.partition(b".")
        subsection, dotted, variable = rest.rpartition(b".")
        if section.lower() in DROPPED_SECTIONS or key.lower() in DROPPED_SETTINGS:
            continue
        if not _CONFIG_NAME.fullmatch(section) or not _CONFIG_NAME.fullmatch(variable):
            continue
        quoted = subsection.replace(b"\\", b"\\\\").replace(b'"', b'\\"')
        lines.append(b"[" + section + (b' "' + quoted + b'"' if dotted else b"") + b"]")
        if value is not None:
            escaped = value.replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n")
            lines.append(b"\t" + variable + b' = "' + escaped + b'"')
        else:
            lines.append(b"\t" + variable)
    return b"\n".join(lines) + b"\n"


def _copy_worktrees(source: Path, target: Path, deadline: float) -> None:
    """Copy only listing metadata, keeping relative gitdir pointers anchored at their source."""
    folder = source / "worktrees"
    try:
        if folder.is_symlink():
            raise FileToolError(UNSUPPORTED_REPOSITORY)
        if not folder.exists():
            return
        for entry in folder.iterdir():
            if time.monotonic() >= deadline:
                raise FileToolError(GIT_TIMED_OUT)
            if not stat.S_ISDIR(entry.lstat().st_mode):
                continue
            pointer = _optional_metadata(entry / "gitdir", GITFILE_MAX_BYTES)
            if not pointer:
                continue
            dest = target / "worktrees" / entry.name
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "commondir").write_bytes(b"../..\n")
            path = entry / os.fsdecode(pointer.rstrip(b"\r\n"))
            (dest / "gitdir").write_bytes(os.fsencode(os.path.normpath(path)) + b"\n")
            _copy_metadata(entry, dest, deadline, listing=True)
    except OSError:
        raise FileToolError(GIT_FAILED) from None


def _copy_metadata(source: Path, target: Path, deadline: float, *, listing: bool = False) -> None:
    """Copy the small files Git reads for refs and status; objects and the index stay where they are."""
    if listing:
        # A reftable worktree stores its HEAD in its own tables.
        names = ["HEAD", "locked"]
        folders = ("refs", "reftable")
    else:
        names = [name for name in COPIED_FILES if (source / name).is_file()]
        names += [entry.name for entry in os.scandir(source) if entry.name.startswith("sharedindex.")]
        folders = COPIED_FOLDERS
    for folder in folders:
        for directory, _, files in os.walk(source / folder):
            relative = Path(directory).relative_to(source)
            (target / relative).mkdir(parents=True, exist_ok=True)
            names += [str(relative / name) for name in files if not name.endswith(".lock")]
    for name in names:
        if time.monotonic() >= deadline:
            raise FileToolError(GIT_TIMED_OUT)
        data = _optional_metadata(source / name)
        if data is not None:  # a ref can be deleted or packed meanwhile
            (target / name).write_bytes(data)


def _private_git_dir(top: Path, git_dir: Path, common_dir: Path, git: str, deadline: float) -> tuple[Path, Path]:
    """A private folder and the Git directory in it, whose configuration nobody else can change.

    Git reads its configuration again in every process, so a filter written into the repository's own
    file after the check would run. These processes read the checked copy instead.
    """
    private = Path(tempfile.mkdtemp(prefix="davellm-git-")).resolve()
    try:
        common = private / "common"
        common.mkdir()
        config = _private_config(top, git_dir, common_dir, private, git, deadline)
        _copy_metadata(common_dir, common, deadline)
        (common / "refs").mkdir(exist_ok=True)
        (common / "config").write_bytes(config)
        if git_dir == common_dir:
            return private, common
        linked = private / "worktree"
        linked.mkdir()
        _copy_metadata(git_dir, linked, deadline)
        (linked / "commondir").write_text("../common\n")
        return private, linked
    except (OSError, FileToolError) as exc:
        shutil.rmtree(private, ignore_errors=True)
        if isinstance(exc, FileToolError) and str(exc) in (GIT_TIMED_OUT, GIT_UNAVAILABLE, NOT_A_WORK_TREE):
            raise
        raise FileToolError(UNSUPPORTED_REPOSITORY) from None


# Revisions and paths --------------------------------------------------------------------------

def check_revision(value: Any) -> str:
    """A ref name, commit hash, or HEAD, optionally followed by ``~N`` or ``^N``.

    Ranges, reflog and upstream forms (``@{...}``), peeling (``^{...}``),
    ``rev:path``, searches, whitespace, and anything starting with ``-`` are
    refused before Git sees them.
    """
    if not isinstance(value, str) or not 1 <= len(value) <= REVISION_MAX_CHARS:
        raise FileToolError(INVALID_REVISION)
    if not _REVISION.fullmatch(value) or ".." in value:
        raise FileToolError(INVALID_REVISION)
    base = re.split(r"[~^]", value, maxsplit=1)[0]
    if any(part.endswith((".", ".lock")) for part in base.split("/")):
        raise FileToolError(INVALID_REVISION)
    return value


def resolve_commit(repository: Repository, revision: str) -> str:
    """The full hash of the commit a checked revision names."""
    result = repository.git("rev-parse", "--verify", "--quiet", "--end-of-options", f"{revision}^{{commit}}")
    oid = result.stdout.decode("ascii", "replace").strip()
    if result.returncode != 0 or not _OBJECT_ID.fullmatch(oid):
        raise FileToolError(REVISION_NOT_FOUND)
    return oid


def check_file(value: Any) -> str:
    """A normalized repository-relative path that obeys the secret denylist."""
    if not isinstance(value, str) or not 1 <= len(value) <= FILE_MAX_CHARS:
        raise FileToolError(INVALID_FILE)
    if value[0] in "/-:" or "\\" in value or any(ord(char) < 32 or char == "\x7f" for char in value):
        raise FileToolError(INVALID_FILE)
    parts = [part for part in value.split("/") if part not in ("", ".")]
    if not parts or ".." in parts:
        raise FileToolError(INVALID_FILE)
    normalized = "/".join(parts)
    if has_secret_component(normalized):
        raise PathNotAllowed()
    return normalized


def _protected_pathspecs() -> list[str]:
    """Pathspecs that keep protected paths out of status lists and patches."""
    names = [*SECRET_NAME_PATTERNS, *sorted(SECRET_DIR_NAMES)]
    return [".", *(f":(exclude,glob,icase)**/{name}{tail}" for name in names for tail in ("", "/**"))]


def _text(value: bytes | str, limit: int = TEXT_FIELD_CHARS) -> str:
    text = value.decode("utf-8", "replace") if isinstance(value, bytes) else value
    return text[:limit]


def _fit_patch(patch: str, envelope: dict[str, Any]) -> tuple[str, bool]:
    """Whole lines of ``patch`` that fit the byte cap and the result budget."""
    raw = patch.encode("utf-8")
    cut = len(raw) > PATCH_MAX_BYTES
    if cut:
        patch = raw[:PATCH_MAX_BYTES].decode("utf-8", "ignore")
        patch = patch[:patch.rfind("\n") + 1]
    lines = patch.split("\n")
    kept = _fitting(lines, {**envelope, "diff": "", "truncated": True})
    if kept < len(lines):
        cut = True
        lines = lines[:kept]
        if lines and lines[-1]:
            lines.append("")
    return "\n".join(lines), cut


# git.status -----------------------------------------------------------------------------------

def git_status(arguments: Mapping[str, Any], *, resolve: Callable[[str], Path],
               roots: Sequence[Path]) -> dict[str, Any]:
    repository = open_repository(arguments, resolve, roots)
    result = repository.output(
        "status", "--porcelain=v2", "-z", "--branch", "--untracked-files=all",
        "--ignore-submodules=all", "--no-renames", "--", *_protected_pathspecs(),
    )
    fields = result.stdout.split(b"\0")
    if result.truncated:
        fields = fields[:-1]
    head: dict[str, Any] = {"branch": None, "detached": False, "commit": None, "upstream": None,
                            "ahead": None, "behind": None}
    lists: dict[str, list[dict[str, str] | str]] = {
        "staged": [], "unstaged": [], "untracked": [], "conflicted": []}
    for field in fields:
        record = field.decode("utf-8", "replace")
        if record.startswith("# "):
            key, _, value = record[2:].partition(" ")
            if key == "branch.oid" and value != "(initial)":
                head["commit"] = value[:12]
            elif key == "branch.head":
                head["detached"] = value == "(detached)"
                head["branch"] = None if head["detached"] else _text(value)
            elif key == "branch.upstream":
                head["upstream"] = _text(value)
            elif key == "branch.ab":
                ahead, _, behind = value.partition(" ")
                head["ahead"], head["behind"] = int(ahead.lstrip("+")), int(behind.lstrip("-"))
        elif record.startswith("1 "):
            parts = record.split(" ", 8)
            if len(parts) == 9:
                staged, unstaged = parts[1][0], parts[1][1]
                if staged != ".":
                    lists["staged"].append({"path": parts[8], "change": _CHANGES.get(staged, staged)})
                if unstaged != ".":
                    lists["unstaged"].append({"path": parts[8], "change": _CHANGES.get(unstaged, unstaged)})
        elif record.startswith("u "):
            parts = record.split(" ", 10)
            if len(parts) == 11:
                lists["conflicted"].append({"path": parts[10], "change": parts[1]})
        elif record.startswith("? "):
            lists["untracked"].append(record[2:])
    counts = {name: len(items) for name, items in lists.items()}
    payload: dict[str, Any] = {"path": repository.display, **head, "counts": counts,
                               **{name: items[:STATUS_MAX_ENTRIES] for name, items in lists.items()},
                               "truncated": result.truncated or any(
                                   count > STATUS_MAX_ENTRIES for count in counts.values())}
    while len(encode_result(payload).encode("utf-8")) > OUTPUT_BUDGET_BYTES - 512:
        longest = max(lists, key=lambda name: len(payload[name]))
        payload[longest] = payload[longest][:-1]
        payload["truncated"] = True
    return payload


# git.log --------------------------------------------------------------------------------------

def git_log(arguments: Mapping[str, Any], *, resolve: Callable[[str], Path],
            roots: Sequence[Path]) -> dict[str, Any]:
    limit = _option(arguments, "limit", LOG_DEFAULT_COMMITS)
    file = _option(arguments, "file", None)
    pathspec = [] if file is None else [f":(literal){check_file(file)}"]
    repository = open_repository(arguments, resolve, roots)
    payload: dict[str, Any] = {"path": repository.display, "file": None if file is None else check_file(file),
                               "commits": [], "count": 0, "truncated": False}
    if repository.git("rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
        return payload  # no commits yet
    result = repository.output(
        "log", "--no-color", "--no-show-signature", "--no-notes", "-z", f"--max-count={limit + 1}",
        "--format=%h%x1f%aI%x1f%an%x1f%s", "--end-of-options", "HEAD", "--", *pathspec,
    )
    records = [record for record in result.stdout.split(b"\0") if record]
    if result.truncated:
        records = records[:-1]
    commits = []
    for record in records:
        parts = record.split(b"\x1f", 3)
        if len(parts) == 4:
            commits.append({"commit": _text(parts[0]), "date": _text(parts[1]),
                            "author": _text(parts[2]), "subject": _text(parts[3])})
    payload["truncated"] = len(commits) > limit or result.truncated
    payload["commits"] = commits[:limit]
    payload["count"] = len(payload["commits"])
    return payload


# git.diff -------------------------------------------------------------------------------------

def git_diff(arguments: Mapping[str, Any], *, resolve: Callable[[str], Path],
             roots: Sequence[Path]) -> dict[str, Any]:
    staged = bool(_option(arguments, "staged", False))
    from_revision = _option(arguments, "from_revision", None)
    to_revision = _option(arguments, "to_revision", None)
    if to_revision is not None and from_revision is None:
        raise FileToolError(TO_WITHOUT_FROM)
    if staged and from_revision is not None:
        raise FileToolError(MODE_CONFLICT)
    if from_revision is not None:
        check_revision(from_revision)
        check_revision(to_revision if to_revision is not None else "HEAD")
    repository = open_repository(arguments, resolve, roots)
    envelope: dict[str, Any] = {"path": repository.display}
    args = ["diff", *DIFF_SAFETY]
    if from_revision is not None:
        to_revision = to_revision if to_revision is not None else "HEAD"
        first, second = resolve_commit(repository, from_revision), resolve_commit(repository, to_revision)
        envelope.update(mode="revisions", from_revision=from_revision, to_revision=to_revision,
                        from_commit=first[:12], to_commit=second[:12])
        args += ["--end-of-options", first, second]
    elif staged:
        envelope["mode"] = "staged"
        args.append("--cached")
    else:
        envelope["mode"] = "working"
    result = repository.output(*args, "--", *_protected_pathspecs(), limit=PATCH_MAX_BYTES + 1)
    patch, cut = _fit_patch(result.stdout.decode("utf-8", "replace"), envelope)
    return {**envelope, "diff": patch, "truncated": cut or result.truncated}


# git.show -------------------------------------------------------------------------------------

def git_show(arguments: Mapping[str, Any], *, resolve: Callable[[str], Path],
             roots: Sequence[Path]) -> dict[str, Any]:
    revision = check_revision(arguments["revision"])
    file = _option(arguments, "file", None)
    normalized = None if file is None else check_file(file)
    repository = open_repository(arguments, resolve, roots)
    oid = resolve_commit(repository, revision)
    envelope: dict[str, Any] = {"path": repository.display, "revision": revision, "commit": oid[:12]}
    if normalized is not None:
        return _show_file(repository, oid, normalized, envelope)
    meta = repository.output("log", "-1", "--no-color", "--no-show-signature", "--no-notes",
                             "--format=%aI%x1f%an%x1f%p%x1f%s%x1f%b", "--end-of-options", oid)
    parts = meta.stdout.decode("utf-8", "replace").split("\x1f", 4)
    if len(parts) != 5:
        raise FileToolError(GIT_FAILED)
    body = parts[4].strip()
    envelope.update(date=parts[0], author=_text(parts[1]), parents=parts[2].split(),
                    subject=_text(parts[3]), body=body[:SHOW_BODY_CHARS])
    if len(body) > SHOW_BODY_CHARS:
        envelope["body_truncated"] = True
    patch = repository.output("show", "--format=", "--patch", "--no-show-signature", "--no-notes",
                              *DIFF_SAFETY, "--end-of-options", oid, "--", *_protected_pathspecs(),
                              limit=PATCH_MAX_BYTES + 1)
    text, cut = _fit_patch(patch.stdout.decode("utf-8", "replace"), envelope)
    return {**envelope, "diff": text, "truncated": cut or patch.truncated}


def _show_file(repository: Repository, oid: str, file: str, envelope: dict[str, Any]) -> dict[str, Any]:
    spec = f"{oid}:{file}"
    kind = repository.git("cat-file", "-t", spec)
    if kind.returncode != 0:
        raise FileToolError(FILE_NOT_AT_REVISION)
    if kind.stdout.strip() != b"blob":
        raise FileToolError(NOT_A_FILE_AT_REVISION)
    content = repository.output("cat-file", "blob", spec)
    data = content.stdout
    if content.truncated:
        data = data[:data.rfind(b"\n") + 1]
    text = decode_text(data)
    if text is None:
        raise FileToolError(NOT_TEXT)
    lines = split_lines(text)
    window = lines[:READ_MAX_LINES]
    shown = [line[:READ_MAX_LINE_CHARS] for line in window]
    base = {**envelope, "file": file, "lines": [], "line_count": 0,
            "total_lines": None if content.truncated else len(lines), "truncated": True, "cut_lines": []}
    kept = _fitting(shown, base)
    cut = [offset + 1 for offset, line in enumerate(window[:kept]) if len(line) > READ_MAX_LINE_CHARS]
    result = {**base, "lines": shown[:kept], "line_count": kept,
              "truncated": content.truncated or kept < len(lines) or bool(cut)}
    del result["cut_lines"]
    if cut:
        result["cut_lines"] = cut
    return result
