# Diamond / Pearl harness — final verification report (A10)

Date: 2026-12-20. Role: A10, verification gate & report (FINAL), for the
integrated A1–A9 Diamond/Pearl typed-reader work.

This report covers the whole harness chain: the library readers in
`pokemon-white/tools/app/ai-plays-online-src/client/pokemon-client`, the app
(MCP server, catalog, launcher jar) in
`pokemon-white/tools/app/ai-plays-online-src`, and the dual-instance driver
side in `pokemon-diamond/tools/`. Agent reports A1–A9 are in
`pokemon-diamond/.harness/agent-reports/`; the reader status note updated
alongside this report is
`ai-plays-online-src/docs/diamond-pearl-reader-status.md`; the A10 gate
report mirrors this file at
`pokemon-diamond/.harness/agent-reports/A10.md`.

Rules followed (app `CONTRIBUTING.md`, library `CONTRIBUTING.md`): same
contract for every game, actions never press blindly (screen check, cursor
re-read, at most 3 corrections, typed errors), no RAM writes, ids never from
displayed text, and skipped ROM tests never counted as passes.

**Headline verdict:** everything that was claimed for A1–A9 and re-run here
passes — offline compiles, the focused DP test suites with both ROMs, the
broader client suite, the new-game boot probe to the first Twinleaf
overworld on both ROMs, jar freshness, and a live dual-instance MCP smoke at
the intro screen. What is *not* verified live is gameplay through MCP beyond
the intro (go_to / interact / battle / save_game), because the field menu
screens and battle cursors are still fail-closed by design. The game is
therefore **not yet playable end-to-end through MCP**, and this report says
exactly where the typed refusals are.

## 1. Verified — command and result

All Gradle runs used
`JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home`
and `--offline`. ROM paths:
`DIAMOND_ROM=/Users/test/Desktop/pokemon-diamond/rom/Pokemon - Diamond Version (USA) (Rev 5).nds`,
`PEARL_ROM=/Users/test/Desktop/pokemon-diamond/rom/Pokemon - Pearl Version (USA) (Rev 5).nds`
(game codes ADAE / APAE, USA Rev 5).

### 1.1 Offline compiles — PASS (exit 0, exit 0)

| Command (working dir) | Result |
| --- | --- |
| `./gradlew compileKotlin --offline` (app src root) | `APP_COMPILE_EXIT=0`, `BUILD SUCCESSFUL` |
| `./gradlew :pokemon-client:compileKotlinJvm --offline` (`client/pokemon-client`) | `CLIENT_COMPILE_EXIT=0`, `BUILD SUCCESSFUL` |

### 1.2 Focused DP ROM tests — PASS (68 tests, 0 skipped)

Command (client dir, both ROM env vars set):

```bash
./gradlew :pokemon-client:jvmTest --offline \
  --tests "dev.kotlinds.pokemonclient.games.diamond.*" \
  --tests "dev.kotlinds.pokemonclient.games.pearl.*"
# FOCUSED_EXIT=0, BUILD SUCCESSFUL
```

JUnit XML (`pokemon-client/build/test-results/jvmTest`), parsed exactly and
saved to `pokemon-diamond/.harness/logs/a10-focused-junit.txt`:

| Suite | tests | skipped | failures | errors |
| --- | ---: | ---: | ---: | ---: |
| DiamondRomTest | 4 | 0 | 0 | 0 |
| PearlRomTest | 4 | 0 | 0 | 0 |
| DiamondFieldRomTest | 5 | 0 | 0 | 0 |
| PearlFieldRomTest | 4 | 0 | 0 | 0 |
| DiamondFieldTest | 6 | 0 | 0 | 0 |
| PearlFieldTest | 3 | 0 | 0 | 0 |
| DiamondIntroScreensTest | 10 | 0 | 0 | 0 |
| PearlIntroScreensTest | 2 | 0 | 0 | 0 |
| DiamondPartyBagBattleTest | 7 | 0 | 0 | 0 |
| PearlPartyBagBattleTest | 7 | 0 | 0 | 0 |
| DiamondRecipesTest | 13 | 0 | 0 | 0 |
| PearlRecipesTest | 3 | 0 | 0 | 0 |
| **Total** | **68** | **0** | **0** | **0** |

