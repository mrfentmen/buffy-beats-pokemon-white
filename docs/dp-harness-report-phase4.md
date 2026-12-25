# DP harness report — Phase 4 FINAL (A24 gate, G1 build closeout)

> **FINAL.** A24 serial gate run is green and the rebuilt jar is published.
> Supersedes the Phase-3 build verdict for the jar only; Phase-3 history stays
> in `dp-harness-report-phase3.md`. Gate owner: A4 (build & gate). Source fixes
> by A1 (battle recipe), A2 (field decoders), A3 (driver/battery); live driving
> by A5–A8, evidence by A9, audit by A10.
> Canonical A4 report: `pokemon-diamond/.harness/agent-reports/a24-A4.md`.
> Reader-status update: `ai-plays-online-src/docs/diamond-pearl-reader-status.md`
> ("2026-12-20 — Phase 4 (A24) build/gate closeout").

Bottom line: A4 folded the Phase-3 broken typed-`attack` fix plus field-decoder
and driver/battery work into a rebuilt uber jar and published it. All **16**
authoritative serial gates exited 0 with clean JUnit counts; the only skips are
18 pre-existing HeartGold-ROM-gated world tests, never counted as passes. Jar
build == shipped byte-identical at **109535073 B / SHA-256 `7dcef995…e3d6d`**.
A4 did no live driving — the new jar is handed to A5–A8 for G2/G3.

## 1. Gates (serial, `--no-daemon`, `--offline`, real Rev 5 ROMs)

Authoritative runner: `pokemon-diamond/.harness/a24_gates.sh`.
Log: `pokemon-diamond/.harness/logs/a24-gates.log` (exit code per command, JUnit
XML parsed after every Gradle run, skips printed explicitly and never counted).
Commands from `pokemon-white/tools/app/ai-plays-online-src` unless noted, with
`JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home` and
`DIAMOND_ROM` / `PEARL_ROM` = Rev 5 files in `pokemon-diamond/rom/`.
Non-Gradle checks run from `/Users/test/Desktop/pokemon-diamond`.

The combined full `jvmTest` run is **skipped by design** (known executor OOM in
Phase 2/3); broader coverage is assembled from per-package splits.

| # | Gate | Verdict | Evidence (exit → JUnit counts) |
|---|------|---------|-------------------------------|
| 1 | App `./gradlew compileKotlin` | **GREEN** | exit 0, BUILD SUCCESSFUL (compile only, no XML) |
| 2 | Client `:pokemon-client:pokemon-client:compileKotlinJvm` | **GREEN** | exit 0, BUILD SUCCESSFUL (compile only, no XML) |
| 3a | Focused split `games.diamond.*` | **GREEN** | exit 0; **9 suites, 90 tests, 0 skipped, 0 failures, 0 errors** |
| 3b | Focused split `games.pearl.*` | **GREEN** | exit 0; **9 suites, 54 tests, 0 skipped, 0 failures, 0 errors** |
| 3c | Focused split `gen4.*` | **GREEN** | exit 0; **5 suites, 13 tests, 0 skipped, 0 failures, 0 errors** |
| 4a | Broader split `actions.*` | **GREEN** | exit 0; **39 suites, 390 tests, 18 skipped, 0 failures, 0 errors** |
| 4b | Broader split `state.*` | **GREEN** | exit 0; **3 suites, 9 tests, 0 skipped, 0 failures, 0 errors** |
| 4c | Broader split `world.*` | **GREEN** | exit 0; **10 suites, 90 tests, 0 skipped, 0 failures, 0 errors** |
| 4d | Broader split `runtime.*` | **GREEN** | exit 0; **10 suites, 48 tests, 0 skipped, 0 failures, 0 errors** |
| 4e | Broader split `data.*` | **GREEN** | exit 0; **4 suites, 10 tests, 0 skipped, 0 failures, 0 errors** |
| 4f | Broader split `view.*` | **GREEN** | exit 0; **11 suites, 47 tests, 0 skipped, 0 failures, 0 errors** |
| 4g | Root `RamMemoryTest` | **GREEN** | exit 0; **1 suite, 5 tests, 0 skipped, 0 failures, 0 errors** |
| 5a | `python3 tools/plan/extract_data.py` | **GREEN** | exit 0 (deterministic rewrite of plan data files) |
| 5b | `python3 tools/plan/check_plan.py --json` | **GREEN** | exit 0 (JSON checks ok) |
| 5c | `python3 tools/plan/check_sources.py` | **GREEN** | exit 0 — `OK - all ROM checks pass` |
| 5d | `python3 -m unittest discover -s tools/agent/tests -v` | **GREEN** | exit 0 — `Ran 72 tests in 0.025s`, `OK` |

Split totals: **101 suites, 756 tests, 18 skipped, 0 failures, 0 errors** —
i.e. **738 tests executed** (18 skips excluded). Diamond/Pearl/gen4 splits are
0-skip with their ROMs set; broader splits total 599 tests / 18 skipped.

