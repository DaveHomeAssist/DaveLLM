# DaveLLM Frontend and Backend Integration

## Runtime flow

1. Electron spawns uvicorn on loopback, or an operator starts uvicorn for browser mode.
2. Electron waits until public `GET /health` answers with the right proof (below) before it sends the API key or loads the UI.
3. Protected UI requests receive `X-API-Key` from the Electron main process or browser `sessionStorage`.
4. The UI loads `GET /nodes`.
5. The UI loads `GET /nodes/{node_id}/models`; the router queries that Ollama node at `GET /api/tags` and records the returned inventory.
6. The UI submits `/chat` or `/chat/stream` only with the selected configured node and a model in that node's loaded inventory.
7. For `/chat`, `/chat/stream`, and summary generation the router sends a native Ollama request to the selected node at `POST /api/chat` (NDJSON when streaming; `message.content` is forwarded, `message.thinking` is parsed; its text is never forwarded, and its arrival becomes one `thinking` status). The tool-loop routes under `/tools/agent/*` use the same native endpoint (DL-TRANSPORT-01b) with the tool schemas in `tools`; the router converts DaveHarness's string tool-call arguments to objects and its tool-result `name` to `tool_name` before sending, and returns Ollama's native reply to DaveHarness unchanged.

There is no `/api` prefix.

## Authentication

`GET /health` is public. All operational, conversation, chat, monitoring, export, project, model, and tool routes are protected.

- Server missing `DAVE_API_KEY`: protected route returns `503`.
- Missing or wrong `X-API-Key`: protected route returns `401`.
- Correct `X-API-Key`: request proceeds.

Keys are compared as UTF-8 bytes with Python's constant-time `hmac.compare_digest`.
This hardens comparison without changing the API-key mechanism, route permissions,
or the existing `401`/`503` failure contracts.

Electron stores no renderer credential. `desktop/main.js` injects the environment key only for the exact `http://127.0.0.1:<DAVE_PORT>` origin. `desktop/preload.js` never receives the key. The window is sandboxed and context isolated, without Node integration, and the preload loads only `electron`. Non-Electron browser use prompts for a session-only value.

## Core contracts

### `GET /health`

```json
{
  "status": "ok",
  "version": "2.1.0"
}
```

The version is read from root `VERSION`, the canonical DaveLLM Semantic Version, and must match the desktop package manifests.
Readiness intentionally exposes no node inventory, addresses, conversation count,
or runtime configuration, even if an API key is supplied. Use authenticated
`GET /nodes` and `GET /nodes/status` for operational information. Existing
Electron readiness checks require only a successful response and remain compatible.

Proof for the desktop app: a caller on the same machine can send `X-Dave-Challenge` with 64 lowercase hex characters. The answer then carries `X-Dave-Proof`, the hex HMAC-SHA256 with the API key as the key over `davellm-backend-proof-v1:<address>:<port>:<challenge>`, where address and port are the ones the router was reached at. Electron compares it before it sends the key, and again when the last proof is more than five seconds old; without it no request of the page leaves the app. A router from before this check gives no proof, so after an update restart the router before you open the app. A request that came through a proxy or from another machine gets no proof.

### `GET /nodes`

Returns configured node objects with `id`, `name`, and `url`.

### `GET /nodes/{node_id}/models`

```json
{
  "node_id": "<configured-node-id>",
  "node_name": "<configured-display-name>",
  "models": [
    {
      "id": "<ollama-model-id>",
      "vision": false,
      "capabilities_source": "ollama",
      "capabilities": ["completion", "tools", "thinking"],
      "thinking": {"values": ["low", "medium", "high"], "default": "medium"},
      "context_length": 131072,
      "quantization": "Q4_K_M"
    }
  ]
}
```

The model IDs are taken from Ollama `/api/tags`; they are not synthesized by the router. `vision` comes from the `capabilities` list in Ollama `POST /api/show` (`capabilities_source: "ollama"`). When that lookup fails, times out, is over the per-inventory limit (32 models, 4 at a time, 3 s each, successful answers cached for 10 minutes), or the node returns no capabilities, `vision` is the router's name guess and `capabilities_source` is `"name"`. The web UI trusts an `"ollama"` answer both ways and applies its own name guess only to `"name"`.

