import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]


class DocumentationAttributeParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.copy_payload = None
        self.copy_handler = None

    def handle_starttag(self, tag, attrs):
        if tag != "div":
            return
        attributes = dict(attrs)
        if "data-copy" in attributes:
            self.copy_payload = attributes["data-copy"]
            self.copy_handler = attributes.get("onclick")


def test_public_documentation_matches_the_desktop_runtime_contract():
    package = json.loads((REPO / "package.json").read_text())
    package_lock = json.loads((REPO / "package-lock.json").read_text())
    version = (REPO / "VERSION").read_text().strip()
    landing = (REPO / "docs" / "index.html").read_text()
    landing_lower = landing.lower()

    assert package["name"] == "davellm-desktop"
    assert package["scripts"]["start"] == "electron ."
    assert re.fullmatch(
        r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?",
        version,
    )
    assert package["version"] == version
    assert package_lock["version"] == version
    assert package_lock["packages"][""]["version"] == version

    for required in (
        "npm start",
        "DAVE_API_KEY",
        "DAVE_NODES",
        "http://127.0.0.1:8000/",
        "Electron",
        "FastAPI",
        "Ollama",
    ):
        assert required in landing

    for obsolete in (
        "npx davellm start",
        "davellm start --model",
        "localhost:3000",
        "/ui",
        "no api keys",
        "drop-in replacement",
        "/v1/chat/completions",
        "gguf",
    ):
        assert obsolete not in landing_lower

    assert "nav { flex-direction: column; align-items: flex-start; gap: 14px; }" in landing
    assert ".nav-links { width: 100%; flex-wrap: wrap; gap: 10px 18px; }" in landing
    assert "data-copy=\"export DAVE_API_KEY=" in landing
    assert "onclick=\"copyToClipboard(this, this.dataset.copy)\"" in landing
    assert "const orig = el.innerHTML;" in landing
    assert "el.innerHTML = orig;" in landing

    parser = DocumentationAttributeParser()
    parser.feed(landing)
    parser.close()
    assert parser.copy_payload == (
        "export DAVE_API_KEY='<local-secret>'\n"
        "export DAVE_NODES='<configured-node-json>'\n"
        "npm start"
    )
    assert parser.copy_handler == "copyToClipboard(this, this.dataset.copy)"
    subprocess.run(
        ["node", "-e", f"new Function({parser.copy_handler!r})"],
        check=True,
    )


def test_documentation_map_and_operations_runbook_preserve_boundaries():
    readme = (REPO / "README.md").read_text()
    operations = (REPO / "docs" / "OPERATIONS.md").read_text()
    project_spec = (REPO / "PROJECT_SPEC.md").read_text()
    integration = (REPO / "INTEGRATION.md").read_text()
    maintainer_contract = (REPO / "CLAUDE.md").read_text()

    for documented_path in (
        "[README.md](README.md)",
        "[PROJECT_SPEC.md](PROJECT_SPEC.md)",
        "[INTEGRATION.md](INTEGRATION.md)",
        "[CLAUDE.md](CLAUDE.md)",
        "[docs/OPERATIONS.md](docs/OPERATIONS.md)",
        "[DaveHarness boundary and versioning decision](docs/decisions/0001-daveharness-boundary-and-versioning.md)",
        "[DaveHarness implementation plan](docs/DAVEHARNESS_IMPLEMENTATION_PLAN.md)",
        "[dave-llm-feature-analysis-2026-03-25.md](dave-llm-feature-analysis-2026-03-25.md)",
        "[Public landing page](https://davehomeassist.github.io/DaveLLM/)",
    ):
        assert documented_path in readme

    for required in (
        "DAVE_API_KEY",
        "DAVE_NODES",
        "DAVE_DATA_DIR",
        "GET /health",
        "GET /nodes",
        "GET /nodes/{node_id}/models",
        "http://127.0.0.1:8000/",
        "X-API-Key",
    ):
        assert required in operations

    for persisted_path in (
        "dave_conversations.json",
        "dave_projects.json",
        "dave_settings.json",
        "dave_project_context.db",
        "dave_vectors.db",
        "feedback.db",
        "performance.db",
        "cost_log.jsonl",
        "run_journal.jsonl",
        "project_uploads/",
    ):
        assert persisted_path in operations
        assert persisted_path in project_spec

    for required_contract in (
        "## 4. Functional requirements",
        "## 7. System architecture",
        "## 9. Security and privacy requirements",
        "## 13. Quality and acceptance criteria",
        "## 15. Known limits and open decisions",
        "DAVE_ENABLE_TOOLS",
        "DAVE_ENABLE_SHELL_TOOL",
        "X-API-Key",
        "DaveHarness",
        "root `VERSION`",
    ):
        assert required_contract in project_spec

    for version_contract in (integration, operations, maintainer_contract):
        assert "`VERSION`" in version_contract

    for harness_contract in (project_spec, maintainer_contract):
        assert "DaveLLM consumes DaveHarness" in harness_contract

    assert "PLACEHOLDER_" not in operations
    assert "PLACEHOLDER_" not in project_spec


