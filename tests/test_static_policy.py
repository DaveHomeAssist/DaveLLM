"""DLQ-41: every file of the static bundle carries one content security policy.

The policy keeps the page to its own origin: scripts, styles and connections from there only,
images from there or made in the page (``data:`` and ``blob:``), and no frames, plugins or
base changes. API routes keep their own headers. The page itself has to stay inside the
policy, so the last tests read the bundle for what the policy refuses, and for the few things
it allows only from the page's own origin and the page does without.
"""

import re
import subprocess
from pathlib import Path

import pytest

from app_source import STATIC
from conftest import TEST_API_KEY

REPO = Path(__file__).resolve().parents[1]
AUTH = {"X-API-Key": TEST_API_KEY}
HEADER = "content-security-policy"
POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-src 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)
STATIC_PATHS = (
    "/", "/index.html", "/monitoring.html", "/wallboard.html", "/app.js", "/composer.js", "/wallboard.js",
    "/style.css", "/wallboard.css", "/vendor/gsap/gsap.min.js", "/vendor/lucide/lucide.svg", "/brand.svg",
    "/favicon.svg",
)
# Every page and every script this project wrote, so a new one is read without being named here.
# The vendored GSAP build is checked in the browser fixtures.
PAGES = tuple(sorted(path.name for path in STATIC.glob("*.html")))
OWN_SCRIPTS = tuple(sorted(path.name for path in STATIC.glob("*.js")))


def directives(policy: str) -> dict[str, list[str]]:
    parsed: dict[str, list[str]] = {}
    for part in policy.split(";"):
        name, *sources = part.split()
        assert name not in parsed, f"{name} is named twice"
        parsed[name] = sources
    return parsed


def test_every_static_response_carries_the_policy(router_factory):
    _, client, _ = router_factory()
    for path in STATIC_PATHS:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers.get(HEADER) == POLICY, path


def test_a_revalidated_static_response_carries_the_policy(router_factory):
    # A browser that kept a file from before the policy existed revalidates it and gets a 304.
    # The headers of that answer replace the stored ones, so the policy has to be on it.
    _, client, _ = router_factory()
    for path in ("/", "/app.js", "/style.css"):
        first = client.get(path)
        revalidated = client.get(path, headers={"If-None-Match": first.headers["etag"]})
        assert revalidated.status_code == 304, path
        assert revalidated.headers.get(HEADER) == POLICY, path
        assert revalidated.headers["cache-control"] == "no-cache", path


def test_api_responses_keep_their_own_headers(router_factory):
    _, client, _ = router_factory()
    assert HEADER not in client.get("/health").headers
    assert HEADER not in client.get("/nodes", headers=AUTH).headers
    assert HEADER not in client.get("/nodes").headers
    assert HEADER not in client.get("/conversations", headers=AUTH).headers
    assert HEADER not in client.get("/app.py").headers


def test_the_policy_is_the_constant_the_router_sends(router_factory):
    router, _, _ = router_factory()
    assert router.STATIC_CONTENT_SECURITY_POLICY == POLICY


def test_the_policy_keeps_the_page_to_its_own_origin():
    parsed = directives(POLICY)
    for name in ("default-src", "script-src", "style-src", "connect-src", "form-action"):
        assert parsed[name] == ["'self'"], name
    assert parsed["img-src"] == ["'self'", "data:", "blob:"]
    for name in ("object-src", "base-uri", "frame-src", "frame-ancestors"):
        assert parsed[name] == ["'none'"], name
    for name, sources in parsed.items():
        for source in sources:
            assert source in ("'self'", "'none'", "data:", "blob:"), f"{name} allows {source}"


def test_the_fixtures_read_the_policy_the_router_sends():
    # Three browser fixtures serve the bundle themselves and send the policy read from app.py.
    script = "process.stdout.write(require('./tests/static_policy.cjs').staticPolicy())"
    result = subprocess.run(["node", "-e", script], cwd=REPO, capture_output=True, text=True, check=True)
    assert result.stdout == POLICY


