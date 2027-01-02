"""Native Ollama ``POST /api/chat`` transport for plain chat and the tool loop (DL-TRANSPORT-01a/01b).

DaveLLM's plain chat paths (``POST /chat``, ``POST /chat/stream`` and the
conversation summary) talk to a node through this module. It owns everything
that is specific to the native endpoint: the request payload, the per-message
base64 ``images`` list, NDJSON line parsing, the final-line timing metrics,
and two thin executors behind one entry point, ``ollama_chat(..., stream=...)``.

Plain chat sends no ``tools``, but a model can still reply with only a tool
call (gpt-oss does, with a hallucinated ``browser.*`` call and empty content).
The parsers keep ``message.tool_calls`` as-is on every chunk and result so the
router can tell that apart from an empty reply; nothing here runs a tool.

Why native and not ``/v1/chat/completions``: Ollama's OpenAI-compatible layer
ignores ``options.num_ctx`` and ``keep_alive`` (verified on Ollama 0.33.3). The
native endpoint honours both, streams ``message.content`` and
``message.thinking`` as separate fields, and reports timing on the ``done``
line. ``keep_alive`` and ``think`` default to ``None`` here, which means the
key is not sent at all; the router's hooks supply ``num_ctx`` and
``keep_alive`` (DL-CTX-01, DL-KEEP-01).

The tool loop (``invoke_harness_model``, ``run_agent_endpoint``) uses
``ollama_chat_bounded`` (DL-TRANSPORT-01b): it sends the tool schemas, reads the
reply with a byte cap, and returns the native response, whose top-level
``message`` DaveHarness reads directly (native tool calls carry an ``id`` and
object ``arguments``). ``native_tool_messages`` converts the only two fields
DaveHarness writes differently on the way in: string arguments and ``name``
on tool results.

Sampling note: ``/v1`` forced ``top_p`` to 1.0 on every request, and would
have forced ``temperature`` to 1.0 for a request that omitted or nulled it
(``app.py``'s ``chat_temperature`` keeps that substitution for the null case).
It never pinned the penalties: Ollama's ``/v1/chat/completions`` layer only
passes ``frequency_penalty``/``presence_penalty`` through when the request
supplies them, and DaveLLM never did. The native endpoint would apply the
model's Modelfile default for ``top_p``, so the payload builder sends 1.0 to
keep sampling identical; a caller can override it through ``options``.

``ollama_loaded_models`` (DL-ROUTE-03) reads ``GET /api/ps`` as a best-effort hint
and never raises.

The module is stateless, reads no environment, and never imports ``app``.
It raises only ``httpx`` exceptions, ``ValueError`` from the tool-loop byte cap,
plus the module exceptions below, so
the call sites' existing ``except`` ladders keep producing today's strings.
"""

from __future__ import annotations

import asyncio
import json
import re
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any, AsyncIterator, Dict, Iterable, Literal, Mapping, Optional, Sequence, Union, overload

import httpx

OLLAMA_CHAT_PATH = "/api/chat"
OLLAMA_PS_PATH = "/api/ps"
# Media-type parameters are allowed before ";base64," (RFC 2397), e.g. ";charset=utf-8".
_DATA_URL_PREFIX = re.compile(r"^data:[^,]*;base64,", re.IGNORECASE)
# /v1 sent top_p 1.0 on every request; keep that so the transport swap does not change sampling.
V1_TOP_P = 1.0
_METRIC_KEYS = (
    "total_duration",
    "load_duration",
    "prompt_eval_count",
    "prompt_eval_duration",
    "eval_count",
    "eval_duration",
    "prompt_eval_cached_count",
)

KeepAlive = Union[str, int, float]
Think = Union[bool, str]


class OllamaChatError(Exception):
    """Base class for the two module-level failures."""


class OllamaResponseError(OllamaChatError):
    """A 2xx body that is not a native chat response (non-stream mode)."""


class OllamaStreamError(OllamaChatError):
    """An in-band ``{"error": "..."}`` NDJSON line (stream mode)."""


