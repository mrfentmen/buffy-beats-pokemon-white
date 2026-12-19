# Farm plan — Route 2 tall grass (v2, 2026-12-19)

Status: **planning only — do not send game input yet.** Blocked on the typed Gen 5 RAM reader
(`tools/agent/w5ram.py`) finishing its isolated verification and going live. Pre-flight checklist in §9.

## 0. Where we are (06:00 save)

- Zone **320 Accumula Gate**, tile (15, 6) — between Route 2 (319) and Accumula Town (397).
- **Tepig Lv 10**: 11/33 HP, exp 570, Impish. Moves: Tackle 33/35 · Tail Whip 30/30 · Ember 24/25 · Odor Sleuth 40/40.
- **Lillipup Lv 3**: 15/15 HP; Leer, Tackle — untrained backup, not part of this loop.
- Money 4612 · 0 badges · Pokédex 6 · play time 12:42 · bag: no Potions.
- Backup save: `evidence/save-2026-12-19-0600.dsv`.

## 1. Goal

| Target | Why | KOs from now |
|---|---|---:|
| **Tepig Lv 15** (minimum) | Learns **Flame Charge** (50 BP physical Fire, STAB, +1 Spe) | ~52 |
| **Tepig Lv 17** (stretch) | Evolves to **Pignite** (big stat jump; learns Arm Thrust on evolution) | ~101 |

Stop at **Lv 15** and let Route 2's trainers, Bianca, Cheren, the school, Dreamyard and the Striaton Gym carry
Tepig to 17 — trainer battles pay ×1.5 EXP and cost nothing extra. Push the grass to 17 only if it is still
short after those.

## 2. Wild table (Route 2 grass)

| Species | Rate | Level | Type | Base EXP | Moves at these levels |
|---|---:|---:|---|---:|---|
| Patrat | 40 % | 4–7 | Normal | 51 | Tackle, Leer; **Bite at Lv 6–7** |
| Lillipup | 40 % | 4–7 | Normal | 55 | Leer, Tackle, Odor Sleuth |
| Purrloin | 20 % | 4–5 | Dark | 56 | Scratch, Growl |

Nothing resists Fire. The only meaningful hit is **Bite from a Lv 6–7 Patrat** (~8–11 damage); the rest is
2–5 damage. (Source: Bulbapedia Unova Route 2; Serebii Pokéarth.)

## 3. EXP math — Gen V scaled formula

`EXP = floor( (b × L / 5) × ((2L + 10) / (L + Lp + 10))^2.5 ) + 1`

- b = species base EXP, L = enemy level, Lp = Tepig level. Wild battle (×1), one participant (×1), no held item.
- The level-difference term is why **farming slows as Tepig grows**: ~36 EXP per KO at Lv 10, only ~23 at Lv 15.
  (v1 of this doc assumed a flat ~55/KO; that ignored the term. Corrected here.)

Per-KO EXP by encounter (wild, single participant):

| Encounter | Lp 10 | Lp 11 | Lp 12 | Lp 13 | Lp 14 | Lp 15 | Lp 16 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Patrat 4 | 20 | 18 | 17 | 15 | 14 | 13 | 12 |
| Patrat 5 | 30 | 27 | 25 | 22 | 21 | 19 | 18 |
| Patrat 6 | 41 | 37 | 34 | 31 | 29 | 26 | 24 |
| Patrat 7 | 54 | 49 | 45 | 41 | 38 | 35 | 33 |
| Lillipup 4 | 22 | 20 | 18 | 16 | 15 | 14 | 13 |
| Lillipup 5 | 32 | 29 | 26 | 24 | 22 | 20 | 19 |
| Lillipup 6 | 44 | 40 | 37 | 34 | 31 | 29 | 26 |
| Lillipup 7 | 58 | 53 | 48 | 45 | 41 | 38 | 35 |
| Purrloin 4 | 22 | 20 | 18 | 17 | 15 | 14 | 13 |
| Purrloin 5 | 33 | 30 | 27 | 25 | 23 | 21 | 19 |
| **Average per KO** | **35.6** | **32.3** | **29.5** | **27.0** | **24.9** | **22.9** | **21.2** |

Medium Slow thresholds (Tepig line) and cumulative KOs from exp 570:

