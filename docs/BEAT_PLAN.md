# How to Beat Pokémon White — Run Plan

> **Speed mode (2026-12-19):** the goal is to be first — skip optional trainers, optional areas and item sweeps;
> fight only required battles and on-path gates. The boss tables and routes below remain the reference.
> Farm/level budget: `docs/FARM_PLAN.md`; catch/kill roster: `docs/CATCH_KILL_PLAN.md`.

Target: **first Hall of Fame entry** (Elite Four -> N's Castle -> catch Zekrom -> beat N -> beat Ghetsis ->
credits). Alder is post-game only and is an optional stretch goal. See `docs/GAME_INFO.md` for facts and
sources.

## 0. Rules and play protocol

- New game, no cheats, no RAM edits, no save edits, no save-state rewinds. In-game saves only.
- Play through the MCP tools only. Since 2026-12-19 the typed Gen 5 RAM driver (`tools/agent/w5ram.py`) is the
  primary reader (position, party/battle HP-PP, dialogue/menu text); screenshots are a fallback only. OCR is
  retired from the play loop.
- Dialogue: send **one `press_a` per `act` call** (or a short chain with `wait` between presses) and check the
  screen. Fast chains of `press_a` can be dropped. Walking uses `hold_*` actions and works in chains.
- Menus: open with **X**. Battle: touch FIGHT (128,80), then move slot 1 (64,60) or slot 2 (192,60).
- When the game asks **"Launch C-Gear communications?"**, answer **No**.
- Save in-game often: X -> SAVE -> YES, then wait with `wait_long` ×8 until `Saving...` is gone (bottom screen
  back to C-Gear/overworld). Copy `~/.ai-plays-online/saves/white.dsv` to `evidence/` after each badge and
  before the League.
- Keep `notes/NOTES.md` and `CHANGELOG.md` current. Update the status after each session.
- If a battle looks bad, use healing items and switch; do not reset. A blackout returns you to the last
  Pokémon Center with your party healed (losing money, not the run).

## 1. Current position (2026-12-16)

- Just left the player's house in **Nuvema Town**. Got the **Xtransceiver** from Mom.
- Party: **Tepig Lv 6** (Tackle, Tail Whip; learns Ember at 7 today). Money $500. 0 badges.
- Bianca walked toward her house on the left/south-west. **Next action: follow Bianca into her house** and
  trigger the talk with her father (required before the lab), then go to **Professor Juniper's lab**
  (north-west building with the fence; Cheren waits outside).

## 2. Team plan (core six + helpers)

Type coverage goal: cover Tepig/Emboar's weaknesses (Water, Ground, Flying, Psychic) and the League.

| Role | Pokémon | Where / when | Key moves | Beats |
|---|---|---|---|---|
| Fire/Fighting starter | **Emboar** (Tepig -> Pignite 17 -> Emboar 36) | Start | Flame Charge, Arm Thrust / Brick Break, Rollout/Heat Crash, Flamethrower (43), Flare Blitz (62); Hammer Arm via Move Reminder | Burgh, Brycen, Grimsley, Lenora, N's Klinklang/Zoroark/Vanilluxe, Ghetsis Bisharp/Hydreigon |
| Grass special | **Lilligant** (Petilil + Sun Stone) | Catch Petilil Lv 14–17 in Pinwheel Forest interior (after Lenora); Sun Stone from Nimbasa City (top floor, building north of Pokémon Center). Petilil learns Sleep Powder 10, Giga Drain 26; use the Sun Stone at Lv 26–27 | Sleep Powder, Giga Drain, Quiver Dance (Lv 28), Petal Dance (46), Leech Seed/Synthesis; TM86 Grass Knot | Clay, N's Carracosta, Ghetsis Seismitoad, Marshal (with Quiver Dance) |
| Ground/Dark | **Krookodile** (Sandile -> Krokorok 29 -> Krookodile 40) | Catch Sandile Lv 15–18 on Route 4 or Lv 19–22 in Desert Resort | Crunch, Dig (level/TM28 Route 4), Rock Slide (TM80) or Rock Tomb (TM39), Bulldoze (TM78), Brick Break | Elesa, Shauntal, Caitlin, N's Reshiram (Rock/Dig), Ghetsis Cofagrigus/Bisharp |
| Ice special | **Vanillish -> Vanilluxe** (Vanillite 20–23 Cold Storage; Vanillish 35; Vanilluxe 47) | Catch Vanillite in Cold Storage (Driftveil) | **Ice Beam (Lv 36)**, Icy Wind, Avalanche, Mirror Shot, Blizzard at 53; TM79 Frost Breath | Skyla, Iris (all dragons), N's Archeops, Ghetsis Hydreigon |
| Electric/Bug | **Galvantula** (Joltik -> Galvantula 36) | Catch Joltik Lv 24–27 in Chargestone Cave | Electro Ball (29), Thunder Wave, Sucker Punch (46), Struggle Bug TM76; Discharge 54 / Bug Buzz 60 if trained; TM25 Thunder ($70k, Icirrus) optional | Skyla, Shauntal's Jellicent, Ghetsis Seismitoad/Hydreigon (Bug move if available) |
| Ghost/Fire special | **Chandelure** (Litwick -> Lampent 41 -> Chandelure with Dusk Stone in Mistralton Cave, needs Surf + Strength; Lampent works if no stone) | Catch Litwick Lv 26–29 in Celestial Tower (before Skyla) | Shadow Ball, Hex, Flame Burst/Will-O-Wisp; TM30 Shadow Ball (Relic Castle B2F) if needed; Fire moves | Caitlin, Shauntal, Burgh, Brycen, Ghetsis Cofagrigus/Bisharp/Eelektross |

