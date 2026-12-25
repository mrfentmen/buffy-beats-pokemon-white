# Continue Prompt

Paste this into a new chat to continue the **offline reader build**:

---

Continue one bounded Pokémon White reader build increment in `/Users/test/Desktop/pokemon-white`.

1. Load the `caveman` and `ponytail` skills first. Read `docs/white-ram-adapter.md`, the current todo list, and the latest scratchpad notes: `white-build-gate.md`, `white-build-increment-latest.md`, `white-run-verification.md`, `white-outcome-review.md`, and `white-capture-review.md`.
2. Work offline only. Do not start the emulator or app; do not use live RAM, controller input, OCR, Vision, screenshots, cheats, RAM writes, save edits, save states, `tools/build_app.sh`, external messages, or ports `3333`/`3334`/`3335`. Any future port-3335 input requires fresh explicit bounded authorization and serialization.
3. Autonomous battle, farm, capture, and legacy OCR/controller automation is disabled. Do not restore prototypes from `/tmp/white-captureinput-rejected` or `/tmp/white-outcome-integration-rejected`. Do not follow the historical play instructions in `PLAN.md` or `docs/BEAT_PLAN.md`; they are route reference only.
4. Delegate independent offline work with distinct files. Integrate the results and run:
   `PYTHONPATH=tools/agent:tools python3 -m unittest discover -s tools -p 'test_*.py'`
   Every test module imports `test_00_offline` before game drivers. Do not bypass that guard or add live-endpoint settings.
5. Record exact changes, test counts, and remaining evidence gates in the scratchpad. Do not mark the reader ready from todo count or mocked tests alone.
6. Never create, cancel, or modify the separately scheduled Freebuff loop. Cancel the build loop only when every core-loop gate in `white-build-gate.md` has real evidence; leave Freebuff running.

Top-level `run.sh` returns `WHITE_LAUNCH_BLOCKED` and has no environment override. Raw `mcp_client`, typed movement/menu primitives, Kotlin UI players, direct Gradle/launcher/dev probes, and direct Java are not authorization. Do not use them during offline build work.

Trust the current adapter documentation and verification ledger, not older play prompts or memory.

---