No Diamond/Pearl ROM test skipped, so there is no RED skip flag. DiamondRomTest
and PearlRomTest at 4/4 grew from the earlier 3/3 by the A2 version-bytes test;
all 68 were executed, none counted from a skip.

### 1.3 Broader client suite — PASS (exit 0), skips are non-DP only

Command (client dir, `DIAMOND_ROM` + `PEARL_ROM` set, no other ROM env):

```bash
./gradlew :pokemon-client:jvmTest --offline
# BROAD_EXIT=0, BUILD SUCCESSFUL
```

JUnit XML totals, parsed exactly and saved to
`pokemon-diamond/.harness/logs/a10-broad-junit.txt`:

- **174 suites, 1207 tests, 171 skipped, 0 failures, 0 errors.**
- The 12 DP suites inside that run are again 68 tests with **0 skipped**
  (DiamondRomTest 4/4, PearlRomTest 4/4).
- All 171 skips are in HGSS/Platinum ROM-gated suites (`POKEMON_ROM` /
  `PLATINUM_ROM` were not set); they are reported as skips, not passes, and
  they do not touch the DP claim.

### 1.4 Boot probe (`--new-game`) — reaches overworld on both ROMs, unknowns=1

Diamond was re-run by A10 into a fresh isolated data dir; Pearl reuses the
lead's log of the identical drive. Both reach the first overworld with
**exactly one transient Unknown — unknowns=1, not 0**.

Diamond (A10 rerun, log `.harness/logs/a10-probe-diamond.log`, exit 1 solely
because the probe exits 1 on any Unknown):

```bash
./gradlew devRun --offline \
  -PdevMain=me.nathanfallet.aiplayspokemon.dev.TypedBootProbeKt \
  -PdevArgs="/Users/test/Desktop/pokemon-diamond/rom/Pokemon - Diamond Version (USA) (Rev 5).nds|60000|desmume|--new-game|--data=/Users/test/Desktop/pokemon-diamond/.harness/probe-data-diamond-a10"
# PROBE_DIAMOND_EXIT=1
# UNKNOWN #1 at frame 46009: field task 0x204b0a0 (start menu, scene...)
# RESULT reached=overworld field=415(Twinleaf Town (Twinleaf Rival House 2F)) x=4 y=6 unknowns=1 decisions=37 frames=48151
# RESULT reached=true unknowns=1 decisions=37 stopped=null
# kinds: Intro -> Dialogue -> ListMenu -> PressToContinue -> YesNo -> Keyboard -> Unknown -> Overworld
```

Inside that run: `Keyboard(purpose=player …)` then `act enter_text("Ash") ->
done`, and `Keyboard(purpose=rival …)` then `act enter_text("Barry") -> done`
— naming is decoded and driven on the real ROM at library level.

Pearl (lead log `.harness/logs/probe-pearl.log`, same drive, exit 1):

```
UNKNOWN #1 at frame 46008: field task 0x204b0a0 (start menu, scene...)
RESULT reached=overworld field=415(Twinleaf Town (Twinleaf Rival House 2F)) x=4 y=6 unknowns=1 decisions=37 frames=48150
kinds: Intro -> Dialogue -> ListMenu -> PressToContinue -> YesNo -> Keyboard -> Unknown -> Overworld
```

The lead's Diamond log (`.harness/logs/probe-diamond.log`) shows the same
shape (`unknowns=1 decisions=37 frames=48152`), and A3/A4 recorded the same
single transient. The Unknown is the field-load task `0x0204B0A0` right after
the TV → field transition; it resolves to overworld/dialogue within ~2k
frames. It is one transient per new game, not zero, and the probe correctly
exits 1 for it.