class OllamaToolsUnsupported(httpx.HTTPStatusError):
    """HTTP 400 from a node that refused a tool request because the model does not support tools.

    A subclass of the error ``ollama_chat_bounded`` already raises for a non-2xx answer, so a
    handler that does not know it changes nothing. Its message is fixed; the node's own text,
    which names a registry path, is not carried.
    """


class OllamaCallUnreadable(httpx.HTTPStatusError):
    """HTTP 500 from a node that could not read the tool call its model wrote (DLQ-151).

    The model wrote broken markup, so the same request can succeed when it is sent again. Like
    ``OllamaToolsUnsupported`` it changes nothing for a handler that does not know it, and its
    message is fixed.
    """


# What a node can make the router hold. A real reply stays far below each of them.
MAX_REPLY_BYTES = 16 * 1024 * 1024
MAX_ERROR_BYTES = 64 * 1024
MAX_STREAM_LINE_BYTES = 4 * 1024 * 1024
MAX_STREAM_BYTES = 64 * 1024 * 1024  # each token is a JSON line of its own, so this is mostly wrapping
REPLY_TOO_LARGE = "The node sent a reply that is too large"
_IDENTITY = {"Accept-Encoding": "identity"}


class _BodyReader:
    """Collects a response body up to its limit: an error body is cut there, any other is refused."""

    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.limit = MAX_REPLY_BYTES if response.is_success else MAX_ERROR_BYTES
        self.body = bytearray()

    def add(self, chunk: bytes) -> bool:
        """Take one chunk; False when nothing more is wanted."""
        self.body.extend(chunk)
        if len(self.body) <= self.limit:
            return True
        if self.response.is_success:
            raise OllamaResponseError(REPLY_TOO_LARGE)
        del self.body[self.limit:]
        return False

    def finished(self) -> httpx.Response:
        return httpx.Response(self.response.status_code, content=bytes(self.body), request=self.response.request)


async def _read_bounded(response: httpx.Response) -> httpx.Response:
    """The response with its body read, for a caller that needs ``text`` or ``json()``."""
    reader = _BodyReader(response)
    async for chunk in response.aiter_raw():
        if not reader.add(chunk):
            break
    return reader.finished()


async def _request_bounded(method: str, url: str, *, timeout: Any, payload: Optional[dict] = None) -> httpx.Response:
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(method, url, json=payload, headers=_IDENTITY) as response:
            return await _read_bounded(response)


# DLQ-32: how much of a refused tool request's body is read to learn why it was refused.
TOOLS_ERROR_BODY_LIMIT = 4096


def _error_text(body: bytes) -> str:
    """The text of a node's ``{"error": "..."}`` body, or nothing for any other body."""
    try:
        data = json.loads(body)
    except ValueError:
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    return error if isinstance(error, str) else ""


def refused_for_missing_tool_support(body: bytes) -> bool:
    """Whether a node's HTTP 400 body says the model does not support tools.

    Ollama 0.20 answers ``{"error": "<registry path of the model> does not support tools"}``.
    That wording is observed, not a documented contract, so any other body stays a plain HTTP
    error and reads as before.
    """
    return "does not support tools" in _error_text(body).lower()


def could_not_read_tool_call(body: bytes) -> bool:
    """Whether a node's HTTP 500 body says it could not read the tool call the model wrote.

    Ollama's parser for the Qwen models reads a call as XML and answers with the error of Go's
    reader, for example ``XML syntax error on line 3: element <function> closed by </parameter>``.
    That is the wording in Ollama's source and log, not a documented contract, so any other
    body stays a plain HTTP error.
    """
    return _error_text(body).startswith("XML syntax error")


@dataclass(frozen=True)
class OllamaMetrics:
    """Timing and token counts from the ``done`` line; durations in nanoseconds.

    Every field is optional because Ollama omits zero values, and
    ``prompt_eval_cached_count`` only exists on 0.33 and later.
    """

    total_duration: Optional[int] = None
    load_duration: Optional[int] = None
    prompt_eval_count: Optional[int] = None
    prompt_eval_duration: Optional[int] = None
    eval_count: Optional[int] = None
    eval_duration: Optional[int] = None
    prompt_eval_cached_count: Optional[int] = None

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> "OllamaMetrics":
        values = {}
        for key in _METRIC_KEYS:
            value = data.get(key)
            values[key] = value if isinstance(value, int) and not isinstance(value, bool) else None
        return cls(**values)


