"""DLQ-41: every file of the static bundle carries one content security policy.

The policy keeps the page to its own origin: scripts, styles and connections from there only,
images from there or made in the page (``data:`` and ``blob:``), and no frames, plugins or
base changes. API routes keep their own headers. The page itself has to stay inside the
policy, so the last tests read the bundle for what the policy refuses, and for the few things
it allows only from the page's own origin and the page does without.

DLQ-62: the same answers carry three more headers. ``X-Content-Type-Options`` stops a browser
from guessing the type of a file, so the bundle's own types are fixed and no longer taken from
the host's table. ``Referrer-Policy`` keeps the router's address out of every request the page
makes and every link a reader follows. ``Permissions-Policy`` takes away the device and sensor
features the page does not use, and keeps the microphone, which voice input uses.
"""

import json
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
# DLQ-62: the three headers every file of the bundle carries beside the policy.
TYPE_OPTIONS = "nosniff"
REFERRER_POLICY = "no-referrer"
PERMISSIONS_POLICY = (
    "accelerometer=(), camera=(), clipboard-read=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), "
    "idle-detection=(), magnetometer=(), microphone=(self), midi=(), payment=(), serial=(), usb=()"
)
MORE_HEADERS = {
    "x-content-type-options": TYPE_OPTIONS,
    "referrer-policy": REFERRER_POLICY,
    "permissions-policy": PERMISSIONS_POLICY,
}
# Every file of the bundle, so a new one is asked for without being named here.
BUNDLE = tuple(sorted(path.relative_to(STATIC).as_posix() for path in STATIC.rglob("*") if path.is_file()))
# The types the router gives the files a page loads, whatever the host's own table says.
BUNDLE_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
# A license and a notice, which no page loads: their type stays the host's.
TYPE_LEFT_TO_THE_HOST = {"", ".md"}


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


def test_every_file_of_the_bundle_carries_the_three_headers(router_factory):
    _, client, _ = router_factory()
    assert len(BUNDLE) > 20
    for name in BUNDLE:
        response = client.get(f"/{name}")
        assert response.status_code == 200, name
        for header, value in MORE_HEADERS.items():
            assert response.headers.get(header) == value, f"{name}: {header}"
    front = client.get("/")
    assert {header: front.headers.get(header) for header in MORE_HEADERS} == MORE_HEADERS


def test_a_revalidated_static_response_carries_the_three_headers(router_factory):
    # A browser adds the headers of a 304 to the copy it kept, which may be older than these headers.
    _, client, _ = router_factory()
    for path in ("/", "/app.js", "/style.css", "/brand.svg"):
        first = client.get(path)
        revalidated = client.get(path, headers={"If-None-Match": first.headers["etag"]})
        assert revalidated.status_code == 304, path
        assert {header: revalidated.headers.get(header) for header in MORE_HEADERS} == MORE_HEADERS, path
        assert revalidated.headers.get(HEADER) == POLICY, path