### 1.5 Jar freshness — PASS (shipped jar is the fresh build, byte-identical)

| File | Size | SHA-256 |
| --- | --- | --- |
| `ai-plays-online-src/build/compose/jars/AI Plays Online-macos-arm64-1.0.1.jar` | 109118195 | `e5025c806df66d0b1b5af7bc97e44e113e4767e64599afcfc22d76ce21391a64` |
| `pokemon-white/tools/app/ai-plays-online-screen-mcp.jar` (shipped) | 109118195 | `e5025c806df66d0b1b5af7bc97e44e113e4767e64599afcfc22d76ce21391a64` |
| `…screen-mcp.jar.bak-20261220-pre-dp` (pre-DP backup) | 108813702 | (previous screen-only jar) |

Both current jars carry the same Dec 20 00:16 timestamp and identical
SHA-256, so the shipped jar is the fresh integrated build, not the stale
screen-only jar A8 found. The launcher default jar path is exactly this
shipped jar (`pokemon-diamond/tools/launch_dp.sh:14`,
`tools/stop_dp.sh:10`):
`/Users/test/Desktop/pokemon-white/tools/app/ai-plays-online-screen-mcp.jar`.

### 1.6 Live dual MCP smoke — PASS at intro (launch, tools, get_state, settle, stop)

Launched with the real launcher (log `.harness/logs/a10-launch.log`):

```bash
cd /Users/test/Desktop/pokemon-diamond
tools/launch_dp.sh        # LAUNCH_EXIT=0
# diamond pid=27162 port 3030, pearl pid=27164 port 4040, "launch_dp: OK"
```

App logs confirm the typed reader on both instances
(`.harness/logs/diamond.log`, `.harness/logs/pearl.log`):

```
ai-plays-online: Pokémon Diamond (TYPED) on DeSmuME git 95b4d79
ai-plays-online: Pokémon Pearl (TYPED) on DeSmuME git 95b4d79
```

Tools listed on **both** ports (typed set of four; transcripts
`.harness/logs/a10-{diamond,pearl}-tools.txt`, exit 0 each):

```
- get_state: What is on screen, your team, the battle, where you are …
- act: Carry out one action …
- lookup: Game knowledge …
- screenshot: A picture of both screens …
```

`get_state {}` on **both** ports (exit 0 each; transcripts
`.harness/logs/a10-{diamond,pearl}-state.json`) returned the typed intro
state, identical to the lead's smoke:

```json
{"screen":{"kind":"intro:intro_movie","awaiting":"input","detail":"intro_movie","goes_on_with":["press a","press start"],"hint":"continue_game goes on to CONTINUE and into the saved game, checking each screen"},"money":0,"badges":[],"bag":{},"actions":[{"type":"continue_game"},{"type":"press"},{"type":"touch"},{"type":"wait"},{"type":"drag"}],"version":1}
```

A bounded live settle was attempted once on Diamond
(`python3 tools/dp_bot.py settle`, log `.harness/logs/a10-diamond-settle.log`,
exit 0): it returned the same intro state untouched and sent no acts — at
`intro:intro_movie` there is nothing for settle to advance. Live
`go_to` / `interact` / battle / `save_game` through MCP were **not driven**
(the fresh boot sits at the intro; reaching them needs the full menu drive),
so those remain **unverified live** — see §2–§3. No fake live pass is claimed.

Clean stop (`tools/stop_dp.sh`, log `.harness/logs/a10-stop.log`, exit 0):
both PIDs stopped, pidfiles removed, and `lsof` on 3030/4040 afterwards
returned exit 1 (nothing listening) for both ports.