@dataclass(frozen=True)
class OllamaChatChunk:
    """One NDJSON line of a streamed reply."""

    content: str
    thinking: str
    done: bool
    done_reason: Optional[str]
    metrics: Optional[OllamaMetrics]
    raw: dict
    tool_calls: tuple[dict, ...] = ()


@dataclass(frozen=True)
class OllamaChatResult:
    """A non-stream reply."""

    content: str
    thinking: str
    done_reason: Optional[str]
    metrics: OllamaMetrics
    model: Optional[str]
    created_at: Optional[str]
    raw: dict
    tool_calls: tuple[dict, ...] = ()


def _message_tool_calls(message: Mapping[str, Any]) -> tuple[dict, ...]:
    """The object entries of ``message.tool_calls``; anything else is ignored, never raised."""
    calls = message.get("tool_calls")
    if not isinstance(calls, list):
        return ()
    return tuple(call for call in calls if isinstance(call, dict))


def ollama_tool_call_names(tool_calls: Iterable[Mapping[str, Any]]) -> list[str]:
    """The ``function.name`` of each native tool call, in order; calls without a string name are skipped."""
    names = []
    for call in tool_calls:
        function = call.get("function")
        name = function.get("name") if isinstance(function, Mapping) else None
        if isinstance(name, str):
            names.append(name)
    return names


def ollama_image_data(images: Iterable[str]) -> list[str]:
    """Return the raw base64 of each image, without any ``data:<type>;base64,`` prefix.

    The UI sends data URLs (``FileReader.readAsDataURL``); Ollama's ``images``
    list wants the bare, padded base64 and rejects a leftover prefix.
    """
    return [_DATA_URL_PREFIX.sub("", str(image).strip(), count=1) for image in images]


def ollama_user_message(text: str, images: Sequence[str]) -> dict:
    """A native user message; ``images`` is omitted when there are none."""
    message: dict = {"role": "user", "content": text}
    if images:
        message["images"] = list(images)
    return message


def build_ollama_chat_payload(
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    stream: bool,
    num_predict: Optional[int] = None,
    temperature: Optional[float] = None,
    options: Optional[Mapping[str, Any]] = None,
    keep_alive: Optional[KeepAlive] = None,
    think: Optional[Think] = None,
    tools: Optional[Sequence[Mapping[str, Any]]] = None,
    format: Optional[str] = None,
) -> dict:
    """The ``/api/chat`` request body.

    ``num_predict`` and ``temperature`` become ``options`` keys (they were the
    OpenAI ``max_tokens`` and ``temperature``). ``top_p`` starts at the /v1
    value. Caller ``options`` are merged last so they win; ``None`` values
    inside them are dropped. ``keep_alive`` and ``think`` pass through verbatim
    and are omitted when ``None``; ``tools`` (function schemas, the same shape
    as OpenAI's) is sent only when non-empty. ``format`` (``"json"``) becomes
    Ollama's top-level ``format`` field and is omitted when ``None``.
    """
    payload: dict = {"model": model, "messages": list(messages), "stream": bool(stream)}
    opts: dict = {"top_p": V1_TOP_P}
    if num_predict is not None:
        opts["num_predict"] = num_predict
    if temperature is not None:
        opts["temperature"] = temperature
    if options:
        opts.update({key: value for key, value in options.items() if value is not None})
    if opts:
        payload["options"] = opts
    if keep_alive is not None:
        payload["keep_alive"] = keep_alive
    if think is not None:
        payload["think"] = think
    if tools:
        payload["tools"] = [dict(tool) for tool in tools]
    if format is not None:
        payload["format"] = format
    return payload


