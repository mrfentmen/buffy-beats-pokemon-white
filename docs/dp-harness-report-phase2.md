# DP harness report — Phase 2 FINAL (A16 Phase B)

> **FINAL.** A16 Phase B at code freeze (lead fixes in: starter direction
> hook + DP overrides, `fnMapTransitionTasks` restore chain, probe trigger
> settle, pocket-id rename, BDHC heights). Supersedes the Phase A
> PREP-DRAFT of the same file. Agent reports: A11–A15 in
> `pokemon-diamond/.harness/agent-reports/`, A16 Phase B section in
> `A16.md`. Reader-status summary:
> `ai-plays-online-src/docs/diamond-pearl-reader-status.md`
> ("2026-12-20 — Phase 2 final (A16)").
>
> **Phase 3 supersession (A22, 2026-12-20):** gate rows 11/12 below are
> updated to GREEN from the Phase-3 live run (typed `attack` caveat in
> row 12). Full Phase-3 record: `dp-harness-report-phase3.md`.
>
> Audit caveat carried forward (S-audit-a13a14): A13 battle decoders and
> A14 starter decoder are **fixture-only** (asm/ROM-byte proven, no live
> transcript); A13's settled outdoor position is (116,886) not (116,885);
> touch-POINTER mechanism rests on code + `cursor=Hidden` probe screens,
> while the touch `choose` acts themselves are transcript-proven.

## 1. Gate table (all runs from app-src root, `JAVA_HOME=openjdk@21`, `--offline`, real Rev 5 ROMs in `pokemon-diamond/rom/`)

Logs: `pokemon-diamond/.harness/logs/a16b-gates.log` (per-run JUnit XML
parsed after every run), `a16b-root-split.log`, `a16b-jar.log`,
`a16b-launch*.log`, `a16b-preflight*.log`, `a16b-mcp-{diamond,pearl2}.log`,
`a16b-{options,save}-*.log`.