Save isolation during the smoke: the only save files in the live data dirs
are each game's own pre-existing battery save —
`.harness/diamond-data/saves/Pokemon - Diamond Version (USA) (Rev 5).dsv`
and `.harness/pearl-data/saves/Pokemon - Pearl Version (USA) (Rev 5).dsv`
(524410 bytes each, untouched Dec 19 timestamps). Nothing was written to the
other game's dir, and no `.sav` appeared in the live dirs because the
instances never left the intro. The probe data dirs
(`.harness/probe-data-{diamond,pearl}` and A10's
`probe-data-diamond-a10`) each hold that ROM's own pair:
`<ROM basename>.sav` (524288 bytes) and `<ROM basename>.dsv` (524410 bytes).

### 1.7 Catalog wording — PASS (lead fix verified in tree)

`GameCatalog.kt` Diamond/Pearl entries now read (lines 112–114, 127–129):
"DiamondRomTest/PearlRomTest pass unskipped; TypedBootProbe --new-game
reaches Twinleaf overworld (1 transient field-task Unknown); party/bag/battle
data decoded, field menu screens and partyRead still in progress" — which is
exactly what §1.2–§1.4 verified. The badge conventions were also corrected
with the client tables: Surf (Relic), Defog (Fen) (`GameCatalog.kt:56`,
`DiamondFieldMoves.kt:17-18`, settled from the decomp `field_move.c` by A6;
the earlier Platinum-ordered wording is gone).

## 2. Still fail-closed (typed refusals, by design — not bugs to press through)

The following are decoded-data or recipe gaps where DP fails closed with a
typed error / `Unknown` / `Animation` instead of guessing. An agent must
treat these as "use screenshot + press, or wait for a decoder", never as
license to press blindly.

1. **`partyRead = false`** (`DiamondGame.kt:40`, `PearlGame.kt:40`). Party
   *data* is decoded and test-verified (A5), but the field party *menu*
   screen is not, so every field move reports
   `FieldMoveAccess.NotSupported` and `use_field_move` / `fly` refuse typed.
2. **Field start-menu / bag / party / OPTIONS screens not decoded.** Opening
   the X menu surfaces the field-task `Unknown`; there is no
   `Screen.ListMenu[START_MENU]`, field `Screen.Bag`, field `Screen.PartyGrid`
   or OPTIONS list for the recipes to drive. Consequently:
   - **`set_options` execution is blocked** on the start-menu screen. The
     persisted encoding is verified (fast/off/set = save u16 `0x00C2`, A5 unit
     test) and availability is listed in the field, but execution fails
     closed at the Navigator screen check. No live round-trip is claimed.
   - **`save_game` execution is blocked** the same way. The recipe accepts
     both valid end screens in tests (overworld via touch, start menu via
     buttons, A6), but live execution needs the start-menu screen. The
     `.sav`/`.dsv` files on disk are libretro-core battery/savestate
     artefacts, **not** proof of a `save_game` action round-trip.
3. **Battle cursors are `Cursor.Hidden`.** `BattleCommand`, `MoveSelect`,
   `TargetSelect`, battle `Bag` and battle `PartyGrid` are decoded (A5) but
   every cursor is `Hidden` because the DP overlay-8 subscreen cursor offsets
   are unverified. Cursor-confirming recipes therefore fail closed instead of
   confirming blindly, so a live `attack` end-to-end is **not verified**.
4. **Battle yes/no, move-learn, evolution and post-battle screens not
   decoded.** The two-option battle prompts (plain yes/no, forget-a-move,
   give-up, switch-or-flee, switch-or-keep), the learn-move flow, level-up
   panel, evolution and post-battle screens fall back to
   `Screen.Battle(Awaiting.ANIMATION)` (`DiamondPartyBagBattle.kt:370-451`).
