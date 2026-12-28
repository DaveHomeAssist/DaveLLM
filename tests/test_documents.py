"""DLQ-97: the text of a PDF or Word file is read on the router's machine, in a program of its own."""

import json
from io import BytesIO

import pytest
import respx

import davellm_documents as documents
from document_files import text_pdf, word_file, word_paragraph
from test_api_contracts import AUTH
from test_reply_sources import _chat, load_inventory

PDF = "application/pdf"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.mark.parametrize("name,media_type,kind", [
    ("a.PDF", "", "pdf"), ("no-extension", "application/pdf; charset=x", "pdf"), ("a.docx", "application/octet-stream", "word"),
    ("a.docm", None, "word"), ("a", WORD, "word"), ("notes.pdf.md", "text/markdown", None), ("old.doc", "application/msword", None),
])
def test_what_counts_as_a_document(name, media_type, kind):
    assert documents.document_kind(name, media_type) == kind


def test_a_pdf_gives_its_text_with_the_page_numbers():
    text = "[Page 1]\nLoad in at 8\n\n[Page 2]\nDoors at 19"
    assert documents.document_text("pdf", text_pdf(["Load in at 8", "Doors at 19"])) == (text, "indexed")


def test_a_word_file_gives_paragraphs_and_tables_in_order():
    def cell(text):
        return f"<w:tc>{word_paragraph(text)}</w:tc>"
    table = f"<w:tbl><w:tr>{cell('Truss')}{cell('12 m')}</w:tr><w:tr>{cell('Motors')}{cell('4')}</w:tr></w:tbl>"
    removed = "<w:p><w:del><w:r><w:delText>old</w:delText></w:r></w:del><w:r><w:t>new</w:t><w:tab/><w:t>Café</w:t></w:r></w:p>"
    text, status = documents.document_text("word", word_file(word_paragraph("Rigging") + table + removed))
    assert (text, status) == ("Rigging\nTruss | 12 m\nMotors | 4\nnew\tCafé", "indexed")


def locked_pdf():
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt("secret", algorithm="RC4-128")
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


ENTITIES = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'


