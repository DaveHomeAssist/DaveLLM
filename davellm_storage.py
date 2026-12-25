"""How the router keeps its JSON files: one router per data folder, whole reads, one save at a time.

The chats, projects and settings live in memory and each save writes the whole file, so three things lose
them: starting from a file that could not be read and then saving over it, two saves that share one
temporary file, and two routers that save over each other in one folder.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

LOCK_NAME = "dave_router.lock"

# Held for a whole save. Take it as well around a save of a changed copy that memory takes over afterwards,
# or a save in between writes a file without one of the two changes.
SAVING = threading.RLock()

_HELD: dict[Path, int] = {}


class StorageError(RuntimeError):
    """The router cannot start on this data folder without a risk to what is in it."""


def hold_data_folder(folder: Path) -> None:
    """Create the data folder and keep it for this process until it ends, however it ends.

    The system drops the lock with the process, so a crash leaves nothing to clean up. The file stays
    and means nothing by itself. A second import in the same process already holds the folder.
    """
    folder.mkdir(parents=True, exist_ok=True)
    folder = folder.resolve()
    if folder in _HELD:
        return
    try:
        handle = os.open(folder / LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        raise StorageError(f"DaveLLM cannot write to its data folder {folder} ({type(exc).__name__})") from None
    try:
        if fcntl:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        os.close(handle)
        if fcntl and not isinstance(exc, BlockingIOError):
            raise StorageError(
                f"DaveLLM cannot lock its data folder {folder} ({type(exc).__name__}). Keep it on a local disk."
            ) from None
        raise StorageError(
            f"Another DaveLLM router is using the data folder {folder}. Stop it first, or give this one its own "
            "DAVE_DATA_DIR. Two routers on one folder overwrite each other's chats."
        ) from None
    _HELD[folder] = handle


def read_store(path: Path) -> dict[str, Any]:
    """The saved object, or an empty one when nothing was saved yet.

    Anything else stops the start and leaves the file alone, because the next save would replace it.
    """
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return value
        why = "it holds no JSON object"
    except FileNotFoundError:
        if not path.is_symlink():
            return {}
        why = "it is a link to a file that is not there"
    except json.JSONDecodeError as exc:
        why = f"it is not complete JSON, line {exc.lineno}"
    except (OSError, ValueError, RecursionError) as exc:
        why = type(exc).__name__
    raise StorageError(
        f"DaveLLM did not start, because it cannot read {path}: {why}. The file was not changed. "
        "Put a good copy in its place, or move it away to start without it."
    )


def write_store(path: Path, value: Any) -> None:
    """Replace the file with `value` in one step. Raises OSError and leaves the old file when that fails."""
    with SAVING:
        # The compact encoder runs in one piece, so no other thread can change `value` halfway through.
        # The indented one does not, and stops when a chat is added while it writes.
        settled = json.loads(json.dumps(value))
        tmp = path.with_suffix(".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as file:
                json.dump(settled, file, indent=2)
                file.flush()
                os.fsync(file.fileno())  # or a power cut can leave the new name on an empty file
            tmp.replace(path)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