def test_daveharness_implementation_plan_is_complete_and_linked():
    plan = (REPO / "docs" / "DAVEHARNESS_IMPLEMENTATION_PLAN.md").read_text()
    project_spec = (REPO / "PROJECT_SPEC.md").read_text()
    action_ids = [
        int(match)
        for match in re.findall(r"^\| (\d+) \|", plan, flags=re.MULTILINE)
    ]

    assert action_ids == list(range(1, 61))
    for phase in range(10):
        assert f"### H{phase}:" in plan
    for required in (
        "**Baseline:** DaveLLM `2.1.0`, DaveHarness `0.1.0`",
        "**Current:** DaveLLM `2.1.0`, DaveHarness `1.0.0-rc.1`",
        "**Target:** DaveHarness `1.0.0`",
        "RunSnapshot",
        "ApprovalDecision",
        "CancellationToken",
        "EventSink",
        "RunStore",
        "POST /tools/agent/runs",
        "Tools and shell remain default-off",
        "September 23 authorization expired; qualification incomplete",
    ):
        assert required in plan
    assert "(docs/DAVEHARNESS_IMPLEMENTATION_PLAN.md)" in project_spec


def test_daveharness_execution_semantics_are_documented_consistently():
    documents = {
        name: (REPO / path).read_text()
        for name, path in {
            "project_spec": Path("PROJECT_SPEC.md"),
            "maintainer": Path("CLAUDE.md"),
            "readme": Path("README.md"),
            "integration": Path("INTEGRATION.md"),
            "decision": Path(
                "docs/decisions/0001-daveharness-boundary-and-versioning.md"
            ),
            "plan": Path("docs/DAVEHARNESS_IMPLEMENTATION_PLAN.md"),
        }.items()
    }

    assert (REPO / "VERSION").read_text().strip() == "2.1.0"
    harness_version = (REPO / "daveharness" / "_version.py").read_text()
    assert re.search(r'^__version__ = "1\.0\.0-rc\.1"$', harness_version, re.MULTILINE)
    for content in documents.values():
        assert "0.2.0" in content
        assert "0.3.0" in content
        assert "0.4.0" in content
        assert "0.5.0" in content
        assert "0.6.0" in content
        assert "0.7.0" in content
        assert "0.8.0" in content
        assert "0.9.0" in content
    for name in ("project_spec", "maintainer", "readme", "integration", "decision"):
        assert "/tools/agent/resume" in documents[name]
        assert "deadline_abandoned" in documents[name]
        assert "300" in documents[name]


def test_h6_support_table_and_deprecation_policy_are_locked():
    guide = (REPO / "docs" / "DAVEHARNESS_H6_FACADE.md").read_text()
    for required in (
        "| API | Support | Contract |",
        "`RunStore`, `InMemoryRunStore`, `Harness`",
        "`run_executor_loop`, `resume_executor_loop`, `run_tool`",
        "No public name in DaveHarness `1.x` is removed.",
        "no root-shim removal before a separately approved DaveLLM major version",
    ):
        assert required in guide