def native_tool_messages(messages: Sequence[Mapping[str, Any]]) -> list[dict]:
    """A DaveHarness transcript in the shape native ``/api/chat`` accepts.

    DaveHarness writes tool calls OpenAI-style: ``function.arguments`` is a
    JSON string and tool results name their tool under ``name``. Native
    ``/api/chat`` rejects string arguments (HTTP 400) and reads the tool name
    from ``tool_name``, which gpt-oss's template needs to place the result.
    Only those two fields change; everything else passes through.
    """
    converted: list[dict] = []
    for message in messages:
        item = dict(message)
        calls = item.get("tool_calls")
        if item.get("role") == "assistant" and isinstance(calls, list):
            native_calls = []
            for call in calls:
                call = dict(call) if isinstance(call, Mapping) else call
                function = call.get("function") if isinstance(call, dict) else None
                if isinstance(function, Mapping) and isinstance(function.get("arguments"), str):
                    function = dict(function)
                    try:
                        function["arguments"] = json.loads(function["arguments"] or "{}")
                    except ValueError as exc:
                        raise OllamaChatError("Tool call arguments are not valid JSON") from exc
                    call["function"] = function
                native_calls.append(call)
            item["tool_calls"] = native_calls
        if item.get("role") == "tool" and "tool_name" not in item and isinstance(item.get("name"), str):
            item["tool_name"] = item["name"]
        converted.append(item)
    return converted


async def ollama_chat_bounded(
    node_url: str,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    tools: Optional[Sequence[Mapping[str, Any]]],
    timeout: Union[float, httpx.Timeout],
    max_bytes: int,
    num_predict: Optional[int] = None,
    temperature: Optional[float] = None,
    options: Optional[Mapping[str, Any]] = None,
    keep_alive: Optional[KeepAlive] = None,
    think: Optional[Think] = None,
) -> dict:
    """One non-streaming ``/api/chat`` call for the tool loop, read with a byte cap.

    Returns the native response object unchanged (DaveHarness reads its top-level
    ``message``). Raises ``httpx.HTTPStatusError`` on non-2xx and ``ValueError``
    when the body exceeds ``max_bytes`` or is not JSON. DLQ-32: when the request
    carried tools and the node answers 400 because the model does not support
    them, the error is the ``OllamaToolsUnsupported`` subclass. DLQ-151: when it
    answers 500 because it could not read the model's tool call, the error is
    ``OllamaCallUnreadable``.
    """
    payload = build_ollama_chat_payload(
        model, native_tool_messages(messages), stream=False, num_predict=num_predict,
        temperature=temperature, options=options, keep_alive=keep_alive, think=think, tools=tools,
    )
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(
            "POST", _endpoint(node_url), json=payload, headers={"Accept-Encoding": "identity"},
        ) as response:
            if response.status_code in (400, 500) and tools:
                error = bytearray()
                async for chunk in response.aiter_raw(chunk_size=TOOLS_ERROR_BODY_LIMIT):
                    error.extend(chunk)
                    if len(error) > TOOLS_ERROR_BODY_LIMIT:
                        break
                whole = bytes(error) if len(error) <= TOOLS_ERROR_BODY_LIMIT else b""
                if response.status_code == 400 and refused_for_missing_tool_support(whole):
                    raise OllamaToolsUnsupported(
                        "The model does not support tools", request=response.request, response=response)
                if response.status_code == 500 and could_not_read_tool_call(whole):
                    raise OllamaCallUnreadable(
                        "The node could not read the model's tool call", request=response.request, response=response)
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_raw(chunk_size=65_536):
                if len(body) + len(chunk) > max_bytes:
                    raise ValueError("Model response exceeds the tool run byte limit")
                body.extend(chunk)
    return json.loads(body)


def parse_ollama_chat_line(line: str) -> Optional[OllamaChatChunk]:
    """Parse one NDJSON line; ``None`` for blank, non-JSON or non-object lines.

    Raises ``OllamaStreamError`` for an in-band ``{"error": ...}`` line.
    Content and thinking are read from every line, including the ``done``
    line, because Ollama may put the last token there.
    """
    text = line.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if "error" in data:
        raise OllamaStreamError(str(data["error"]))
    message = data.get("message") or {}
    if not isinstance(message, Mapping):
        message = {}
    done = bool(data.get("done"))
    return OllamaChatChunk(
        content=message.get("content") or "",
        thinking=message.get("thinking") or "",
        done=done,
        done_reason=data.get("done_reason") if done else None,
        metrics=OllamaMetrics.from_payload(data) if done else None,
        raw=data,
        tool_calls=_message_tool_calls(message),
    )