The same `/api/show` answer fills four more fields (DLQ-31). `capabilities` is Ollama's list in lower case, for example `completion`, `vision`, `tools` and `thinking`. `thinking` holds the values Ollama lists for the model's `think` setting, which are either on and off switches (`[false, true]`) or named levels, and the model's default, or `null` when Ollama lists none. `context_length` is the model's largest context from `model_info`, and `quantization` is `details.quantization_level`. Each of the four is `null` when the router could not read it, and all four are `null` whenever `capabilities_source` is `"name"`. `null` means unknown: a client must not read it as "this model cannot". A part the node sends in the wrong shape is dropped on its own. The web UI shows the same marks for a model in the model picker and in the Cluster view (`modelCapabilityMarks` in `static/app.js`).

### `POST /conversations/from_template`

```json
{
  "template_name": "code_review",
  "project_id": null
}
```

The body is validated by Pydantic. Existing templates remain `general`, `code_review`, and `brainstorm`. There is no template CRUD API.

### `POST /chat`

```json
{
  "conversation_id": "<conversation-id>",
  "prompt": "Exact text displayed in the UI",
  "node_id": "<configured-node-id>",
  "model": "<model-id-from-that-node>",
  "max_tokens": 2048,
  "temperature": 0.7,
  "project_id": null,
  "images": []
}
```

`node_id` and `model` are required at runtime. The streaming route refreshes a missing process-local inventory from the node's `/api/tags` endpoint; a failed refresh returns `409`. An unavailable model returns `400`; an unknown node returns `404`. Attached text and the Support prefix are incorporated into one effective prompt used both for display and the backend request. `images` holds base64 image strings; a `data:<type>;base64,` prefix is accepted and stripped, and the router sends them as the user message's `images` list on the native request. `max_tokens` and `temperature` reach the node as `options.num_predict` and `options.temperature`; an explicit `"temperature": null` becomes 1.0 (the value the previous `/v1` transport substituted) and an explicit `"max_tokens": null` omits `num_predict`, as before.

Plain chat sends no tools and runs none. When the node replies with blank content and at least one `message.tool_calls` entry (gpt-oss, for example, emits a hallucinated `browser.run` call), the router keeps no assistant message, cost, embedding or artifact for that turn; the user message stays, as it does after a node error, and a first message still titles its chat (DLQ-25). `/chat` then answers `200` with the usual five fields, where `response` is a notice rather than model output, plus `notice` (the same text), `reason: "tool_call_only"`, and `tools` (the attempted tool names, plain identifiers only, at most four). The notice tells the user to use the Run tools button (`web.search`, `web.read`) for lookups. A reply with any visible content keeps the unchanged contract, even if it also carries a tool call.

DLQ-112: a reply that ends normally with no visible text and no tool call is no reply either. The router keeps the question and saves nothing else: no assistant message, cost, performance row, embedding or artifact. `/chat` answers `422` with "The model returned no text; no reply was saved". `/chat/stream` sends that sentence as its error event, then the normal terminal event. An older router saved such a reply with empty `content`. It stays in the conversation and in `GET /conversations/{id}`, no model reads it any more, and the app shows "The model returned no text." in its bubble.

`think` is optional on `/chat`, `/chat/stream` and `/chat/redo` (DLQ-33). It is `true`, `false`, or one of the model's own named levels as a string, spelled exactly as `thinking.values` lists it for that model in `GET /nodes/{node_id}/models`. A number or an empty, padded or long string is refused with `422`. An explicit value is checked against the list the router holds for that node and model, type included (`true` is not `"true"`), and then forwarded unchanged as Ollama's top-level `think` field. The check runs right after the model check, before any node call and before anything is saved:

- A value the model does not list answers `422` with "This model does not list that thinking setting. Choose one it lists, or leave thinking at the model default."
- When the router holds no list for the model, a boolean is forwarded as before and a named level answers `422` with "The router holds no thinking levels for this model, so it cannot send one. Load the node's models again, or leave thinking at the model default."

Ollama uses the model default for a level name it does not know, so without this check a wrong name would pass silently. Neither message names a model, a node or the value. With `node_policy: "auto"`, a message that carries `think` moves only to a node that would accept the same value.

With no override, image requests disable thinking only when Ollama has reported `thinking` in that node/model's capabilities and off is a value the model lists (or the router holds no list for it); a model that lists named levels only keeps its own default. This prevents a small image-answer budget from being consumed entirely by hidden reasoning. Text requests and models without known thinking support keep their provider defaults.

The web UI's Thinking control sits under the model in the Send to dialog. It offers exactly the listed values plus "Model default", or On and Off for a model that reports the `thinking` capability without listing values, and it is hidden when there is nothing to choose. The choice is kept per model in this browser (`dave_thinking_by_model` in `localStorage`), named on the Model chip while it applies, and sent on Send, Regenerate, Continue and Ask again for the model that answers. Tool runs take no `think` and use the model's own default.

