# Pokémon White Challenge — Changelog

Read this file first in any new chat. It says where we are and what comes next.

**Rule: after every work session or big step, add an entry at the TOP of the log and
update "Current status" below.** Keep it short: date, done, next. The in-game notes
(team, places, badges, goals) live in `notes/NOTES.md`.

## Current status (updated 2026-12-16)

- **Phase:** 3 of 6 — playing. Research and beat plan are written. New game started, starter obtained,
  2 rival battles won, left the house and got the Xtransceiver.
- **ROM:** `rom/white.nds` — Pokémon White (USA, Europe) (NDSi Enhanced), code `IRAO`,
  268,435,456 bytes (256 MiB),
  sha256 `b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6`. Not in git.
- **Tools:** Java 21 (`/opt/homebrew/opt/openjdk@21/bin/java`); patched ai-plays-online built from `main` +
  `patches/screen-mcp.patch`; MCP client `tools/mcp_client.py`; OCR `tools/ocr.py`.
  MCP on `http://127.0.0.1:3333/mcp`; app data in `~/.ai-plays-online/`; save `~/.ai-plays-online/saves/white.dsv`
  (last save backup: `evidence/save-2026-12-16-0231.dsv`, from the bedroom before leaving the house).
- **Game:** player `AAAAAAA`, Tepig Lv 6 (Tackle, Tail Whip; Ember at Lv 7), Nuvema Town outside the player's
  house, 0 badges. Got the Xtransceiver from Mom. Progress after the last in-game save is not saved yet —
  save soon.
- **Next step:** follow Bianca into her house on the west/south-west side of town (required father scene),
  then go to Professor Juniper's lab (north-west) for the Pokédex and Town Map. Then Route 1 (5 Poké Balls),
  Accumula Town, Striaton City, Dreamyard (Pansage), Striaton Gym (Cress) for badge 1.
- **Docs to read before playing:** `docs/GAME_INFO.md` (facts, controls, shops, missables) and
  `docs/BEAT_PLAN.md` (team plan, stage-by-stage route, boss counters, story gates).

## Files

| File | What it is |
|---|---|
| `README.md` | Public repo front page |
| `PLAN.md` | The whole plan, rules, phases |
| `CONTINUE_PROMPT.md` | Prompt to paste into a new chat to continue |
| `CHANGELOG.md` | This file — status + history |
| `docs/GAME_INFO.md` | Game facts: controls, mechanics, TMs, items, missables, level curve, sources |
| `docs/BEAT_PLAN.md` | How to beat the game: team plan, stage-by-stage route, boss counters, story gates |
| `notes/NOTES.md` | In-game notes: team, places, badges, next goal |
| `evidence/` | Proof: logs, screenshots, save backups |
| `run.sh` | Starts the patched app: `./run.sh rom/white.nds` |
| `patches/screen-mcp.patch` | Screen MCP server patch for ai-plays-online |
| `tools/` | MCP client, OCR, build script |

App data folder (outside project): `~/.ai-plays-online/` — cores, saves, run logs.

## Log (newest first)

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