def parse_ollama_chat_response(data: object) -> OllamaChatResult:
    """Parse a non-stream body; ``OllamaResponseError`` when it is not native."""
    try:
        if not isinstance(data, dict):
            raise TypeError(f"expected a JSON object, got {type(data).__name__}")
        if "error" in data:
            raise ValueError(str(data["error"]))
        message = data["message"]
        content = message["content"]
        if not isinstance(content, str):
            raise TypeError("message.content is not a string")
        thinking = message.get("thinking") or ""
        if not isinstance(thinking, str):
            raise TypeError("message.thinking is not a string")
    except (KeyError, TypeError, ValueError) as exc:
        raise OllamaResponseError(str(exc)) from exc
    return OllamaChatResult(
        content=content,
        thinking=thinking,
        done_reason=data.get("done_reason"),
        metrics=OllamaMetrics.from_payload(data),
        model=data.get("model"),
        created_at=data.get("created_at"),
        raw=data,
        tool_calls=_message_tool_calls(message),
    )


class OllamaChatStream:
    """A streamed ``/api/chat`` reply: async context manager plus async iterator.

    No I/O happens until ``__aenter__``. Iteration yields one
    ``OllamaChatChunk`` per NDJSON line, accumulates ``content``,
    ``thinking`` and ``tool_calls`` on the object, records ``done_reason`` and ``metrics`` from
    the ``done`` line, and stops there. A stream that ends without a ``done``
    line leaves ``completed`` false; the caller decides what that means
    (DLQ-34: plain chat keeps the text marked incomplete and reports an early end).
    The context manager closes the response and the client, including on a
    UI abort in the middle of the stream.

    DL-TIME-01: ``first_chunk_timeout`` bounds the wait from the request start
    to the first NDJSON line (model load plus prompt reading), and
    ``idle_timeout`` bounds each gap after that. Either one expiring raises
    ``httpx.ReadTimeout``, the same exception an httpx read timeout raises, so
    callers keep their existing handling. ``None`` leaves that deadline off.
    A non-2xx reply's error body is read within the first-chunk budget too.

    A node that keeps sending passes both of those, so ``stream_timeout`` is the wall
    clock for the whole reply from the request start (again ``httpx.ReadTimeout``), and
    one line and the whole stream each have a size limit (``OllamaStreamError``).
    """

    def __init__(
        self,
        endpoint: str,
        payload: dict,
        timeout: Union[float, httpx.Timeout],
        *,
        first_chunk_timeout: Optional[float] = None,
        idle_timeout: Optional[float] = None,
        stream_timeout: Optional[float] = None,
    ) -> None:
        self.endpoint = endpoint
        self.payload = payload
        self.timeout = timeout
        self.first_chunk_timeout = first_chunk_timeout
        self.idle_timeout = idle_timeout
        self.stream_timeout = stream_timeout
        self._started: Optional[float] = None
        self.content = ""
        self.thinking = ""
        self.tool_calls: list[dict] = []
        self.done_reason: Optional[str] = None
        self.metrics: Optional[OllamaMetrics] = None
        self.completed = False
        self._stack: Optional[AsyncExitStack] = None
        self._response: Optional[httpx.Response] = None

    async def __aenter__(self) -> "OllamaChatStream":
        stack = AsyncExitStack()
        await stack.__aenter__()
        self._started = asyncio.get_running_loop().time()
        try:
            client = await stack.enter_async_context(httpx.AsyncClient(timeout=self.timeout))
            try:
                response = await asyncio.wait_for(
                    stack.enter_async_context(client.stream(
                        "POST", self.endpoint, json=self.payload, headers=_IDENTITY)),
                    self.first_chunk_timeout,
                )
            except asyncio.TimeoutError:
                raise httpx.ReadTimeout("No response from the node before the first-chunk deadline") from None
            if not response.is_success:
                # Read the error body (so .response.text is available to the handler) within the same
                # first-chunk budget: a node that sends error headers and then stalls must still time out.
                try:
                    failed = await asyncio.wait_for(_read_bounded(response), self._first_chunk_wait())
                except asyncio.TimeoutError:
                    raise httpx.ReadTimeout("The node stopped sending its error before the first-chunk deadline") from None
                failed.raise_for_status()
        except BaseException:
            await stack.aclose()  # __aexit__ never runs when __aenter__ raises
            raise
        self._stack = stack
        self._response = response
        return self

    def _first_chunk_wait(self) -> Optional[float]:
        """What is left of the first-chunk budget; the idle budget when there is none."""
        if self.first_chunk_timeout is None:
            return self.idle_timeout
        elapsed = asyncio.get_running_loop().time() - (self._started or 0.0)
        return max(0.0, self.first_chunk_timeout - elapsed)

    async def __aexit__(self, *exc: object) -> None:
        stack, self._stack, self._response = self._stack, None, None
        if stack is not None:
            await stack.aclose()

    def _stream_wait(self) -> Optional[float]:
        """What is left of the wall clock for the whole reply."""
        if self.stream_timeout is None:
            return None
        return max(0.0, self.stream_timeout - (asyncio.get_running_loop().time() - (self._started or 0.0)))

    async def _lines(self, response: httpx.Response) -> AsyncIterator[str]:
        """The reply's lines. httpx's own line reader holds a line of any length."""
        line = bytearray()
        total = 0
        async for chunk in response.aiter_raw():
            total += len(chunk)
            if total > MAX_STREAM_BYTES:
                raise OllamaStreamError(REPLY_TOO_LARGE)
            *ended, rest = chunk.split(b"\n")
            for piece in ended:
                line.extend(piece)
                if len(line) > MAX_STREAM_LINE_BYTES:
                    raise OllamaStreamError(REPLY_TOO_LARGE)
                yield line.decode("utf-8", errors="replace")
                line.clear()
            line.extend(rest)
            if len(line) > MAX_STREAM_LINE_BYTES:
                raise OllamaStreamError(REPLY_TOO_LARGE)
        if line:
            yield line.decode("utf-8", errors="replace")

    async def __aiter__(self) -> AsyncIterator[OllamaChatChunk]:
        if self._response is None:
            raise RuntimeError("OllamaChatStream must be entered with 'async with' before iterating")
        lines = self._lines(self._response)
        first = True
        while True:
            wait = self._first_chunk_wait() if first else self.idle_timeout
            left = self._stream_wait()
            total_is_next = left is not None and (wait is None or left < wait)
            if total_is_next:
                wait = left
            try:
                line = await asyncio.wait_for(lines.__anext__(), wait)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                which = "total" if total_is_next else "first-chunk" if first else "idle"
                raise httpx.ReadTimeout(f"The node stopped sending before the {which} deadline") from None
            first = False
            chunk = parse_ollama_chat_line(line)
            if chunk is None:
                continue
            self.content += chunk.content
            self.thinking += chunk.thinking
            self.tool_calls.extend(chunk.tool_calls)
            if chunk.done:
                self.done_reason = chunk.done_reason
                self.metrics = chunk.metrics
                self.completed = True
            yield chunk
            if chunk.done:
                break


