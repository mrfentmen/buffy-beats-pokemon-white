# Speed plan — Route 2 farm cut, level budget, runbook (v3, 2026-12-19)

Status: **planning only — do not send game input yet.** Waiting on the typed Gen 5 RAM reader
(`tools/agent/w5ram.py`) to go live; pre-flight in §6.

## 0. Speed doctrine (what changed)

**Speed is the priority — we want to be first.** Speed mode supersedes the thorough-run rules:

- **Required battles only.** Fight story/gate battles and on-path trainers that cannot be walked around; skip
  optional trainers, optional areas, item sweeps, Dowsing MCHN detours and Rare Candy hunts.
- **No normal-grass farming.** Route 2 grass pays ~35.6 EXP/KO at Lv 10 down to ~22.9 at Lv 15 (Gen V scaled
  formula). After the Trio Badge, **shaking-grass Audino** pays ~530–990 EXP per KO (10–20×). Farm only when a
  level gap actually blocks a boss, and then with Audino.
- **Minimal team.** 5 core catches + Zekrom (see `docs/CATCH_KILL_PLAN.md`); skip every optional catch.
- **Checkpoint saves only** (before bosses/captures, after badges, on stop) instead of after every battle.
- Every optional battle costs ~15–30 act calls of text/turns. The old 52-KO Route 2 farm was ~600–1000 calls;
  cutting it is the single biggest time save available.

## 1. State (06:00 save)

- Zone **320 Accumula Gate**, tile (15, 6).
- **Tepig Lv 10**: 11/33 HP, exp 570, Impish. Tackle 33/35 · Tail Whip 30/30 · Ember 24/25 · Odor Sleuth 40/40.
- **Lillipup Lv 3**: 15/15 HP; untrained tag-along.
- Money 4612 · 0 badges · Pokédex 6 · play time 12:42 · bag: no Potions. Backup `evidence/save-2026-12-19-0600.dsv`.

## 2. Farm budget — **0 KOs** (default)

Path simulation: Gen V scaled formula, trainer ×1.5; BW base EXP Snivy/Oshawott **28**, Patrat 51, Lillipup 55,
Purrloin 56, Panpour **63**. Order: 3 Route 2 trainers → Bianca → school Cheren → gym trainers Maxwell, Tia → Cress.

**0 grass KOs (default):**

| Fight | Tepig after |
|---|---|
| Jimmy Patrat 7 | L10, exp 650 |
| Mali Purrloin 7 | L10, 738 |
| Roland Lillipup 7 | L11, 825 |
| Bianca Lillipup 6, Snivy 7 | L11, 925 |
| Cheren Oshawott 8, Purrloin 8 | L12, 1071 |
| Maxwell Lillipup 11 | L12, 1240 |
| Tia Patrat 10, Purrloin 10 | L13, 1504 |
| Cress Lillipup 12 | L14, 1689 |
| Cress Panpour 14 | L14, 1954 (81 short of L15) |

Grass-KO options (same fight list):

| Route 2 grass KOs | Tepig at Cress | After Cress | Cost |
|---:|---|---|---|
| **0 (default)** | L13–14 | L14 (1954) | free; Pansage L10 beats Panpour |
| 12 (safety) | L14 | L15 | ~18 Embers, 1 Center trip |
| 22 (hard cap) | L14–15 | L15 | Flame Charge learned at Tia; 2 Center trips |
| 35 / 52 / 101 (old v2) | — | L16 / L17 / — | do not do |

**Decision: default 0 KOs.** Walk around grass tiles where the path allows (grass steps are random encounters);
any encounter that happens anyway is a free KO. If Cress looks risky (Tepig low, no heals), the safety option
is **12 KOs → L12**; never more than 22.