| # | Gate | Verdict | Evidence (exit → counts) |
|---|---|---|---|
| 1 | App `./gradlew compileKotlin --offline` | **GREEN** | exit 0, BUILD SUCCESSFUL (UP-TO-DATE at gate time; post-catalog-edit recompile exit 0, 5 tasks executed) |
| 2 | Client `:pokemon-client:pokemon-client:compileKotlinJvm --offline` | **GREEN** | exit 0, BUILD SUCCESSFUL (UP-TO-DATE at gate time; jar build later executed 7 tasks) |
| 3 | Focused DP combined `diamond.* + pearl.*` | **RED-OOM (run shape)** | exit 1, BUILD FAILED 4s; executor `OutOfMemoryError … Java heap space`; XML incomplete: 15 suites, 102 tests, 1 skipped (transient PearlRomTest version-table), 0 failures. Pearl start-menu/starter suites never reported in this shape |
| 3a | Focused DP split Diamond | **GREEN** | exit 0; XML **9 suites, 71 tests, 0 skipped, 0 failures, 0 errors** (incl. `DiamondStarterRomTest` 1/0 — Phase A name-case failure resolved at freeze) |
| 3b | Focused DP split Pearl | **GREEN** | exit 0; XML **9 suites, 40 tests, 0 skipped, 0 failures, 0 errors**. DP ROM suites 0 skipped in splits ✓ |
| 4 | `gen4.*` split (BDHC etc.) | **GREEN** | exit 0; XML **5 suites, 13 tests, 0 skipped, 0 failures** |
| 5 | Broader `jvmTest` full | **RED-OOM (run shape)** | exit 1; executor OOM; XML incomplete: 142 suites, 1022 tests, 163 skipped, 0 failures — not a complete broader result, not counted |
| 5a | Broader split fallback (all exit 0) | **GREEN (split evidence)** | HGSS **503 tests / 144 skipped**; Platinum **28 / 9 skipped**; actions+state+world+runtime+data+view **593 / 18 skipped**; root `RamMemoryTest` **5 / 0 skipped** (separate run, exit 0). Split total with rows 3a/3b/4: **1253 tests, 171 skipped, 0 failures, 0 errors, 181 suites**. Every skip is HGSS/Platinum ROM-gated (`POKEMON_ROM`/`PLATINUM_ROM` unset); no skip counted as pass |
| 6 | Jar rebuild + backup + copy | **GREEN** | Backup first: `ai-plays-online-screen-mcp.jar.bak-phase2-20261220-022607` (109118515 B, SHA-256 `35881436…ed42` = old shipped). `./gradlew packageUberJarForCurrentOS -Puniversal --offline` exit 0, BUILD SUCCESSFUL 19s. Copied to `pokemon-white/tools/app/ai-plays-online-screen-mcp.jar`. Build = shipped: **109235758 B, SHA-256 `e0472ef5002a933a66832d75abff950edc01c1e7e85b8ccdebeac1f47db17c07`** (both quoted from `shasum -a 256`). Caveat: GameCatalog wording edit (row 10) landed after this build — string-only, compile-verified, **not in shipped jar** |
| 7 | Live launch + preflight | **GREEN** | `tools/launch_dp.sh` exit 0 (×2 launches; Diamond pid 38853/39194 :3030, Pearl 38855/39196 :4040). `python3 tools/agent/dp_dual_preflight.py` exit 0 ×2: `PREFLIGHT OK: diamond, pearl live, saves isolated, identities distinct` (tools `[act, get_state, lookup, screenshot]` both) |
| 8 | Live MCP intro → overworld (both ROMs) | **GREEN** | Diamond drive exit 0 → `RESULT reached=overworld Twinleaf Town (Twinleaf Rival House 2F) x=4 y=6`. Pearl attempt 1 on default dir: stuck `intro:loading` ×300 driver iterations, exit 1 (honest fail, skipped options/save); retry on fresh dir `.harness/a16b-data-pearl` exit 0 → same overworld. **0 occurrences of `unknown` in either successful drive log** (restore-chain decode in rebuilt jar). Naming `enter_text Ash/Barry`, gender/help `choose`, touch YES `choose(option:yes)` all in transcripts |
| 9 | Live `set_options` + `save_game` via MCP overworld (both ROMs) | **GREEN** | `dp_bot.py options` exit 0 both: `detail "text speed fast, battle scene off, battle style set"`, `OPTIONS_VERIFIED {text_speed, battle_scene, battle_style: True}`. `dp_bot.py save` exit 0 both: `detail "saved"` (+ evidence `.dsv` backups `evidence/20261220-022850-…Diamond….dsv`, `…-023338-…Pearl….dsv`). Persistence checked by A16: each instance `.dsv` (524410 B) contains u16 **`0x00C2` at 0x40060**, count 1. A12's probe-level reload proof (boot from `.sav` only, options already FAST/off/SET) stands as the restart evidence |
| 10 | Catalog + reader-status updates | **GREEN*** | `GameCatalog.kt` Diamond/Pearl `tested` rewritten (accurate wording below; `replaceAll` both profiles) + app `compileKotlin` exit 0 after edit. `diamond-pearl-reader-status.md` top paragraph + Phase 2 section updated. *Wording **not in shipped jar** (row 6 caveat) — lead decision: rebuild again or accept string-only lag |
| 11 | Live starter (`choose_starter`) | **GREEN (Phase 3, A22)** | Fresh jar `751df361…` (`a22-diamond2-starter390.log`): `STARTER_TEXT await=text_printing stage=looking` → `STARTER {"ok": true, "detail": "took CHIMCHAR"}` → `STARTER_TEAM [('CHIMCHAR', 5, '20/20')]` (`mon:b5312201.8209800c`, Scratch 35/35, Leer 30/30, exp 135). Pearl parallel leg identical shape (`a22-pearl-09-starter390.log`, `mon:b165115a.e8995191`). Path: `dp_bot go "Lake Verity"` (Twinleaf (110,867) pin → built-in detour `go_to map:413`, Barry OnFrame sets gate var `0x4070=2`, hedge inert; transient `0x21dae14` at (105,877) self-resolved on wait/re-read). Supersedes the Phase-2 RED evidence in git history of this file |
| 12 | Live battle | **GREEN (Phase 3, A22)** | Both ROMs: forced Starly battle won to overworld. Battler move strings captured live, e.g. `move:10 Scratch (NORMAL, physical, power 40, accuracy 100%) 35/35` (`a22-diamond2-battle-state2.log`; Pearl `a22-pearl-11b-battle-state-full.log`). Caveat, exact on both ROMs: typed `attack` still fails — `ATK move:10 -> BATTLE_ERR {"code": "UNEXPECTED_SCREEN", "message": "Expected the move list, but the screen is battle_command"}` (`a22-diamond2-battle-dpbot.log`, `a22-pearl-12-dpbot-battle.log`) — battle finished via typed `choose(move:*)` from the live `move_select:battle` screen (fresh-jar `moveTaskScreen` decode) after the documented cursor-show sequence (`press down`, `press up`, `choose(option:fight)`). Diamond: Starly faints turn 3, CHIMCHAR exp 151, overworld Verity Lakefront (81,845); `save_game` `"saved"`; stop/relaunch → `CONTINUE_OK True`, fingerprint identical (`a22-diamond2-save.log`, `a22-diamond2-continue.log`). Pearl: same via `choose(move:10)` turns, `"saved"`, typed continue ok then settle-overworld fingerprint identical (`a22-pearl-19-save.log`, `a22-pearl-22-continue.log`, `a22-pearl-22c-state-postcontinue.log`) |
| 13 | Clean stop, ports free | **GREEN** | First pair: `stop_dp.sh` exit 0. Retry pair: `stop_dp.sh` exit 1 refused Pearl (custom data dir — by-design check quotes cmdline lacking `pearl-data`); A16 killed its own Pearl pid 39196, removed stale `pearl.pid`. Final: `lsof` 3030 exit 1, 4040 exit 1 (none listening) |