async def ollama_loaded_models(node_url: str, *, timeout: float) -> Optional[frozenset[str]]:
    """Names of the models the node holds in memory (``GET /api/ps``); ``None`` when unknown.

    DL-ROUTE-03: residency is a hint, so every failure (unreachable, slow, non-2xx,
    unexpected body) is ``None`` and nothing is raised. ``timeout`` is the wall clock for
    the whole probe, not just each read. The opt-in Auto node (DLQ-38) reads ``None`` as
    "did not answer" and ranks that node behind every node that answered.
    """
    async def probe() -> Any:
        response = await _request_bounded("GET", f"{node_url.rstrip('/')}{OLLAMA_PS_PATH}", timeout=timeout)
        return response.json().get("models") if response.is_success else None

    try:
        # httpx timeouts are per operation; the wall clock bounds the whole probe.
        models = await asyncio.wait_for(probe(), timeout)
    except Exception:  # asyncio.TimeoutError included
        return None
    if not isinstance(models, list):
        return None
    return frozenset(
        item[key] for item in models if isinstance(item, dict)
        for key in ("name", "model") if isinstance(item.get(key), str)
    )


async def ollama_load_model(
    node_url: str, model: str, *, options: Optional[Mapping[str, Any]], keep_alive: Any, timeout: httpx.Timeout,
) -> None:
    """Ask the node to load ``model`` into memory without generating anything (DLQ-22).

    Ollama loads a model when ``/api/chat`` names it with no messages. Callers pass the same
    ``options`` and ``keep_alive`` plain chat sends, so the next real message finds the model
    loaded with the same Runner settings instead of reloading it. Raises on any failure.
    """
    payload: Dict[str, Any] = {"model": model, "messages": [], "stream": False}
    if options:
        payload["options"] = dict(options)
    if keep_alive is not None:
        payload["keep_alive"] = keep_alive
    response = await _request_bounded("POST", _endpoint(node_url), timeout=timeout, payload=payload)
    response.raise_for_status()