Helpers / rotation:
- **Pansage** (gift, Lv 10, Dreamyard, before Striaton Gym): beats Cress's Panpour. Keep as backup or rotate.
- **Lillipup** (Route 1/2) and **Roggenrola** (Wellspring Cave): early muscle/backup; not required long term.
- **Swanna** (Ducklett Lv 22–25 on Driftveil Drawbridge shadows; evolves 35): Water/Flying HM helper (Surf, Fly)
  and strong vs Ground/Fighting. Swap it in for HM travel or when a Water/Flying attacker helps; its Ice/Flying
  coverage is useful, but it is frail (4× weak to Electric).
- **Cryogonal** (Twist Mountain, Lv 28–31) or **Cubchoo** (Twist Mountain, Lv 28, evolves to Beartic at 37); wild **Beartic** is in Dragonspiral Tower (Lv 33). Extra Ice options for Iris if Vanillish is behind.
- Keep party size 5–6 with open PC space. Use Exp. Share/Lucky Egg on new catches.

## 3. Stage-by-stage plan

### Gym puzzle quick answers

| Gym | Puzzle answer |
|---|---|
| Striaton | Stand on the type panel that beats the shown type. For Cress (Water): stand on the Grass panel. |
| Nacrene | Library puzzle: read the books/examine the shelves in order; the last bookcase has the hidden switch that opens the stairs. |
| Castelia | Honey maze: walk through the honey, press the floor switches, and check the Harlequins hiding under the floor to open the path to Burgh. |
| Nimbasa | Roller-coaster: press the track switches at junctions to change direction; pick the path that reaches Elesa. |
| Driftveil | Lift maze: use the lifts and switches to reach the key lift (the one near the traffic cone), then ride it down to Clay. |
| Mistralton | Cannon maze: use the cannons to cross gaps; pick the cannon path that climbs to Skyla. |
| Icirrus | Ice slide: slide across ice, step on colored switches to turn curved pieces, and use ramps to cross gaps. |
| Opelucid | Dragon statues: hop on floor switches to move the dragon heads/arms and make a path north to Iris. |

### Stage A — Nuvema Town to Trio Badge (Striaton City)
1. Follow Bianca into her house (west/south-west of player's house), watch her father scene. Required.
2. Go to Professor Juniper's lab (north-west), talk to Cheren and Juniper. Get **Pokédex** and **Town Map**.
3. Walk north to **Route 1**. Professor Juniper gives the catching tutorial and **5 Poké Balls**.
   Catch a **Lillipup** (Lv 2–4) if useful, then reach **Accumula Town**.
4. Accumula: watch Ghetsis's speech, beat **N** (Purrloin Lv 7), get the Pokémon Center tour and shop.
   Buy a few Potions/Poké Balls when money allows.
5. **Route 2** -> **Striaton City**. Beat Bianca and Cheren at the Trainers' School (Cheren battle makes Cilan
   return to the gym).