5. **Safari Zone / Pal Park battle menus are `Unknown`**
   (`DiamondPartyBagBattle.kt:375`: "safari/Pal Park battle menu not decoded
   for Diamond").
6. **Signpost windows read `Animation(CUTSCENE)`, not `Dialogue(SIGN)`.**
   `fnScrSignpostPrinting` / `fnScrSignpostInput` stay `0L` in both version
   tables (`DiamondVersion.kt:166,168`); there is no named DP signpost native
   in the decomp, so the SIGN text source is never claimed (A4).
7. **Map-transition tasks set is empty.** `fnMapTransitionTasks = emptySet()`
   in both tables (`DiamondVersion.kt:142`): the DP transition tasks are
   unnamed asm (`sub_0205xxxx`), so transitions are recognised only via the
   verified screen-fade guard; without a fade they stay typed `Unknown`.
8. **BDHC heights unknown.** DP land members use a different BDHC layout from
   Platinum/HGSS; the shared parser now returns null heights instead of
   crashing (A4), so areas build with empty height plates. Collision and tile
   behaviour are unaffected; vertical (multi-floor) pathfinding can mislead.
9. **Hidden-item flag base is `-1`** (`DiamondWorldSource.kt:219`,
   `PearlWorldSource.kt:219`): hidden-item *kind and script* decode, but
   their flag numbers are not trusted (no `FLAG_OFFSET_HIDDEN_ITEMS` in the
   local decomp).
10. **One transient `Unknown` per new game**: field task `0x0204B0A0` at
    frame ~46009 on the TV → field load (§1.4). It resolves by itself but
    makes the probe exit 1 and will appear once in any fresh-boot polling.
11. **Libretro touch POINTER flag (A3):** port-0 `POINTER` in `LibretroConsole`
    ignores `InputFrame.touch` (reads the mouse pointer only), so registry
    touch actions over MCP — e.g. the intro control YES/NO touch boxes — are
    dead on DS cores until the engine consumes `input.touch`. The A3 probe
    worked around it with `clickAt`; that workaround is **not** in the shipped
    MCP path. Touch-dependent choices must be treated as unverified live.

Also refused by design: `tune_radio` is `NotInThisGame` for DP (Pokétch, no
Pokégear — A6 override); `choose_starter` has no `Screen.StarterChoice` to
drive (starter pick is library-probe `ListMenu`/`YesNo` only, A6 B7);
`vs_seeker` is not exposed in `state.actions`, so `dp_bot.vs_seeker_loop`
fails closed with a typed `RuntimeError` (A9).

## 3. Actions actually supported vs fail-closed

Action names are the common contract (same for every game); "supported"
below means decoded screen + recipe verified at the stated level. Nothing
here was verified by pressing through a menu screen that does not exist.

| Action | Status |
| --- | --- |
| `continue_game`, `press`, `wait`, `touch`, `drag` | **Live-listed** at intro on both ports (§1.6). `touch` carries the §2.11 POINTER caveat. |
| `advance_dialogue` | Supported on decoded `Dialogue` / `PressToContinue` (probe-driven to overworld, both ROMs; A3/A4). |
| `choose` | Supported on decoded `Selectable` screens (intro ListMenu gating, YES/NO confirms at library level). Touch-only intro YES/NO needed the probe `clickAt` workaround (§2.11). |
| `enter_text` | **Live-proven at library level**: `enter_text("Ash")` and `enter_text("Barry")` typed on both ROMs through `Screen.Keyboard` (§1.4). Not re-driven through MCP by A10. |
| `go_to`, `interact` | Wired to the decoded world (targets, warps, tiles, encounters — A4, ROM-test verified); availability needs overworld + in-control. **Not driven live via MCP** (fresh boot at intro). Start-menu legs still hit §2.2. |
| `attack`, battle `choose` | Battle data + `BattleCommand`/`MoveSelect`/`TargetSelect`/battle `Bag`/`PartyGrid` screens decoded (A5 layout + ROM tests), but cursors `Hidden` (§2.3) → Navigator confirmation fails closed. **Live battle unverified.** |
| `use_item`, `teach` / `learn_move`, `heal`, `buy` / `sell`, `use_field_move`, `fly` | Recipes are the common ones and refuse correctly in tests (A6), but execution needs the undecoded field Bag/Party/Shop screens (§2.1–§2.2). Field moves additionally gated by `partyRead=false`. Badge gates themselves are correct: Rock Smash Coal, Cut Forest, Fly Cobble, **Defog Fen, Surf Relic**, Strength Mine, Rock Climb Icicle, Waterfall Beacon. |
| `set_options{text_speed,battle_scene,battle_style}` | Listed in field; encoding verified (`0x00C2`); **execution blocked** on start-menu/OPTIONS screens (§2.2). |
| `save_game` | Recipe accepts both end screens in tests; **execution blocked** (§2.2); live write+reload unverified. |
| `choose_starter` | No `StarterChoice` screen emitted → refused typed. |
| `tune_radio` | `NotInThisGame` (Pokétch). |
| `vs_seeker` (driver-side) | Not exposed → `dp_bot` fails closed. |

Driver-side (`dp_play.py` / `dp_bot.py`, A9) behaviour on top of the above:
`settle()` advances dialogue/press-to-continue/yes-no/move-learn/evolution
shapes and returns unknown prompts untouched (observed live at intro, §1.6);
`auto_battle` fails closed with `BATTLE_DATA_MISSING` and sends zero acts
when battler move type/power data is absent; `go_to` refuses blind
coordinates and unexposed ids, and stops after 3 identical stuck signatures
with a screenshot. These were offline-tested by A9 and are unchanged; A10 did
not re-run A9's synthetic suite (Python was out of A10's edit/run scope
beyond the one bounded live settle).

