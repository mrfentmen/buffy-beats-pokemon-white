# Pokémon White — AI Challenge Plan

Goal: beat Pokémon White (USA, Europe) (NDSi Enhanced) from a new game. Enter the Hall of Fame.
Keep proof so the run can be published.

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

## Phases

### Phase 1 — Setup (done)
- Pulled the HeartGold repo as a template, found only Pokémon White locally.
- ai-plays-online 1.0.1 did not start MCP for Gen 5 (no RAM reader). Built upstream `main` with a screen MCP server patch.
- New repo: `deepseek-beats-pokemon-white`.

### Phase 2 — Start the game (done)
- New game, player name `AAAAAAA`, starter Tepig.
- Beat Bianca (Snivy) and Cheren (Oshawott). Tepig grew to Lv 6.
- Saved in-game in the bedroom, Nuvema Town.

### Phase 3 — Play loop
- Each turn: `get_state` -> decide -> `act` -> check screens/reports.
- Save in-game often (X menu -> SAVE -> YES). Back up `~/.ai-plays-online/saves/white.dsv` after each badge.
- Keep `notes/NOTES.md` current (places, team, badges, goals).

### Phase 4 — Unova (8 badges)
Order: Cilan/Chili/Cress (Striaton, Trio Badge) -> Lenora (Nacrene, Basic Badge) -> Burgh (Castelia, Insect Badge) ->
Elesa (Nimbasa, Bolt Badge) -> Clay (Driftveil, Quake Badge) -> Skyla (Mistralton, Jet Badge) ->
Brycen (Icirrus, Freeze Badge) -> Drayden/Iris (Opelucid, Legend Badge).

### Phase 5 — League
- Victory Road -> Elite Four (Shauntal, Grimsley, Caitlin, Marshal) -> Champion Alder -> N -> Ghetsis.
- Enter the Hall of Fame and let the credits finish.

### Phase 6 — Proof pack
- `evidence/`: ROM hash, app + Java versions, milestone log, screenshots, final save backup, copy of run logs.
- Short result write-up for publishing.
