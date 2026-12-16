# Pokémon White — AI Challenge Plan

Goal: beat Pokémon White (USA, Europe) (NDSi Enhanced) from a new game. Enter the Hall of Fame.
Keep proof so the run can be published.

Detailed docs:
- `docs/GAME_INFO.md` — game facts, controls, mechanics, items, TMs, missables, level curve, sources.
- `docs/BEAT_PLAN.md` — team plan, stage-by-stage route, boss counters, story gate checklist.

## Tools

- Java 21 (Homebrew `openjdk@21`).
- Harness: ai-plays-online (`main` branch) with `patches/screen-mcp.patch`: adds a screen-only MCP server
  for games without a typed RAM reader (Pokémon White). Server: `http://127.0.0.1:3333/mcp`.
- Tools: `get_state` (both screens as PNG + actions), `act` (press / hold / wait / touch), `screenshot`.
- Data folder used by the app: `~/.ai-plays-online/` (cores, saves, runs).

## Rules I follow (for honest proof)

- No cheats. No RAM edits. No save edits. Only buttons/touch and the MCP tools.
- No save-state rewinds to win a battle. In-game saves only.
- Everything is logged: app logs, notes, screenshots, save backups.

## Win condition

First Hall of Fame entry: **Elite Four -> N's Castle -> catch Zekrom -> beat N -> beat Ghetsis -> Hall of Fame
and credits**. Alder is NOT fought on the first run; he is post-game only (after the Lv 71–73 Elite Four
rematch). Alder is an optional stretch goal, not part of the mission target.

## Phases

### Phase 1 — Setup (done)
- Pulled the HeartGold repo as a template, found only Pokémon White locally.
- ai-plays-online 1.0.1 did not start MCP for Gen 5 (no RAM reader). Built upstream `main` with a screen MCP server patch.
- New repo: `deepseek-beats-pokemon-white`.

### Phase 2 — Start the game (done)
- New game, player name `AAAAAAA`, starter Tepig.
- Beat Bianca (Snivy) and Cheren (Oshawott). Tepig grew to Lv 6.
- Saved in-game in the bedroom, Nuvema Town. Left the house, got the Xtransceiver from Mom.

### Phase 3 — Play loop
- Each turn: `get_state` -> decide -> `act` -> check screens/reports.
- Read both screens. OCR helps, but trust the PNGs when OCR is empty.
- Use one `press_a` per `act` call for dialogue; use `hold_*` chains for walking.
- Save in-game often (X menu -> SAVE -> YES, then `wait_long` until `Saving...` is gone). Copy
  `~/.ai-plays-online/saves/white.dsv` to `evidence/` after each badge.
- Keep `notes/NOTES.md` and `CHANGELOG.md` current.

### Phase 4 — Unova (8 badges) — see `docs/BEAT_PLAN.md` stages A–H
Order: Cress (Striaton, Trio Badge) -> Lenora (Nacrene, Basic Badge) -> Burgh (Castelia, Insect Badge) ->
Elesa (Nimbasa, Bolt Badge) -> Clay (Driftveil, Quake Badge) -> Skyla (Mistralton, Jet Badge) ->
Brycen (Icirrus, Freeze Badge) -> Iris (Opelucid, Legend Badge; Iris is White's leader).
Team: Emboar, Lilligant, Krookodile, Vanillish/Vanilluxe, Galvantula, Chandelure/Lampent (+ Swanna helper).

### Phase 5 — League
- Victory Road -> Elite Four (Shauntal, Grimsley, Caitlin, Marshal; any order; Lv 48–50) ->
  N's Castle -> catch Zekrom (Master Ball) -> N (Lv 50–52) -> Ghetsis (Lv 52–54; Hydreigon Lv 54) ->
  Hall of Fame + credits. Collect the five N's Castle items before the throne room.

### Phase 5B — Optional post-game stretch (only if user asks)
- Elite Four rematch (6 each, Lv 71–73) -> Champion Alder (Lv 75–77) -> second Hall of Fame/credits.

### Phase 6 — Proof pack
- `evidence/`: ROM hash, app + Java versions, milestone log, screenshots, final save backup, copy of run logs.
- Short result write-up for publishing.