Note: after Cress Tepig is L14 (81 XP short of Flame Charge) — the next battle (Fennel's Dreamyard grunts)
gives it immediately. No farming needed.

## 3. Optional safety farm loop (only if chosen)

- Bounce (748, 642) ↔ (749, 642); each step verified by `state()` position.
- **Ember** while PP > 0; **Tackle** if Ember is 0; **Flame Charge** only if Lv 15+ already.
- HP ≤ 35 % max → **Run** (verified entry from `state().screen.entries`); if Run fails, attack once.
- Heal trip if HP < 50 % or Ember PP ≤ 5. 12 KOs ≈ 18 Embers (under one 25-PP bar), ~1 Center trip.
- No Bag, no catching, no switching. Abort on any trainer battle or non-wild screen.
- Save after the heal trip.

## 4. Heal trip — Accumula Pokémon Center (zone 398)

**First action after the reader is live: heal Tepig 11/33 at the Center** (also restores Ember PP). Route:
319 → gate **320** → Accumula Town **397** → Center **398**.

1. From the gate exit to Route 2 / 319, `go_to` the warp to 320 (`state()["exits"]`, `target_zone == 320`).
2. In 320: `go_to` the warp to 397. ⚠ **OPEN v1 issue:** probes walked (15,4), (15,5), (15,6) and re-entered
   (14,4) without the warp firing. `w5ram` now crosses warp outer edges with verified steps — re-test on the
   isolated copy. Fallback: exit to 319, walk Route 2 side around to Accumula Town; record the working route.
3. In 397: `go_to` (796, 658), step **up** onto the Center door (796, 657) → zone 398.
4. In 398: `go_to` the nurse (`person:<id>`) → `interact` → advance → `choose("option:yes")` → advance →
   **verify `team` HP == max_hp and PP == max_pp**.
5. Exit: `go_to` (7, 19), step down → 397 → warp (768, 647) → 320 (1, 4) → 319 (760, 648).
6. Save via `save_game()`, confirm `save_confirmed`.

## 5. Audino budget — only real farm after badge 1

Shaking grass opens after the Trio Badge. Audino: base EXP 390, wild, the large majority of shaking-grass
encounters; a shaking patch appears about 10 % per 20 steps in normal grass and Repel does not remove it.

| Point | EXP per Audino |
|---|---:|
| Lp 15 vs Audino L10 | 531 |
| Lp 20 vs Audino L12 | 552 |
| Lp 25 vs Audino L15 | 670 |
| Lp 30 vs Audino L20 | 989 |
| Lp 42 vs Audino L40 (Victory Road) | 2,954 |

Medium Slow EXP bands and Audino budget (if relying on Audino alone):

| Band | EXP needed | Audino (approx) |
|---|---:|---:|
| L15 → L20 | 3,425 | ~7 |
| L20 → L30 | 16,300 | ~25 |
| L30 → L40 | 34,900 | ~35 (fewer on later routes) |
| L40 → L50 | 60,700 | ~21 on Victory Road |
| L15 → L50 | 115,325 | story battles cover a big chunk — farm only the shortfall |

Hunt loop: stand next to grass, wait for a shaking patch (don't step in normal grass), step in → Audino battle →
**Arm Thrust (Fighting 2×)** / Flame Charge; settle to overworld; repeat. Use Repel while walking between patches.
Multipliers: **Lucky Egg** (Chargestone Cave, Juniper) ×1.5 EXP; **Exp. Share** (Castelia Battle Company 55F,
optional) shares with a non-fighter.

## 6. Pre-flight checklist — needs the reader (no game input until all ticked)

- [ ] `w5ram.py state` on the isolated copy (port 3335): `screen.kind == "overworld"`, party, position, exits.
- [ ] `attack` by move name ("Ember"): PP decrements, live HP drops, battle end returns to overworld.
- [ ] **Trainer battle** on the isolated copy (e.g. Youngster): attack + text + reward + return to overworld
  (trainer battles are still unverified in `w5ram`; the speed path fights trainers immediately).
- [ ] `Run` via `choose` in a wild battle (success + failure path) — only needed for the optional farm.
- [ ] Level-up move prompt: choose new move + replace slot (Flame Charge at 15, Arm Thrust on evolution).
- [ ] Gate warp 320 → 397 via `go_to warp:<i>` (open v1 issue).
- [ ] Heal NPC loop: `interact` nurse → YES → team HP/PP restored.
- [ ] Bag item use (Fresh Water / Oran Berry in battle) — only if we want mid-battle heals at Cress; otherwise skip.
- [ ] Live port 3333: fresh save backup to `evidence/`, then switch the driver live.

## 7. Ordered runbook to Cress (speed)

1. **Heal** at the Accumula Center (Tepig 11/33 → full, Ember 24/25 → 25/25). Save.
2. **Route 2**: exit gate 320 → 319. Walk the road, avoid grass tiles when the path allows. Fight the three
   on-path trainers: **Youngster Jimmy** (Patrat 7) → **Lass Mali** (Purrloin 7) → **Youngster Roland**
   (Lillipup 7): Ember. $112 each.
3. **Bianca** at the Striaton gate: Lillipup 6 + Snivy 7 → Tepig Ember (Snivy's Vine Whip hurts Tepig 2×; heal
   first if Tepig < 60 %). $700.
4. **Striaton City**: skip shopping and item sweeps. Grab the 2 Great Balls only if the talk is on the way.
5. **Dreamyard**: Lass Eri (Purrloin 8 ×2) and Youngster Joey (Patrat 7 ×2 + Lillipup 7); talk to the girl →
   **Pansage Lv 10** gift. (Open question: whether the two trainers must be beaten for the gift — fight them if
   they block or if the girl won't give it; they are ~330 EXP + $240.)
6. **Trainers' School**: Cheren — Oshawott 8 (Oran Berry) + Purrloin 8. Lead **Pansage** (Vine Whip → Oshawott),
   **Tepig** Ember → Purrloin. $800 + 3 Oran Berries. Heal at the Center if Tepig < 60 %.
7. **Striaton Gym**: fight the on-path waiters if they block — Maxwell (Lillipup 11, $440), Tia (Patrat 10 +
   Purrloin 10, $400). Then **Cress**: Lillipup 12 (Bite, Work Up) + Panpour 14 (Water Gun, Work Up).
   - Lead **Pansage** vs Panpour (Vine Whip 2×); Tepig Ember/Flame Charge vs Lillipup.
   - If Tepig is low: Fresh Water (Clyde, 30 HP) / Oran Berries, or switch to Pansage on Lillipup.
   - **Save before Cress.** Win **Trio Badge + TM83 Work Up**. Save + copy to `evidence/`.
8. **Fennel** → HM01 Cut → Dreamyard tree → two Plasma grunts (Patrat 10, Purrloin 10) → Dream Mist →
   **C-Gear**. These two battles take Tepig from L14 to L15 (Flame Charge) if it is not there yet.
9. **Route 3 (Stage B)** with Audino only when a level gap blocks a boss: `docs/BEAT_PLAN.md`,
   `docs/CATCH_KILL_PLAN.md`.

## 8. Stop / abort rules

- Abort to manual check if: unexpected trainer battle during the optional farm; non-Tepig faint; zone mismatch;
  screen kind unexpected after two checks; `go_to` NO_PATH / WARP_FAILED twice; save fail; Tepig HP 0.
- No RAM writes, no save edits, no rewind, no cheats. Blackout = recover from last Center, never restart.

## 9. After Cress — order

- Route 3 → Nacrene → Lenora → Pinwheel (skull chase, catch Petilil on the way) → Castelia → Burgh → Route 4
  (catch Sandile) → Nimbasa (Sun Stone) → Elesa → Driftveil (catch Vanillite) → Clay → Chargestone (Lucky Egg,
  optional Joltik) → Skyla → Twist Mountain → Brycen → Dragonspiral → Relic Castle → Nacrene → Route 8 →
  Opelucid → Iris → Route 10 → Victory Road → League (team to L50–52, Rare Candies only from N's Castle here) →
  E4 → N's Castle → Zekrom → N → Ghetsis → Hall of Fame.
- Catch list + boss answers + money: `docs/CATCH_KILL_PLAN.md`. Route detail: `docs/BEAT_PLAN.md`.
