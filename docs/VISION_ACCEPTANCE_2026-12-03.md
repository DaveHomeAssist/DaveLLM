# Vision answer-budget verification

Tested on Duncan with Python 3.12, DaveLLM 2.1.0 based on main
`3a2fd65d2d1500bc8375d86e15294c15a36869a8` plus the accompanying fix,
and Ollama 0.40.4. FastAPI's TestClient exercised the actual authenticated
`/nodes/duncan/models` and `/chat/stream` routes, with real HTTP inference
to local Ollama and disposable conversation persistence. This is backend
integration evidence; the installed Mac app and its UI were not tested.

The fixture was a 640 by 480 PNG with a green square at top left, an orange
circle at top right, a purple triangle at bottom center, and the black code
`V7`. SHA-256: `2adfe2cdc7e1fcc305d27d48b3f265505bbf2f0e1fe82b385a0d480e363ff1ca`.
The prompt asked for those locations and the code without supplying the answers.
Both inventories reported `vision: true` from authoritative Ollama capabilities.
Requests used 8,192 context tokens, 2,048 output tokens, temperature zero,
and automatic model unloading after each request.

| Model | Before fix | With fix |
| --- | --- | --- |
| `qwen3.5:4b` | 62.52 seconds, 2,048 generated tokens, empty visible answer saved as an assistant message | 12.56 seconds, 95 generated tokens, all three shapes and colors correct; visible answer persisted |
| `gemma3:27b` | 131.62 seconds, all three shapes and colors and `V7` correct | 132.75 seconds, 49 generated tokens, all three shapes and colors and `V7` correct; answer persisted |

Qwen read `V7` as `W7` after the fix. Its strict four-check fixture score
therefore remains 3/4, and the combined strict acceptance script reports a
failure. This is an observed OCR accuracy limitation, not a full model-quality
qualification. The repaired transport produces visible image answers for both
models; it does not guarantee accurate interpretation of every image.

The new regression file `tests/test_vision_thinking_budget.py` first produced
eight failures on the baseline. With the fix, its twelve parameterized cases
pass. The broader local run passed 102 cases and failed two unchanged transport
deadline tests on Windows, including when those two tests were rerun alone.
The affected transport implementation and timing-test file have no source diff.
The frontend capability tests passed both cases after using canonical LF source
line endings. Full exact-commit Linux CI remains the source delivery gate.

No production conversations or project data were read or changed. The Mac SSH
route could not be used because this host has no trusted host key for it; trust
settings were not changed. No deployed-service or installed-app claim follows
from these checks.
