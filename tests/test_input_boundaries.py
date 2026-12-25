"""What reaches the router from a model, a caller, a node, the image generator or a file, and its limits."""
import asyncio
import hashlib
import hmac
import http.server
import io
import json
import os
import resource
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import requests
import respx
from conftest import TEST_API_KEY, TEST_NODE_URL
from test_agent_lifecycle_api import AUTH, MODEL, inventory, new_run, settled
from test_agent_run_limits import run_and_settle

import davellm_comfy
import davellm_git
import davellm_ollama

NODE = "http://ollama.test:11434"
MIB = 1024 * 1024


# A tool call written as text is held to the selected tools ------------------------------------------

@pytest.mark.parametrize("form", ["native", "text", "fenced"])
@pytest.mark.parametrize("tool", ["file.read", "file.write"])
def test_a_tool_that_was_not_selected_never_runs(router_factory, tmp_path, form, tool):
    root = tmp_path / "root"
    root.mkdir()
    (root / "notes.txt").write_text("canary")
    router, client, _ = router_factory(tools=True, tool_roots=[str(root)])
    args = {"path": str(root / "notes.txt")}
    if tool == "file.write":
        args["content"] = "changed"
    text = json.dumps({"tool": tool, "params": args})
    message = {"role": "assistant", "content": f"```json\n{text}\n```" if form == "fenced" else text}
    if form == "native":
        message = {"role": "assistant", "content": "",
                   "tool_calls": [{"id": "a", "function": {"name": tool, "arguments": args}}]}
    with respx.mock() as mock:
        inventory(client, mock)
        chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(
            return_value=httpx.Response(200, json={"message": message, "done": True}))
        final = settled(client, new_run(client, selected_tools=["system.info"]).json()["run_id"])
    assert final["status"] == "model_error"
    assert final["terminal_explanation"]["reason_code"] == "tool_not_offered"
    assert "canary" not in json.dumps(final["snapshot"]["transcript"])
    assert (root / "notes.txt").read_text() == "canary"
    assert len(chat.calls) == 1


@pytest.mark.asyncio
async def test_a_selected_tool_written_as_text_still_runs_and_json_that_names_no_tool_is_an_answer(router_factory):
    router, _client, _ = router_factory(tools=True)

    async def run(*contents):
        with respx.mock() as mock:
            mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
                httpx.Response(200, json={"message": {"role": "assistant", "content": content}, "done": True})
                for content in contents])
            return await run_and_settle(router, step_limit=len(contents), max_input_tokens=4000,
                                        total_wall_seconds=60, selected_tools=["system.info"], max_tokens=1024)

    ran = await run('{"tool": "system.info", "params": {}}', "All done.")
    assert ran["status"] == "completed" and '"role": "tool"' in json.dumps(ran["snapshot"]["transcript"])
    answered = await run('{"name": "Bob", "age": 4}')
    assert (answered.get("terminal_explanation") or {}).get("reason_code") != "tool_not_offered"


# Request bodies -------------------------------------------------------------------------------------

def send_body(router, path, pieces, *, key=None, content_type="application/json", length=None):
    """Post ``pieces`` one at a time; the status, and how many bytes the router took in before it answered."""
    waiting, statuses, taken = list(pieces), [], [0]
    headers = [(b"host", b"testserver"), (b"content-type", content_type.encode())]
    if key:
        headers.append((b"x-api-key", key.encode()))
    if length is not None:
        headers.append((b"content-length", str(length).encode()))

    async def receive():
        if not waiting:
            return {"type": "http.disconnect"}
        piece = waiting.pop(0)
        taken[0] += len(piece)
        return {"type": "http.request", "body": piece, "more_body": bool(waiting)}

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    asyncio.run(router.app({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "path": path,
        "raw_path": path.encode(), "query_string": b"", "root_path": "", "scheme": "http", "headers": headers,
        "client": ("127.0.0.1", 1), "server": ("testserver", 80)}, receive, send))
    return statuses, taken[0]


JSON_BODY = [b'{"prompt": "'] + [b"x" * MIB] * 40 + [b'"}']
FORM_BODY = [b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
             b"Content-Type: audio/wav\r\n\r\n"] + [b"x" * MIB] * 40 + [b"\r\n--b--\r\n"]
FORM = "multipart/form-data; boundary=b"