INLINE_SCRIPT = re.compile(r"<script\b(?![^>]*\bsrc=)[^>]*>", re.I)
BLOCKED_IN_A_PAGE = {
    "an inline script": INLINE_SCRIPT,
    "an inline style block": re.compile(r"<style\b", re.I),
    "a style attribute": re.compile(r"\sstyle\s*=", re.I),
    "an inline event handler": re.compile(r"<[^>]*\son[a-z]+\s*=", re.I),
    "a javascript: address": re.compile(r"javascript:", re.I),
    "a frame, plugin or base element": re.compile(r"<(iframe|frame|object|embed|base)\b", re.I),
    # Something the page would load or post to. A plain link to another site is not one: the
    # policy does not stop a reader from following it.
    "an address on another host": re.compile(
        r"""(?:\b(?:src|action|poster|data)|<(?:link|use|image)\b[^>]*\b(?:xlink:)?href)\s*=\s*["']\s*(?:[a-z][a-z0-9+.-]*:)?//""", re.I),
}
# The first five are refused outright. A script element, a worker and a socket are allowed from the
# page's own origin, which a pattern cannot tell from the refused kind; the page uses none of them,
# and a first use is a reason to read the policy and then to narrow these patterns.
BLOCKED_IN_A_SCRIPT = {
    "eval": re.compile(r"\beval\s*\("),
    "a function made from text": re.compile(r"\bnew\s+Function\s*\(|[^.\w]Function\s*\(\s*[\"'`]"),
    "a timer given text": re.compile(r"\bset(?:Timeout|Interval)\s*\(\s*[\"'`]"),
    "markup written as text": re.compile(r"\.(?:innerHTML|outerHTML)\s*[+]?=(?!=)|insertAdjacentHTML|document\.write"),
    "a style attribute set as text": re.compile(r"""setAttribute\(\s*["']style["']"""),
    "a made style, script or frame element": re.compile(r"""createElement\(\s*["'](?:style|script|iframe|frame|object|embed|base)["']"""),
    "a worker": re.compile(r"\bnew\s+(?:Shared)?Worker\s*\(|serviceWorker\s*\.\s*register"),
    "a socket": re.compile(r"\bnew\s+WebSocket\s*\(|\bnew\s+EventSource\s*\("),
    "an address on another host": re.compile(r"""["'`](?:https?:|wss?:)?//[a-z0-9]""", re.I),
}
# Addresses a script may name without loading anything from them.
NAMED_ADDRESSES = {
    # The XML namespaces of the elements the page builds.
    "http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink",
    # The router's default address, which app.js falls back to only where there is no window
    # (the unit tests). In a browser the page talks to the origin it was loaded from.
    "http://127.0.0.1:8000",
}


def blocked(text: str, patterns: dict[str, re.Pattern]) -> list[str]:
    found = []
    for label, pattern in patterns.items():
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            excerpt = text[match.start():match.start() + 60].splitlines()[0]
            found.append(f"{label} at line {line}: {excerpt}")
    return found


def without_named_addresses(text: str) -> str:
    for address in NAMED_ADDRESSES:
        text = text.replace(address, "")
    return text


@pytest.mark.parametrize("page", PAGES)
def test_a_page_holds_nothing_the_policy_blocks(page):
    assert blocked((STATIC / page).read_text(), BLOCKED_IN_A_PAGE) == []


@pytest.mark.parametrize("script", OWN_SCRIPTS)
def test_a_script_stays_clear_of_the_policy(script):
    assert blocked(without_named_addresses((STATIC / script).read_text()), BLOCKED_IN_A_SCRIPT) == []


def test_the_page_checks_catch_what_the_policy_blocks():
    # The two checks above pass on a clean bundle, so they are held to samples of each kind.
    page_samples = {
        "an inline script": "<script>run()</script>",
        "an inline style block": "<style>p { color: red }</style>",
        "a style attribute": '<p style="color: red">',
        "an inline event handler": '<button onclick="run()">',
        "a javascript: address": '<a href="javascript:run()">',
        "a frame, plugin or base element": '<iframe src="page.html"></iframe>',
        "an address on another host": '<script src="https://cdn.example/app.js"></script>',
    }
    assert set(page_samples) == set(BLOCKED_IN_A_PAGE)
    for label, sample in page_samples.items():
        assert any(found.startswith(label) for found in blocked(sample, BLOCKED_IN_A_PAGE)), label
    script_samples = {
        "eval": "eval(text)",
        "a function made from text": 'const run = new Function("return 1")',
        "a timer given text": 'setTimeout("run()", 10)',
        "markup written as text": "box.innerHTML = text",
        "a style attribute set as text": 'box.setAttribute("style", "color: red")',
        "a made style, script or frame element": 'document.createElement("style")',
        "a worker": 'new Worker("work.js")',
        "a socket": 'new WebSocket("/live")',
        "an address on another host": 'fetch("https://api.example/data")',
    }
    assert set(script_samples) == set(BLOCKED_IN_A_SCRIPT)
    for label, sample in script_samples.items():
        assert any(found.startswith(label) for found in blocked(sample, BLOCKED_IN_A_SCRIPT)), label
    assert blocked('<script src="app.js"></script><p class="note"><a href="https://example.org/">site</a>'
                   '<link rel="stylesheet" href="style.css"><svg><use href="icons.svg#mark"></use></svg>', BLOCKED_IN_A_PAGE) == []
    for loaded in ('<link rel="stylesheet" href="https://cdn.example/site.css">', '<img src="//cdn.example/a.png">',
                   '<svg><use href="https://cdn.example/icons.svg#mark"></use></svg>', '<form action="https://example.org/post">'):
        assert any(found.startswith("an address on another host") for found in blocked(loaded, BLOCKED_IN_A_PAGE)), loaded
    assert blocked('box.textContent = text; if (a.innerHTML === b) run(); box.style.width = "4px";', BLOCKED_IN_A_SCRIPT) == []
