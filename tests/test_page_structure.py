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


STYLE = INDEX.with_name("style.css")


def theme_tokens():
    """The color tokens of the light and the dark theme, read from the two blocks at the top of the sheet."""
    import re

    source = STYLE.read_text(encoding="utf-8")
    blocks = {
        "light": re.search(r":root \{(.*?)\n\}", source, re.S).group(1),
        "dark": re.search(r':root\[data-theme="dark"\] \{(.*?)\n\}', source, re.S).group(1),
    }
    found = {theme: re.findall(r"(--[a-z0-9-]+):\s*#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", block) for theme, block in blocks.items()}
    return {theme: {name: "#" + (value if len(value) == 6 else "".join(char * 2 for char in value)) for name, value in pairs}
            for theme, pairs in found.items()}


def channels(color):
    return [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]


def saturation(color):
    high, low = max(channels(color)), min(channels(color))
    lightness = (high + low) / 2
    return 0.0 if high == low else (high - low) / (1 - abs(2 * lightness - 1))


def luminance(color):
    return sum(weight * (value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
               for weight, value in zip((0.2126, 0.7152, 0.0722), channels(color)))


def contrast(first, second):
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_a_week_old_chat_is_not_shown_in_a_status_color():
    # DLQ-36: the 3 to 7 day band used the danger red, so an older chat read as an error.
    for theme, tokens in theme_tokens().items():
        week = tokens["--age-week"]
        assert week not in {tokens["--danger"], tokens["--warning"], tokens["--success"]}, theme
        assert saturation(week) < 0.25, (theme, week)


def test_the_week_band_is_readable_and_differs_from_the_old_band():
    for theme, tokens in theme_tokens().items():
        week, old = tokens["--age-week"], tokens["--age-old"]
        assert contrast(week, tokens["--panel"]) >= 4.5, theme
        assert contrast(week, old) >= 1.5, theme