If the model exhausts its output budget (`done_reason: "length"`) before producing any visible answer or tool call, `/chat` returns `422` with an output-limit explanation. `/chat/stream` and `/chat/redo` emit an error event instead of persisting an empty assistant answer.

The explanation is one sentence, and its advice is the one the model allows (DLQ-58): "Disable thinking or increase max_tokens." where the model lists an off value, or where the router holds no list for it; "Lower thinking or increase max_tokens." where it lists only named levels below the one in use; and "Increase max_tokens." where it lists nothing lower, or where no reasoning arrived. On the two streams the error event also carries `"reason": "output_limit"` and `"lower_thinking"`: the settings the model lists below the one the reply used. That is `[false]` for a switch, level names in rising order for a model with levels, `[]` for none, and `null` when the router holds no list. Only the names `low`, `medium` and `high` are ranked; another name is never called lower or higher.

```json
{"error": "Model reached its output limit before producing an answer. Lower thinking or increase max_tokens.", "reason": "output_limit", "lower_thinking": ["low", "medium"], "done": true}
```

Every other error event is unchanged and carries neither field, apart from the one for a conversation that changed, which has a `reason` of its own (`not_kept`, DLQ-73 below). The web UI sets no output limit, so it does not show that sentence. It names its Thinking control with the lower settings the control offers for the model that answered, and says only that the reply reached its length limit when there is none.

### `POST /chat/size-check`

Pre-send size check (DL-ROUTE-05). The composer calls it about 600 ms after typing pauses, and again when the node, model, project, conversation, attached file or Support flag changes. It assembles the messages `/chat/stream` would send for the draft (instructions, project context, history and the draft), applies the stream's warm-cache rule, and compares the estimate with the node's limit for the model:

```json
{
  "conversation_id": "conversation-id-or-null",
  "prompt": "the effective draft, with attached text and the Support prefix",
  "node_id": "duncan",
  "model": "gpt-oss:120b",
  "project_id": null,
  "max_tokens": 2048
}
```

```json
{"prompt_tokens": 13520, "prompt_token_limit": 2500, "over_limit": true, "reads_new_message_only": false, "node_id": "duncan", "model": "gpt-oss:120b"}
```

`prompt_token_limit` is `null` when the node has no profile limit for the model, and `over_limit` is then `false`. `reads_new_message_only` is `true` when the node still holds the conversation's cached prefix (the same rule as the stream's waiting status below), and `prompt_tokens` then counts only the draft. The check is read-only: it creates or changes no conversation, calls no model, and does not count as in flight. When the stream would write a new summary of the earlier messages (DLQ-91), a short note counts in its place, which can be some hundred tokens shorter. It probes `GET /api/ps` (2 s limit) only when the cached prefix could apply. Errors match the stream: a failed inventory refresh returns `409`, an unavailable model `400`, an unknown node `404`, and a different project on an attached conversation `409`. The limit stays advisory: sending is never blocked or rerouted.

### `POST /documents/text`

The text of one PDF or Word file (`.pdf`, `.docx`, `.docm`) for a chat attachment (DLQ-97). Send the file as the form field `file`. The answer is `{"text": "..."}`; each page of a PDF starts with a line such as `[Page 3]`. Nothing is kept. A file over 10 MB returns `413`. A document that gives no text, and any other kind of file, returns `422` with one sentence that says why. The composer asks once for each attached document and puts the text into the message as it does for a text file.

### `GET /backup` and `POST /backup/restore`

`GET /backup` returns one zip with every chat and project, the project files, the BRAIN with its revisions, artifacts, notepads and the global instructions (DLQ-100). It holds no key, node address, image, rating, search memory or statistic. A backup over 512 MB returns `413`.

`POST /backup/restore` takes that file as the form field `file` and puts all of it in place, or nothing. It returns `409` on a router that has a project or a chat with messages, `422` with one sentence for a file that is damaged, does not fit together or was made by a newer DaveLLM, and `413` over 512 MB. The answer counts `chats`, `projects` and `files`. `folders_left_out` counts the projects whose output folder this router does not allow, which come back without one, and `instructions_kept` says that this router's own global instructions stayed.

### `POST /eval/chat`

```json
{
  "node_id": "<configured-node-id>",
  "model": "<model-id-from-that-node>",
  "messages": [
    {"role": "system", "content": "<the caller's own system prompt>"},
    {"role": "user", "content": "<case input>"}
  ],
  "max_tokens": 4096,
  "temperature": 0.4,
  "format": "json"
}
```