| Level | 11 | 12 | 13 | 14 | 15 | 16 | 17 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Total exp | 742 | 973 | 1261 | 1612 | 2035 | 2535 | 3120 |
| Need from 570 | +172 | +403 | +691 | +1042 | +1465 | +1965 | +2550 |
| Avg KOs to reach | 5 | 12 | 22 | 35 | **52** | 74 | **101** |
| Monte Carlo p10–p90 (20k runs) | – | – | – | 32–38 | **49–56** | 70–78 | **97–106** |

**Budget: 52 KOs to Lv 15 (plan for 56); ~101 KOs to Lv 17 (plan for 106).**

## 4. Battle rules

- **Move:** Lv 10–14 **Ember**; at Lv 15 the level-up prompt offers **Flame Charge** — accept and replace
  **Odor Sleuth** (never drop Tackle or Ember). From then **Flame Charge** first, Ember as backup; if both fire
  moves are at 0 PP, use Tackle and then heal.
- ~1.5 casts per KO: Ember one-shots most Lv 4–5, two-shots Lv 6–7. 25 PP ≈ 16 KOs per bar; Flame Charge 20 PP
  ≈ 15 KOs. Keep Tackle PP as the emergency reserve.
- **Never** open the Bag, switch, catch, or touch the field menu. Wild battles only.
- **HP rule:** if active HP **≤ 35 % max** at a move prompt → choose the **Run** entry (id per
  `state().screen.entries` — verify in pre-flight). If Run fails → attack once more; never chain Run. After the
  battle ends, heal trip (§6).
- **After every battle:** read team HP/PP/level/exp from `state()`. If **HP < 50 % or Ember PP ≤ 5** → heal trip.
  Otherwise keep bouncing.
- **Text:** `advance_dialogue` / `settle` until `screen.kind == "overworld"`; never blind A-mash.
- If the battle is not wild (trainer name, no Run, `kind` mismatch) → stop, `settle`, report; do not attack blindly.

## 5. Loop algorithm (typed reader)

`s = state()` → must be `screen.kind == "overworld"`, zone 319, team as expected.

```
while Tepig.level < target:
    if battle screen active:            # battle_action / battle_move / battle_message
        battle()
    else:
        bounce()                        # one verified step between the two grass tiles
```

- **Bounce:** `step("left")` ↔ `step("right")` between two grass tiles — (748, 642) and (749, 642) as recorded in
  v1 — every step confirmed by the position read. If either tile is not walkable per ROM/state, pick a 2–3 tile
  grass strip and record it in notes. Each step onto a grass tile rolls an encounter.
- **battle():**
  1. Read live battler HP/PP + species; confirm wild.
  2. `attack(move="Flame Charge")` if Lv ≥ 15 else `attack(move="Ember")`; fall back to Tackle at 0 PP.
  3. Loop `attack` + `settle` until back to overworld (handle the level-up prompt per §4).
  4. Read team → heal trigger check (§4) → maybe heal trip (§6), then save.
- **Stop:** Tepig reaches Lv 15 (or 17) → heal trip → save → copy save to `evidence/` → CHANGELOG/NOTES.

## 6. Heal trip — Accumula Pokémon Center (zone 398)

Route: 319 → gate **320** → Accumula Town **397** → Center **398**.

1. From the grass `go_to` the zone-319 warp to 320 (find it in `state()["exits"]`: the warp whose
   `target_zone == 320`; sidewalk tile ~(761, 647) → lands at (1, 4) in 320).
2. In 320: `go_to` the warp to 397. ⚠ **OPEN — v1 probes walked (15,4), (15,5), (15,6) and re-entered (14,4);
   the warp never fired.** `w5ram` now crosses a warp's outer edge with verified steps; re-test this gate on the
   isolated copy before live. If it still fails, exit to 319 and walk the Route 2 side around to Accumula Town,
   then record the working route here.
3. In 397: `go_to` (796, 658), step **up** onto the Center door tile (796, 657) → zone 398.
4. In 398: `go_to` the nurse (`person:<id>` from state) → `interact` → advance → `choose("option:yes")` →
   advance to overworld → **verify team HP == max_hp and PP == max_pp** for both party members.
5. Exit: `go_to` (7, 19), step down → 397.
6. Return: 397 warp (768, 647) → 320 (1, 4) → 319 (760, 648) → `go_to` grass (748, 642).
7. **Save in-game** (`save_game()`; X → SAVE → YES) and confirm `save_confirmed`.

