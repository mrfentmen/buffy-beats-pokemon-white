# Pokémon White — AI Challenge Plan

> **Historical plan only; autonomous play is disabled.** Read `docs/white-ram-adapter.md` and
> `CONTINUE_PROMPT.md` before work. This file does not authorize emulator startup, live RAM, OCR,
> port `3333`, legacy scripts, or controller input.

Long-term goal: beat Pokémon White (USA, Europe) (NDSi Enhanced) and enter the Hall of Fame using
honest, separately authorized evidence. Current work is limited to offline reader construction and tests.

Detailed docs:
- `docs/GAME_INFO.md` — game facts, controls, mechanics, items, TMs, missables, level curve, sources.
- `docs/BEAT_PLAN.md` — team plan, stage-by-stage route, boss counters, story gate checklist.

## Tools and current restrictions

- Current instructions and guards: `CONTINUE_PROMPT.md` and `docs/white-ram-adapter.md`.
- Offline work uses the typed RAM/ROM readers and mocked tests. `test_00_offline` blocks test network access.
- The old ai-plays-online screen MCP endpoint was `http://127.0.0.1:3333/mcp`. It is historical context,
  not a command to start or contact that port. Port `3333` remains untouched.
- Raw `mcp_client`, Kotlin UI players, and dev probes are not authorization. Any future isolated port-3335
  input requires fresh explicit bounded authorization and serialization. Do not run `tools/build_app.sh`.

## Rules for honest proof

- No cheats, RAM edits, save edits, save-state rewinds, OCR, Vision, or screenshot-dependent decisions.
- Offline increments emit no controller input and send no external messages.
- Record exact test results and evidence gates. Mocked tests and historical saves are not autonomous-play proof.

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

### Phase 3 — Play loop (historical; currently disabled)
- The old `get_state` -> decide -> `act` loop, OCR, button chains, and autonomous walking must not be used.
- Current battle, farm, capture, and legacy controller/OCR entry points return disabled blockers.
- Resume only through a new evidence-gated design with chain identity, atomic snapshots, independent review,
  and fresh explicit bounded live authorization. See `docs/white-ram-adapter.md`.
- Keep `notes/NOTES.md` and `CHANGELOG.md` limited to verified facts and current offline test evidence.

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