def model_is_loaded(model_id: str, loaded: Iterable[str]) -> bool:
    """Whether ``model_id`` is among ``loaded``; ``llama3`` and ``llama3:latest`` are one model."""
    def canonical(name: str) -> str:
        return name if ":" in name else f"{name}:latest"
    return canonical(model_id) in {canonical(name) for name in loaded}


def _endpoint(node_url: str) -> str:
    return f"{node_url.rstrip('/')}{OLLAMA_CHAT_PATH}"


def ollama_chat_complete(
    node_url: str,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    timeout: Union[float, httpx.Timeout],
    num_predict: Optional[int] = None,
    temperature: Optional[float] = None,
    options: Optional[Mapping[str, Any]] = None,
    keep_alive: Optional[KeepAlive] = None,
    think: Optional[Think] = None,
    total_timeout: Optional[float] = None,
    format: Optional[str] = None,
) -> OllamaChatResult:
    """One blocking ``/api/chat`` request, cancellable when a total is set.

    Blocking by design: ``chat`` runs in FastAPI's threadpool and the summary
    is synchronous. From async code, wrap it in ``asyncio.to_thread`` (01b).
    Raises ``httpx.HTTPStatusError`` on non-2xx (body already read) and
    ``OllamaResponseError`` when a 2xx body is not a native chat response.

    httpx timeouts are per operation, so ``timeout`` alone lets a node that keeps
    sending a few bytes at a time run forever. ``total_timeout`` (seconds) is the
    wall clock for the whole reply, including headers and body completion.
    One async deadline cancels an in-progress read; it does not restart when
    bytes arrive or leave a blocking request running in a background thread.
    """
    payload = build_ollama_chat_payload(
        model, messages, stream=False, num_predict=num_predict, temperature=temperature,
        options=options, keep_alive=keep_alive, think=think, format=format,
    )
    async def complete() -> httpx.Response:
        try:
            # Includes the entire body read, even for a non-2xx response.
            return await asyncio.wait_for(
                _request_bounded("POST", _endpoint(node_url), timeout=timeout, payload=payload), total_timeout)
        except asyncio.TimeoutError:
            raise httpx.ReadTimeout(
                "The node did not finish its reply before the total deadline",
                request=httpx.Request("POST", _endpoint(node_url)),
            ) from None

    if total_timeout is None:
        # The background summarizer calls this synchronous path from its event
        # loop. Preserve that path; asyncio.run() is only for deadline-bound chat.
        with httpx.Client(timeout=timeout) as client:
            with client.stream("POST", _endpoint(node_url), json=payload, headers=_IDENTITY) as streamed:
                reader = _BodyReader(streamed)
                for chunk in streamed.iter_raw():
                    if not reader.add(chunk):
                        break
            response = reader.finished()
    else:
        response = asyncio.run(complete())
    response.raise_for_status()
    try:
        data = response.json()
    except ValueError as exc:  # json.JSONDecodeError is a ValueError
        raise OllamaResponseError(str(exc)) from exc
    return parse_ollama_chat_response(data)