def test_a_part_of_a_file_and_an_answer_without_a_body_carry_them_too(router_factory):
    _, client, _ = router_factory()
    part = client.get("/app.js", headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and len(part.content) == 10
    bare = client.head("/style.css")
    assert bare.status_code == 200 and bare.content == b""
    for response in (part, bare):
        assert {header: response.headers.get(header) for header in MORE_HEADERS} == MORE_HEADERS


def test_api_responses_carry_none_of_the_three(router_factory):
    # DLQ-62 changes the static mount only. An answer of the mount that is no file is the
    # router's own error answer and stays as it was too.
    _, client, _ = router_factory()
    answers = {
        "health": client.get("/health"),
        "nodes": client.get("/nodes", headers=AUTH),
        "nodes without a key": client.get("/nodes"),
        "conversations": client.get("/conversations", headers=AUTH),
        "a path that is no file": client.get("/app.py"),
        "a write to a file": client.post("/app.js"),
    }
    assert [answers[name].status_code for name in answers] == [200, 200, 401, 200, 404, 405]
    for name, response in answers.items():
        for header in MORE_HEADERS:
            assert header not in response.headers, f"{name}: {header}"


def test_the_headers_are_the_constants_the_router_sends(router_factory):
    router, _, _ = router_factory()
    assert router.STATIC_SECURITY_HEADERS == {
        "Content-Security-Policy": POLICY,
        "X-Content-Type-Options": TYPE_OPTIONS,
        "Referrer-Policy": REFERRER_POLICY,
        "Permissions-Policy": PERMISSIONS_POLICY,
    }


def test_the_fixtures_read_the_headers_the_router_sends(router_factory):
    # The fixtures that serve the bundle themselves send what app.py holds, name for name.
    router, _, _ = router_factory()
    script = "process.stdout.write(JSON.stringify(require('./tests/static_policy.cjs').staticHeaders()))"
    result = subprocess.run(["node", "-e", script], cwd=REPO, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == router.STATIC_SECURITY_HEADERS


def permissions(policy: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for part in policy.split(", "):
        name, allowlist = part.split("=")
        assert name not in parsed, f"{name} is named twice"
        parsed[name] = allowlist
    return parsed


def test_the_permissions_policy_keeps_only_what_the_page_uses():
    parsed = permissions(PERMISSIONS_POLICY)
    assert list(parsed) == sorted(parsed), "the features are in the order of the alphabet"
    kept = {name: allowlist for name, allowlist in parsed.items() if allowlist != "()"}
    assert kept == {"microphone": "(self)"}
    assert set(parsed) - set(kept) == set(FEATURE_USE)


# What a script writes to use a feature the header takes away. Chromium then refuses the call
# without a word in the page, so a first use is a reason to read the header and to change it
# together with these patterns.
FEATURE_USE = {
    "accelerometer": re.compile(r"\b(?:Accelerometer|LinearAccelerationSensor|GravitySensor|DeviceMotionEvent)\b|devicemotion"),
    "camera": re.compile(r"getUserMedia\(\s*\{[^}]*\bvideo\b|\bfacingMode\b|\bImageCapture\b"),
    "clipboard-read": re.compile(r"clipboard\s*\.\s*read(?:Text)?\s*\("),
    "display-capture": re.compile(r"\bgetDisplayMedia\b"),
    "geolocation": re.compile(r"\.\s*geolocation\b"),
    "gyroscope": re.compile(r"\b(?:Gyroscope|\w*OrientationSensor|DeviceOrientationEvent)\b|deviceorientation"),
    "hid": re.compile(r"navigator\s*\.\s*hid\b"),
    "idle-detection": re.compile(r"\bIdleDetector\b"),
    "magnetometer": re.compile(r"\bMagnetometer\b"),
    "midi": re.compile(r"\brequestMIDIAccess\b"),
    "payment": re.compile(r"\bPaymentRequest\b"),
    "serial": re.compile(r"navigator\s*\.\s*serial\b"),
    "usb": re.compile(r"navigator\s*\.\s*usb\b"),
}
# The feature the header keeps, and what the page does with it.
MICROPHONE_USE = re.compile(r"getUserMedia\(\s*\{\s*audio\b|\bSpeechRecognition\b")


@pytest.mark.parametrize("script", OWN_SCRIPTS)
def test_a_script_uses_no_feature_the_header_takes_away(script):
    assert blocked((STATIC / script).read_text(), FEATURE_USE) == []


def test_the_page_uses_the_feature_the_header_keeps():
    # When voice input goes, the header can take the microphone away as well.
    assert any(MICROPHONE_USE.search((STATIC / script).read_text()) for script in OWN_SCRIPTS)


def test_the_feature_checks_catch_a_first_use():
    samples = {
        "accelerometer": 'window.addEventListener("devicemotion", moved)',
        "camera": "navigator.mediaDevices.getUserMedia({ audio: true, video: true })",
        "clipboard-read": "const text = await navigator.clipboard.readText()",
        "display-capture": "navigator.mediaDevices.getDisplayMedia()",
        "geolocation": "navigator.geolocation.getCurrentPosition(found)",
        "gyroscope": "new Gyroscope({ frequency: 10 })",
        "hid": "navigator.hid.requestDevice({ filters: [] })",
        "idle-detection": "new IdleDetector()",
        "magnetometer": "new Magnetometer()",
        "midi": "navigator.requestMIDIAccess()",
        "payment": "new PaymentRequest(methods, details)",
        "serial": "navigator.serial.requestPort()",
        "usb": "navigator.usb.requestDevice({ filters: [] })",
    }
    assert set(samples) == set(FEATURE_USE)
    for label, sample in samples.items():
        assert [found.split(" at line")[0] for found in blocked(sample, FEATURE_USE)] == [label], label
    assert MICROPHONE_USE.search("navigator.mediaDevices.getUserMedia({ audio: true })")
    # What the page does today: the microphone, a text put on the clipboard, a notification.
    assert blocked('navigator.mediaDevices.getUserMedia({ audio: true }); navigator.clipboard.writeText(text); '
                   'new Notification(title); hidden.focus();', FEATURE_USE) == []


def test_the_bundle_keeps_its_types_whatever_the_host_says(router_factory, monkeypatch):
    # With nosniff a browser runs a script and applies a style sheet only when the type of the
    # file says so. The framework asks the host's own table for the type, which on Windows is
    # the registry and can name plain text for a script. This host calls every file plain text.
    monkeypatch.setattr("starlette.responses.guess_type", lambda *args, **kwargs: ("text/plain", None))
    _, client, _ = router_factory()
    assert client.get("/vendor/lucide/LICENSE").headers["content-type"].startswith("text/plain"), "the host's table is asked"
    for name in BUNDLE:
        suffix = Path(name).suffix
        if suffix in BUNDLE_TYPES:
            assert client.get(f"/{name}").headers["content-type"] == BUNDLE_TYPES[suffix], name
    assert client.get("/").headers["content-type"] == BUNDLE_TYPES[".html"]
    assert client.get("/app.js", headers={"Range": "bytes=0-9"}).headers["content-type"] == BUNDLE_TYPES[".js"]


def test_every_kind_of_file_in_the_bundle_has_a_fixed_type_or_is_left_out_by_name(router_factory):
    # A new kind of file is a reason to give it a type here and in the router, or to say that no page loads it.
    router, _, _ = router_factory()
    assert router.STATIC_CONTENT_TYPES == BUNDLE_TYPES
    assert {Path(name).suffix for name in BUNDLE} == set(BUNDLE_TYPES) | TYPE_LEFT_TO_THE_HOST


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