6. **Dreamyard** (east of Striaton): get the gift **Pansage Lv 10**. Train Tepig to Lv 12+ (Ember at 7,
   Flame Charge at 15). Tepig evolves at 17, but the gym is at Lv 12–14; Pansage is the main answer.
7. **Striaton Gym**: leader is **Cress** (Water): Lillipup Lv 12, Panpour Lv 14. Puzzle: walk onto the type
   that beats the shown type. Use Pansage (Vine Whip/Leech Seed? use its Grass moves) and Tepig; heal with
   Potions. Win **Trio Badge** and **TM83 Work Up**.
8. Required afterwards: exit gym, Fennel gives **HM01 Cut**. Go east to **Dreamyard**, cut the tree, beat the
   two Plasma Grunts (consecutive single battles: Patrat Lv 10, then Purrloin Lv 10; save first), watch
   Munna/Musharna and get Dream Mist. Return to Fennel: get the **C-Gear**. Route 3 opens.
   Note: the C-Gear now sits on the bottom screen; use X for menus. When it asks "Launch C-Gear
   communications?", answer No. (The Sage's TM75 Swords Dance gift in Dreamyard is post-game only.)

### Stage B — Basic Badge (Nacrene City)
1. **Route 3**: Cheren battle (Lv 12/14); Day Care/Preschooler area; **Wellspring Cave** stolen-Pokémon
   event with Cheren (mandatory tag Double Battle vs two Grunts; save first, keep two strong Pokémon).
   Optional pickups: TM46 Thief, TM47 Low Sweep, Roggenrola.
2. **Nacrene City**: N battle outside the gym; heal at Center.
3. **Nacrene Gym (Lenora, Normal)**: Herdier Lv 18, Watchog Lv 20 (Intimidate, Hypnosis, Retaliate).
   Pignite should be Lv 18–20 with **Arm Thrust** (Fighting, Lv 17) and/or TM47 Low Sweep. Heal status
   with Awakening/Full Heal or switch after Hypnosis. Win **Basic Badge** and **TM67 Retaliate**.
4. Mandatory: Team Plasma steals the Dragon Skull from the museum. Chase four Grunts through **Pinwheel
   Forest** with Burgh; recover the skull; Gorm appears and Lenora/Burgh arrive. Bianca gives the
   **Dowsing MCHN**.
5. In **Pinwheel Forest interior** (during/after the chase, before leaving for Castelia): catch **Petilil**
   (Lv 14–17). Do not trade it in Nacrene. Optional TMs here: TM22 Solar Beam, TM86 Grass Knot.
   Also catch **Throh** (Lv 12–15) if you want a Fighting backup.
6. Cross **Skyarrow Bridge** to **Castelia City**. Save and heal.

### Stage C — Insect Badge (Castelia City)
1. Burgh is not in his gym. Go with Bianca/Iris to **Prime Pier**: Bianca's Munna is stolen. Chase the Plasma
   Grunt, then clear three Grunts in the building across from the gym. Ghetsis returns Munna. Gym opens.
2. Optional but useful: **Battle Company** (Castelia): beat trainers on 47F/55F; pick up Revive (47F),
   Hyper Potion (55F) and **Exp. Share** from disguised President Geoff (55F). Give Exp. Share to Petilil.
3. **Castelia Gym (Burgh, Bug)**: Whirlipede Lv 21, Dwebble Lv 21, Leavanny Lv 23. Pignite with Flame
   Charge/Ember sweeps; watch Dwebble's Rock moves and Leavanny's Razor Leaf. Aim Lv 21–24. Win **Insect
   Badge** and **TM76 Struggle Bug**.
4. Leaving Castelia: Bianca battle at the gate. **Route 4** opens. Get **TM28 Dig** from a house on Route 4
   and **TM39 Rock Tomb** in the south-west corner of **Desert Resort**. Catch **Sandile** (Route 4 Lv 15–18
   or Desert Resort Lv 19–22). Optional: Scraggy (Route 4) as a Psychic-immune backup, Sigilyph (Desert
   Resort Lv 20, 10%), fossil in Relic Castle 1F–2F (Cover -> Tirtouga or Plume -> Archen; one only).
   Doctor Jerry near the Desert Resort entrance heals your team repeatedly after you beat him.
