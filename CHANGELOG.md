# Pokémon White Challenge — Changelog

Read this file first in any new chat. It says where we are and what comes next.

**Rule: after every work session or big step, add an entry at the TOP of the log and
update "Current status" below.** Keep it short: date, done, next. The in-game notes
(team, places, badges, goals) live in `notes/NOTES.md`.

## Current status (updated 2026-12-19)

- **Phase:** 3 of 6 — playing a **fresh new game as BUFFY** (2026-12-19 user override; old `AAAAAAA` save
  abandoned). **Speed mode is active (2026-12-19 user: speed first — we want to be first):** required battles
  only, skip optional trainers/areas/items, no thorough clears; the Route 2 grass farm is **cut** (0 KOs
  default, ≤22 safety) — see `docs/FARM_PLAN.md` v3 and `docs/CATCH_KILL_PLAN.md` (speed roster).
- **ROM:** `rom/white.nds` — Pokémon White (USA, Europe) (NDSi Enhanced), code `IRAO`,
  268,435,456 bytes (256 MiB),
  sha256 `b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6`. Not in git.
  **2026-12-19: a byte-matching ROM copy is in hand — typed Gen 5 field and wild-battle actions are
  verified on an isolated copy; live integration is pending, so OCR is not needed by the new driver.**
- **Tools:** Java 21 (`/opt/homebrew/opt/openjdk@21/bin/java`); patched ai-plays-online built from `main` +
  `patches/screen-mcp.patch` (includes `read_memory`); MCP client `tools/mcp_client.py`; OCR `tools/ocr.py`;
  Gen 5 RAM reader `tools/gen5ram.py` (`tools/gen5data.json`); ROM map/collision reader `tools/g5rom.py`;
  ROM-path walker `tools/g5nav.py travel X Y`; text skipper `tools/g5skip.py` (RAM text + OCR gate, run with
  the Vision venv python); legacy RAM-only driver `tools/agent/w5fast.py`; typed RAM-only driver
  `tools/agent/w5ram.py` (no OCR/Vision); older farm/heal loop `tools/agent/w5farm.py`.
  Screen MCP on `http://127.0.0.1:3333/mcp`; app data in `~/.ai-plays-online/`; save `~/.ai-plays-online/saves/white.dsv`.
- **Game:** new game as **BUFFY**, 0 badges; **Tepig Lv 10** (Tackle 33/35, Tail Whip 30/30, Ember 24/25,
  Odor Sleuth 40/40; 11/33 HP, exp 570, Impish) + **Lillipup Lv 3** (Leer, Tackle; 15/15 HP, exp 57).
  Beat Bianca, Cheren, Mom's Xtransceiver scene, Nuvema lab, Route 1 (caught Lillipup), Route 2 grass.
  Now in **Accumula Gate** (zone 320, tile 15,6); money 4612; Pokédex 6; play time 12:42.
  In-game save 2026-12-19 6:00 at Accumula Gate ("Saving..." completed); backup `evidence/save-2026-12-19-0600.dsv`.
- **Thorough-run plan:** clear every accessible trainer one by one; no wild grinding/farming; collect every
  Rare Candy and save them for League prep; catch higher-level/evolved Pokemon with Great/Ultra Balls (Master
  Ball only for Zekrom); save before and after every battle/capture; save money; copy save to `evidence/`
  after each badge and before the League. Details and checklists: `docs/THOROUGH_RUN_PLAN.md`, `walkthroughs.md`.
- **Next step (planning finished; no game input until the typed reader is live):** work the pre-flight checklist
  in `docs/FARM_PLAN.md` §6 on the isolated copy (attack, Run, level-up prompt, gate warp 320→397, heal NPC,
  **trainer battle**), back up the live save, then run the §7 ordered runbook: heal at the Accumula Center →
  Route 2 trainers → Bianca → Dreamyard (Pansage) → school Cheren → gym trainers → Cress, with **0 grass KOs**
  (safety cap 22). Level math + Audino budgets: `docs/FARM_PLAN.md`; catches + required kills: `docs/CATCH_KILL_PLAN.md`.