DL-EVAL-01. A stateless completion for evaluation harnesses such as Prompt Lab's Library Tests. The node receives exactly the caller's `messages` (1 to 64, roles `system`, `user` or `assistant`): no DaveLLM persona, project, session layer or history is added. Same `X-API-Key` guard and rate limit as `/chat`, and the same inventory errors (`404` unknown node, `409` unloaded inventory, `400` unavailable model). `format` accepts only `"json"` and becomes Ollama's top-level `format` field; omit it for an unconstrained reply. `max_tokens` defaults to 4,096 and `temperature` to the `/chat` null default.

The reply is `{response, node, node_id, model, done_reason, stats, latency_ms}`, where `response` is the raw model content and `stats` has the `/chat/stream` speed fields. A reply with blank content and a tool call adds `notice`, `reason: "tool_call_only"` and `tools`, and `response` stays empty. Node failures map to `503` (connect), `504` (timeout) and `502` (node error, invalid body, or a transport failure mid-reply).

Nothing is written: no conversation, embedding, cost log, performance row, title, artifact, budget charge or model-health entry, so eval load cannot change routing advice or cost totals. The call does count on the in-memory node activity so other users' waiting status sees it.

### `POST /chat/stream`

Progress events (DL-UX-01). The stream opens with a status event, before the node has answered:

```text
data: {"status":"waiting","done":false}
```

When the prompt is over the node's prompt limit for that model (DL-ROUTE-02, see the node profiles in the README), the same event also carries the estimate and the limit. The request still goes to the chosen node:

```text
data: {"status":"waiting","prompt_tokens":4100,"prompt_token_limit":1300,"done":false}
```

Two more hints can ride on the same event:

- `model_loaded` (DL-ROUTE-03) is `true` or `false` when the node answered a quick `GET /api/ps` probe (2 s limit). It is left out when residency is unknown.
- `others_in_flight` (DL-ROUTE-04) is the number of other requests this router already has running on that node. Nodes serve one request at a time, so this reply may wait. It is a busy count, not a queue position: requests reach the node in whatever order their setup finishes.

The count covers streamed and plain chat, summaries and tool-loop model turns, and it is released however the reply ends. A follow-up in the conversation the node last served, with the model still loaded, nothing else in flight, no project context and no more than 10 history messages (past that the history window slides and the prefix changes), counts only its new message toward the prompt limit. Ollama reuses the cached conversation prefix: on Dominic a follow-up's first token took 3.5 s, against 189 s for the same conversation read cold.

```text
data: {"status":"waiting","model_loaded":false,"others_in_flight":1,"done":false}
```

DLQ-91: when a chat is longer than 10 messages and the summary of its earlier ones has to be written or extended, `POST /chat/stream` and `POST /chat/redo` first send `{"status":"summarizing","done":false}`. The model and node of the request write it (at most 120 s), and the `waiting` event follows. When it fails, the reply still comes, and the model is told how many earlier messages it does not have. The router keeps the summary with the conversation and uses it again, so most messages send no such event. `GET /conversations/{id}` carries `memory`: `null` while the next message sends the whole conversation, otherwise `{"from_index": 15, "failed": false}`. `from_index` is the zero based place in `messages` of the first message that is sent word for word; everything before it reaches the model as the summary. `failed` is `true` when the last try to write one failed; the next message tries again.

If the model sends reasoning before its first token, one `{"status":"thinking","done":false}` follows. The reasoning text itself is never forwarded. The renderer shows the status in the empty reply bubble until the first token arrives.

After a successful reply, just before the terminal event, the router sends the reply's speed. It comes from Ollama's `done` line plus the router's own time to first token. Fields the node did not report are left out:

```text
data: {"stats":{"gen_tokens":256,"gen_tps":58.2,"prompt_tokens":1200,"prompt_tps":2600.0,"load_s":1.5,"total_s":6.1,"ttft_s":1.9},"done":false}
```

No `stats` event follows an error or a tool-call-only notice. The renderer shows the stats as one line under the reply. They are not persisted, so reloading the conversation drops them. Clients that do not know these events can ignore any event without `token`, `notice` or `error`.

DLQ-07: `POST /chat/redo` with `{"conversation_id", "mode": "regenerate" | "continue", "node_id", "model"}`, and optionally `max_tokens`, `temperature` and `think` as on `/chat/stream`, streams a new version of the last reply with the same events as `/chat/stream`. `regenerate` asks again without the last reply; `continue` sends an incomplete last reply as the assistant prefix and joins the new text to it. The router decides the join before it sends the first token, so a client only appends (SHOT-2): it adds one space between two words when both are known words and the two together are not, or when the model reasoned first; it changes nothing next to a space, a line break or punctuation, inside a code block, or where it cannot tell a whole word from one the reply was cut inside. The saved reply changes only when the new one completes: an error, Stop, a node stream that ends without its final line (DLQ-34), a tool-call-only or empty reply, or a conversation that changed meanwhile leaves it as it was. It answers `409` "There is no reply to redo" when the last chat turn is not a reply and "Only an incomplete reply can be continued" for `continue` on a finished one.

