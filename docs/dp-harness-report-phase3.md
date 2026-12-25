# DP harness report — Phase 3 FINAL (A22 final gate)

> **FINAL.** A22 at code freeze (jar `751df361…`, see §2). Supersedes the
> Phase-2 gate verdicts for rows 11/12 only; Phase-2 history stays in
> `dp-harness-report-phase2.md` (rows 11/12 updated there to GREEN citing
> this run). Agent reports: A17–A21 in
> `pokemon-diamond/.harness/agent-reports/`, A22 in `A22.md` (same dir).
> Reader-status summary:
> `ai-plays-online-src/docs/diamond-pearl-reader-status.md`
> ("2026-12-20 — Phase 3 final (A22)").

Bottom line: on fresh data dirs with the rebuilt jar, both ROMs were driven
over MCP `intro → set_options → Lake Verity → choose_starter Chimchar →
forced Starly battle → overworld → save_game → stop → relaunch →
continue_game` with the saved team fingerprint identical after restart.
One typed action remains broken and is reported, not hidden: `attack`
(`Expected the move list…`, §4). Battles were finished with typed
`choose(move:*)` from the live `move_select:battle` screen.

## 1. Gates (serial, `--no-daemon`, `--offline`, real Rev 5 ROMs)

Log: `pokemon-diamond/.harness/logs/a22-gates.log` (JUnit XML parsed after
every run; runner `.harness/a22_gates.sh`). Commands from
`pokemon-white/tools/app/ai-plays-online-src`,
`JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home`,
`DIAMOND_ROM`/`PEARL_ROM` = Rev 5 files in `pokemon-diamond/rom/`.

| # | Gate | Verdict | Evidence (exit → XML counts) |
|---|---|---|---|
| 1 | App `./gradlew compileKotlin` | **GREEN** | exit 0, BUILD SUCCESSFUL |
| 2 | Client `:pokemon-client:pokemon-client:compileKotlinJvm` | **GREEN** | exit 0, BUILD SUCCESSFUL |
| 3a | Focused split Diamond `games.diamond.*` | **GREEN** | exit 0; **9 suites, 89 tests, 0 skipped, 0 failures, 0 errors** |
| 3b | Focused split Pearl `games.pearl.*` | **GREEN** | exit 0; **9 suites, 53 tests, 0 skipped, 0 failures, 0 errors** |
| 4 | `gen4.*` split | **GREEN** | exit 0; **5 suites, 13 tests, 0 skipped, 0 failures** |
| 5 | Broader `jvmTest` full | **RED-OOM (run shape)** | exit 1; executor `OutOfMemoryError … Java heap space`; XML incomplete: 142 suites, 1047 tests, 163 skipped, 0 failures — not counted |
| 5a | Broader splits (all exit 0) | **GREEN (split evidence)** | HGSS **503 / 144 skipped**; Platinum **28 / 9**; actions+state+world+runtime+data+view **593 / 18**; root `RamMemoryTest` **5 / 0**. Split total with 3a/3b/4: **1284 tests, 171 skipped, 0 failures, 0 errors, 181 suites**. Every skip HGSS/Platinum ROM-gated; no skip counted as pass |
| 6 | Jar rebuild + backup + copy | **GREEN** | §2 |
| 7 | Live launch + preflight | **GREEN** | `launch_dp.sh` exit 0 (Diamond pid 48158 :3030, Pearl 48159 :4040, a22 dirs); `dp_dual_preflight.py` exit 0: `PREFLIGHT OK: diamond, pearl live, saves isolated, identities distinct` (`a22-launch.log`, `a22-preflight.log`) |
| 8 | Live starter `choose_starter` species:390 (both ROMs) | **GREEN** | Diamond `a22-diamond2-starter390.log`: `STARTER_TEXT await=text_printing stage=looking` → `{"ok": true, "detail": "took CHIMCHAR"}` → `STARTER_TEAM [('CHIMCHAR', 5, '20/20')]`, `mon:b5312201.8209800c`, Scratch/Leer, exp 135. Pearl `a22-pearl-09-starter390.log`: identical shape, `mon:b165115a.e8995191` |
| 9 | Live battle → overworld (both ROMs) | **GREEN with typed-`attack` caveat** | Battler strings live: `move:10 Scratch (NORMAL, physical, power 40, accuracy 100%) 35/35` (`a22-diamond2-battle-state2.log`, `a22-pearl-11b-battle-state-full.log`). Typed `attack` fails both ROMs (exact §4). Finish path both ROMs: cursor-show (`press down`, `press up`) → `choose(option:fight)` → typed `choose(move:10)` per turn → Starly faints → overworld Verity Lakefront (81,845), exp 151 |
| 10 | `save_game` + restart typed CONTINUE (both ROMs) | **GREEN** | Diamond `saved` (`a22-diamond2-save.log`, backup `evidence/a22-diamond2-20261220-052647-…Diamond….dsv`); stop/relaunch same dir → `CONTINUE {"ok": true, "detail": "continued the saved game, at Verity Lakefront 81,845…"}`, `CONTINUE_OK True`, fingerprint identical (`mon:b5312201.8209800c` CHIMCHAR Lv5 20/20 exp 151 money 3000). Pearl: `saved` (`a22-pearl-19-save.log`); continue detail ok, immediate screen `unknown 0x2048dac`, settle → overworld with identical fingerprint (`a22-pearl-22-continue.log`, `a22-pearl-22c-state-postcontinue.log`) |
| 11 | Clean stops, ports free | **GREEN** | `stop_dp.sh diamond` exit 0 in all three Diamond stops (custom a22 dirs stop without env); final `lsof` 3030 exit 1, 4040 exit 1. Pearl stopped by its own agent (`a22-pearl-23-stop-relaunched.log`) |