- **Docs to read before playing:** `docs/FARM_PLAN.md`, `docs/CATCH_KILL_PLAN.md`, `docs/THOROUGH_RUN_PLAN.md`,
  `docs/GAME_INFO.md`, `docs/BEAT_PLAN.md`, `walkthroughs.md`, `notes/NOTES.md`.

## Files

| File | What it is |
|---|---|
| `README.md` | Public repo front page |
| `PLAN.md` | The whole plan, rules, phases |
| `CONTINUE_PROMPT.md` | Prompt to paste into a new chat to continue |
| `CHANGELOG.md` | This file — status + history |
| `docs/GAME_INFO.md` | Game facts: controls, mechanics, TMs, items, missables, level curve, sources |
| `docs/BEAT_PLAN.md` | How to beat the game: team plan, stage-by-stage route, boss counters, story gates |
| `docs/FARM_PLAN.md` | Route 2 farm plan: Gen V exp math, KO budget, battle + RUN rules, heal loop, pre-flight checklist |
| `docs/CATCH_KILL_PLAN.md` | Catch ledger, kill ledger (order + counters), ball and money plan |
| `notes/NOTES.md` | In-game notes: team, places, badges, next goal |
| `evidence/` | Proof: logs, screenshots, save backups |
| `run.sh` | Starts the patched app: `./run.sh rom/white.nds` |
| `patches/screen-mcp.patch` | Screen MCP server patch for ai-plays-online |
| `tools/` | MCP client, OCR, Gen 5 RAM reader (`gen5ram.py`), build script |

App data folder (outside project): `~/.ai-plays-online/` — cores, saves, run logs.

## Log (newest first)

### 2026-12-19 — speed mode re-plan (no game input): Route 2 farm cut to 0 KOs, Audino-only farming after badge 1
- User: speed is the priority (first to finish). Speed mode supersedes thorough-run clearing: required battles
  only, skip optional trainers/items/areas/backtracks, core catches only, checkpoint saves.
- Simulated the Striaton path with the Gen V scaled formula (BW starter base EXP 28, Panpour 63, trainer ×1.5):
  with **0 Route 2 KOs** Tepig is L14 by Cress (exp 1954, 81 short of L15) — Pansage L10 handles Panpour.
  12 KOs → L15 right after Cress; 22 KOs → L15 at Tia (Flame Charge for Cress). Default 0, safety 12, cap 22.
- After badge 1 only shaking-grass Audino is worth farming: 531 XP at Lp15 (vs 22.9 for a Route 2 wild),
  989 at Lp30, 2,954 at Lp42 on Victory Road. Level-band Audino budgets added (L15→20 ≈ 7; L40→50 ≈ 21).
- Rewrote `docs/FARM_PLAN.md` (v3 speed) and `docs/CATCH_KILL_PLAN.md` (5 core catches + Zekrom; boss-only
  kill ledger; skip list; money plan). Superseded banners on THOROUGH_RUN_PLAN; speed notes on BEAT_PLAN/README.

### 2026-12-19 — planning deep-dive (no game input): corrected farm math, catch/kill ledger, ordered runbook
- Corrected the Route 2 farm math to the Gen V scaled EXP formula: ~36 EXP/KO at Lv 10 down to ~23 at Lv 15 →
  **~52 KOs to Tepig L15 (Flame Charge)**, ~101 KOs to Lv 17 (Pignite) — not the 27/46 in v1 (v1 ignored the
  level-difference term). Added the per-encounter EXP table, Monte Carlo ranges and a PP/heal-trip budget.
- Rewrote `docs/FARM_PLAN.md` (v2): snapshot, wild table, battle + RUN rules, loop algorithm, heal-trip runbook,
  stop/abort rules, 7-item pre-flight checklist for the typed reader, and the ordered post-farm steps.
- Added `docs/CATCH_KILL_PLAN.md`: full catch ledger (16 entries, gift Pansage → Zekrom Master Ball, what not
  to catch, capture routine, ball inventory), kill ledger (Route 2 → Cress in exact order, Stage B–K bosses,
  Elite Four / N / Ghetsis answers), and the money plan.
- Status: still planning — waiting for `w5ram` to go live. No game input sent.