5. At the Nimbasa gate: Professor Juniper gives **10 Ultra Balls**. Cheren battle before Nimbasa. Buy
   Hyper Potions/Revives now unlocked (3 badges). Money for the Icirrus TMs can wait.

### Stage D — Bolt Badge (Nimbasa City)
1. **Nimbasa City**: beat the Plasma grunts harassing the Day-Care Man (Watchog/Trubbish Lv 18) -> get the
   **Bicycle**. Trigger the Bianca/her-father/Elesa scene; trigger **N's Ferris-wheel event** with Elesa.
2. Get the **Sun Stone** from the top floor of the building north of the Pokémon Center (man with blue hair).
   Optional: HM04 Strength from the house north of the Battle Institute (not required for the main story).
3. Train Petilil: let it learn Sleep Powder and Giga Drain, then use the Sun Stone to get **Lilligant**.
   Lilligant learns **Quiver Dance at Lv 28**. Level Sandile to 25–28 with Dig TM28 and Rock Tomb TM39.
4. **Nimbasa Gym (Elesa, Electric)**: Emolga Lv 25 ×2 (Electric/Flying; Ground immune!) and Zebstrika Lv 27
   (Electric; Volt Switch, Flame Charge). Use **Rock Tomb on Emolga** (2×), **Dig on Zebstrika** (2×); do
   not use Electric or Ground on Emolga. Heal between Emolga swaps. Aim Lv 25–28. Win **Bolt Badge** and
   **TM72 Volt Switch**.

### Stage E — Quake Badge (Driftveil City)
1. **Route 5**: Cheren battle; Alder introduction; mandatory **Double Battle with Cheren vs two Preschoolers**
   (save first). Optional: catch Solosis (White-only) or Trubbish; TM43 Flame Charge is later (Tubeline Bridge).
2. **Driftveil City**: Team Plasma escapes to **Cold Storage**. Clear eight Grunts with Cheren. In Cold
   Storage catch **Vanillite Lv 20–23** (also give Exp. Share/Lucky Egg). Cross **Driftveil Drawbridge**
   shadows to catch **Ducklett Lv 22–25** for Swanna (if using it). (Cold Storage's TM01 Hone Claws gift from
   the Sage is post-game only.)
3. **Driftveil Gym (Clay, Ground)**: Krokorok Lv 29, Palpitoad Lv 29, Excadrill Lv 31. Use **Lilligant**
   (Quiver Dance + Giga Drain; keep HP high; watch Excadrill Rock Slide) or Swanna/Water moves. Aim Lv 29–31.
   Win **Quake Badge** (TM78 Bulldoze comes later from Clay at Chargestone Cave entrance).
4. Leaving Driftveil: Bianca battle; she gives **HM02 Fly**. Next stop **Route 6** -> **Chargestone Cave**.

### Stage F — Jet Badge (Mistralton City)
1. **Route 6**: at the Galvantula web, Clay clears it and gives **TM78 Bulldoze**; receive Lucky Egg from
   Professor Juniper inside **Chargestone Cave**. Catch **Joltik Lv 24–27** (evolves to Galvantula at 36).
   Traverse the floating-stone/magnetic puzzle to **Mistralton City**. Optional: TM84 Poison Jab on Route 6.
2. Meet Cedric Juniper. Go north via **Route 7** to **Celestial Tower**: climb, ring the bell (required for
   Skyla), catch **Litwick Lv 26–29** (Ghost/Fire special attacker). Train Vanillite to Lv 35 (Vanillish) and
   Lv 36 (learns **Ice Beam**). Joltik to 36 for Galvantula; Ducklett to 35 for Swanna if used.
3. **Mistralton Gym (Skyla, Flying)**: Swoobat Lv 33, Unfezant Lv 33, Swanna Lv 35. Use **Galvantula**
   (Electro Ball/Thunder Wave/Struggle Bug) and **Vanillish** (Ice Beam 2× on Swoobat/Unfezant; neutral on
   Swanna), plus Krokorok's **TM39 Rock Tomb** (from the Desert Resort). TM80 Rock Slide is in Mistralton Cave
   and needs Surf + Strength (Surf comes from Alder in Stage G), so it cannot help here. Win **Jet Badge**
   and **TM62 Acrobatics**. N appears outside.