DLQ-24: mode `answer` gives the first reply to a question that has none, which is what a Stop or a node failure before any text leaves behind. The question is already saved, so the request carries no prompt and no second copy is saved. Unlike the other two modes it ends the way `/chat/stream` does: a complete reply is appended after the question, text shown before an error, an early end of the node stream or a Stop is kept as an `incomplete` reply with its `error`, and no text saves nothing ("The model returned no text; no reply was saved"). A reply is saved only while that question is still the last chat turn; otherwise the stream ends with `reason` `not_kept`, as a first reply does (DLQ-73 below). It answers `409` "There is no unanswered message to ask again" when the last chat turn is not a question. Attached images are not stored, so the question is asked again as text only, the same limit Regenerate has. In the app this is the Ask again action on the last question. It uses the node and model selected now, and it is not offered on a message the router refused, on a tool run's question, or on a question sent with images.

DLQ-59: a redo is counted and saved like a first send. A redo whose reply is saved adds one line to `cost_log.jsonl` and one performance row, counted from the text the request added and the question it answers (for `continue` the new part only), so it counts toward the budget; a redo that saves nothing adds none. The router decides what to save from the conversation as it keeps it when the reply ends. When the conversation was cleared or deleted while the model wrote, nothing is saved, the stream reports "The conversation changed during the reply; nothing was replaced" (`answer` ends with `reason` `not_kept`, below), and `message_count` in the last event is the number of messages the conversation holds then, 0 for one that is gone. A question sent with images is saved with `image_count`, the number of images it came with, beside `role` and `content`. The images themselves are not kept and the number never reaches a model, so `regenerate` and `continue` ask with the text alone, and a question that was only an image is asked as `[image]`. A client reads `image_count` from `GET /conversations/{id}` to say so before the press. The app does: its Regenerate and Continue read "Regenerate without image" and "Continue without image" there ("images" for more than one), and it offers no Ask again on such a question, also after a reload. Questions saved before this change carry no `image_count`.

DLQ-73, DLQ-113: a first reply, from `/chat/stream` or from `/chat/redo` with mode `answer`, is saved only while its question is still the conversation's last chat turn. When the conversation was cleared, deleted or changed while the model wrote, none of the text is kept, whether the reply was complete or broke off, and the error event says so with a reason:

```json
{"error": "The chat changed while the reply was being written, so the reply was not kept", "reason": "not_kept", "done": true}
```

`/chat` answers `409` with the same sentence. The text a client has shown is then the only copy, so there is nothing to continue or to write again: the app leaves it on screen with that sentence under it and offers neither. A reply that ended before any text reads as it does in a conversation that did not change.

DLQ-25: a conversation still titled "New Conversation" takes its title from its first user message that has text (on one line, up to 60 characters and cut after a whole word, then `...`; 30 characters before 2026-12-29) at the moment the router saves that message, not when a reply completes. So the title is on disk before the node is asked, and an error, a Stop, a tool-call-only notice, `/chat/redo` or a recorded tool run leaves the same title a complete reply does. A title set by a rename or a template is never replaced, and a message sent with only an image leaves the title for the next message with text. No stream event carries the title: a client reads it from `GET /conversations/{id}` or `GET /conversations`.

DLQ-55: the response to `POST /chat/stream` carries the header `X-Dave-Message-Index`, the zero based place at which the router has just saved the question in the conversation's `messages`, and names it in `Access-Control-Expose-Headers` so a page on another allowed origin can read it. A client that keeps bubbles of its own between the saved messages (an attached image, an error line, a notice) uses that place, and the positions of `GET /conversations/{id}`, to name a message; it must not send a position on its screen. `POST /conversations/{id}/fork` (Edit) takes `{"message_index": 3, "content": "the text the client shows"}`. With `content` the router copies only when that place holds a user message with exactly that text, and otherwise answers `409` ("This chat no longer matches what is shown here. Load it again, then press Edit once more.") and copies nothing. `content` without `message_index` names the conversation's last chat turn, for a question whose place the client never received. `message_index` without `content` is answered as before: `400` for a place outside the conversation or one that is not a user message. A body with neither is `422`. The answer is the new conversation with the turns before that message, and the message itself as `draft`. Its title is the original's followed by " (edited)". DLQ-59: a conversation still called "New Conversation" gives its copy no such title; the copy is titled as any conversation is (DLQ-25), from the first user message with text among the copied turns, followed by " (edited)", and a copy without such a message stays "New Conversation" until the edited message is sent and titles it.