def test_maintainer_notes_describe_the_native_tool_loop_transport():
    """DLA-04: CLAUDE.md once said the tool loop used /v1 without num_ctx and that
    thinking and metrics reached no client; the native adapter (DL-TRANSPORT-01b)
    and DL-UX-01 superseded all three statements."""
    notes = (REPO / "CLAUDE.md").read_text()
    integration = (REPO / "INTEGRATION.md").read_text()
    app = (REPO / "app.py").read_text()

    for superseded in (
        "the tool loop does not use it",
        "because their `/v1` requests send no `num_ctx`",
        "nothing forwards them to the UI yet",
    ):
        assert superseded not in notes, superseded
    assert "parsed but not yet surfaced" not in integration

    # What the notes say now is what the code does.
    assert "ollama_chat_bounded" in notes and "await ollama_chat_bounded(" in app
    assert "Agent runs pass the same `window`" in notes
    assert "capture_brain=True, window=chat_num_ctx(req.model)" in app
    assert '"/v1/chat/completions"' not in app and "/v1/chat/completions\"" not in app


# DLQ-64: PROJECT_SPEC.md section 8 names every key the page's scripts write to the browser's storage.
#
# The section allowed one record in the browser's lasting storage, the suggestion preferences, while
# the scripts had come to write sixteen keys there, each added with a task of its own. A rule that the
# code has left behind protects nothing, so the section lists the keys and what each holds, and the
# tests below read the writes out of the scripts and compare. A new key fails here until it has a
# row, which is the moment to check it against the rule the section keeps.

STORES = ("localStorage", "sessionStorage")


def own_scripts():
    """The page's own scripts. Vendored ones sit in a folder below and use no storage."""
    return {path.name: path.read_text(encoding="utf-8") for path in sorted((REPO / "static").glob("*.js"))}


def storage_writes(store, scripts):
    """Each key the scripts write to one store, with the places that write it.

    A write is `<store>.setItem(key, ...)`. The key is a quoted name, a constant that holds one, or
    the first parameter of a small function that the scripts call with one of those. Anything else
    cannot be read here and fails, so that no write is left out of the comparison without a word.
    """
    constants = {}
    for text in scripts.values():
        for name, value in re.findall(r'^const ([A-Z][A-Z0-9_]*) = "([^"\n]+)";', text, re.M):
            assert constants.setdefault(name, value) == value, f"{name} holds two values"

    def key_of(argument):
        quoted = re.fullmatch(r'"([^"\n]+)"', argument)
        return quoted.group(1) if quoted else constants.get(argument)

    def first_arguments(call, text):
        """The first argument of every call in a text, and its line. No call is passed over."""
        found = [
            (match.group(1), text.count("\n", 0, match.start()) + 1, match.group(0))
            for match in re.finditer(call + r"\(\s*([^,]+?)\s*,", text)
        ]
        assert len(found) == len(re.findall(call + r"\(", text)), f"a call of {call} without a second argument"
        return found

    found = {}
    unread = []
    for name, text in scripts.items():
        for argument, line, write in first_arguments(re.escape(store) + r"\.setItem", text):
            key = key_of(argument)
            if key:
                found.setdefault(key, set()).add(f"{name}:{line}")
                continue
            # A function that passes its first parameter on: read the keys from its calls.
            holder = re.search(
                r"^function (\w+)\(" + re.escape(argument) + r"\b[^)]*\) \{\n[^\n]*" + re.escape(write),
                text,
                re.M,
            )
            if not holder:
                unread.append(f"{name}:{line} {argument}")
                continue
            for other, body in scripts.items():
                for passed, at, _ in first_arguments(r"(?<!function )\b" + holder.group(1), body):
                    if key_of(passed):
                        found.setdefault(key_of(passed), set()).add(f"{other}:{at}")
                    else:
                        unread.append(f"{other}:{at} {passed}")
    assert not unread, f"{store} writes whose key cannot be read from the source: {unread}"
    return found


def storage_section():
    spec = (REPO / "PROJECT_SPEC.md").read_text(encoding="utf-8")
    return spec[spec.index("## 8. Data and persistence"):spec.index("## 9. Security and privacy requirements")]