## 4. Exact relaunch commands

From `/Users/test/Desktop/pokemon-diamond`:

```bash
# Launch both instances (Diamond :3030, Pearl :4040), isolated data dirs.
tools/launch_dp.sh
#   Diamond -> .harness/diamond-data, MCP http://127.0.0.1:3030/mcp
#   Pearl   -> .harness/pearl-data,   MCP http://127.0.0.1:4040/mcp
#   Optional overrides: --jar=PATH --diamond=ROM --pearl=ROM (or env below)

# Per-instance MCP env (never cross the two):
#   Diamond: MCP_URL=http://127.0.0.1:3030/mcp MCP_SESSION_FILE=$PWD/tools/.mcp_session.diamond
#   Pearl:   MCP_URL=http://127.0.0.1:4040/mcp  MCP_SESSION_FILE=$PWD/tools/.mcp_session.pearl

MCP_URL=http://127.0.0.1:3030/mcp MCP_SESSION_FILE=$PWD/tools/.mcp_session.diamond \
  python3 tools/mcp_client.py tools
MCP_URL=http://127.0.0.1:3030/mcp MCP_SESSION_FILE=$PWD/tools/.mcp_session.diamond \
  python3 tools/mcp_client.py call get_state '{}'

# Driver CLIs (A9), same per-instance env:
python3 tools/dp_play.py state [--full]
python3 tools/dp_play.py act '{"type":"press","button":"a"}' "why"
python3 tools/dp_play.py call TOOL '[JSON]'
python3 tools/dp_play.py advance [n] | loopadv [maxn] | screenshot [path]
python3 tools/dp_bot.py state|settle|battle|go TARGET|options|save|vs-seeker N

# Stop (both, or one): tools/stop_dp.sh [diamond|pearl]
tools/stop_dp.sh
```