DLQ-11: a project reply that used project context sends one `{"sources": {"brain_revision": 3, "files": ["launch.md"], "artifacts": ["Run of show"]}, "done": false}` event before `stats`, and the saved assistant message carries the same `sources` object. `/chat` adds `sources` to its body for such replies only, so a reply without project context keeps the exact key set. Sources are names only: the router strips them from history before any prompt, and the renderer shows them in a collapsed "Sources" row built with `textContent`.

Success token:

```text
data: {"token":"partial text","done":false}
```

Terminal event:

```text
data: {"token":"","done":true,"message_count":2}
```

Tool-call-only reply (see `POST /chat`): one notice event, then the normal terminal event, with no reply persisted. Both chat endpoints save the retained user turn before returning the notice, so it survives a restart without needing a later successful reply. The renderer shows the notice in place of the empty assistant bubble.

```text
data: {"notice":"The model tried to use a tool (browser.run) instead of replying. ...","reason":"tool_call_only","tools":["browser.run"],"done":false}
data: {"token":"","done":true,"message_count":1}
```

Node failures (timeout, connection refused, non-2xx status, unexpected exception) are returned as SSE error events. DLQ-01: the user turn is written to disk before the node is asked (if that write fails, the stream reports the persistence failure and no node is called). Any partial text already streamed when a transport failure ends the reply is saved the same way as an in-band error below, marked `"incomplete": true` with the reported error: `Node timed out`, `Cannot connect to node`, `Node error <status>: <body>`, `Connection to node lost` for a dropped connection, or `Unexpected error while streaming` (the exception text goes only to `recent_errors`). When the client goes away mid reply (Stop or a closed window), the partial text is saved marked incomplete with `Stopped before the reply finished`, and the renderer marks its copy the same way, so a reload shows what the screen showed. DLQ-34: an end of stream without Ollama's final `done` line is an ending of this kind too, because Ollama marks the last object of a streamed reply `done`, so a stream that closes without it did not finish. The client gets `{"error": "Node ended the reply before it finished", "done": true}` and then the normal terminal event; visible text is saved first, marked `"incomplete": true` with that reason, so Continue is offered on it, and an early end with no visible text saves no reply and sends no tool-call notice. No `stats` follow. The router records a `stream_ended_early` entry, without any reply text, in `GET /monitoring/health` `recent_errors` and counts the reply in the model scorecard as its own failure kind, `ended_early`. (Until DLQ-34 such a reply was saved as a normal, complete one.) The renderer promotes `error` events into the visible chat error state rather than treating them as JSON parse failures. An in-band Ollama `{"error": ...}` NDJSON line at any point, including before the first token (for example a runner crash), is an error event too: `{"error": "Model stopped with an error: <node message, first 200 characters>", "done": true}`, then the normal terminal event. Partial text the model had already sent is saved first as an assistant message marked `"incomplete": true` with that `"error"` string, so `GET /conversations/{id}` still returns it after a reload; whitespace-only output saves nothing, and if that save fails the error event carries the persistence failure instead. No `stats` or tool-call notice follows, and the renderer keeps the partial text with an "Incomplete reply" note. (The `/v1` transport rendered that line as an empty delta, so a crash once looked like a complete reply.) The router also records it as a `stream_node_error` entry in `GET /monitoring/health` `recent_errors`.

### `GET /conversations/{conversation_id}/export`

The renderer performs authenticated fetch, converts the response to a Markdown Blob, triggers a download, and revokes the object URL. Non-success responses are shown to the user.

### `GET /tools` and `POST /tools/execute`

Both return `403` unless `DAVE_ENABLE_TOOLS=true`. `DAVE_TOOL_ROOTS` must be a JSON array of absolute paths. File read, write, and append use the same resolved-path containment rule. `shell.exec` also requires `DAVE_ENABLE_SHELL_TOOL=true`.

The generic registry, validation, policy, budgets, execution result, call parsing, exact-call approval state, and bounded loop are provided by the in-process `daveharness` package at version `1.0.0-rc.1`. Its `CONTRACT_VERSION = 1` envelope from `0.3.0` serializes only `ParsedToolCall`, `PendingCall`, `ToolExecution`, and `ExecutorOutcome` through `encode_contract`/`decode_contract`; it is not an HTTP response format. `app.py` owns and injects the concrete tools, configured roots, authentication, Ollama model adapter, and HTTP routes. `tool_executor.py` remains a compatibility re-export only. First-party handlers are synchronous except for explicitly opted-in and name-allowlisted `web.fetch`.

