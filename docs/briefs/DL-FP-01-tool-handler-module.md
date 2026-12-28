# DL-FP-01: Tool handlers and the lines they pin in `app.py`

Written 2026-12-23 against `main` at `efa45ca` (queue task DLQ-44). This is a brief. It changes no code, and none of its options starts without Dave's word.

**Outcome, 2026-12-28: option B is built.** One thing differs from the trial below. The digest is not made with `marshal` at all, because the older format the last probe names refuses a constant slice such as `value[1:3]`, which Python 3.14 keeps among a function's constants. The code is written out by type and value instead, which also gives the same value in every process. The rest of this page is the brief as it was written.

## Problem

An approval is tied to the tool's definition as it was when the call paused. DaveHarness keeps that definition as a fingerprint: one SHA-256 over the tool's name, description, schema, permission, approval flag, timeout, cancellation mode, its two handler flags, and the provenance of its handler and of its approval preflight (`ToolDefinition.fingerprint` in `daveharness/registry.py`). The provenance holds the module, the qualified name, the captured state, and a digest of the compiled code, taken as `marshal.dumps(code)`.

A compiled code object carries the path of its file and the line of each instruction. So a handler that did not change gets a new fingerprint when a line is added above it, and when the repository sits in another folder.

DaveLLM lives with that through a rule. `tests/fixtures/davellm/tool_catalog.json` pins the first line, the last line and a source digest of 29 functions in `app.py`: 26 tool handlers and 3 approval preflights, between lines 1155 and 1601. `tests/test_tool_catalog_provenance.py` fails when one of them moves or changes. `CLAUDE.md` turns that into the rule every task follows: new `app.py` code goes below the handlers.

| What the rule costs | Measured at `efa45ca` |
|---|---|
| Lines that cannot be added or removed | Lines 1 to 1154 of the 7,500 in `app.py` |
| Imports out of place | 28 of the 62 module level import statements sit at or below line 1155, and 7 carry a lint exemption |
| Dead code kept for its line count | `choose_model_for_prompt`, 50 lines with no caller, and four placeholder nodes with made up addresses |
| Restating the rule | 9 statements in `CLAUDE.md`, 20 comments in `app.py`, 10 of the 17 tests in the provenance test file, and the tool execution plan for each new tool family |
| One fix, many pins | A fix that changes a handler's length moves every pinned function below it |

## What the fingerprint is for

- The registry computes it once, when the tool is registered, and keeps it. A decision on a paused call is refused as `definition_changed` when the kept value is not the one the call paused with. A registration revision beside it refuses a tool that was revoked and registered again.
- It is not compared between processes, machines or dates. No file in the repository holds a real fingerprint: a search at `efa45ca` finds placeholders in tests only. The capabilities manifest leaves fingerprints out on purpose, because they depend on the checkout path and the Python version.
- Pending calls live in memory and end with the process, so no stored approval refers to an old value.
- The implementation plan gave it one rule (action 15): "Equivalent definitions produce one digest; any security-relevant change produces a different digest." The first half does not hold today. The same definition gives another digest after a line shift, in another folder, and in one more case that the measures below show.

So the line pins guard no stored value. They exist so that a change to a handler is noticed, and the source digest pinned beside them does that on its own.

## Options

### A. Move the 29 functions into a module of their own

One commit takes the 26 handlers and 3 preflights out of `app.py` into a new module and pins them again once. After it `app.py` can change freely. The rule goes with the functions into the new file, where it costs less: the file holds little else, and a new tool is added at its end.

What the move involves, measured at `efa45ca`:

- The 29 functions are 206 lines. They read 57 names from `app.py`'s module scope: 38 that `app.py` imports and 19 that it defines. Through those they reach 11 helper functions of `app.py`, two of them above line 1155 (`resolve_tool_path` and `validate_public_url`).
- Tests replace 11 of the names that code reaches on the router module, at 18 places in 8 test files. That works today because the handlers look the names up in `app.py`. Another 31 places in 6 test files call a pinned function through the router module.
- 14 places in 8 files drop the router module and load it again with other settings: 4 test files and 4 scripts, the H9 runner among them.
- So the move has two shapes. In the first, the functions take the names they read with them. Then the 18 replacements have to aim at the new module, and the 14 places have to load it again too, because it would read settings when it is imported. In the second, the functions move alone and reach `app.py` through one host object. Then no test changes, but the text of each of the 29 does, and with it all 29 source digests.
- In both shapes each of the 26 tools gets a new fingerprint, because the module name is part of it. And a fingerprint still changes with a line shift in the new file and with the folder.

### B. Make the fingerprint ignore where the code sits

