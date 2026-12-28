"""One file that holds the chats and projects of a router, and reading it back (DLQ-100).

A backup is a zip of JSON files and the uploaded project files. `manifest.json` names every part with
its SHA-256, so a damaged file is refused before anything is changed. The project database travels as
rows and never as a database file, because a file from outside is not opened as a database.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

FORMAT = "davellm-backup"
VERSION = 1
MANIFEST = "manifest.json"
JSON_PARTS = ("chats.json", "projects.json", "settings.json", "project_context.json")
FILES = "files/"
MAX_JSON_BYTES = 1024 * 1024 * 1024
MAX_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024
PIECE = 1024 * 1024

DAMAGED = "This is not a DaveLLM backup, or the file is damaged. Nothing was changed."
NOT_FITTING = "The parts of this backup do not fit together, so it does not come from a backup of DaveLLM. Nothing was changed."
NEWER = "This backup was made by a newer DaveLLM. Update this router first. Nothing was changed."
TOO_LARGE = "This backup unpacks to more than 2 GB. Nothing was changed."


class BackupError(Exception):
    """Carries one of the sentences above."""


@dataclass
class Backup:
    chats: dict[str, dict]
    projects: dict[str, dict]
    settings: dict[str, str]
    context: dict[str, list[dict[str, Any]]]


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def write_backup(target: Path, backup: Backup, uploads_root: Path, *, product_version: str, created_at: str) -> None:
    parts: dict[str, str] = {}
    values = (backup.chats, backup.projects, backup.settings, backup.context)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in zip(JSON_PARTS, values):
            content = json.dumps(value, ensure_ascii=False).encode("utf-8", "surrogatepass")
            archive.writestr(name, content)
            parts[name] = digest(content)
        for row in backup.context["project_files"]:
            name = f"{row['project_id']}/{row['stored_name']}"
            try:
                content = (uploads_root / name).read_bytes()
            except FileNotFoundError:
                continue  # its text is in the rows, so the model can still use it
            archive.writestr(FILES + name, content)
            parts[FILES + name] = digest(content)
        manifest = {"format": FORMAT, "version": VERSION, "product_version": product_version,
                    "created_at": created_at, "parts": parts}
        archive.writestr(MANIFEST, json.dumps(manifest, indent=2))


def read_backup(source: BinaryIO, files_into: Path) -> Backup:
    """Check the whole backup and unpack its project files into `files_into`, an empty folder of the caller."""
    try:
        with zipfile.ZipFile(source) as archive:
            return _read(archive, files_into)
    except BackupError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, ValueError, KeyError, TypeError, AttributeError,
            RecursionError, NotImplementedError, RuntimeError, zlib.error):
        raise BackupError(DAMAGED) from None


def _read(archive: zipfile.ZipFile, files_into: Path) -> Backup:
    sizes = {entry.filename: entry.file_size for entry in archive.infolist()}
    if sum(sizes.values()) > MAX_UNPACKED_BYTES or max((sizes.get(name, 0) for name in (MANIFEST, *JSON_PARTS))) > MAX_JSON_BYTES:
        raise BackupError(TOO_LARGE)
    manifest = json.loads(archive.read(MANIFEST))
    if manifest["format"] != FORMAT:
        raise BackupError(DAMAGED)
    if manifest["version"] > VERSION:
        raise BackupError(NEWER)
    parts = manifest["parts"]
    if len(sizes) != len(archive.infolist()) or set(sizes) != {MANIFEST, *parts} or not set(JSON_PARTS) <= set(parts):
        raise BackupError(NOT_FITTING)
    values = []
    for name in JSON_PARTS:
        content = archive.read(name)
        if digest(content) != parts[name]:
            raise BackupError(DAMAGED)
        values.append(json.loads(content.decode("utf-8", "surrogatepass")))
    backup = Backup(*values)
    names = _file_names(backup)
    for name in set(parts) - set(JSON_PARTS):
        if name not in names:
            raise BackupError(NOT_FITTING)
        target = files_into / name.removeprefix(FILES)
        target.parent.mkdir(parents=True, exist_ok=True)
        seen = hashlib.sha256()
        with archive.open(name) as part, open(target, "wb") as file:
            while piece := part.read(PIECE):
                seen.update(piece)
                file.write(piece)
        if seen.hexdigest() != parts[name]:
            raise BackupError(DAMAGED)
    return backup


def _plain_name(value: Any) -> bool:
    """A name that stays inside its folder on every system."""
    return (isinstance(value, str) and 0 < len(value) <= 200 and value.strip(". ") == value
            and not any(character in '/\\:*?"<>|' or character < " " for character in value))


def _file_names(backup: Backup) -> set[str]:
    """Check the shape of each part and what one says about another. The project files it may hold."""
    chats, projects, settings, context = backup.chats, backup.projects, backup.settings, backup.context
    fits = (
        all(isinstance(part, dict) for part in (chats, projects, settings, context))
        and all(isinstance(chat, dict) and isinstance(chat.get("messages"), list)
                and all(isinstance(message, dict) for message in chat["messages"])
                and (chat.get("project_id") is None or chat["project_id"] in projects) for chat in chats.values())
        and all(_plain_name(key) and isinstance(project, dict) and isinstance(project.get("name"), str)
                for key, project in projects.items())
        and all(isinstance(value, str) for value in settings.values())
        and all(isinstance(rows, list) and all(isinstance(row, dict) for row in rows) for rows in context.values())
        and all(row["project_id"] in projects for rows in context.values() for row in rows if "project_id" in row)
        and all(_plain_name(row["stored_name"]) for row in context["project_files"])
    )
    if not fits:
        raise BackupError(NOT_FITTING)
    return {f"{FILES}{row['project_id']}/{row['stored_name']}" for row in context["project_files"]}