The `0.2.0` milestone introduced the current sync-first execution and exact-call approval/resume semantics. H1 leaves those behaviors in place.

DaveHarness `0.4.0` added policy, fingerprints, and budgets. Version `0.5.0` adds a separate serializable run-state contract; Version `0.6.0` adds opt-in cancellation and absolute deadlines; version `0.7.0` adds metadata-only ordered events; version `0.8.0` adds the bounded store and instance-owned facade. DaveHarness `0.9.0` adds DaveLLM lifecycle routes, a run ledger, and frozen project context.

### `POST /tools/agent/runs`

Starts a bounded run and answers with it at once; [the lifecycle contract](docs/DAVEHARNESS_H7_INTEGRATION.md) lists its routes, and `GET /tools/agent/runs/{run_id}` or its events show how the run goes on. It takes a message array, an inventory-backed node and model, a step ceiling (eight by default) and an error budget. FastAPI sends the current registered JSON schemas on every Ollama request. `max_tokens` must be at least 1 (`422` otherwise). When the schemas, the messages (tool calls and other message fields included) and `max_tokens` together exceed the context window the router asks Ollama for, the route answers `413` before calling the model; the detail names each part and suggests fewer tools, shorter messages or a lower `max_tokens`. A run with a project also reserves the schema tokens when it assembles project context.

The route checks the model before any node call (DLQ-32). When the node's inventory read the model's capability list (`capabilities` in `GET /nodes/{node_id}/models`) and the list has no `tools` entry, it answers `422` with one fixed detail, `This model cannot use tools. Choose a model that lists tools, or send the message as plain chat.`, and no run is created. The check reads what the inventory already holds and never asks the node. A model whose list could not be read (`capabilities` is `null`) is unknown, not unable, and runs. If the node then refuses the request because the model does not support tools, the run ends as `model_error` with `terminal_explanation.reason_code` `model_without_tools`, the same message, and `tools_unsupported` as that request's `model_usage` status. The router does not send the request again. The activity saved with the conversation (`tool_activity` on `GET /conversations/{conversation_id}`) keeps that `reason_code` and `message`, so a reloaded chat shows the cause.

An approval-required call is schema-validated before it is exposed as pending. Its in-process record contains the call ID, tool name, canonical arguments, SHA-256 digest, transcript revision, single-use nonce, creation time, and expiry time. Its default time-to-live is 300 seconds. The pending record is memory-only, so a process restart makes a waiting run unavailable. Tool-result `termination` is additive and may be `completed`, `deadline_abandoned`, `denied`, or `error`; existing `status` values and transcript fields remain intact. `deadline_abandoned` means the harness stopped waiting and the underlying synchronous worker may still run.

### Retired routes

DLQ-45 removed these on 2026-12-28. The app called none of them. A request to one is now answered `404` or `405`.

| Retired | Use instead | What differs |
|---|---|---|
| `POST /tools/agent/run` | `POST /tools/agent/runs` | It answers with `run_id` and a run that may still be `running`; read `GET /tools/agent/runs/{run_id}` until it ends. The transcript is `snapshot.transcript` and the answer `snapshot.last_content`. There is no `approved_tools`: each call that needs approval waits for its own. |
| `POST /tools/agent/resume` | `POST /tools/agent/runs/{run_id}/decisions` | Send `call_id`, `digest`, `definition_fingerprint`, `permission` and `nonce` from `snapshot.pending_call`, with `decision` `approve` or `reject` (it was `deny`). A mismatch, a stale or a repeated decision answers `409`. A rejection ends the run as `approval_rejected`; the old route let the model go on. |
| `POST /models/download` | `ollama pull <model>` on the node | The old route saved a file on the router's computer, where no node reads it. `POST /nodes/{node_id}/models/warm` loads a model that a node already has. |