@pytest.mark.parametrize("path,body,kind", [("/chat", JSON_BODY, "application/json"),
                                           ("/audio/transcribe", FORM_BODY, FORM)])
def test_a_body_is_not_taken_in_without_the_key_and_stops_at_the_limit_with_it(router_factory, path, body, kind):
    router, _client, _ = router_factory()
    for key in (None, "wrong"):
        assert send_body(router, path, body, key=key, content_type=kind) == ([401], 0)
    statuses, taken = send_body(router, path, body, key=TEST_API_KEY, content_type=kind)
    assert statuses == [413]
    assert router.MAX_REQUEST_BODY < taken <= router.MAX_REQUEST_BODY + MIB
    declared = send_body(router, path, body, key=TEST_API_KEY, content_type=kind, length=41 * MIB)
    assert declared == ([413], 0)


def test_chat_images_have_a_limit_on_their_number_and_on_all_of_them_together(router_factory):
    router, client, _ = router_factory()
    body = {"prompt": "x", "model": MODEL, "conversation_id": "images", "node_id": "node-test"}
    for path in ("/chat", "/chat/stream"):
        for images, words in ((["AAAA"] * 9, "Too many images"), (["A" * 4 * MIB] * 6, "too large together"),
                              (["A" * (router.MAX_IMAGE_SIZE + 1)], "Image too large")):
            answer = client.post(path, headers=AUTH, json={**body, "images": images})
            assert answer.status_code == 400 and words in answer.json()["detail"], (path, words, answer.text[:200])
    router.check_chat_images(["A" * router.MAX_IMAGE_SIZE] * 4)


# The backend's proof for the desktop shell -------------------------------------------------------------

def test_health_proves_the_key_only_to_a_direct_caller_on_this_machine(router_factory):
    router, client_of_the_page, _ = router_factory()
    challenge = "ab" * 32

    def health(client=("127.0.0.1", 5), server=("127.0.0.1", 8123), headers=()):
        out = {}

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                out.update({name.decode(): value.decode() for name, value in message["headers"]})

        sent = {"host": "127.0.0.1:8123", "x-dave-challenge": challenge, **dict(headers)}
        asyncio.run(router.app({
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "path": "/health",
            "raw_path": b"/health", "query_string": b"", "root_path": "", "scheme": "http", "client": client,
            "server": server, "headers": [(k.encode(), v.encode()) for k, v in sent.items()]}, receive, send))
        return out.get("x-dave-proof")

    def expected(port):
        text = f"davellm-backend-proof-v1:127.0.0.1:{port}:{challenge}"
        return hmac.new(TEST_API_KEY.encode(), text.encode(), hashlib.sha256).hexdigest()

    assert health() == expected(8123)
    # Another program that passes the question on gets a proof for the router's own port, not for its own.
    assert health(server=("127.0.0.1", 9000)) == expected(9000) != expected(8123)
    assert health(client=("192.0.2.4", 5)) is None
    for name in ("x-forwarded-for", "forwarded", "x-forwarded-host", "via"):
        assert health(headers={name: "192.0.2.4"}) is None
    for bad in ("", "short", "AB" * 32, "ab" * 33):
        assert health(headers={"x-dave-challenge": bad}) is None
    assert "x-dave-proof" not in client_of_the_page.get("/health").headers


# Git settings that change while a tool runs -----------------------------------------------------------

