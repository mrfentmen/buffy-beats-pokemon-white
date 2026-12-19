# Pokémon White Run Notes

## Status
- Started: 2026-12-19 **fresh new game as BUFFY** (old 2026-12-16 save abandoned by user request)
- Badges: 0 / 8
- Location: Accumula Gate (zone 320, x=15 y=6; parent Route 2, zone 319)
- Last in-game save: 2026-12-19 6:00, Accumula Gate, play time 12:42 (0 badges); backup `evidence/save-2026-12-19-0600.dsv`
- Play time: 12:42
- Money: 4612 · Pokédex: 6
- Thorough-run rules active: see `docs/THOROUGH_RUN_PLAN.md` (all trainers, no wild grinding, collect Rare
  Candies and save them for League, high-level/evolved captures with Great/Ultra/Master Balls, save before
  and after battles/captures, save money).

## Team
- Tepig (Lv 10; Tackle 33/35, Tail Whip 30/30, Ember 24/25, Odor Sleuth 40/40; 11/33 HP; exp 570; Impish)
- Lillipup (Lv 3; Leer, Tackle; 15/15 HP; exp 57; Lax; caught on Route 1 with a Poké Ball)
- Bag: no potions.

## Progress (new run)
- Intro complete; named **BUFFY**; started in the bedroom with Cheren and Bianca.
- Opened the gift box and chose **Tepig**.
- Beat Bianca's Snivy and Cheren's Oshawott in the bedroom (Tepig grew to Lv 6).
- Went downstairs: Mom healed Tepig and gave the **Xtransceiver** after the apology scene.
- Saved at Nuvema Town (0 badges, play time 1:00; backup `evidence/save-2026-12-19-0134.dsv`) and walked out the front door.
- Left Nuvema Town to Route 1 (Juniper's catching tutorial passed, 5 Poké Balls received).
- Beat a wild Lillipup with Tackle, caught it with a Poké Ball (4 balls left); Lillipup added to the
  Pokédex. Skipped the nickname screen (keyboard OK = keep default name).
- Saved on Route 1 at 3:51 (play time 6:31; backup `evidence/save-2026-12-19-0351.dsv`).
- Beat a wild Patrat (Tepig Lv 7, learned Ember); Tepig 8/26 HP, Lillipup 2/15 HP — need the Accumula
  Town Pokémon Center.
- Reached Route 2; fought wild Pokémon in the grass (Tepig Lv 10, exp 570, Ember 24/25 PP, 11/33 HP).
- Heal-trip script (`tools/agent/w5farm.py`) reached the Accumula Gate (zone 320) from Route 2, but the
  gate's east warp strip (320, 15,4–15,6 → 397) did not trigger. Saved in-game at the gate 6:00 (play 12:42).

## Tools for speed (2026-12-19)
- `python3 tools/g5rom.py zone <id> --render` — zone -> matrix -> chunk -> permission collision grid straight
  from `rom/white.nds` (NARC a/0/1/2 zone headers, a/0/0/9 matrices, a/0/0/8 map containers; blocked =
  flags & 1). `path <zone> x1 y1 x2 y2` = BFS; `locate`/`blocked`/`path` importable.
- `python3 tools/g5nav.py travel X Y` — walk to world tile X,Y over the ROM collision grid; `pos` / `step` /
  `goto` still work. Position read is one `read_memory` of the map-position block.
- `tools/g5skip.py` (Vision venv python) — text/cutscene skipper: OCR gate on both screens (stops on
  YES/NO/FIGHT/BAG/POKéMON/RUN tokens), then presses A (hold 2 / settle 10) while the RAM message buffer
  text changes; re-OCRs when it stops changing. The RAM buffer keeps stale text after a box closes, so the
  OCR gate matters. Verified: skipped the Pokédex box in 2 presses; refused to press in the battle menu.

## RAM reader (2026-12-19)
- `python3 tools/gen5ram.py state --pretty` reads live Pokémon White RAM through the MCP `read_memory` tool.
  Addresses (White = Black + 0x20): party count `0x022349D0`, party `0x022349D4` (6 x 220 PK5), name
  `0x02234FD0`, money `0x0223CDCC`, badges `0x0223CDD0`, zone `0x022592D2`, parent zone `0x022592D4`,
  position `0x0224F92C` (zone; X at +6, Z at +10, Y at +14; Y grows downward).
- Overworld world coords sit in a matrix cell (cell_x*32, cell_z*32): Route 1 matrix 0 cell (24,21) =
  origin (768,672); Nuvema Town cell (24,23) = origin (768,736). Interiors use small tile coords.
- The party PK5 HP field can lag during battle. `w5ram` instead reads live `BtlPokeParam` HP/PP through
  validated pointer chains; no screen or OCR reading is used.
- `tools/agent/w5ram.py` is the typed RAM-only driver: `state`, `go_to`, `interact`, `advance_dialogue`,
  `choose`, `attack`, `settle`, and `save_game`. Isolated tests verified field save/dialogue and multi-turn
  wild battles through return to overworld. See `docs/white-ram-adapter.md`; live integration is still pending.

## Next objective (speed mode — waiting on the typed RAM reader; no game input)
- Speed mode active (2026-12-19): required battles only, skip optional trainers/areas/items, 5 core catches
  + Zekrom, checkpoint saves.
- Pre-flight on the isolated copy (`docs/FARM_PLAN.md` §6): `w5ram` state, attack by move name, **trainer
  battle**, `Run` in a wild battle (success + failure paths), level-up move prompt (Flame Charge, drop Odor
  Sleuth), gate warp 320 → 397, heal NPC → full HP/PP. Only then back up the live save and switch live.
- Then (`docs/FARM_PLAN.md` §7): heal at the Accumula Center (Tepig 11/33 → full) → **0 grass KOs** → Route 2
  trainers (Jimmy, Mali, Roland) → Bianca → Dreamyard (Eri, Joey, gift Pansage Lv10) → Trainers' School Cheren
  → gym trainers Maxwell / Tia → Cress (Trio Badge) → Fennel Cut → Dreamyard grunts → C-Gear.
- Simulated result: 0 grass KOs → Tepig L14 by Cress (1954 exp, 81 short of L15); Pansage L10 beats Panpour;
  L15 (Flame Charge) after the Dreamyard grunts. Safety 12 KOs → L15 right after Cress; hard cap 22.
- After badge 1: only shaking-grass Audino is worth farming (531 XP at Lp15 vs 22.9 for a Route 2 wild; 2,954
  at Lp42 on Victory Road). Never normal grass again.
- Open issues: gate warp (320, 15,4–15,6 → 397) never fired in v1 probes; trainer battles, `Run`, level-up
  moves, heal NPC, bag/captures are not verified in `w5ram` yet.
