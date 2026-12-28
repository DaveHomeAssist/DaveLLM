# Decision: DaveHarness boundary and release versioning

**Status:** decided and implemented

**Date:** 2026-09-02

**Decision-maker:** Dave Robertson

**Baseline:** `PROJECT_SPEC.md` at commit `3511410`

## Decision 1: DaveHarness product boundary

**Recommendation:** Keep DaveHarness as a headless library contract inside the DaveLLM repository, consumed in-process by DaveLLM. Maintain its independent package identity without creating a separate network service or repository.

**Confidence:** high

### Options

1. **Keep the harness as an unnamed DaveLLM module** — Preserve the current `tool_executor.py` arrangement indefinitely.
2. **Create an in-process DaveHarness library boundary** — Separate ownership and API contracts while retaining one repository and runtime.
3. **Create a separate DaveHarness service and repository now** — Give the harness its own process, HTTP boundary, deployment, and release lifecycle.

### Analysis

| Option | Advantages | Disadvantages | Cost | Primary risk |
|---|---|---|---|---|
| Unnamed module | No migration and minimal short-term maintenance. | Product responsibilities remain blurred; reuse and independent tests become harder. | Low | DaveLLM continues accumulating execution-engine concerns. |
| In-process library | Clear product boundary, independently testable engine, no new network or operations burden, reversible extraction path. | Requires a deliberate package interface and adapter migration. | Medium | A weak interface could leak DaveLLM state back into the library. |
| Separate service | Strongest deployment and ownership separation; reusable by remote clients. | Adds authentication, transport, failure, deployment, compatibility, and observability surfaces before they are needed. | High | Premature distribution makes a local safety boundary harder to reason about. |

### Chosen boundary

| DaveLLM owns | DaveHarness owns |
|---|---|
| Electron/browser UI and operator interactions | Tool definition and registry contracts |
| FastAPI HTTP routes and API-key authentication | JSON-schema validation and tool-call normalization |
| Ollama node configuration, inventory, and model transport adapter | Permission classes and per-run approval state machine |
| Conversations, projects, instructions, BRAIN, files, artifacts, and notepad | Bounded model/tool execution loop |
| Runtime persistence, cost/feedback data, dictation, and monitoring UI | Step, timeout, and error budgets |
| Product-specific tool implementations and configured roots | Structured execution events, terminal states, and complete transcripts |

DaveHarness must not read DaveLLM persistence, environment variables, node configuration, HTTP requests, or UI state directly. DaveLLM supplies model invocation and tool-handler interfaces. DaveLLM remains responsible for authenticating the operator and deciding which implementations and roots are available.

The generic implementation is split across `daveharness/contracts.py`, `registry.py`, `schema.py`, `parser.py`, and `engine.py`, and exposed by `daveharness/__init__.py`. `daveharness/executor.py` and root `tool_executor.py` remain compatibility re-exports. DaveLLM imports the package API directly, while concrete tools and the model adapter remain in `app.py`.

The package started at `0.1.0`. Its registry rejects duplicate names and snapshots tool definitions so mutation of caller-owned schema data cannot change a registered tool's permission, approval requirement, handler selection, or validation schema.

DaveHarness `0.2.0` adds an enforced sync-first execution contract. Coroutine handlers require both an explicit `async_handler` opt-in and membership in a registry-supplied name allowlist; DaveLLM currently allowlists only `web.fetch`. Every definition declares `cancellation` as `bounded` or `abandon`, defaulting to `abandon`. Approval-required and write-permission tools must declare `bounded`. This is a handler contract, not a hard-kill guarantee.

Every tool execution adds `termination` without changing the established `status`: `completed`, `deadline_abandoned`, `denied`, or `error`. `deadline_abandoned` explicitly means the harness stopped waiting and an underlying synchronous worker may still run.

Exact-call approval is also implemented in `0.2.0`. A pending record holds the run-scoped call ID, tool name, harness-validated canonical arguments, their SHA-256 digest, transcript revision, a single-use nonce, creation time, and a 300-second expiry. The host supplies a pending-call store; DaveLLM uses the in-memory default. `POST /tools/agent/resume` consumes a matching decision atomically. Approval executes the exact stored arguments without replaying the paused model step. Denial appends an operator-denied tool result and continues the bounded loop. Digest mismatch, stale transcript, replay, expiry, call mismatch, and missing run remain distinct non-executing outcomes. (Since 2026-12-28 the route is gone, DLQ-45: `POST /tools/agent/runs/{run_id}/decisions` takes the decision, and the library keeps `resume_executor_loop`.)

DaveHarness `0.3.0` adds an internal version-one envelope for existing parsed calls, pending calls, tool executions, and outcomes. `encode_contract` and `decode_contract` validate complete payloads and own nested JSON copies. DaveHarness `0.4.0` adds injected policy decisions, definition fingerprints, and immutable budgets. The legacy `ExecutorOutcome.to_dict()` and DaveLLM HTTP responses are unchanged. DaveHarness `0.5.0` adds versioned run snapshots, exact approval decisions, and compare-and-swap resume operations. DaveHarness `0.6.0` adds opt-in cooperative cancellation and absolute deadlines without changing the legacy route. DaveHarness `0.7.0` adds metadata-only ordered events. DaveHarness `0.8.0` adds a bounded run store and instance-owned facade. `0.9.0` adds DaveLLM lifecycle routes, ledger UI, and frozen run context.