A change to DaveHarness. Before the code is hashed, it is copied without its file name and its line numbers, nested code the same way. Everything else stays in the fingerprint: the module, the qualified name, the instructions, constants and names of the code, its defaults and closure, and the declared boundary. `app.py` is not touched.

A throwaway trial of this, not committed, is 8 lines in `daveharness/registry.py`. This is the trial, for reading only:

```python
def _portable_code(code: types.CodeType) -> types.CodeType:
    """The code without where it sits: no file name and no line numbers, in nested code too."""
    consts = tuple(_portable_code(item) if isinstance(item, types.CodeType) else item for item in code.co_consts)
    return code.replace(co_filename="", co_firstlineno=0, co_linetable=b"", co_consts=consts)

# in _handler_provenance:
"code_sha256": hashlib.sha256(marshal.dumps(_portable_code(code))).hexdigest() if code is not None else None,
```

After it the 29 functions may sit anywhere in `app.py`, so the placement pins and the rule can go. The source digests stay, so a changed handler still fails a test until someone pins it again on purpose.

### C. Leave it

Nothing changes. The rule stays, with the costs in the table above. A task that changes a handler updates the fixture in the same commit, as the two handler changes recorded in `docs/DAVELLM_TOOLS.md` did.

## Measured

All at `efa45ca`, in a cloud container, on throwaway copies of the tree. "Today" is `main` as it is. "Trial" is `main` with the 8 lines of option B and nothing else.

| Measure | Today | Trial |
|---|---|---|
| Three comment lines added at the top of `app.py`, 26 tools registered | 26 of 26 fingerprints change | 0 of 26 change |
| The same tree in another folder, 26 tools | 26 of 26 change | 0 of 26 change |
| The same tree in another folder, with the Tools100 pack registered too | 128 of 128 change | 0 of 128 change |
| A probe handler: lines added above it, another folder, a comment line inside it | The fingerprint changes each time | It does not change |
| A probe handler: an edit, an edit of a nested function, an edit of the docstring, another module name, another function name | Changes each time | Changes each time |
| A probe handler that returns one of its own constants, while that result is kept | Changes | Does not change |
| The three probe rows on Python 3.12.3, 3.13.18 and 3.14.6 | Same on all three | Same on all three |
| Whole Python suite, no test adjusted | 2,123 passed, 5 skipped, 1 failed | 2,107 passed, 21 skipped, 1 failed |
| `scripts/qualify_daveharness.py` | Passes in CI | Passed: 24 evaluations, 0 unauthorized effects |
| `scripts/measure_daveharness.py` and `mypy daveharness` | Pass in CI | Both passed |

The one failure is the same test in both columns: a Git case of the live evaluation tests that fails only in this container. CI ran the tree of `efa45ca` with 2,125 passed and 4 skipped on each of the three Python versions. The trial copy has no Git metadata, so 16 repository hygiene tests skip there, which is the whole difference between the two columns.

The sixth row is a second way the digest moves without a change. `marshal` marks each object that something else holds at that moment, so the bytes of an unchanged function differ while one of its constants is held elsewhere, for example by a result it returned. On the real catalog that can be provoked for 111 of 128 tools by holding their constants (110 on Python 3.14). The results of four real calls (`system.info`, `file.read`, `file.write`, `file.append`) moved nothing, and a value computed again after startup was the kept one for all 128. It cannot refuse an approval today, because the registry compares kept values. It would matter to anything that computes a fingerprint twice. The trial removes it as a side effect of the copy. A task for B should remove it on purpose and test it. A probe showed that the older `marshal` format without those marks is enough on the three versions.

The trial did not remove the placement pins or the rule. It shows that the 8 lines break nothing that exists.

## What each option changes