4. From here, buy TMs sparingly; Icirrus PokéMart sells Blizzard/Thunder/Fire Blast for $70,000 each if rich.

### Stage G — Freeze Badge (Icirrus City)
1. **Route 7** -> **Twist Mountain**: Cheren battle at the entrance (Lv 33s/35); Alder gives **HM03 Surf**.
   Traverse Twist Mountain to **Icirrus City**. Optional: catch Cryogonal (Twist Mountain, Lv 28–31) or
   Cubchoo (Twist Mountain, Lv 28, evolves to Beartic at 37) as extra Ice types.
2. **Icirrus Gym (Brycen, Ice)**: Vanillish Lv 37, Cryogonal Lv 37, Beartic Lv 39. Use **Emboar** (Flame
   Charge, Arm Thrust, Brick Break TM31 from Icirrus) and **Lampent/Chandelure** (Fire moves). Watch
   Beartic's Icicle Crash and Cryogonal's Reflect. Aim Lv 37–39. Win **Freeze Badge** and **TM79 Frost Breath**.
3. Story after badge: Shadow Triad sends you to **Dragonspiral Tower**; climb with Cheren/Brycen, beat Plasma
   Grunts, reach the top. In White, N awakens **Reshiram** and leaves. Optional: catch Beartic (Lv 33) there.
4. Return to **Relic Castle** (B1F–B5F now open): beat Ryoku and Grunts; grab the **Sun Stone** (B4F) if
   missed and **TM30 Shadow Ball** (B2F). Then go to **Nacrene Museum**: Lenora gives the **Dark Stone**
   (required).
5. **Route 8** -> **Moor of Icirrus** (Strength optional) -> **Tubeline Bridge**: Bianca battle; Ghetsis
   confronts you; TM43 Flame Charge on the bridge -> **Route 9** -> **Opelucid City**.

### Stage H — Legend Badge (Opelucid City, Iris)
1. **Opelucid City**: Ghetsis speech; Drayden/Iris explain the twin dragons.
2. **Opelucid Gym (Iris, Dragon)**: Fraxure Lv 41 (Dragon Rage = flat 40 damage; Dragon Dance/Dragon Tail),
   Druddigon Lv 41, Haxorus Lv 43 (Dragon Dance, Dragon Tail). Use **Vanillish Ice Beam** (Lv 36+; Ice 2×),
   **TM79 Frost Breath** (always crit) on other Ice users, or Beartic/Cryogonal. Watch Haxorus after Dragon
   Dance; heal with Hyper Potions. Aim Lv 41–44. Win **Legend Badge** and **TM82 Dragon Tail**.
3. At the north gate, Professor Juniper gives the **Master Ball**. Keep it for Zekrom.
4. **Route 10**: Cheren battle (Lv 43s/45). After the battle Cheren heals you; Bianca gives **3 Max Revives**.
5. **Badge-check gates** (all 8 badges open the way) -> **Victory Road** (TM02 Dragon Claw 3F, TM12 Taunt;
   use Repels; heal at the League Pokémon Center) -> **Pokémon League**.

### Stage I — League preparation (before entering the Elite Four)
1. Team target: **Emboar, Lilligant, Krookodile, Vanillish/Vanilluxe, Galvantula, Chandelure/Lampent** at
   **Lv 50–52** (mid-50s is safer). Use Audino grinding in shaking grass on Route 10/Victory Road, or battle
   trainers in Victory Road, with Lucky Egg/Exp. Share on the lowest levels.
2. Moves checklist:
   - Emboar: strong Fire + Fighting moves (Flame Charge/Flamethrower, Arm Thrust/Brick Break/Hammer Arm).
   - Lilligant: Sleep Powder, Quiver Dance, Giga Drain, Petal Dance (if Lv 46).
   - Krookodile: Crunch, Dig/Bulldoze, Rock Slide/Rock Tomb, Brick Break.
   - Vanillish: Ice Beam, Frost Breath, Icy Wind/Mirror Shot; evolve to Vanilluxe at 47 if possible.
   - Galvantula: Electro Ball, Thunder Wave, Sucker Punch, Struggle Bug; Thunder if bought.
   - Chandelure/Lampent: Shadow Ball, Flame Burst/Will-O-Wisp, Hex; TM30 Shadow Ball.
