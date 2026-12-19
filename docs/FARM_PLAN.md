# Farm plan — Route 2 grass (research, 2026-12-19)

Status: **research only**. Do not start farming until the typed Gen 5 RAM reader (SoulSilver-style state)
is live — with a byte-matching ROM copy in hand, OCR gates are retired.

## Goal

Tepig **L10 → L15–17** in the Route 2 tall grass before the Route 2 trainers and the Striaton Gym
(Cress: Lillipup L12, Panpour L14). Tepig learns **Flame Charge at Lv 15** and evolves to **Pignite at Lv 17**.

## Where

- Route 2 (zone **319**), the tall grass patch by the Accumula Gate: around world **(747–749, 642)**.
- Wild table Route 2: **Patrat 40 % · Lillipup 40 % · Purrloin 20 %**, Lv 4–7.

## EXP math

- Gen 5, wild, single participant: EXP ≈ base × enemy level / 5.
- Base EXP: Patrat **51**, Lillipup **55**, Purrloin **56** → e.g. L5 Patrat 51, L5 Lillipup 55,
  L6 Purrloin 67, L7 Lillipup 77. Average ≈ **55–60 per KO**.
- Tepig (Medium Slow) thresholds:

  | Level | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 |
  |---|---:|---:|---:|---:|---:|---:|---:|---:|
  | Total exp | 560 | 742 | 974 | 1261 | 1613 | 2035 | 2535 | 3121 |
  | From 570 (now) | 0 | +172 | +404 | +691 | +1043 | +1465 | +1965 | +2551 |
  | ≈ KOs at ~55 | 0 | 3 | 7 | 13 | 19 | 27 | 36 | 46 |

- Lillipup (Medium Fast, L3, exp 57) is **not** trained in this loop; it stays as backup.
- Incident EV yield: Patrat / Lillipup +1 Atk, Purrloin +1 Spe.

## Loop design (typed reader state, no OCR)

State fields to read (SoulSilver schema): `position` (zone, x, y), `team` (hp, level, moves + pp),
`battle` (kind wild/trainer, battlers ally_left / foe_left with hp + moves), `bag`, `screen.kind`, messages.

1. **Bounce in the grass** — alternate `left` / `right` between two adjacent grass tiles
   (e.g. (748,642) ↔ (749,642)); every step into grass rolls an encounter. Verify each step with the position
   read; never step out of grass.
2. **Battle (wild only)**
   - Move: **Ember** while PP > 0 (40 BP, STAB); else **Tackle**; from Lv 15 **Flame Charge** over Ember.
     Route 2 species are all neutral to Fire.
   - HP rule: active HP ≤ **35 %** → **RUN** (no potions in bag; user: "just run"). If RUN fails, attack anyway.
   - Never touch BAG (no catching — this is XP, not balls).
   - Advance text with A / `advance_dialogue`; exit when `screen.kind == overworld`.
3. **Heal-trip trigger** — after a battle: Tepig HP < **50 %** or Ember PP ≤ **5** → heal trip
   (the Center restores HP and PP).
4. **Heal trip** — Accumula Pokémon Center (zone 398):
   - zone 319 warp **(761,647)** → gate 320 (lands (1,4)).
   - gate 320: walk the east door strip **(15,4–15,6)** → warp to 397 (warp 5 at (768,647)).
     ⚠ **OPEN:** in the 2026-12-19 probes this warp did not trigger — walked (15,4),(15,5),(15,6) and
     re-entered from (14,4); zone stayed 320. Re-check with the typed reader / screen.
   - 397: goto (796,658), step up onto door tile (796,657) → zone 398.
   - 398: goto (7,12), face up (blocked desk tile) → A on nurse → YES → advance → confirm `team` HP == max
     → goto (7,19), step down → 397.
   - return 397 → warp (768,647) → 320 → (1,4) → 319 at (760,648) → goto grass (748,642).
   - Save in-game after a successful cycle (X → SAVE → YES; wait until "Saving..." is gone).
5. **Stop** — Tepig hits the target level (15 → Flame Charge, 17 → Pignite), or a user stop. Then heal,
   save, and go back to the Route 2 trainers.

## Existing code (blind / pre-reader versions)

- `tools/agent/w5farm.py` — `heal()`, `farm()`, `battle()`; the open gate-warp issue lives in `hop()`.
- `tools/agent/w5fast.py` — RAM-only driver: `pos`, `state`, `party`, `step`, `goto` (BFS + learned-block
  overlay `.w5_blocked.txt`).
- `tools/g5rom.py` / `tools/g5nav.py` — ROM collision grid + path walker.

## Safety

- Wild only: if a trainer/script interrupt appears, abort the loop to a manual check.
- No catching, no bag actions.
- Save after each heal cycle.