Text legs note (Diamond): dialogue/script legs were driven with typed
`advance_dialogue` loops and `press(a)` bursts (`.harness/a22_burst.py`,
timestamps in `a22-diamond-burst*.log`); the Lake Verity script leg ended
at `starter_choice` on go attempt 2 (`a22-diamond2-go-lake2.log`). One
burst overshot the briefcase on the first Diamond drive and took TURTWIG
by raw A presses (`a22-diamond-burst3.log`); that leg still proved typed
battle/save/continue (TURTWIG `mon:c883926b.a7d88ccb`, `CONTINUE_OK True`)
before the disciplined Chimchar redo on a fresh dir — recorded here, not
hidden. The redo is the row-8 evidence above.

## 2. Jar

- Backup first: `ai-plays-online-screen-mcp.jar.bak-phase3-20261220-045616`
  (109531514 B, SHA-256 `e2744d66f2c9002deaa342f542df89fe8c6bb791c9452cfe8d193e78dc26b2ed` = old shipped jar).
- Build: `./gradlew packageUberJarForCurrentOS -Puniversal --offline --no-daemon --console=plain` exit 0, BUILD SUCCESSFUL 26s (`a22-jar-build.log`).
- Copied to `pokemon-white/tools/app/ai-plays-online-screen-mcp.jar`.
  Build = shipped: **109533862 B, SHA-256 `751df3611824d684c1c9e766bb71c6a09b4e44ade59ab13d76063bffb09295a7`** (both from `shasum -a 256`).
- Folds in, verified by class-string diff old→new jar: `moveTaskScreen`
  precedence in both `*PartyBagBattle` (absent in old jar), `DiamondStarterScreen`
  TEXT_PRINTING phase (absent in old jar), `Recipes.chooseStarter` text-phase-A
  (lead, compiled in the gate runs), `fnSummaryInit`/`fnSummaryMain` Version
  constants (lead/A20 spec, both Version tables), Twinleaf map-name swap
  (lead), and the updated `GameCatalog` `tested` wording (`partyRead true`,
  live starter/battle — new strings present in shipped `GameCatalog.class`).
  Client `compileKotlinJvm` was UP-TO-DATE at jar-build time because the
  gate runs (§1 rows 1–5a, same frozen tree) had just compiled those sources.

## 3. What Phase 3 closed (per A17–A21 + lead fixes)

- **Twinleaf trigger + warps (A17):** gate var `0x4070` proved; Barry-house
  detour disarms it; hedge crosses inert; `fnMapTransitionTasks` extended
  (both chains) so warp landings decode `Animation(TRANSITION)`. Live in
  every A22 `go` leg (detour + `0x21dae14` transient at (105,877), resolved
  by wait/re-read).
- **Starter live (A18 + lead):** briefcase `TEXT_PRINTING` phase decoded;
  `Recipes.chooseStarter` presses A through the text phase instead of
  burning turn taps. Live `took CHIMCHAR` both ROMs (row 8).
- **Party/bag decode (A19):** mon context menu, bag action menu,
  USE_ITEM/GIVE/TEACH grids decoded (asm + both ROMs, fixture tests);
  `partyRead = true` both games. Live item use/teach **not** driven in
  Phase 3 (no reachable item in the starter window) — recipe paths are
  fixture-proven only. Summary-forget labels remain `MOVE_<id>` (no ROM
  data in that decoder).
- **Battle residuals (A20 + lead):** evolution summary `fnSummaryInit`
  version constant, move-invalid mask from the move task, trapped-mon
  party check, DP battle-bag page-turn links — implemented + fixture
  tests. Plus lead `moveTaskScreen` precedence fix: the move list now
  decodes `move_select:battle` (awaiting input, real cursor) on the touch
  path instead of `battle/animation` — live-proven rows 9.
- **Title CONTINUE + ops (A21):** `mainMenu` decode
  (`ListMenu(MAIN_MENU)`, `option:continue`) — typed `continue_game` live
  both ROMs (row 10), no stuck-tap fallback. `stop_dp.sh` stops custom
  `*_DATA_DIR` instances from pidfile lines (used repeatedly in A22).
  `vs_seeker` unchanged: no library action; `dp_bot.py vs-seeker` maps to
  `use_key_item{item:443}` fail-closed until exposed.