A router that starts without `DAVE_NODES` now lists no nodes and says so in its log. Until then two made up nodes stood in for an inventory. The eight Windows setup scripts became one; [the setup guide](deploy/README.md#from-the-older-setup-scripts) lists what each one did.

### Instruction endpoints

`GET /conversations/{conversation_id}/instructions` returns the global, project, and session layers plus their precedence and exact effective text. `PUT` on the same route saves supplied layers and applies them to the next message. `DELETE /conversations/{conversation_id}/instructions/session` reverts the session override. `GET` and `DELETE /instructions/global` inspect or restore the source-controlled global default.

### Project notepad endpoints

`GET /projects/{project_id}/notepad` returns the project-scoped plain text. `PUT` autosaves a bounded `content` string. The notepad does not create artifact history, rich text, or browser-persisted note copies.

### Output folder picker

`GET /tool-folders` lists the configured tool roots; `?path=<absolute folder>` lists the folders directly inside one. The answer is `path`, `parent` (`null` for a root or the list of roots), `folders` (each `name` and `path`) and `truncated`. It needs `X-API-Key`, reads only, and leaves out files, links, secret folders and ignored folders such as `.git`. A folder that is outside the roots, missing, secret or unreadable gets the same 404. Saving a project still validates `output_directory`.

### Project Homepage and context contracts

`GET /projects/{project_id}/homepage` returns the project record, attached conversation IDs, exact baseline quotas, usage, and four independently owned components: Project Instructions, File Context Uploads, Artifact History, and BRAIN.

- `POST /projects/{project_id}/files`, plus file `PUT`, `reindex`, and `DELETE` routes, own local upload, status, attach/detach, reindex, and deletion. Only attached, successfully indexed text chunks are eligible for requests. The text of a PDF or Word file is indexed too (DLQ-97), and its upload is answered when the reading ended, after at most 30 seconds. A file's `status` is `indexed`, `empty`, `decode_failed`, `stored_unindexed` (a kind the router does not read), or for a document `no_text_found`, `could_not_be_read`, `needs_a_password`, `too_much_text` or `pdf_reader_not_installed`. `reindex` reads a document that was stored before the router could.
- Artifact list/get/update/delete routes own retained assistant outputs. Attached-chat responses are captured automatically; pinning affects retrieval priority and archiving removes an artifact from request context.
- BRAIN get/update/delete, compact, revisions, and restore routes own tiered durable context. Updates use optimistic revision checks; deletion is soft until the configured recovery window expires.
- `PUT /projects/{project_id}` changes the fields it names; `name` cannot be blank (422). `DELETE /projects/{project_id}` removes the project with its instructions, BRAIN, files, artifacts and notepad for good. Its chats stay, with `project_id` `null` and without the project's instructions.
- `POST /projects/{project_id}/context-preview` returns the exact assembled next-request messages and budget without calling a model or mutating the conversation.
- `PUT /conversations/{conversation_id}/project` is the only route that reattaches an existing chat. It records a future-only context event. A `null` project creates a General chat context.

The request allocator reserves model output, a five-percent safety margin, and non-project history first. Its baseline project split is 25 percent instructions, 25 percent BRAIN, 30 percent files, and 20 percent artifacts. Unused tokens roll forward to BRAIN, files, then artifacts. The payload order is one exact primary system prompt containing global, project, and session instruction layers; BRAIN; ranked file context; ranked artifact history; bounded conversation history; and the current user message.

## Persistence and static serving

All persistence artifacts, including `dave_settings.json`, `dave_project_context.db`, and `project_uploads/`, resolve under `DAVE_DATA_DIR`, with the current directory retained as the unset default. Runtime UI files are served only from `static/`. Requests for source, `.git`, JSON, SQLite, and log paths return `404` unless a separately declared API route owns the path.

## Verified versus runtime-dependent

Automated tests verify auth states, static isolation, Ollama inventory (`/api/tags`) and native chat (`/api/chat`) transports, stream success and failure events, templates, export, tools default-off behavior, title generation, raw embedding indexes, exact effective-prompt construction, Project Homepage lifecycles, request-context order and preview, BRAIN compaction/recovery, token rollover, and data-directory containment.

Real cluster reachability, actual model inventory, Whisper binaries, inference performance, and end-to-end hardware behavior remain runtime-dependent and require an authorized cluster check.

DaveHarness `1.0.0-rc.1` adds H8 offline qualification, bounded JSON admission, and Python 3.12–3.14 CI. See [H8 qualification](docs/DAVEHARNESS_H8_QUALIFICATION.md). This candidate does not establish live-model qualification or human acceptance. DaveLLM remains `2.1.0`.

H9 action 55 adds the authorized live-evaluation runner `scripts/evaluate_live_daveharness.py`, which runs DaveLLM's Ollama adapter and file/system tools inside disposable roots and reports the action 56 thresholds per model. See [H9 live evaluation](docs/DAVEHARNESS_H9_LIVE_EVALUATION.md). No target model is qualified yet, and DaveHarness remains `1.0.0-rc.1`.