### 2026-12-19 — typed RAM-only field + wild-battle driver verified on isolated White
- Added `tools/agent/w5ram.py` and expanded `tools/gen5ram.py` / `tools/g5rom.py`: typed position, NPCs,
  Strbuf dialogue, menus, saving, ROM interactables, verified warp crossing, live battle Pokémon/HP/PP,
  move cursors, packed Fight actions, battle text, and the server’s post-battle A wait. No OCR, Vision,
  screenshot decisions, RAM writes, cheats, or save-state rewinds.
- Verified on isolated port 3335: NPC interaction, confirmed in-game save, one-turn and multi-turn wild wins,
  hidden-cursor activation, diagonal move routing, Tail Whip PP 30 → 29, live HP updates, and return to
  Route 2 overworld. Post-battle field events are settled separately. Live port 3333 and its save were not
  touched; live save SHA-256 stayed `c7931c1c57cb5e13f4f381da5aa4263934f30ab73a70cff3d4cac4318bd6aea2`.
- Added `tools/test_gen5ram.py` and `tools/test_w5ram.py` (15 tests passing) and
  `docs/white-ram-adapter.md`. Bag, switching, Run, captures, items, forced choices, double battles, trainer
  battles, and a full-game run remain unverified. Next: integrate the heal/farm loop and re-test the Accumula
  gate warp in isolation before live play.

### 2026-12-19 — farm research (docs/FARM_PLAN.md), heal script w5farm.py, saved at Accumula Gate; byte-matching ROM → typed reader; repo buffy-beats-pokemon-white
- New script `tools/agent/w5farm.py`: `heal()` (319 → gate 320 → 397 → Center 398 → nurse → back), `farm()`
  (grass bounce + A-spam battle), `battle()`. Uses `tools/agent/w5fast.py` RAM-only driver (`pos`, `state`,
  `step`, `goto` with learned-block overlay `.w5_blocked.txt`; learned `319,748,641`).
- Heal trip got from Route 2 into the gate (zone 320, landed (1,4)); the gate's east warp strip
  (320, 15,4–15,6 → 397) did not trigger while walking every strip tile — open issue for the typed-reader
  session.
- Tepig reached Lv 10 (exp 570, 11/33 HP, Ember 24/25 PP); no potions in bag.
- **Saved in-game at Accumula Gate**, 12/19/2026 6:00 (X → SAVE → YES; "Saving..." completed), Pokédex 6,
  play time 12:42. Backup `evidence/save-2026-12-19-0600.dsv`.
- User obtained a **byte-matching ROM copy** → a typed Gen 5 RAM reader (SoulSilver-style) is being built in
  another chat; **OCR retired**.
- Added `docs/FARM_PLAN.md`; README / notes updated; `.gitignore` ignores `__pycache__` and the learned
  block file.
- Repo created: https://github.com/mrfentmen/buffy-beats-pokemon-white