def listed_keys(store, section):
    """The rows of the section's table for one store: each key with the rest of its row."""
    header = f"| Key in `{store}` | Holds | Written by |"
    assert section.count(header) == 1, f"section 8 has no table that starts with: {header}"
    lines = section[section.index(header):].split("\n\n", 1)[0].splitlines()[2:]
    rows = [re.fullmatch(r"\| `([^`]+)` \| (\S[^|]*) \| ([^|]+) \|", line) for line in lines]
    assert lines and all(rows), [line for line, row in zip(lines, rows) if not row]
    names = [row.group(1) for row in rows]
    assert len(names) == len(set(names)), "a key is listed twice"
    return {row.group(1): row.group(3) for row in rows}


def test_the_scripts_reach_browser_storage_only_in_ways_the_comparison_reads():
    # A write through another name, an index or `clear` would pass the comparison unseen, so every
    # mention of a store is one of the three calls. A comment that names a store counts as a mention.
    for name, text in own_scripts().items():
        for use in re.finditer(r"\b(?:localStorage|sessionStorage)\b(?!\.(?:getItem|setItem|removeItem)\()", text):
            line = text.count("\n", 0, use.start()) + 1
            raise AssertionError(
                f"static/{name}:{line} names browser storage without getItem, setItem or removeItem, "
                "which the comparison with PROJECT_SPEC.md section 8 cannot read"
            )
    # The scripts the comparison leaves out name neither store: the vendored ones, and the desktop
    # shell, whose preload runs beside the page.
    others = sorted(path for path in (REPO / "static").rglob("*.js") if path.parent != REPO / "static")
    others += sorted((REPO / "desktop").glob("*.js"))
    assert len(others) >= 3, others
    for path in others:
        text = path.read_text(encoding="utf-8")
        assert "localStorage" not in text and "sessionStorage" not in text, str(path.relative_to(REPO))
    # The reader finds the writes it is known to have: one direct, one through a constant, one through
    # the small function, and the two of the session.
    scripts = own_scripts()
    lasting = storage_writes("localStorage", scripts)
    assert {"davellm.toolMode", "dave_theme", "dave_convo_sort"} <= set(lasting), sorted(lasting)
    assert {"dave_api_key_session", "davellm_draft_session"} <= set(storage_writes("sessionStorage", scripts))


def test_the_spec_lists_every_key_the_scripts_write_to_browser_storage():
    scripts = own_scripts()
    section = storage_section()
    for store in STORES:
        written = storage_writes(store, scripts)
        listed = listed_keys(store, section)
        assert set(listed) == set(written), {
            "written and not listed": {key: sorted(written[key]) for key in set(written) - set(listed)},
            "listed and not written": sorted(set(listed) - set(written)),
        }
        # The last column names every script that writes the key.
        for key, places in written.items():
            for script in sorted({place.split(":")[0] for place in places}):
                assert f"`static/{script}`" in listed[key], f"the row of {key} does not name static/{script}"

    # The rule the list is checked against stays in the section, and the earlier one is gone.
    assert "may persist only the versioned, allowlisted suggestion preferences" not in section
    rule = re.search(r"^No key in `localStorage` holds ([^\n]+)$", section, re.M)
    assert rule, "section 8 no longer says what lasting storage never holds"
    for never in ("message text", "attachment", "address", "API key", "system prompt"):
        assert never in rule.group(1), never
    # The key and the unsent draft last no longer than the tab.
    assert set(storage_writes("sessionStorage", scripts)) & set(storage_writes("localStorage", scripts)) == set()


def test_the_spec_names_every_key_the_page_removes_at_startup_and_none_of_them_is_written():
    app = (REPO / "static" / "app.js").read_text(encoding="utf-8")
    removed = []
    for name in ("LEGACY_CONTENT_STORAGE_KEYS", "RETIRED_STORAGE_KEYS"):
        listed = re.search(r"^const " + name + r" = \[([^\]\n]*)\];$", app, re.M)
        assert listed, f"static/app.js no longer holds {name} in one line"
        keys = re.findall(r'"([^"\n]+)"', listed.group(1))
        assert keys, name
        # The list is removed in one loop, so every key in it goes.
        assert f"{name}.forEach((key) => localStorage.removeItem(key));" in app, name
        removed += keys

    section = storage_section()
    written = set(storage_writes("localStorage", own_scripts()))
    for key in removed:
        assert f"`{key}`" in section, f"section 8 does not name the removed key {key}"
        assert key not in written, f"{key} is removed at startup and written again"