@pytest.mark.parametrize("kind,content,status", [
    ("pdf", b"%PDF-1.7", documents.UNREADABLE),
    ("pdf", b"plain words", documents.UNREADABLE),
    ("pdf", text_pdf([""]), documents.NO_TEXT),
    ("pdf", text_pdf(["x"] * (documents.MAX_PAGES + 1)), documents.TOO_LARGE),
    ("word", b"PK\x03\x04 damaged", documents.UNREADABLE),
    ("word", word_file(""), documents.NO_TEXT),
    ("word", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", documents.PASSWORD),
    ("word", word_file(word_paragraph("&b;"), before=ENTITIES), documents.UNREADABLE),
    ("word", word_file(word_paragraph("a" * (documents.MAX_WORD_XML_BYTES + 1))), documents.TOO_LARGE),
], ids=["cut pdf", "not a pdf", "scan", "too many pages", "damaged word", "empty word", "locked word", "entities", "unpacks huge"])
def test_a_document_without_text_says_why(kind, content, status):
    assert documents.document_text(kind, content) == ("", status)


def test_a_locked_pdf_says_so():
    assert documents.document_text("pdf", locked_pdf()) == ("", documents.PASSWORD)


def test_a_document_that_takes_too_long_is_given_up():
    assert documents.document_text("pdf", text_pdf(["x"]), seconds=0.001) == ("", documents.UNREADABLE)


def test_the_reader_gets_none_of_the_routers_secrets(monkeypatch):
    monkeypatch.setenv("DAVE_API_KEY", "not-for-the-reader")
    seen = {}

    def run(command, **options):
        seen.update(options)
        raise OSError("not started")

    monkeypatch.setattr(documents.subprocess, "run", run)
    assert documents.document_text("pdf", b"") == ("", documents.UNREADABLE)
    assert "not-for-the-reader" not in seen["env"].values()


@pytest.fixture
def project(router_factory):
    router, client, _ = router_factory()
    created = client.post("/projects", json={"name": "Tour"}, headers=AUTH)
    return router, client, created.json()["project_id"]


@pytest.mark.parametrize("name,media_type,content", [
    ("rider.pdf", PDF, text_pdf(["The walrus code is 4417"])),
    ("rider.docx", WORD, word_file(word_paragraph("The walrus code is 4417"))),
])
def test_a_chat_is_answered_from_a_document_with_the_source_named(project, name, media_type, content):
    router, client, project_id = project
    sent = client.post(f"/projects/{project_id}/files", files={"file": (name, content, media_type)}, headers=AUTH)
    assert sent.status_code == 200 and sent.json()["status"] == "indexed" and sent.json()["token_count"] > 0
    with respx.mock(assert_all_called=True) as mock:
        load_inventory(client, mock)
        answer, messages = _chat(client, mock, "rider", project_id, "What is the walrus code?", "4417")
    assert "The walrus code is 4417" in json.dumps(messages)
    assert answer["sources"]["files"] == [name]


def test_a_document_stored_before_it_could_be_read_is_read_by_reindex(project, monkeypatch):
    router, client, project_id = project
    import project_context
    with monkeypatch.context() as older:
        older.setattr(project_context, "document_kind", lambda *_: None)
        file = client.post(f"/projects/{project_id}/files", files={"file": ("a.pdf", text_pdf(["Hello"]), PDF)}, headers=AUTH).json()
    assert file["status"] == "stored_unindexed"
    again = client.post(f"/projects/{project_id}/files/{file['file_id']}/reindex", headers=AUTH).json()
    assert again["status"] == "indexed"


def test_a_project_deleted_while_its_document_is_read_keeps_no_file(project, monkeypatch):
    router, client, project_id = project
    import project_context

    def read_slowly(*_):
        assert client.delete(f"/projects/{project_id}", headers=AUTH).status_code == 200
        return "text", "indexed"

    monkeypatch.setattr(project_context, "document_text", read_slowly)
    sent = client.post(f"/projects/{project_id}/files", files={"file": ("a.pdf", b"%PDF", PDF)}, headers=AUTH)
    assert sent.status_code == 400 and "was not found" in sent.json()["detail"]
    assert not [path for path in router.PROJECT_CONTEXT.uploads_root.rglob("*") if path.is_file()]


def test_a_chat_attachment_is_read_and_not_kept(project):
    router, client, _ = project
    sent = client.post("/documents/text", files={"file": ("a.pdf", text_pdf(["Hello"]), PDF)}, headers=AUTH)
    assert (sent.status_code, sent.json()) == (200, {"text": "[Page 1]\nHello"})
    assert not [path for path in router.PROJECT_CONTEXT.uploads_root.rglob("*") if path.is_file()]
    scan = client.post("/documents/text", files={"file": ("scan.pdf", text_pdf([""]), PDF)}, headers=AUTH)
    assert scan.status_code == 422 and "no text" in scan.json()["detail"] and len(scan.json()["detail"]) <= 200
    other = client.post("/documents/text", files={"file": ("a.txt", b"hello", "text/plain")}, headers=AUTH)
    assert other.status_code == 422
    big = client.post("/documents/text", files={"file": ("a.pdf", b"x" * (router.MAX_FILE_SIZE + 1), PDF)}, headers=AUTH)
    assert big.status_code == 413
    assert client.post("/documents/text", files={"file": ("a.pdf", b"", PDF)}).status_code == 401


def test_a_router_without_the_pdf_package_says_so(tmp_path, monkeypatch):
    """The package is loaded only to read a PDF, so an environment without it still runs everything else."""
    source = open(documents.__file__, encoding="utf-8").read().replace("from pypdf import", "from pypdf_missing import")
    copy = tmp_path / "davellm_documents.py"
    copy.write_text(source, encoding="utf-8")
    monkeypatch.setattr(documents, "__file__", str(copy))
    assert documents.document_text("pdf", text_pdf(["x"])) == ("", documents.NO_READER)