### 2026-12-19 — ROM collision maps (g5rom.py), ROM-path travel, text skipper (g5skip.py); caught Lillipup
- `tools/g5rom.py`: reads Gen 5 map data straight from `rom/white.nds` — zone headers (a/0/1/2, 427 x 0x30),
  map matrices (a/0/0/9, fmt 1 overworld cells + fmt 0 interiors) and map containers (a/0/0/8, WB/GC/NG/RD
  permission sections); collision = tile flags & 1. `zone <id> --render` prints the 32x32 grid; `path` BFS;
  `locate`, `blocked`, `path` importable. Checked against the walked `tools/maps/389.json` (the mismatches
  were that probe's own errors: a house-interior blob marked walk and NPC-blocked tiles marked blocked).
- `tools/g5nav.py`: `travel X Y` walks the BFS path from g5rom using fast position reads (one read_memory of
  0x0224F92C); `loc()` no longer calls the full gen5ram.state().
- `tools/g5skip.py`: text/cutscene skipper — OCR gate on the screens (stops on YES/NO/FIGHT/BAG/POKéMON/RUN
  tokens) plus RAM message-buffer (0x0225B044) change tracking; presses A hold 2 / settle 10. Works with the
  Vision venv python. Tested: skipped the Pokédex box in 2 presses; refused to press in the battle menu.
- Played: beat wild Lillipup (Tackle), caught it with a Poké Ball (4 left; Lillipup Lv 3 in party, dex #12),
  skipped the nickname screen (keyboard OK), saved in-game on Route 1 at 3:51 (backup
  `evidence/save-2026-12-19-0351.dsv`). Beat a wild Patrat (Tepig Lv 7, learned Ember, 8/26 HP).
- Next step: north on Route 1 -> Accumula Town (Center heal, N battle) -> Route 2.

### 2026-12-19 — Gen 5 RAM reader (tools/gen5ram.py) on top of MCP `read_memory`
- Added `read_memory` to the screen MCP server (ScreenMcpServer.kt, patch updated, jar rebuilt, app restarted):
  reads main RAM `0x02000000..0x023FFFFF` (1..4194304 bytes) and returns hex.
- Wrote `tools/gen5ram.py` + `tools/gen5data.json` (Ironmon Black/White species/move/location tables).
  White addresses = Black + 0x20 (NDS-Ironmon-Tracker): party count `0x022349D0`, mons `0x022349D4` (6 x 220,
  PK5 decrypt), name `0x02234FD0`, money `0x0223CDCC`, badges `0x0223CDD0`, zone `0x022592D2`, parent
  `0x022592D4`, position `0x0224F92C` (zone; X +6, Z +10, Y +14).
- Verified live: BUFFY, ¥4000, 0 badges, zone 390 (parent 389 Nuvema Town), Tepig Lv 6 HP 23/23 Impish,
  Tackle/Tail Whip PP 35/30, stats 13/11/9/10/11.
- Live test 2026-12-19: each step changes X/Y by 1 (left X-1, right X+1, down Y+1, up Y-1); the house door
  switched zone 390 -> 389 "Nuvema Town" and re-entering switched back to 390 (6,10). Indoor zones use small
  tile coords (e.g. 3,9); outdoor Nuvema Town uses large world coords (782,749) that still step by 1 — use
  deltas + zone id for location. `gen5ram.py dump FILE` writes the 4 MiB snapshot fine.
- Next step: play through the house/outdoor (Bianca's house, Juniper lab) using `gen5ram.py state` for state.

### 2026-12-19 — Both bedroom rivals beaten; Mom healed + Xtransceiver; outside Nuvema house
- Beat Bianca's Snivy and Cheren's Oshawott in the bedroom (Tepig Lv 6).
- Mom healed Tepig and gave the Xtransceiver; saved at Nuvema Town (0 badges, play time 1:00; backup
  `evidence/save-2026-12-19-0134.dsv`); walked outside the front door.
- Next step: follow Bianca to her house (southwest), then Professor Juniper's lab (northwest).

### 2026-12-19 — BUFFY intro done, Tepig chosen, rivals beaten, first save
- Started the fresh thorough run as **BUFFY**; chose Tepig and beat both Bianca's Snivy and Cheren's Oshawott.
- First in-game save at Nuvema Town bedroom (0 badges, play time 0:21 → later 1:00). (Earlier guest-mode name vanished because it never saved.)
- Next step: finish Mom's scene and leave the house.

### 2026-12-19 — Fresh thorough run started (BUFFY)
- User requested a clean new game and self-naming; started NEW GAME and entered **BUFFY**.
- Added `docs/THOROUGH_RUN_PLAN.md` (thorough route, all trainers, no wild grinding, capture policy, Rare
  Candy checklist, save-before/after-battle and money rules); expanded `walkthroughs.md` with the in-order
  thorough walkthrough; updated `CONTINUE_PROMPT.md`, `README.md`, and `notes/NOTES.md`.
- Harness started from `tools/app/ai-plays-online-screen-mcp.jar` on port 3333; progress is at Professor
  Juniper's intro/name entry. Old `AAAAAAA` save is intentionally superseded (not yet overwritten).
- Next step: finish intro, get Tepig, beat Bianca and Cheren, save in-game, then Stage 0/A.

### 2026-12-16 — Screen MCP fast-forward enabled
- Screen-only MCP server now turns emulator fast-forward on at startup and exposes a `fast_forward` tool (`{"enabled":true|false}`); `get_state` reports `fast_forward`.
- Rebuilt `tools/app/ai-plays-online-screen-mcp.jar` and updated `patches/screen-mcp.patch`; verified the patch applies to the pinned commit with `git apply --check`.
- Effect: press/hold/wait settle frames run without 60 fps pacing sleeps while an `act` is executing. The game still pauses while the agent thinks (`pauseWhileThinking=true`). Restart the harness if it was already running.
- Next step unchanged: follow Bianca to her house, then the lab.

### 2026-12-16 — Audit fixes: docs corrected, OCR CLI restored, build pinned, run.sh tested
- Fixed docs: removed post-game Seven Sages TMs (TM75 Swords Dance, TM01 Hone Claws) from pre-League plans;
  TM80 Rock Slide and Dusk Stone are in Mistralton Cave and need Surf + Strength; TM30 Shadow Ball is Relic
  Castle B2F; Twist Mountain has Cubchoo/Cryogonal (Beartic is in Dragonspiral Tower); corrected Pignite and
  Petilil level-up details; added gym puzzle quick answers for all 8 gyms; noted the C-Gear prompt answer (No)
  and the two Dreamyard Grunts.
- Restored `tools/ocr.py` as a working CLI (it had been overwritten by a library copy without a `__main__`).
- `tools/build_app.sh` now pins the tested ai-plays-online commit `266fae4ebf971f13274070f453e860d65b642f5c`.
- Tested `./run.sh` with the packaged jar on port 3334 with a temporary home: MCP returned HTTP 200 and the log
  showed the screen game loaded. Live app on port 3333 was not touched.
- Removed unobserved claims ("Mom healed Tepig", play time after last save) from notes/changelog.
- Next step unchanged: follow Bianca to her house, then the lab.

### 2026-12-16 — Research, game info, beat plan docs
- Gathered facts on Pokémon White: controls, UI, saving, free healing, shops, Exp. Share/Lucky Egg/Audino,
  pre-League TMs, missables, Zekrom rules, level curve, gyms, Elite Four, N and Ghetsis teams.
- Key correction: the first Hall of Fame comes after **Elite Four -> N's Castle -> catch Zekrom -> N -> Ghetsis**.
  Alder is post-game only (after the Lv 71–73 Elite Four rematch).
- Added `docs/GAME_INFO.md` and `docs/BEAT_PLAN.md`. Updated `PLAN.md`, `README.md`, `CONTINUE_PROMPT.md`.
- Next step unchanged: follow Bianca to her house, then the lab.
- Sources are listed at the end of `docs/GAME_INFO.md`.

### 2026-12-16 — Saved in bedroom; left house and got Xtransceiver
- Waited out the in-game save (`Saving...` finished) and saved backup `evidence/save-2026-12-16-0231.dsv`.
- Went downstairs, talked to Mom and friends, got the **Xtransceiver**, left the house.
- Bianca walked west toward her house. Player is outside the player's house. No new in-game save yet.
- Note for MCP play: one `press_a` per `act` call advances dialogue reliably; fast press chains can be
  dropped. Saves need several `wait_long` actions to finish because the game pauses between calls.

### 2026-12-16 — Setup, screen MCP patch, new game to first save
- User picked Pokémon White. Only local ROM is White (no Black ROM on disk).
- ai-plays-online 1.0.1 loaded White as `Unknown DS game (SCREEN)` and did not start MCP (Gen 5 has no RAM reader).
- Cloned upstream `main` (SamurAI-Official/ai-plays-online) and added `ScreenMcpServer`:
  screen-only MCP with `get_state` (top/bottom PNGs + action list), `act` (press/hold/wait/touch), `screenshot`.
  Build: `./gradlew startApp` / `packageUberJarForCurrentOS -Puniversal`.
- Played via MCP: new game, name `AAAAAAA`, starter Tepig. Beat Bianca's Snivy and Cheren's Oshawott (Tepig Lv 6).
- Saved in-game at Nuvema Town, 0 badges, play time 0:06. Backup in `evidence/`.
- Created public repo https://github.com/mrfentmen/deepseek-beats-pokemon-white . ROM, saves, jars ignored.