3. Items: 15+ Hyper Potions, 10+ Revives, 10+ Full Heals/Awakenings, 20+ Ultra Balls (Juniper gave 10),
   plus Dusk Balls if available. Put **Master Ball** in the bag. Save at the League Center, copy save to
   `evidence/`. Make sure at least one party slot is free and PC has space before the finale (for Zekrom).

### Stage J — Elite Four (any order; each has 4 Pokémon)

| Member | Type | Team (Lv) | Plan |
|---|---|---|---|
| **Shauntal** | Ghost | Cofagrigus 48, Jellicent 48, Golurk 48, Chandelure 50 | Krookodile **Crunch** (Dark 2×) and Dig/Rock Slide; Chandelure Shadow Ball; Lilligant Giga Drain on Jellicent. Watch Cofagrigus Mummy/Will-O-Wisp and Chandelure's Fire Blast. |
| **Grimsley** | Dark | Scrafty 48, Liepard 48, Krookodile 48, Bisharp 50 | Emboar Fighting moves 2× (4× on Bisharp); Krookodile Dig/Brick Break; heal paralysis/status. Emboar resists Dark. |
| **Caitlin** | Psychic | Reuniclus 48, Musharna 48, Sigilyph 48, Gothitelle 50 | Krookodile is **immune to Psychic**; use Crunch 2×. Chandelure Shadow Ball 2×. Watch Sigilyph's coverage moves. |
| **Marshal** | Fighting | Throh 48, Sawk 48, Conkeldurr 48, Mienshao 50 | Lilligant Quiver Dance + Petal Dance/Giga Drain with Sleep Powder; Swanna Aerial Ace/Fly if in party (watch Rock moves). Chandelure Shadow Ball is neutral damage. Heal often; Marshal hits hard. |

- Heal with items between battles if the game lets you stay in the League; save before the Champion's room.
- After all four, inspect the central statue, enter the Champion's room, and follow the N's Castle event.

### Stage K — N's Castle, Zekrom, N, Ghetsis

**N's Castle prep**
- 2F: Anthea heals your party. Collect **Max Potion** (2F east).
- 3F: PC, **Max Revive** (center room), **Ultra Ball** from the Plasma Grunt (west room); a Grunt can warp you
  to the League Pokémon Center and back.