Environment the launcher sets per instance (`launch_dp.sh:121-125`):
`DECISION_BACKEND=mcp`, `START_MUTED=true`, `EMULATOR_CORE=desmume`,
`MCP_PORT=3030|4040`, `AI_PLAYS_ONLINE_DATA_DIR=<own data dir>`,
`AI_PLAYS_ONLINE_ROM=<own ROM>`,
`AI_PLAYS_ONLINE_WALKTHROUGH_URL=http://127.0.0.1:1/` (fail-fast offline
walkthrough fetch — the bounded-stall workaround from A7, now in the
launcher), Java 21 at `/opt/homebrew/opt/openjdk@21`, JVM args `-Xmx2g
-Duser.country=US -Duser.language=en -Dai.plays.online.dataDir=<own data dir>
-jar <jar> <ROM>`. Default jar:
`/Users/test/Desktop/pokemon-white/tools/app/ai-plays-online-screen-mcp.jar`
(env `AI_PLAYS_JAR|JAR`, `--jar=`, or a positional `*.jar` overrides). Stop
verifies each pidfile PID's cmdline contains the jar and that instance's own
data dir before signalling it (`stop_dp.sh:22-28`) — never `kill` by port or
by name pattern.

Boot-probe rerun (library-level new-game drive, isolated data dir):

```bash
cd /Users/test/Desktop/pokemon-white/tools/app/ai-plays-online-src
export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
./gradlew devRun --offline \
  -PdevMain=me.nathanfallet.aiplayspokemon.dev.TypedBootProbeKt \
  -PdevArgs="<ROM>|60000|desmume|--new-game|--data=/Users/test/Desktop/pokemon-diamond/.harness/probe-data-<game>"
# Exit 1 expected: reached=overworld with unknowns=1 (transient 0x0204B0A0).
```

Save filenames (per instance, only inside its own data dir):
`<ROM basename>.sav` — 524288 bytes (the DP flash-save size) — plus
`<ROM basename>.dsv` — 524410 bytes observed (libretro savestate/battery) —
e.g. `Pokemon - Diamond Version (USA) (Rev 5).sav` under
`.harness/diamond-data/saves/` or `.harness/probe-data-diamond/saves/`, Pearl
likewise under its own dirs. Never copy a save between the two games.

## 5. Residual risks and notes for Agent B (the playthrough agent)

1. **A fresh MCP boot is at `intro:intro_movie` with no save.** The route
   title → help → naming (Ash/Barry) → TV → overworld is proven at library
   level (TypedBootProbe), not yet driven end-to-end through MCP. Budget
   acts for it, expect the one transient field-task Unknown at field load,
   and do not mistake the probe's `clickAt` touch workaround for shipped MCP
   behaviour (§2.11).
2. **The X/start menu is a typed dead end.** `set_options` and `save_game`
   will be *listed* but refuse at execution. Verify options from
   `state.options` after any attempt, and verify a save by the `.sav` file
   in the instance's own saves dir — never by the act listing. Until the
   menu screens are decoded, plan screenshot + `press` fallbacks and
   checkpoint discipline from `DUAL_PLAY_PLAN.md` §4 (switch only at a saved
   overworld checkpoint, per-game evidence copies, never cross-copy saves).
3. **First battle is the next unverified cliff.** Battle screens decode but
   cursors are `Hidden` (§2.3), and move-learn/evolution prompts degrade to
   `Battle(ANIMATION)` (§2.4). Expect `attack` to be able to fail closed with
   a verification error; screenshot before forcing anything, and treat
   `BATTLE_DATA_MISSING` from `dp_bot` as a hard stop, not a suggestion.
4. **Badge/HM order matters and is now correct — use it, not memory:**
   Defog needs Fen (4th), Surf needs Relic (5th) despite being learned
   earlier. Rock Climb (Icicle) and Waterfall (Beacon) gate the late routes;
   `partyRead=false` means field moves refuse typed until the party screen
   lands, so routes must walk/surf only where the reader already allows —
   check `state.actions` / field-move access in every `get_state`, never
   assume an HM works because it is taught.
5. **Vertical maps:** BDHC heights are unknown (§2.8) — on multi-floor areas
   (gyms, towers, Victory Road) confirm the floor visually before trusting
   `go_to` height routing; collision-based walking is unaffected.
