# Pokémon White Challenge — Changelog

Read this file first in any new chat. It says where we are and what comes next.

**Rule: after every work session or big step, add an entry at the TOP of the log and
update "Current status" below.** Keep it short: date, done, next. The in-game notes
(team, places, badges, goals) live in `notes/NOTES.md`.

## Current status (updated 2026-12-16)

- **Phase:** 3 of 6 — playing. New game started, starter obtained, 2 rival battles won, in-game save done.
- **ROM:** `rom/white.nds` — Pokémon White (USA, Europe) (NDSi Enhanced), code `IRAO`,
  268,435,456 bytes (256 MiB),
  sha256 `b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6`. Not in git.
- **Tools:** Java 21 (`/opt/homebrew/opt/openjdk@21/bin/java`); patched ai-plays-online built from `main` +
  `patches/screen-mcp.patch`; MCP client `tools/mcp_client.py`; OCR `tools/ocr.py`.
  MCP on `http://127.0.0.1:3333/mcp`; app data in `~/.ai-plays-online/`; save `~/.ai-plays-online/saves/white.dsv`
  (backup: `evidence/save-2026-12-16-0231.dsv`).
- **Game:** player `AAAAAAA`, Tepig Lv 6 (18/23 HP), Nuvema Town bedroom, 0 badges, play time 0:06.
- **Next step:** leave the house, go to Professor Juniper's lab, get the Pokédex and Poké Balls, then head to
  Striaton City for the first gym.
- **Open question for user:** none.

## Files

| File | What it is |
|---|---|
| `README.md` | Public repo front page |
| `PLAN.md` | The whole plan, rules, phases |
| `CONTINUE_PROMPT.md` | Prompt to paste into a new chat to continue |
| `CHANGELOG.md` | This file — status + history |
| `notes/NOTES.md` | In-game notes: team, places, badges, next goal |
| `evidence/` | Proof: logs, screenshots, save backups |
| `run.sh` | Starts the patched app: `./run.sh rom/white.nds` |
| `patches/screen-mcp.patch` | Screen MCP server patch for ai-plays-online |
| `tools/` | MCP client, OCR, build script |

App data folder (outside project): `~/.ai-plays-online/` — cores, saves, run logs.

## Log (newest first)

### 2026-12-16 — Setup, screen MCP patch, new game to first save
- User picked Pokémon White. Only local ROM is White (no Black ROM on disk).
- ai-plays-online 1.0.1 loaded White as `Unknown DS game (SCREEN)` and did not start MCP (Gen 5 has no RAM reader).
- Cloned upstream `main` (SamurAI-Official/ai-plays-online) and added `ScreenMcpServer`:
  screen-only MCP with `get_state` (top/bottom PNGs + action list), `act` (press/hold/wait/touch), `screenshot`.
  Build: `./gradlew startApp` / `packageUberJarForCurrentOS -Puniversal`.
- Played via MCP: new game, name `AAAAAAA`, starter Tepig. Beat Bianca's Snivy and Cheren's Oshawott (Tepig Lv 6).
- Saved in-game at Nuvema Town, 0 badges, play time 0:06. Backup in `evidence/`.
- Created public repo https://github.com/mrfentmen/deepseek-beats-pokemon-white . ROM, saves, jars ignored.