def ollama_chat_stream(
    node_url: str,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    timeout: Union[float, httpx.Timeout],
    num_predict: Optional[int] = None,
    temperature: Optional[float] = None,
    options: Optional[Mapping[str, Any]] = None,
    keep_alive: Optional[KeepAlive] = None,
    think: Optional[Think] = None,
    first_chunk_timeout: Optional[float] = None,
    idle_timeout: Optional[float] = None,
    stream_timeout: Optional[float] = None,
) -> OllamaChatStream:
    """A not-yet-entered ``OllamaChatStream`` for ``async with``; no I/O here."""
    payload = build_ollama_chat_payload(
        model, messages, stream=True, num_predict=num_predict, temperature=temperature,
        options=options, keep_alive=keep_alive, think=think,
    )
    return OllamaChatStream(
        _endpoint(node_url), payload, timeout,
        first_chunk_timeout=first_chunk_timeout, idle_timeout=idle_timeout, stream_timeout=stream_timeout,
    )


@overload
def ollama_chat(
    node_url: str, model: str, messages: Sequence[Mapping[str, Any]], *, stream: Literal[False],
    timeout: Union[float, httpx.Timeout], num_predict: Optional[int] = None, temperature: Optional[float] = None,
    options: Optional[Mapping[str, Any]] = None, keep_alive: Optional[KeepAlive] = None,
    think: Optional[Think] = None, total_timeout: Optional[float] = None, format: Optional[str] = None,
) -> OllamaChatResult: ...


@overload
def ollama_chat(
    node_url: str, model: str, messages: Sequence[Mapping[str, Any]], *, stream: Literal[True],
    timeout: Union[float, httpx.Timeout], num_predict: Optional[int] = None, temperature: Optional[float] = None,
    options: Optional[Mapping[str, Any]] = None, keep_alive: Optional[KeepAlive] = None,
    think: Optional[Think] = None, first_chunk_timeout: Optional[float] = None,
    idle_timeout: Optional[float] = None,
    stream_timeout: Optional[float] = None,
) -> OllamaChatStream: ...


def ollama_chat(
    node_url: str,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    stream: bool,
    timeout: Union[float, httpx.Timeout],
    num_predict: Optional[int] = None,
    temperature: Optional[float] = None,
    options: Optional[Mapping[str, Any]] = None,
    keep_alive: Optional[KeepAlive] = None,
    think: Optional[Think] = None,
    first_chunk_timeout: Optional[float] = None,
    idle_timeout: Optional[float] = None,
    stream_timeout: Optional[float] = None,
    total_timeout: Optional[float] = None,
    format: Optional[str] = None,
) -> Union[OllamaChatResult, OllamaChatStream]:
    """The shared plain-chat entry point; dispatches on ``stream``.

    ``stream=False`` is ``ollama_chat_complete`` (blocking, returns the parsed
    reply). ``stream=True`` is ``ollama_chat_stream`` (returns an un-entered
    ``OllamaChatStream`` for ``async with ... as stream: async for chunk in stream``).
    ``node_url`` is a validated ``NodeConfig.url``; ``messages`` are already in
    native shape (see ``ollama_user_message``). ``timeout`` is a number or an
    ``httpx.Timeout``; the stream-only ``first_chunk_timeout``, ``idle_timeout``
    and ``stream_timeout`` are ignored for a complete (non-streaming) call, and the complete-only
    ``total_timeout`` (wall clock for the whole reply) and ``format`` are
    ignored for a stream.
    """
    kwargs = dict(
        timeout=timeout, num_predict=num_predict, temperature=temperature,
        options=options, keep_alive=keep_alive, think=think,
    )
    if stream:
        return ollama_chat_stream(
            node_url, model, messages, **kwargs,
            first_chunk_timeout=first_chunk_timeout, idle_timeout=idle_timeout, stream_timeout=stream_timeout,
        )
    return ollama_chat_complete(node_url, model, messages, **kwargs, total_timeout=total_timeout, format=format)
