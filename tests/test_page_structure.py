"""The app page's own structure (DLQ-36): every dialog has a name a screen reader can announce,
and no text field starts with white space in it."""
from html.parser import HTMLParser
from pathlib import Path

INDEX = Path(__file__).resolve().parents[1] / "static" / "index.html"
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Page(HTMLParser):
    """Collects each dialog's attributes, the text under every id, and each textarea's first value."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open = []          # [tag, id, text parts] for every element that is still open
        self.text_by_id = {}
        self.dialogs = []
        self.textareas = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "dialog":
            self.dialogs.append(attributes)
        if tag in VOID:
            return
        self.open.append([tag, attributes.get("id"), [], attributes])

    def handle_endtag(self, tag):
        if tag not in [entry[0] for entry in self.open]:
            return
        while self.open:
            name, element_id, parts, attributes = self.open.pop()
            text = "".join(parts)
            if element_id:
                self.text_by_id[element_id] = text
            if name == "textarea":
                self.textareas.append((attributes.get("id") or attributes.get("name"), text))
            if name == tag:
                break

    def handle_data(self, data):
        for entry in self.open:
            entry[2].append(data)


def read_page():
    page = Page()
    page.feed(INDEX.read_text(encoding="utf-8"))
    page.close()
    return page


def dialog_name(attributes, text_by_id):
    label = (attributes.get("aria-label") or "").strip()
    if label:
        return label
    names = [text_by_id.get(ref, "").strip() for ref in (attributes.get("aria-labelledby") or "").split()]
    return " ".join(name for name in names if name)


def test_every_dialog_has_a_name():
    page = read_page()
    assert len(page.dialogs) >= 9
    unnamed = [attributes.get("id") for attributes in page.dialogs if not dialog_name(attributes, page.text_by_id)]
    assert unnamed == []


def test_a_dialog_is_named_by_its_own_heading():
    page = read_page()
    names = {attributes["id"]: dialog_name(attributes, page.text_by_id) for attributes in page.dialogs}
    assert names["runtimeDialog"] == "Send to"
    assert names["projectPickerDialog"] == "Project for this chat"
    assert names["credentialDialog"] == "Connect to DaveLLM"
    assert names["newProjectDialog"] == "New project"


def test_a_label_reference_points_at_one_element_of_the_page():
    page = read_page()
    source = INDEX.read_text(encoding="utf-8")
    for attributes in page.dialogs:
        for ref in (attributes.get("aria-labelledby") or "").split():
            assert source.count(f'id="{ref}"') == 1, ref


def test_no_text_field_starts_with_white_space():
    page = read_page()
    assert len(page.textareas) >= 6
    padded = [name for name, text in page.textareas if text and not text.strip()]
    assert padded == []