Commands (exact, exits in table):

```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
cd /Users/test/Desktop/pokemon-white/tools/app/ai-plays-online-src
./gradlew compileKotlin --offline
./gradlew :pokemon-client:pokemon-client:compileKotlinJvm --offline
DIAMOND_ROM="…Diamond….nds" PEARL_ROM="…Pearl….nds" \
./gradlew :pokemon-client:pokemon-client:jvmTest --offline \
  --tests "dev.kotlinds.pokemonclient.games.diamond.*"   # Pearl/gen4 splits likewise
./gradlew packageUberJarForCurrentOS -Puniversal --offline --console=plain  # exit 0
cd /Users/test/Desktop/pokemon-diamond
tools/launch_dp.sh                                        # exit 0
python3 tools/agent/dp_dual_preflight.py                  # exit 0
MCP_URL=http://127.0.0.1:3030/mcp MCP_SESSION_FILE=$PWD/tools/.mcp_session.diamond \
  python3 .harness/a14_mcp_intro.py                       # Diamond exit 0; Pearl retry: fresh dir + cap-900 copy in /tmp
MCP_URL=… python3 tools/dp_bot.py options                 # exit 0 both, verified fast/off/set
MCP_URL=… python3 tools/dp_bot.py save                    # exit 0 both, "saved"
tools/stop_dp.sh                                          # exit 0 first pair; refused custom Pearl dir on retry (see row 13)
```

## 2. What Phase 2 closed (per A11–A15 + lead freeze fixes)

- **Start menu / Bag / PartyGrid / Options decoders** (A11): `ListMenu(START_MENU)`
  (asm-proven entry ids, simple-menu cursor cross-check), field `Screen.Bag`
  (overlay 75, common pocket ids, LEFT/RIGHT pocket switching — no tabs/pages
  in DP), field `PartyGrid(FIELD)` (overlay-app proc state 1, real cursor
  byte +0xB25, per-mode movement tables), Options `ListMenu(OTHER)`
  (overlay 60, `setting:*` ids, 7 rows). Live bench-proven at bedroom on both
  ROMs (A11 §8; bag empty, options values live). Save is **not** an app mode —
  entry 4 queues field script `0x7D5` (A11 §1).
- **Pocket-id rename** (A12 + lead): DP bag pockets now common lowercase ids
  (`items, key_items, tms_hms, mail, medicine, berries, balls, battle_items`)
  in `state.bag` live dumps.
- **`set_options` live** (A12 recipe override: exit row confirmed with A, no
  LEFT→CONFIRM in DP; readback via save `0x00C2`) — re-proven over MCP in
  Phase B (row 9).
- **`save_game` live** (A12: script-YesNo decode refinement + wait-without-press
  DP procedure) — re-proven over MCP in Phase B (row 9); A12 reload-from-`.sav`
  proof stands.
- **Starter-choice decoder** (A14): `Screen.StarterChoice` overlay 64,
  species 387/390/393, clamped LEFT/RIGHT machine; lead direction hook +
  DP overrides in at freeze. Fixture/ROM-proven; live drive blocked (row 11).
- **Naming + touch intro** (A14): `enter_text` Ash/Barry live over MCP both
  ROMs (old jar, S-audit proven); touch `choose` acts live; POINTER mechanism
  code-proven (`LibretroConsole` port-0). Re-driven in Phase B drives (row 8).
- **Transient Unknown solved**: restore-overworld task chain
  (`0x0204B0A0` et al.) decoded as `Animation(TRANSITION)`; lead put the set
  in `fnMapTransitionTasks` (`DiamondVersion.kt:165`). Probe unknowns=0
  (A14), MCP drives 0 `unknown` (Phase B).
- **BDHC heights** (A15): DP triangle-plate layout decoded in `Gen4LandData`;
  `gen4.*` split green (row 4). Residual: 10/578 members null, 4 zero-normal
  partial, strip/access trailing formula unresolved (not guessed).
- **Battle screens** (A13): real `Cursor.At` for command/move/target/battle
  bag/party, two-option prompts configs 13–17, level-up panel, evolution —
  asm-proven offsets (audit spot-checked), **fixture-only**.
- **`vs_seeker`** (A15 Phase B): no library action; `dp_bot.py` maps to
  `use_key_item{item:443}` (`ITEM_VS__SEEKER=443`), fail-closed `RuntimeError`
  otherwise. Positive path offline-proven only (no save with the item exists).