## 4. Agent B interface (verified at A22 freeze, jar `751df361…`)

Per instance (`MCP_URL=http://127.0.0.1:3030|4040/mcp`, own
`MCP_SESSION_FILE`, own data dir — never cross):

- Launch/stop: `pokemon-diamond/tools/launch_dp.sh` (fresh dir per
  new-game drive) / `stop_dp.sh [diamond|pearl]` (custom dirs supported).
  Preflight: `python3 tools/agent/dp_dual_preflight.py` (set
  `DIAMOND_DATA_DIR`/`PEARL_DATA_DIR` to the a22-style dirs).
- Tools: `get_state`, `act`, `lookup`, `screenshot`.
- Screens live over MCP: intro (movie/title/Rowan, naming `enter_text`,
  touch YES via typed `choose`), dialogue/press-to-continue, field
  dialogue, `animation:transition`/`animation:cutscene` scripts,
  overworld, start menu/bag/options, **starter_choice** (incl.
  `awaiting=text_printing` text phase → `input`),
  **battle_command** (cursor hidden until first D-pad press),
  **move_select:battle** (real cursor + entries `move:<id>`),
  title main menu (`option:continue`).
- Actions live: `continue_game` (typed, both ROMs), `press`, `touch`,
  `wait`, `drag`, `advance_dialogue`, `choose`, `enter_text`,
  `go_to`/`interact` (incl. map:413 detour pattern in `dp_bot.go`),
  `set_options` fast/off/set, `save_game` ("saved"),
  **`choose_starter{s​tarter: species:390}` → "took CHIMCHAR"** (team
  verified), and typed **`choose{entry: move:<id>}`** on
  `move_select:battle`.
- **`attack` status: BROKEN (typed refusal, reproduced 4× on the fresh
  jar — Diamond leg1/leg2, Pearl, plus S-pearl-drive on the old jar):**
  from `battle_command` (cursor hidden), `{"type":"attack","move":"move:10"}`
  returns `{"code": "UNEXPECTED_SCREEN", "message": "Expected the move list,
  but the screen is battle_command"}` even though the move list decodes
  correctly once opened. Working sequence (used in A22, screenshot-free
  because the decoder reports the cursor): `press down` → `press up`
  (cursor shows on FIGHT) → `choose(option:fight)` → `choose(move:<id>)`.
  Do not rely on `dp_bot.py battle`'s `attack` until the lead fixes the
  recipe's cursor-hidden fight-open. **Touch fallback: not needed** in
  any A22 leg (no touch coordinates were used; `touch` remains listed in
  `state.actions` for touch-only menus).
- Typed refusals / transients to expect: `go_to` INTERRUPTED on script
  triggers (retry/settle; Twinleaf pin → detour map:413 once);
  momentary `unknown` field tasks `0x21dae14` (RivalThud end),
  `0x204aea8` (post-starter), `0x204653c` (post-battle), `0x2048dac`
  (post-continue landing) — each self-resolves to overworld/battle on
  wait/re-read, never press blind through them more than the documented
  burst; `fly`/`use_field_move` badge/knower refusals untouched.

## 5. Still fail-closed / residuals

- `attack` recipe (above) — first bug for the lead; the decoder side
  (`moveTaskScreen`) is proven live, the recipe's fight-open from a
  hidden cursor is not.
- Live `use_item` / `teach` / field-move effects: fixture+ROM proven
  (A19), not live-driven (no item reachable in the starter window).
  Earliest live field move remains B tier-0 (Rock Smash after Coal).
- Battle paths beyond the forced battle (bag/switch/prompts configs
  13–17, level-up, evolution, move-learn forget) fixture-only; the
  forced Starly battle exercised command/move only, and the script
  restored HP/PP after it.
- Unknown transients listed in §4 (`0x21dae14` et al.) still surface
  once per relevant leg; typed, self-resolving, undecoded.
- Signposts `Animation(CUTSCENE)` (A21: `sub_0203A94C` candidate
  unproven); `hiddenItemFlagBase = -1`; safari/Pal Park Unknown;
  viewer apps Unknown; summary-forget labels `MOVE_<id>`.
- Combined-shape test runs still executor-OOM (row 5); split evidence
  is the standing pattern. Skipped tests are never counted as passes.

Commands (exact, exits in §1/§2): gate script
`pokemon-diamond/.harness/a22_gates.sh` → `a22-gates.log`; jar per §2;
live legs `a22-launch.log`, `a22-preflight.log`, `a22-diamond-intro.log`,
`a22-diamond-options.log`, `a22-diamond-go-lake*.log`,
`a22-diamond2-{intro,options,go-lake2,starter390,battle-*,save,continue}.log`,
`a22-pearl-01…23*.log` — all under `pokemon-diamond/.harness/logs/`.