Skips enumerated (all 18 in row 4a, none counted as passes): pre-existing
HeartGold (USA) world-decoder tests aborted because `POKEMON_ROM` is unset —
`BikeRideTest` (3), `IcePathPuzzleHintTest` (4), `StrengthWayProofTest` (11).
Every `XMLSKIP` line is in the log; no Diamond/Pearl/gen4 test was skipped.

## 2. Jar

- Pre-build shipped jar re-verified: SHA-256
  `751df3611824d684c1c9e766bb71c6a09b4e44ade59ab13d76063bffb09295a7` =
  Phase-3 jar (109533862 B). OK to proceed.
- Backup written **before** overwrite:
  `ai-plays-online-screen-mcp.jar.bak-phase4-20261220-110304`
  (109533862 B, SHA-256 `751df361…b09295a7`) next to the shipped jar.
- Build: `./gradlew packageUberJarForCurrentOS -Puniversal --offline --no-daemon --console=plain`
  from `pokemon-white/tools/app/ai-plays-online-src`, exit 0, `BUILD SUCCESSFUL in 25s`
  (`a24-jar-build.log`). Output: `build/compose/jars/AI Plays Online-macos-arm64-1.0.1.jar`.
- Published: copied build output to
  `pokemon-white/tools/app/ai-plays-online-screen-mcp.jar`.
  Build = shipped, byte-identical (`cmp`): **109535073 B, SHA-256
  `7dcef995f4fa17beb7a5111fd813f6120cddd7f20ce6ac65ebd0d96ce69e3d6d`**.
- Marker: `.harness/a24-gates/G1-GREEN` contains `PASS sha256=7dcef995…e3d6d`.

## 3. What changed vs Phase 3

- **A1 — typed `attack` fix (Kotlin recipe).** Phase 3 shipped jar left typed
  `attack` broken: from a cursor-hidden `battle_command`,
  `{"type":"attack","move":"move:10"}` returned
  `UNEXPECTED_SCREEN: Expected the move list, but the screen is battle_command`.
  Root cause: `Navigator.confirm` returned on the cursor-alone change
  (`At(0) → Hidden`), `settle()` accepted the still-drawn command menu, and
  `attack()` read that transient instead of waiting for the real `MoveSelect`.
  Fix adds `Navigator.settleUntil(want, maxFrames)` and uses it in
  `BattleRecipes.attack` to wait for the move panel / turn by screen shape.
  Proven red-before / green-after by a named fixture; A1 gates green.
- **A2 — field decoder fixes.** Summary-forget labels now use party move names
  instead of bare `MOVE_<id>` (`DiamondStartMenu.kt`; Pearl delegates); hidden-item
  bogus positive event flag removed (`Gen4WorldSource.kt`, flag `null` when base
  unknown). Diamond 90 / Pearl 54 / gen4 13, 0 skipped. Remaining decoder gaps
  (PC heal, shop buy, withdraw, gym puzzles, signposts, true hidden-item base,
  vs_seeker item 443) stay fail-closed and were not owned this phase.
- **A3 — driver/battery ops.** `typed_attack_with_fallback` (typed `attack`
  first; guarded down/up + `choose(option:fight)` + `choose(move:<id>)` only on
  refusal), fail-closed typed helpers, and an offline one-instance live battery
  `tools/agent/dp_live_battery.py` with guard rails against shared ports/paths.
  72 unittest OK; battery `--self-test` is mock-only (`PASS=1 FAIL=0 SKIP=13`).
  No live battery run by A4 — A5/A6 own live instances after this jar.

## 4. Scope / non-goals for A4

No live driving, emulator start, or port binding. Ports :6060 (pid 48412, old
jar), :4040, :3335 left untouched. A running instance keeps the old jar in
memory until restart; A4 only publishes the jar. No Kotlin/tools source edited
by A4; fixes go back to A1/A2/A3. No RAM/save edits, cheats, or fabricated state.

## 5. Skips / risks

- Skipped: combined full `jvmTest` (executor OOM in Phase 2/3; split pattern
  used instead); all live driving / emulator / battery-live work (A5–A8).
- Skips counted as passes: none. The 18 HGSS skips are excluded from totals.
- Risk: live behavior of the new jar is not verified by A4 — it is handed to
  A5–A8 for G2/G3. A1's untested doubles move→target slide and a >2 s slide
  ceiling remain residual risks reported by A1. A2's hidden-item flags are now
  `null` (no false positive). The live typed-`attack` fix is fixture-proven only
  until A5/A6 re-drive it on the new jar.

## 6. Evidence paths

- Gate runner + log: `pokemon-diamond/.harness/a24_gates.sh`,
  `pokemon-diamond/.harness/logs/a24-gates.log`.
- Jar build log: `pokemon-diamond/.harness/logs/a24-jar-build.log`.
- Marker: `pokemon-diamond/.harness/a24-gates/G1-GREEN`.
- Canonical A4 report (exact commands/exits/counts/hash/backup):
  `pokemon-diamond/.harness/agent-reports/a24-A4.md`.
- Source-change reports: `a24-A1.md`, `a24-A2.md`, `a24-A3.md` (same dir).
- JUnit XML: `pokemon-white/tools/app/ai-plays-online-src/client/pokemon-client/pokemon-client/build/test-results/jvmTest/` (per split; the runner clears it before each run).