6. **Signs read as cutscene animation** (§2.6) and hidden items carry
   untrusted flag numbers (§2.9): read sign text from the screenshot/`Dialogue`
   that does appear, and do not build logic on hidden-item flag ids.
7. **Touch choices over MCP are suspect** (§2.11): prefer button-path entries
   where both exist; if a screen only offers touch entries (intro YES/NO
   boxes), screenshot-verify before assuming a `choose`/`touch` landed.
8. **Instance hygiene is load-bearing:** one data dir, one port, one session
   file per game; stop only via `stop_dp.sh`; if a launch is refused because
   a pidfile PID is alive, stop that instance first — do not delete pidfiles
   by hand while a java process may still own the port.
9. **Doc debt found during verification (non-blocking):** A2's report file is
   truncated on disk at its §5 marker (line 220 is a literal
   `...[truncated 9113 chars]`), so its final commands section is missing;
   its §§1–4 conclusions are intact, and A10's rerun tests supersede the
   tail. Earlier "address table blocked / no boot yet" wording in
   `diamond-pearl-reader-status.md` has been updated by A10; A8's
   "shipped jar is screen-only" finding is superseded by the rebuilt jar in
   §1.5.
10. **What would turn this gate fully green for gameplay:** decode the
    start-menu app (`UNK_020F96DC`, A2 §4) into START_MENU/Bag/PartyGrid/
    OPTIONS screens, flip `partyRead` only with the party screen bench-proven,
    verify battle subscreen cursor offsets so cursors stop being `Hidden`,
    fix libretro port-0 POINTER to consume `touch`, then re-run one MCP drive
    intro → overworld → starter → first wild battle → `save_game` with the
    `.sav` reload checked. Until then, every refusal above is the correct
    behaviour — typed, explained, and never a blind press.

## 6. Transcripts kept

All evidence from this gate is under `pokemon-diamond/.harness/logs/`:
`a10-app-compile`/`a10-client-compile` (in `/tmp`, exits quoted above),
`a10-focused-junit.txt`, `a10-broad-junit.txt`, `a10-probe-diamond.log`,
`a10-launch.log`, `a10-{diamond,pearl}-tools.txt`,
`a10-{diamond,pearl}-state.json` (+ `.err`), `a10-diamond-settle.log`,
`a10-stop.log`, plus the lead logs reused in §1.4/§1.6
(`probe-{diamond,pearl}.log`, `smoke-{diamond,pearl}-state.json`).
No Kotlin/Python/shell code was edited by A10; the only files written are
this report, the reader-status update, and `A10.md`.

## Addendum (2026-12-20 00:35) — libretro touch fixed, jar rebuilt

The libretro port-0 POINTER flag (A3, §2.11) is fixed: `LibretroConsole.inputStateInner` now answers the
port-0 POINTER device from `pointerState(input, id)` whenever `InputFrame.touch != null` (agent touch/drag,
the human finger), keeping the mouse `pointer` (`clickAt`) when no touch is held.
Evidence: `TypedBootProbe --new-game --touch-action` (Diamond, fresh data dir `.harness/probe-touch-diamond`)
reached the Twinleaf overworld (field 415, x=4 y=6, frames 48772, unknowns=1 — the transient task only) with
`choose(option:yes)` and `choose(option:poke_ball)` handled by the library's own touch action
(no `clickAt`); transcript `.harness/logs/probe-touch-diamond.log`. Jar rebuilt and shipped:
`tools/app/ai-plays-online-screen-mcp.jar` 109118515 B, SHA-256 `35881436…4ed42`, backup
`.bak-20261220-pre-touch`; `launch_dp.sh` + compact `get_state` + `stop_dp.sh` re-smoked (exit 0).
`set_options` / `save_game` / battle remain fail-closed as listed above.
