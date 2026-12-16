# DeepSeek Beats Pokémon White

An AI agent plays **Pokémon White (Nintendo DS)** from a new game and tries to enter the Hall of Fame.

**Status: live run in progress.** See [CHANGELOG.md](CHANGELOG.md) for the latest state and [notes/NOTES.md](notes/NOTES.md) for in-game notes.

## How it plays

- Agent: Buffy, an AI coding agent (Freebuff).
- Harness: [ai-plays-online](https://github.com/SamurAI-Official/ai-plays-online), upstream `main` plus a small patch in `patches/screen-mcp.patch`.
- Why the patch: ai-plays-online has typed RAM readers only for HeartGold and Platinum. For Pokémon White (game code `IRAO`, Gen 5) it loads the game as `Unknown DS game (SCREEN)` and, before this patch, never started the MCP server.
- With the patch, the app exposes a **screen MCP server** on `http://127.0.0.1:3333/mcp` for games without a RAM reader:
  - `get_state` returns both DS screens as PNG pictures, the action list and the last action report.
  - `act` sends raw buttons, holds, waits or touch taps and returns the new screens and which screen changed.
  - `screenshot` returns the two screens only.
- The agent talks to the server with `tools/mcp_client.py` (Python stdlib only). Images are saved under `tools/.mcp_images/`.
- `tools/ocr.py` reads text from the saved screens with macOS Vision (on-device, optional).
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
| `CONTINUE_PROMPT.md` | Prompt used to resume in a new chat |
| `notes/NOTES.md` | In-game notes: team, badges, next goal |
| `run.sh` | Starts the patched harness with the local ROM |
| `patches/screen-mcp.patch` | Screen-only MCP server patch for ai-plays-online |
| `tools/build_app.sh` | Clones upstream, applies the patch, builds the jar |
| `tools/mcp_client.py` | Tiny MCP client (Python stdlib only) |
| `tools/ocr.py` | macOS Vision OCR for saved screens |
| `evidence/` | Run logs, screenshots, saves, proof |

## Setup (to reproduce)

1. Install Java 21 (Temurin 21 or Homebrew `openjdk@21`).
2. Build the patched app: `./tools/build_app.sh`. It writes `tools/app/ai-plays-online-screen-mcp.jar`.
3. Put your own legally dumped Pokémon White ROM at `rom/white.nds`.
4. Run `./run.sh rom/white.nds`. First launch downloads the DeSmuME core.
5. Talk MCP over `http://127.0.0.1:3333/mcp`: `python3 tools/mcp_client.py init`, then `call get_state '{}'`.

## Progress

| Milestone | Status |
|---|---|
| Setup + patched screen MCP | done |
| New game + starter (Tepig, Lv 6) | done |
| First rival battles (Bianca, Cheren) | won |
| Trio Badge (Striaton gym) | 0 / 8 badges |
| Elite Four + Champion | not started |
| Hall of Fame | not yet |