## 3. Still fail-closed / unproven (typed, never guessed)

- `partyRead = false` (`DiamondGame.kt:45`, `PearlGame.kt:45`) → field moves
  `NotSupported`. Blockers: mon context menu (party proc state 2, ListMenu
  app+0x6FC, values = callback fns from `UNK_020F9CAC` — mapping to
  `option:summary/switch/item/give/take/fieldmove:*` undone), bag action menu
  (ov75 proc state 4), party USE_ITEM/TEACH modes (5/9/0x10) undecoded.
  `use_item`/`teach` execution stops at the bag action menu even with items.
- Live starter + live battle (rows 11–12): Twinleaf (110,867) guitarist
  trigger refires by design (gate var never cleared by its own script —
  S-github-decomp §1; Platinum `scripts.s` evidence, Diamond scripts are
  binary). Needs pathfinding/scene handling, not more presses.
  Also A13 residuals: evolution nested-summary `MoveSelect(FORGET_SUMMARY)`
  stays `Unknown` (missing version constant), move-invalid mask uses PP>0
  only, trapped-mon party check not applied, battle-bag page-turn rule
  copied from HGSS (DP tick link handling verified, branch not re-read).
- Signposts → `Animation(CUTSCENE)` (`fnScrSignpostPrinting/Input = 0L`):
  no provable named DP native; candidate `sub_0203A94C`/cmd 0x003A unproven.
- `hiddenItemFlagBase = -1`: 0 decomp hits, unprovable locally.
- Safari/Pal Park battle menus `Unknown` (out of scope), trainer-card/
  pokedex/mail viewer apps behind start-menu entries `Unknown`, party modes
  outside {0,2,3,0x11,0x12} fail-closed.
- Title CONTINUE screen is not decoded as a menu (A12 risk note; reload
  drives used probe stuck-tap fallback).

## 4. Agent B interface (verified at Phase B freeze)

Per instance (`MCP_URL=http://127.0.0.1:3030|4040/mcp`, own
`MCP_SESSION_FILE`, own data dir — never cross):

- Launch/stop: `pokemon-diamond/tools/launch_dp.sh` / `stop_dp.sh [diamond|pearl]`
  (custom `*_DATA_DIR` launches are refused by `stop_dp.sh` by design — kill
  own pid + remove pidfile, or use default dirs). Preflight:
  `python3 tools/agent/dp_dual_preflight.py [--games diamond,pearl]`.
- Tools: `get_state`, `act`, `lookup`, `screenshot`.
- Screens live over MCP (rebuilt jar `e0472ef5…`): intro (movie/title/Rowan),
  keyboard naming (`enter_text`), YesNo/multichoice/other-menu `choose`
  (incl. touch-only entries), dialogue/`advance_dialogue`, press-to-continue,
  field Dialogue (TV), `animation:transition` (0 Unknown on intro drives),
  **overworld**, and at overworld: start menu via X → `option:bag/options/save`
  (bag screen with LEFT/RIGHT pocket cycling via `press`, options
  `ListMenu(OTHER)` with `setting:*` ids).
- Actions live: `continue_game`, `press`, `touch`, `wait`, `drag`,
  `advance_dialogue`, `choose`, `enter_text`, `set_options`
  (`{text_speed: fast, battle_scene: off, battle_style: set}` verified +
  persisted `0x00C2`), `save_game` ("saved", own `.dsv`/`.sav`).
  `dp_bot.py` helpers: `state`, `settle`, `options`, `save`, `go`, `battle`,
  `vs-seeker` (fail-closed `RuntimeError` until `use_key_item{item:443}` or a
  seeker action is exposed — `vs_seeker` is not a library action name).
- Typed refusals to expect: `fly`/`use_field_move` `NOT_SUPPORTED_BY_GAME`
  ("party menu isn't decoded" — accurate text is now "context menu not
  decoded"; `partyRead=false`), `open_menu(option:pokemon)` `NotOnScreen`
  pre-starter (mask-hidden), battle/starter actions unavailable until a
  party exists and the Twinleaf trigger is passable.

## 5. Skipped / risks

Skipped: MCP `go_to Lake Verity`/starter/battle attempts (no party; brief
routes starter through A14 probe result — row 11); combined-shape test runs
executor-OOM (split evidence used, per A12 precedent); jar rebuild after the
catalog wording edit (flagged rows 6/10 for lead). Risks: gate compiles were
UP-TO-DATE (mitigated by jar/catalog recompiles executing tasks); Pearl
default-dir intro stall (`intro:loading` ×300) recurs for agents reusing
`pearl-data` — use a fresh data dir per new-game drive; shared build dir +
concurrent probes can still clobber results/daemon (starter10's
"daemon stopped" death was external, exact line quoted row 11).