| Record | A | B | C |
|---|---|---|---|
| `daveharness/registry.py` | Nothing | About 8 lines in the code digest | Nothing |
| `app.py` | The 29 functions leave, with what the chosen shape needs | Nothing has to change. The 20 comments and the imports out of place can be tidied later, a commit at a time | Nothing |
| New module | Joins the compile lists in `CLAUDE.md` and `.github/workflows/ci.yml` | None | None |
| `tests/fixtures/davellm/tool_catalog.json` | 29 line pairs and 35 identity strings (`app.tool_...` and `app.preflight_...`, 29 distinct). In the second shape also the 29 source digests | The 29 line pairs go and its `_comment` changes. The digests stay | Nothing |
| `tests/test_tool_catalog_provenance.py` | Its 10 placement tests are written again for the new file. One reads `app.py` by pattern | 9 placement tests go, the tenth keeps its digest half, and the 4 pin tests compare digests only | Nothing |
| Other tests and scripts | First shape: 18 replacements in 8 test files, and 14 reloads in 8 files | New harness tests for the recipe (last section) | Nothing |
| `tests/fixtures/daveharness/public_api.json` | Nothing | Nothing. No public name changes | Nothing |
| `CLAUDE.md` | The 9 statements of the rule are written again for the new file. Source layout gains the module | The 9 statements go. One sentence states the recipe | Nothing |
| `docs/DAVELLM_TOOLS.md` | A third note that earlier evidence is historical, this time for all 26 tools | One note: the values changed once, no handler did | Nothing |
| `docs/DAVEHARNESS_H2_POLICY_BUDGETS.md` | Nothing | The sentence that lists what the fingerprint hashes | Nothing |
| `docs/DAVEHARNESS_PREFLIGHT.md` | Its fingerprint section names the new file | Its fingerprint section says source where it says placement | Nothing |
| `docs/DAVEHARNESS_CAPABILITIES.md`, `.json` and their generator | Generated again | The note on why fingerprints are not listed names the Python version only | Nothing |
| `docs/decisions/0001-daveharness-boundary-and-versioning.md` | The sentence that concrete tools remain in `app.py` | A dated line, as for the run state change of 2026-12-22 | Nothing |
| `docs/DAVELLM_TOOL_EXECUTION_PLAN.md` | Where a new family's handlers go | Its placement advice goes | Nothing |
| `docs/NEXT_STEPS.json` | Limit L7 closes | Limit L7 closes | L7 stays |
| H8 record, `docs/DAVEHARNESS_H8_QUALIFICATION.md` | Nothing | Not amended, as after the preflight change of 2026-10-01. Of its checks, the type check, the 24 offline evaluations and the load measure ran on the trial and passed | Nothing |
| H9 records (`DAVEHARNESS_H9_RESULTS.md`, `DAVEHARNESS_H9_LIVE_EVALUATION.md`, `DAVEHARNESS_H9_READINESS_REVIEW.md`, `DAVEHARNESS_H9_PROTOCOL.md`) | No file changes. Each of the 26 tools gets a new identity, so evaluation evidence from before the move is historical for them, as the two earlier notes say. In the first shape the runner changes too. No model is qualified today, so no qualified claim is lost | No change. The handlers stay byte for byte, and these records name commits, a runner digest and a corpus digest, not a fingerprint | Nothing |
| DaveHarness version | Nothing | Dave's call: stay within `1.0.0-rc.1`, as the run state change did, or name a second candidate, which 18 files spell out | Nothing |
| `CHANGELOG.md` | An entry | An entry | Nothing |

## Recommendation

**B.**

1. It removes the cause. Under A and C a fingerprint still changes when nothing about the tool changed. A only moves the place where that hurts.
2. It makes the fingerprint keep its own rule: equivalent definitions, one digest.
3. It is the smallest change: about 8 lines in one function, against a move of 206 lines that 57 names, 18 test replacements and 14 reloads hang on.
4. It costs nothing that is recorded. No fingerprint value is stored anywhere, and the H9 evidence keeps its meaning because no handler changes.
5. It is cheapest now. DaveHarness is a release candidate. After 1.0.0 the recipe is harder to change. And a store that outlives the process, which the run state contract is built for and DaveLLM does not use, would refuse its pending approvals after any deploy that shifts a line above a handler or moves the checkout.
6. The existing suite passes with it as it is.

What B does not do. It does not make `app.py` shorter. It does not make fingerprints comparable between Python versions, since compiled code differs between them. If the handlers should leave `app.py` later for its size, B takes the line pins out of that move, and the test changes of option A stay.

What B asks for:

- It changes the identity check that approvals rest on, inside DaveHarness. The property is simple, same code and same name give the same value, but it needs its own tests and a careful reading.
- A comment, a blank line or other layout inside a handler no longer changes its fingerprint. The source digest in the fixture still notices it.
- Every fingerprint value changes once: 128 of 128 between today and the trial. A call that is paused at that moment is lost with the restart, as with any restart.

## What a go for B would start

One task, small:

1. Tests first, beside the fingerprint test in `tests/test_daveharness_policy_budgets.py`. Lines added above, another folder, a comment inside and a kept result keep the value. An edit of the handler, of a nested function and of the docstring, another module name and another function name change it.
2. The change in `_handler_provenance`, made so that the value does not depend on what else holds a constant.
3. The fixture drops the 29 line pairs, the placement tests go, and the source digests stay.
4. The documents in the table above.

Only then, each as a commit of its own and only where wanted: remove `choose_model_for_prompt` and the two models only it uses, and move imports to the top of `app.py`. The placeholder nodes belong to decision D7 (task DLQ-45).

## Exclusions

- No handler changes its behavior under any option.
- No fingerprint value is written into a file.
- No change to the approval flow, the argument digest, the nonce or the registration revision.
- Splitting `app.py` for its size is a separate question. This brief is about the line rule only.
