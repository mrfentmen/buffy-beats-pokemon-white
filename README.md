# Buffy Beats Pokémon White

An AI agent plays **Pokémon White (Nintendo DS)** from a new game and tries to enter the Hall of Fame.

**Status: 2026-12-19 restart — new game as BUFFY, 0 badges.** See [CHANGELOG.md](CHANGELOG.md) for the latest state,
[notes/NOTES.md](notes/NOTES.md) for in-game notes, and [docs/THOROUGH_RUN_PLAN.md](docs/THOROUGH_RUN_PLAN.md)
for the thorough-run rules, Rare Candy checklist, and save/money/capture policy.

**Game research and plan:**
- [docs/GAME_INFO.md](docs/GAME_INFO.md) — controls, saving, healing, shops, TMs, missables, level curve, boss teams, sources.
- [docs/BEAT_PLAN.md](docs/BEAT_PLAN.md) — team plan, stage-by-stage route, gym/League counters, story gate checklist.
- [docs/THOROUGH_RUN_PLAN.md](docs/THOROUGH_RUN_PLAN.md) — 2026-12-19 thorough-run plan (all trainers, no wild
  grinding, high-level captures, saves before/after battles, Rare Candy and money discipline).
- [docs/FARM_PLAN.md](docs/FARM_PLAN.md) — **speed plan**: Route 2 farm cut (0 KOs default, 12 safety, 22 cap), Striaton path simulation, Audino budget after badge 1, heal runbook, reader pre-flight checklist.
- [docs/CATCH_KILL_PLAN.md](docs/CATCH_KILL_PLAN.md) — **speed roster**: 5 core catches + Zekrom, required-only kill order (Route 2 → Cress, Stage B–K bosses), skip list, ball and money plan.

## How it plays

- Agent: Buffy, an AI coding agent (Freebuff).
- Harness: [ai-plays-online](https://github.com/SamurAI-Official/ai-plays-online), upstream `main` plus a small patch in `patches/screen-mcp.patch`.
- Why the patch: ai-plays-online has typed RAM readers only for HeartGold and Platinum. For Pokémon White (game code `IRAO`, Gen 5) it loads the game as `Unknown DS game (SCREEN)` and, before this patch, never started the MCP server.
- With the patch, the app exposes a **screen MCP server** on `http://127.0.0.1:3333/mcp` for games without a RAM reader:
  - `get_state` returns both DS screens as PNG pictures, the action list and the last action report.
  - `act` sends raw buttons, holds, waits or touch taps and returns the new screens and which screen changed.
  - `screenshot` returns the two screens only.
  - `fast_forward` toggles emulator fast-forward.
  - `read_memory` reads main RAM (`0x02000000..0x023FFFFF`, 1..4194304 bytes) — the raw feed for the Gen 5 RAM reader.
- `tools/gen5ram.py` decodes Pokémon White live RAM through `read_memory`: trainer name, money, badge bitfield, zone + parent zone + raw map position X/Y (1 per step; small tile coords indoors, larger world coords outdoors), and the party with PK5 decryption (species, nickname, level, HP/status, moves + PP, stats, nature, ability, held item). Static tables (species, moves, Black/White location names) are in `tools/gen5data.json`.
- `tools/agent/w5ram.py` is the typed, RAM-only driver (SoulSilver-style): position/exits, dialogue/menus, live battle HP/PP, verified move selection, save. **OCR is retired from the play loop (2026-12-19)** — the driver reads typed RAM state; screenshots stay a fallback only.
- The agent talks to the server with `tools/mcp_client.py` (Python stdlib only). Images are saved under `tools/.mcp_images/`.
- `tools/ocr.py` reads text from the saved screens with macOS Vision (on-device, optional). It needs `pillow` and `pyobjc-framework-Vision`; on this Mac the existing local little-brother venv has both.
- Emulator: DeSmuME libretro core (downloaded by the app into `~/.ai-plays-online/cores/`).
- App data folder: `~/.ai-plays-online/` (cores, saves, run logs).

## Rules (for an honest run)

- Start from a new game. No cheats, no RAM edits, no save edits, no save-state rewinds. In-game saves only.
- Only the MCP tools are used.
- No ROM in this repo. The run uses the owner's own dump of Pokémon White (USA, Europe) (NDSi Enhanced), code `IRAO`, 256 MiB, sha256 `b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6`.
- Every session is logged in [CHANGELOG.md](CHANGELOG.md). Proof goes in `evidence/`.

## Files

| File | What it is |
|---|---|
| `PLAN.md` | Goal, phases, rules |
| `CHANGELOG.md` | Live status + session history |
| `docs/GAME_INFO.md` | Game facts: controls, mechanics, TMs, items, missables, level curve |
| `docs/BEAT_PLAN.md` | How to beat the game: team, route stages, boss counters, story gates |
| `docs/FARM_PLAN.md` | Speed plan: farm cut (0 KOs default), level simulation, Audino budget, heal runbook, pre-flight checklist |
| `docs/CATCH_KILL_PLAN.md` | Speed roster: core catches, required kills, skip list, ball and money plan |
| `CONTINUE_PROMPT.md` | Prompt used to resume in a new chat |
| `notes/NOTES.md` | In-game notes: team, badges, next goal |
| `run.sh` | Starts the patched harness with the local ROM |
| `patches/screen-mcp.patch` | Screen-only MCP server patch for ai-plays-online |
| `tools/build_app.sh` | Clones upstream, applies the patch, builds the jar |
| `tools/mcp_client.py` | Tiny MCP client (Python stdlib only) |
| `tools/ocr.py` | macOS Vision OCR for saved screens |
| `tools/gen5ram.py` | Gen 5 RAM reader (`state` / `dump`) over the MCP `read_memory` tool |
| `tools/gen5data.json` | Species, move and Black/White location-name tables for the reader |
| `evidence/` | Run logs, screenshots, saves, proof |

## Setup (to reproduce)

1. Install Java 21 (Temurin 21 or Homebrew `openjdk@21`).
2. Build the patched app: `./tools/build_app.sh`. It clones the tested upstream commit `266fae4ebf971f13274070f453e860d65b642f5c`, applies the patch, and writes `tools/app/ai-plays-online-screen-mcp.jar`.
3. Put your own legally dumped Pokémon White ROM at `rom/white.nds`.
4. Run `./run.sh rom/white.nds`. First launch downloads the DeSmuME core.
5. Talk MCP over `http://127.0.0.1:3333/mcp`: `python3 tools/mcp_client.py init`, then `call get_state '{}'`.

## Progress

| Milestone | Status |
|---|---|
| Setup + patched screen MCP | done |
| Game research + beat plan | done |
| New game + starter (Tepig, Lv 6) | done |
| First rival battles (Bianca, Cheren) | won |
| Xtransceiver from Mom, outside house | done |
| Speed mode: Route 2 farm cut (0 KOs default) | planned — blocked on typed RAM reader live |
| Trio Badge (Striaton gym) | 0 / 8 badges |
| Elite Four + N + Ghetsis | not started |
| Hall of Fame | not yet |
