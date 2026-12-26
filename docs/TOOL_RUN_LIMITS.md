# Tool run limits

## Scope and acceptance

The operator needs to enforce a small live-tool experiment's limits without changing normal chat defaults. The smallest slice adds two optional limits to the existing authenticated `POST /tools/agent/runs` request: `max_input_tokens` and `total_wall_seconds`. No new route, service, model configuration or permission is introduced. Callers that send neither field get the default run budget (15 minutes since DLQ-114, five before) and no additional input ceiling.

Acceptance: invalid limits fail before a run; the input estimate includes selected schemas and the complete accumulated transcript before every provider call; an over-limit call never reaches the provider; a shorter run deadline cancels the owned async model request and prevents subsequent steps. Responses expose the requested limits and bounded, content-free provider usage records. Fake-model tests cover initial admission, growth after a tool result, expiry, cancellation, output/step limits and default compatibility.

## Contract

`X-API-Key` authentication and existing ownership rules are unchanged. The optional fields are:

- `max_input_tokens`: integer from 1 to 262144, or null/omitted for existing behavior. This is an estimate using the existing host token estimator, not a provider tokenizer or a guaranteed billed-token ceiling. Tool schemas and non-content message fields count at the existing JSON estimate rate.
- `total_wall_seconds`: finite number from 0.1 to 900; omitted means 900. It bounds the whole run, including model and tool steps, and can only shorten the default. The time a run waits for an approval does not count.

The approved pilot sends `max_input_tokens: 4000`, `total_wall_seconds: 180`, `max_tokens: 1024`, `step_limit: 4`, and `error_budget: 2`, with the exact selected tools and a fresh message array. The collector must also enforce its batch limit and never retry uncertain POST outcomes.

Creation returns HTTP 413 for an initial input-limit violation and HTTP 422 for invalid fields. A later input-limit violation ends the run as the existing `model_error` status with a labelled harness `terminal_explanation.reason_code` of `input_limit`; it does not fabricate a model reply. A node that refuses a request because the model cannot use tools ends the run the same way, with reason code `model_without_tools` and `tools_unsupported` as that request's `model_usage` status (DLQ-32; see `docs/DAVELLM_TOOLS.md`). A run whose model calls a tool that was not offered also ends this way, with `tool_not_offered` as both the reason code and that request's `model_usage` status (L13); the call does not run. A run whose task fails with an error of the router's own is ended by the router as `cancelled`, or as `cancellation_failed` when a model step or a call was still held as in progress, with the reason code `run_task_failed` and one fixed message; the error's type name goes to the recent errors and its text goes nowhere (DLQ-56). Deadline expiry retains `run_expired` (the terminal event carries `run_deadline`; later snapshot reads use `run_expired`). The snapshot, permission/approval contracts and generic DaveHarness state schema are unchanged.

Additive `limits` and `model_usage` response fields expose the limits, admission estimate, whether a provider request was sent, provider-reported prompt/generated token counts when present, and duration/status. Missing usage stays null; no message text, thinking, credentials or node URL is included.

## The answer before the deadline (DLQ-114)

The last part of a run is kept for its answer: 240 seconds, or 40 percent of the run's limit or of the time one model step may take (`DAVE_NODE_TOTAL_TIMEOUT`), whichever is least. With the defaults that is 240 seconds.

- A model step of a run that has tool results since the user's question may use the time up to that reserve. Then the router cancels its request and asks the same model, in the same step, for the answer, with no tools offered and one system message that says so. A step that begins inside the reserve is asked for the answer at once.
- A tool call in that reply is dropped and never runs. An empty reply, or one that only calls a tool, is asked once more.
- The added message is not kept in the transcript. The cancelled request stays in `model_usage` as `cancelled`.
- A run with no tool results has nothing to answer from, so it keeps all of its time and ends as `run_expired`. So does a run whose answer does not arrive in the reserve.
- The step limit is unchanged: a run that uses its last step on a tool ends as `step_limit` with no answer.

## Operational boundaries

Cancelling the owned HTTP request closes its transport; it is not proof that the remote provider has already stopped computing. After any timeout, cancellation or uncertain provider state, stop the batch and verify the owned request is no longer in flight before any further inference. Never unload another job's model or kill a shared service to obtain that proof.

This change does not qualify a model, authorize H9, alter sampling/context/model settings, increase the pilot budget, or add retries. Native macOS activation uses the existing installed launcher and existing app data. Preserve the previous revision as the rollback reference; do not change settings or data layout. Version remains 2.1.0, as for the preceding scoped source repair; this is not a new packaged product release. Full packaged signing, cross-platform, durability and human acceptance are outside this guard slice.
