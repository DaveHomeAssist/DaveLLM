"""Read the text of a PDF or Word file (DLQ-97).

The file comes from outside, so it is never opened in the router's own process. `document_text` hands
the bytes to this file run as a program of its own, which has a time limit and, where the system has
one, a memory limit. A file that hangs or fills the memory ends that program and nothing else. The
program runs no macro, follows no link and asks no other machine for anything.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import zipfile
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

READ_SECONDS = 30
MEMORY_BYTES = 1024 * 1024 * 1024
MAX_PAGES = 500
MAX_TEXT_CHARS = 2_000_000
MAX_WORD_XML_BYTES = 30 * 1024 * 1024

# At most two documents are read at once, so a batch of large ones cannot take the whole machine.
READERS = threading.BoundedSemaphore(2)

# The status of a document that gave no text, and what a chat attachment says for it.
NO_TEXT = "no_text_found"
UNREADABLE = "could_not_be_read"
PASSWORD = "needs_a_password"
TOO_LARGE = "too_much_text"
NO_READER = "pdf_reader_not_installed"

PROBLEMS = {
    NO_TEXT: "This document holds no text. A scan has only pictures of its pages. Attach a text version instead.",
    UNREADABLE: "This document could not be read. It may be damaged. Save it again, or choose a text file.",
    PASSWORD: "This document needs a password. Save a copy without one and attach that.",
    TOO_LARGE: "This document holds too much text. Attach a shorter part of it.",
    NO_READER: "This router has no PDF reader installed. Install requirements.txt again, or choose a text file.",
}

PDF_TYPE = "application/pdf"
WORD_TYPES = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",
              "application/vnd.ms-word.document.macroenabled.12")
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class DocumentProblem(Exception):
    """Carries one of the words above."""


def document_kind(name: str, media_type: str | None = "") -> str | None:
    """`pdf`, `word` or None. An old .doc file is neither: only its own program reads it well."""
    suffix = Path(name).suffix.lower()
    kind = (media_type or "").split(";")[0].strip().lower()
    if suffix == ".pdf" or kind == PDF_TYPE:
        return "pdf"
    if suffix in (".docx", ".docm") or kind in WORD_TYPES:
        return "word"
    return None


def document_text(kind: str, content: bytes, *, seconds: float = READ_SECONDS) -> tuple[str, str]:
    """The text and `indexed`, or an empty text and why there is none."""
    # The reader needs none of the router's settings, and the API key is one of them.
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if name in os.environ}
    try:
        with READERS:
            done = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), kind], input=content,
                                  capture_output=True, timeout=seconds, check=False, env=env)
        answer = json.loads(done.stdout) if done.returncode == 0 else {}
    except (subprocess.TimeoutExpired, OSError, ValueError):
        answer = {}
    text = answer.get("text") or ""
    return (text, "indexed") if text else ("", answer.get("problem") or UNREADABLE)


def _clean(text: str) -> str:
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text.replace("\r\n", "\n").replace("\r", "\n"))
    return text.encode("utf-8", "replace").decode("utf-8").strip()


def _pdf_text(content: bytes) -> str:
    try:
        from pypdf import PdfReader
        from pypdf.errors import DependencyError, FileNotDecryptedError
    except ImportError:
        raise DocumentProblem(NO_READER) from None
    try:
        reader = PdfReader(BytesIO(content))
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentProblem(PASSWORD)
        if len(reader.pages) > MAX_PAGES:
            raise DocumentProblem(TOO_LARGE)
        parts, size = [], 0
        for number, page in enumerate(reader.pages, 1):
            text = _clean(page.extract_text() or "")
            size += len(text)
            if size > MAX_TEXT_CHARS:
                raise DocumentProblem(TOO_LARGE)
            if text:
                parts.append(f"[Page {number}]\n{text}")
    except (DependencyError, FileNotDecryptedError):
        raise DocumentProblem(PASSWORD) from None
    return "\n\n".join(parts)


def _word_paragraph(paragraph: ElementTree.Element) -> str:
    out = []
    for node in paragraph.iter():
        if node.tag == f"{WORD}t":
            out.append(node.text or "")
        elif node.tag == f"{WORD}tab":
            out.append("\t")
        elif node.tag in (f"{WORD}br", f"{WORD}cr"):
            out.append("\n")
    return "".join(out)


def _word_blocks(parent: ElementTree.Element) -> list[str]:
    """Paragraphs in order. A table is one line for each row, with ` | ` between its cells."""
    blocks = []
    for node in parent:
        if node.tag == f"{WORD}p":
            blocks.append(_word_paragraph(node))
        elif node.tag == f"{WORD}tbl":
            for row in node.iter(f"{WORD}tr"):
                blocks.append(" | ".join(" ".join(_word_blocks(cell)).strip() for cell in row.findall(f"{WORD}tc")))
        elif node.tag in (f"{WORD}sdt", f"{WORD}sdtContent", f"{WORD}ins"):
            blocks.extend(_word_blocks(node))
    return blocks


def _word_text(content: bytes) -> str:
    if content.startswith(b"\xd0\xcf\x11\xe0"):  # Word wraps a file with a password in its old container
        raise DocumentProblem(PASSWORD)
    with zipfile.ZipFile(BytesIO(content)) as archive, archive.open("word/document.xml") as part:
        xml = part.read(MAX_WORD_XML_BYTES + 1)
    if len(xml) > MAX_WORD_XML_BYTES:
        raise DocumentProblem(TOO_LARGE)
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:  # Word writes neither
        raise DocumentProblem(UNREADABLE)
    body = ElementTree.fromstring(xml).find(f"{WORD}body")
    text = _clean("\n".join(_word_blocks(body)) if body is not None else "")
    if len(text) > MAX_TEXT_CHARS:
        raise DocumentProblem(TOO_LARGE)
    return text


def main() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    except (ImportError, ValueError, OSError):
        pass  # Windows has no such limit and macOS refuses this one; the time limit holds on both
    content = sys.stdin.buffer.read()
    try:
        text = {"pdf": _pdf_text, "word": _word_text}[sys.argv[1]](content)
        answer = {"text": text} if text else {"problem": NO_TEXT}
    except DocumentProblem as problem:
        answer = {"problem": str(problem)}
    except Exception:  # whatever a damaged file makes a reader raise
        answer = {"problem": UNREADABLE}
    print(json.dumps(answer))


if __name__ == "__main__":
    main()