- 4F: **Rare Candy** (N's room) and **Full Restore** (center room). Take all five; the castle closes after
  Ghetsis.
- Save before the throne room if possible. Keep one open party slot for Zekrom.

**Zekrom (Lv 50, Dragon/Electric, required)**
- It appears in the throne room; it must be caught to proceed. If KO'd or fled from, it respawns immediately.
- Use the **Master Ball** (safest). If not using it, throw Ultra/Dusk Balls and keep healing.
- After capture, you may add Zekrom to the party (it becomes slot 1 and leads) or send it to the PC. N fully
  heals the party before the battle.

**N (White team)**

| Pokémon | Lv | Type | Answer |
|---|---:|---|---|
| Reshiram | 52 | Dragon/Fire | **Zekrom Dragon Breath** (2×), Krookodile **Rock Slide/Dig** (2×), or Vanillish Ice Beam (neutral) |
| Carracosta | 50 | Water/Rock | Lilligant **Giga Drain** (4×), Emboar Fighting (2×) |
| Vanilluxe | 50 | Ice | Emboar Fire/Fighting (2×), Krookodile Rock Slide (2×) |
| Archeops | 50 | Rock/Flying | Vanillish **Ice Beam** (2×) or Galvantula Electric (2×); Defeatist weakens it at low HP |
| Zoroark | 50 | Dark | Emboar Fighting (2×); Illusion may disguise it as N's last Pokémon — its real type is still Dark |
| Klinklang | 50 | Steel | Emboar Fighting (2×); Krookodile Dig (2×) |

**Ghetsis (White team)**

| Pokémon | Lv | Type | Answer |
|---|---:|---|---|
| Cofagrigus | 52 | Ghost | Krookodile **Crunch** (2×) or Chandelure **Shadow Ball** (2×); avoid contact moves (Mummy) |
| Bouffalant | 52 | Normal | Emboar **Arm Thrust/Brick Break** (2×) |
| Seismitoad | 52 | Water/Ground | Lilligant **Giga Drain/Petal Dance** (4×) |
| Bisharp | 52 | Dark/Steel | Emboar Fighting (4×) or Krookodile Dig (2×) |
| Eelektross | 52 | Electric | Levitate = no weakness; use neutral strong moves: Chandelure Shadow Ball/Flamethrower, Vanillish Ice Beam, Emboar Flamethrower, Krookodile Crunch. Do not use Ground. |
| Hydreigon | 54 | Dark/Dragon | Vanillish **Ice Beam** (2×), Emboar Fighting (2×), Zekrom Dragon Breath (2×), Galvantula Bug move (2×) |

- Ghetsis uses Full Restores. Keep hitting hard and heal when below half HP.
- Some guides say the game fully restores the party between N and Ghetsis; other sources say it does not.
  **Do not depend on it.** Enter N's battle near full HP/PP and keep healing items.
- After Ghetsis: Hall of Fame records the party, credits roll. Let the credits finish and save when the game
  returns to Nuvema Town. Copy the final save to `evidence/` and record the final team in the changelog.

### Optional post-game — Champion Alder (stretch goal only)
- Requires Elite Four rematch (six Pokémon each, Lv 71–73) and Alder: Accelgor 75, Bouffalant 75, Druddigon 75,
  Vanilluxe 75, Escavalier 75, Volcarona 77. Needs a Lv 75+ team; not part of the first Hall of Fame target.

## 4. Story gate checklist (do not skip these)

- [ ] Nuvema: Bianca at her house (father argument) before the lab.
- [ ] Striaton: Dreamyard monkey before gym -> Trio Badge -> Fennel gives Cut -> Dreamyard tree cut + 2 Grunts
      -> return to Fennel for C-Gear.
- [ ] Route 3: Wellspring Cave stolen-Pokémon event + tag Double Battle with Cheren.
- [ ] Nacrene: N battle outside gym -> Lenora -> Dragon Skull chase in Pinwheel -> recover skull -> Dowsing MCHN.
- [ ] Castelia: Prime Pier Munna event + 3 Grunts -> Burgh -> Bianca battle at exit.
- [ ] Route 4/Nimbasa: Cheren battle -> Juniper's 10 Ultra Balls -> Day-Care Man event -> Bianca father scene ->
      N Ferris-wheel event -> Elesa.
- [ ] Route 5: Cheren -> Alder intro -> Double Battle with Cheren -> Driftveil Cold Storage 8 Grunts -> Clay ->
      Bianca battle + HM02 Fly.
- [ ] Route 6/Chargestone: Clay gives TM78 Bulldoze -> Juniper Lucky Egg -> Mistralton -> Celestial Tower bell
      -> Skyla.
- [ ] Route 7/Twist Mountain: Cheren battle -> Alder gives HM03 Surf -> Icirrus -> Brycen -> Dragonspiral Tower
      (N awakens Reshiram) -> Relic Castle (Ryoku) -> Lenora gives Dark Stone at Nacrene Museum.
- [ ] Route 8/Tubeline/Route 9: Bianca battle -> Ghetsis scene -> Opelucid -> Iris -> Juniper gives Master Ball
      at north gate -> Route 10 Cheren battle (Cheren heals, Bianca gives 3 Max Revives).
- [ ] Victory Road -> League -> Elite Four -> N's Castle (collect all five items) -> catch Zekrom -> N -> Ghetsis
      -> Hall of Fame + credits.

## 5. Proof checklist for the repo

- `evidence/`: ROM hash, app/Java versions, app logs, screenshots of badges and Hall of Fame, save backups
  (`save-<date>-<badge>.dsv`), final Hall of Fame screenshot, final save backup.
- `CHANGELOG.md`: entry for each session with badges, team levels, location, and next step.
- `notes/NOTES.md`: current team, moves, badges, location, play time.