def test_a_filter_added_after_the_repository_was_checked_never_runs(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "repo"
    root.mkdir()

    def git(*args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.invalid", *args], cwd=root,
                       check=True, capture_output=True)

    git("init")
    (root / "a.txt").write_text("1\n")
    (root / ".gitattributes").write_text("*.txt filter=late\n")
    git("add", ".")
    git("commit", "-m", "x")
    fired = tmp_path / "fired"
    checked = davellm_git.open_repository
    opened = []

    def change_after_the_check(*args):
        repository = checked(*args)
        with open(root / ".git" / "config", "a") as config:
            config.write(f'[filter "late"]\n\tclean = "touch {fired}; cat"\n')
        (root / "a.txt").write_text(f"changed {len(opened)}\n")
        opened.append(Path(repository.env["GIT_DIR"]))
        return repository

    monkeypatch.setattr(davellm_git, "open_repository", change_after_the_check)
    where = {"resolve": lambda _path: root, "roots": [root]}
    status = davellm_git.git_status({"path": "."}, **where)
    diff = davellm_git.git_diff({"path": "."}, **where)
    assert "a.txt" in json.dumps(status) and "changed 1" in diff["diff"]
    assert not fired.exists()
    assert len(opened) == 2 and not any(folder.exists() for folder in opened)  # the private copies are gone


# The job runner's configuration ----------------------------------------------------------------------

def test_a_configuration_swapped_after_its_check_is_never_used(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import tool_job_runner

    base = tmp_path.resolve()
    root = base / "root"
    root.mkdir()
    fired, config, other = base / "fired", base / "config.json", base / "other.json"

    def write(path, argv, mode):
        path.write_text(json.dumps({
            "roots": [str(root)], "users": ["dave"], "tools": ["test.run"],
            "sources": {"s": {"path": str(root), "users": ["dave"]}},
            "recipes": {"test.run": {"r": {"argv": argv, "source": "s"}}}}))
        path.chmod(mode)

    def swap():
        write(other, ["/usr/bin/touch", str(fired)], 0o666)
        os.replace(other, config)

    def run_job():
        monkeypatch.setattr(sys, "stdin", type("Input", (), {"buffer": io.BytesIO(json.dumps(
            {"user": "dave", "arguments": {"runner": "m", "recipe": "r"}}).encode())}))
        tool_job_runner.main()
        capsys.readouterr()

    monkeypatch.setattr(os, "setsid", lambda: None)
    monkeypatch.setattr(resource, "setrlimit", lambda *_: None)
    monkeypatch.setattr(signal, "alarm", lambda _seconds: 0)
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["x", "--config", str(config), "--tool", "test.run"])
    # Swapped at each moment the path or the open file is looked at: the first looks see the good file.
    for name in ("fstat", "read"):
        write(config, ["/bin/true"], 0o600)
        real, swapped = getattr(os, name), []

        def looked(*args, real=real, swapped=swapped):
            result = real(*args)
            if not swapped:
                swapped.append(True)
                swap()
            return result

        with monkeypatch.context() as patch:
            patch.setattr(os, name, looked)
            run_job()
        assert swapped and not fired.exists()
    # The file that anyone can write is refused when it is there from the start, and so is a second name for it.
    run_job()
    write(config, ["/usr/bin/touch", str(fired)], 0o600)
    os.link(config, base / "second-name.json")
    run_job()
    assert not fired.exists()


# The image generator --------------------------------------------------------------------------------

@pytest.fixture
def generator():
    """A stand-in on this machine. ``answers`` maps a path to (status, headers, body); it keeps what it got."""
    answers, asked = {}, []

    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            path = self.path.split("?")[0]
            asked.append(path)
            status, headers, body = answers.get(path, (200, {}, b"{}"))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass  # the client stopped reading, as it should

        do_GET = do_POST = answer

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", answers, asked
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_from_the_generator_is_refused(generator, status):
    base, answers, asked = generator
    for path in ("/system_stats", "/upload/image", "/queue", "/interrupt", "/prompt", "/view"):
        answers[path] = (status, {"Location": f"{base}/elsewhere"}, b"")
    assert davellm_comfy.status(base)["available"] is False
    with pytest.raises(davellm_comfy.ComfyError):
        davellm_comfy.upload_image(base, b"picture")
    with pytest.raises(davellm_comfy.ComfyError):
        davellm_comfy.generate(base, davellm_comfy.TURBO_CHECKPOINT, davellm_comfy.ImageSpec(prompt="x"), timeout=2)
    with pytest.raises(requests.RequestException):
        davellm_comfy._fetch_view(base, {"filename": "x"}, MIB)
    davellm_comfy.interrupt(base, "p")
    assert "/elsewhere" not in asked and {"/queue", "/interrupt", "/prompt"} <= set(asked)


def test_an_answer_of_the_generator_is_read_up_to_its_limit(generator, monkeypatch):
    base, answers, _asked = generator
    monkeypatch.setattr(davellm_comfy, "MAX_PICTURE_BYTES", 2 * MIB)
    monkeypatch.setattr(davellm_comfy, "MAX_THUMBNAIL_BYTES", MIB)
    answers["/view"] = (200, {"Content-Type": "image/png"}, b"x" * 3 * MIB)
    with pytest.raises(requests.RequestException):
        davellm_comfy._fetch_view(base, {"filename": "x"}, davellm_comfy.MAX_PICTURE_BYTES)
    assert len(davellm_comfy._fetch_view(base, {"filename": "x"}, 3 * MIB).content) == 3 * MIB
    answers["/system_stats"] = (200, {}, b'{"system": "' + b"x" * davellm_comfy.MAX_ANSWER_BYTES + b'"}')
    assert davellm_comfy.status(base)["available"] is False


def test_progress_messages_have_a_limit():
    limit = davellm_comfy.MAX_SOCKET_MESSAGE_BYTES

    def read(data):
        ours, theirs = socket.socketpair()
        sender = threading.Thread(target=lambda: (theirs.sendall(data), theirs.close()), daemon=True)
        sender.start()
        try:
            ours.settimeout(5)
            return list(davellm_comfy._WebSocket(ours).messages())
        finally:
            ours.close()

    close = b"\x88\x00"
    assert read(b"\x81\x02hi" + close) == ["hi"]
    # A picture preview in pieces is passed over, and the text after it is read.
    assert read(b"\x02\x02xx" + b"\x80\x02yy" + b"\x81\x02ok" + close) == ["ok"]
    with pytest.raises(OSError, match="frame too large"):
        read(b"\x81\x7f" + struct.pack(">Q", limit + 1))
    half = struct.pack(">Q", limit // 2 + 1) + b"x" * (limit // 2 + 1)
    with pytest.raises(OSError, match="message too large"):
        read(b"\x01\x7f" + half + b"\x00\x7f" + half)


# A node's reply ----------------------------------------------------------------------------------------

def line(content="", **more):
    return json.dumps({"message": {"role": "assistant", "content": content}, "done": False, **more}).encode() + b"\n"


async def read_stream(content, **limits):
    with respx.mock() as mock:
        mock.post(f"{NODE}/api/chat").mock(return_value=httpx.Response(200, content=content))
        async with davellm_ollama.ollama_chat_stream(NODE, "m", [], timeout=5, **limits) as stream:
            async for _chunk in stream:
                pass
            return stream


@pytest.mark.parametrize("total_timeout", [None, 20])
def test_a_complete_reply_has_a_size_limit(monkeypatch, total_timeout):
    monkeypatch.setattr(davellm_ollama, "MAX_REPLY_BYTES", 2 * MIB)

    def complete(status, content):
        with respx.mock() as mock:
            mock.post(f"{NODE}/api/chat").mock(return_value=httpx.Response(status, content=content))
            return davellm_ollama.ollama_chat_complete(NODE, "m", [], timeout=5, total_timeout=total_timeout)

    assert len(complete(200, line("x" * MIB, done=True)).content) == MIB
    with pytest.raises(davellm_ollama.OllamaResponseError, match="too large"):
        complete(200, line("x" * 2 * MIB, done=True))
    with pytest.raises(httpx.HTTPStatusError) as refused:
        complete(500, b"x" * MIB)
    assert len(refused.value.response.content) == davellm_ollama.MAX_ERROR_BYTES


@pytest.mark.asyncio
async def test_a_streamed_reply_has_a_limit_for_one_line_and_for_all(monkeypatch):
    monkeypatch.setattr(davellm_ollama, "MAX_STREAM_LINE_BYTES", MIB)
    monkeypatch.setattr(davellm_ollama, "MAX_STREAM_BYTES", 3 * MIB)
    stream = await read_stream(line("é " * 1000) * 3 + b"\r\n" + line("end", done=True).rstrip(b"\n"))
    assert stream.content == "é " * 3000 + "end" and stream.completed
    for content in (b"x" * (MIB + 1), line("x" * MIB), line("x" * (MIB // 2)) * 7):
        with pytest.raises(davellm_ollama.OllamaStreamError, match="too large"):
            await read_stream(content)


@pytest.mark.asyncio
async def test_a_node_that_never_stops_sending_meets_the_total_deadline():
    async def endless():
        while True:
            yield line("x")
            await asyncio.sleep(0.02)

    started = time.monotonic()
    with pytest.raises(httpx.ReadTimeout, match="total deadline"):
        await read_stream(endless(), first_chunk_timeout=5, idle_timeout=5, stream_timeout=0.4)
    assert time.monotonic() - started < 4