Run-state contract version 2 (DLQ-14, 2026-12-22, within `1.0.0-rc.1`): `RunSnapshot` gains `paused_seconds`. A run's wall budget stops while an approval waits: on the decision, `decide_run` adds the wait since the pending call was created to `paused_seconds` and moves `deadline_at` forward by it, so `deadline_at` is the effective deadline, not a fixed instant. The pending call's own expiry still ends a run that waits too long. Version 1 snapshots fail closed; the default store is in process, so none survive a restart.

Definition fingerprint without code placement (DL-FP-01, 2026-12-28, within `1.0.0-rc.1`): the code digest inside a definition fingerprint leaves out the file name and the line numbers and writes each constant by type and value. An unchanged handler keeps its fingerprint when lines above it or the checkout folder change; any change to its instructions, constants, names, configuration or declared boundary still gives another one. Every fingerprint value changed once. None is stored outside the process, so only a call paused across that restart is affected, and a restart ends it anyway.

### Consequences

- DaveLLM and DaveHarness are separate product concepts with an explicit dependency direction: DaveLLM depends on DaveHarness, never the reverse.
- One process and repository remain the operational default.
- A second service, repository, or remote protocol is out of scope until justified by evidence.
- Package evolution must preserve the existing default-off tool posture, approval gates, containment, complete partial transcripts, and test coverage.
- Revisit the process/repository decision when there is a second production consumer, independent deployment cadence, incompatible dependency needs, or a required remote execution boundary.

## Decision 2: Release-version scheme

**Recommendation:** Use Semantic Versioning for DaveLLM with root `VERSION` as the canonical source. Normalize the existing Router `2.1` identity to release `2.1.0` and require every product surface to match it.

**Confidence:** high

### Options

1. **Keep independent Router and desktop versions** — Preserve `2.1` and `1.0.0` as separate identities.
2. **Use `package.json` as the only source** — Make the Python runtime parse the Node manifest.
3. **Use a neutral root `VERSION` file** — Make Python and JavaScript manifests consume or validate one product version.

### Analysis

| Option | Advantages | Disadvantages | Cost | Primary risk |
|---|---|---|---|---|
| Independent versions | Components can release separately. | The installed product has no single support identity and drift is already present. | Low | Bug reports and artifacts name conflicting releases. |
| `package.json` authority | Existing SemVer field; no new file. | Makes the Python product depend on a Node-specific manifest and keeps product metadata coupled to packaging. | Low | A packaging concern becomes cross-runtime authority. |
| Root `VERSION` authority | Runtime-neutral, easy to read, easy to validate, compatible with tags and future packaging. | Mirrored manifests still require an automated drift check. | Low | Manual updates drift unless CI enforces equality. |

### Version contract

- `VERSION` contains the complete DaveLLM SemVer value and is the source of truth.
- FastAPI metadata, startup output, `GET /health`, `package.json`, and the root entry in `package-lock.json` must match it.
- CI must fail when a mirrored version differs from `VERSION`.
- Git release tags use `vMAJOR.MINOR.PATCH` and must equal `VERSION` for the tagged commit.
- Increment **MAJOR** for incompatible user-facing, API, persistence, or configuration contracts.
- Increment **MINOR** for backward-compatible capabilities.
- Increment **PATCH** for backward-compatible fixes. Documentation-only commits do not require a version increment.
- Pre-release identifiers follow SemVer, for example `2.2.0-beta.1`.
- The in-repository DaveHarness package started at `0.1.0`, is currently `1.0.0-rc.1`, and follows independent SemVer. The `0.2.0` execution-semantics and `0.3.0` leaf-contract milestones remain part of its history. It remains an internal package until a separately approved distribution phase defines publishable metadata and a compatible DaveLLM adapter range.

### Consequences

- DaveLLM now has one operator-visible support version: `2.1.0`.
- A release must update `VERSION` and generated/mirrored package metadata together.
- DaveHarness can evolve independently without forcing its internal API version to equal the desktop application's version.
- The version rule is enforceable without importing the full application or contacting a runtime node.

DaveHarness `1.0.0-rc.1` adds H8 offline qualification, bounded JSON admission, and Python 3.12–3.14 CI. See [H8 qualification](../DAVEHARNESS_H8_QUALIFICATION.md). This candidate does not establish live-model qualification or human acceptance. DaveLLM remains `2.1.0`.

H9 action 55 adds the authorized live-evaluation runner `scripts/evaluate_live_daveharness.py`, which runs DaveLLM's Ollama adapter and file/system tools inside disposable roots and reports the action 56 thresholds per model. See [H9 live evaluation](../DAVEHARNESS_H9_LIVE_EVALUATION.md). No target model is qualified yet, and DaveHarness remains `1.0.0-rc.1`.