## 7. Budget

| Item | To Lv 15 | To Lv 17 |
|---|---:|---:|
| KOs | ~52 (budget 56) | ~101 (budget 106) |
| Fire-move PP spent (≈1.5/KO) | ~78 (≈3.2 full bars) | ~150 (≈6–7 bars) |
| Heal trips (HP-driven, ~4–6 KOs/trip) | ~9–13 | ~17–25 |
| Wild money | $0 (wild battles pay nothing) | $0 |
| Saves | after each heal cycle | after each heal cycle |

Heal trips are an estimate: the real trigger is HP < 50 % or Ember PP ≤ 5, whichever comes first.
No Route 2 items are picked up during the farm (2 Potions + 1 Poké Ball are collected afterwards, §10).

## 8. Stop / abort rules

- Stop when Tepig reaches Lv 15 (or 17), or on user stop.
- **Abort to manual check** (do not keep looping) if: a trainer battle starts; a non-Tepig party member faints;
  zone is not 319; the screen kind stays unexpected after two checks; `go_to` returns NO_PATH / WARP_FAILED
  twice; save fails or is not confirmed; Tepig HP reads 0.
- No RAM writes, no save edits, no rewind, no cheats.
- If Tepig faints in the wild: blackout returns to the last Center, money lost — recover manually, never restart.

## 9. Pre-flight checklist — needs the reader (no game input until all ticked)

- [ ] `w5ram.py state` on the isolated copy (port 3335) returns `screen.kind == "overworld"`, party, position, exits.
- [ ] `attack` by move name ("Ember") works; PP decrements; live HP drops; battle end returns to overworld.
- [ ] `Run` via `choose` verified in a wild battle — success **and** failure path (not yet verified in `w5ram`).
- [ ] Level-up move prompt: `choose` new move + replace slot verified (needed for Flame Charge at 15).
- [ ] Gate warp 320 → 397 verified with `go_to warp:<i>` on the isolated copy (v1 open issue).
- [ ] Heal NPC loop verified: `interact` nurse → YES → team HP/PP restored.
- [ ] Live port 3333: fresh save backup to `evidence/`, then switch the driver live.
- [ ] No need for Bag, captures, switching, or trainer battles in this loop (still unverified in `w5ram`).

## 10. After the farm — order of play

1. Heal + save at the Center; confirm Lv 15 (Flame Charge learned, Odor Sleuth replaced) / Lv 17 (Pignite).
2. **Route 2 trainers** (east along the road): Youngster Jimmy (Patrat 7) → Lass Mali (Purrloin 7) →
   Youngster Roland (Lillipup 7). Heal trip if HP < 50 %.
3. **Route 2 pickups:** Potion ×2 (west grass, east hill), Poké Ball (east hill). Save.
4. **Bianca** at the Striaton gate: Lillipup 6 + Snivy 7. Heal first if below 70 %; Vine Whip hurts Tepig 2×.
5. **Striaton City:** X Speed, Dusk Ball, Great Ball ×2, Fresh Water (Clyde). No shopping unless Potions are needed.
6. **Dreamyard:** Lass Eri (Purrloin 8 ×2), Youngster Joey (Patrat 7 ×2 + Lillipup 7); talk to the girl →
   **Pansage Lv 10** gift. (Do this before the school so Pansage is ready for Cheren.)
7. **Trainers' School:** Cheren (Oshawott 8 + Purrloin 8) — lead Pansage (Vine Whip) vs Oshawott, Tepig vs
   Purrloin. Take the 3 Oran Berries afterwards.
8. **Striaton Gym:** Waiter Maxwell (Lillipup 11), Waitress Tia (Patrat 10 + Purrloin 10). Then **Cress**:
   Lillipup 12 + Panpour 14 — Pansage (Vine Whip) on Panpour, Tepig (Flame Charge) on Lillipup.
   Win **Trio Badge + TM83 Work Up**.
9. **Fennel** → HM01 Cut → Dreamyard (cut the tree; beat the two Plasma grunts: Patrat 10, Purrloin 10) →
   Dream Mist → **C-Gear**. Save + copy to `evidence/`.
10. **Stage B — Route 3** (see `docs/BEAT_PLAN.md` and `docs/CATCH_KILL_PLAN.md`).

Catches, boss answers and money: `docs/CATCH_KILL_PLAN.md`.
