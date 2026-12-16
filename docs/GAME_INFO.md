# Pokémon White — Game Information Sheet

Facts gathered on 2026-12-16 for this run. Sources are at the end.

## 1. Which game is this?

- **Pokémon White Version** (Nintendo DS, Generation 5, Unova region).
- ROM: `rom/white.nds` — USA/Europe NDSi Enhanced, game code `IRAO`, 256 MiB,
  sha256 `b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6`.
- Save file used by the harness: `~/.ai-plays-online/saves/white.dsv` (in-game saves only).

## 2. What counts as "beating the game"?

The **first Hall of Fame entry** comes after this sequence:

1. Beat all four Elite Four members (Shauntal, Grimsley, Caitlin, Marshal — any order).
2. Enter the Champion's room. N has already beaten Alder. **N's Castle** rises.
3. Go through N's Castle. Catch **Zekrom** (Lv 50, required).
4. Beat **N**. Then beat **Ghetsis** (no save or shop between them).
5. The game records the party in the Hall of Fame and plays the credits.

**Alder is not fought on the first run.** Alder (Lv 75–77) is only fought in the post-game, after beating the
stronger Elite Four rematch team (Lv 71–73). That gives a second Hall of Fame entry. Our mission target is the
first Hall of Fame. Alder is an optional stretch goal only.

## 3. Pokémon White differences (vs Black)

- 8th Gym Leader in Opelucid City is **Iris** (Dragon). Drayden is Black only.
- White-only Pokémon include **Petilil / Lilligant**, **Solosis / Duosion / Reuniclus**,
  **Rufflet / Braviary**, and **Zekrom**.
- At N's Castle, N awakens **Reshiram**, and the player's Dark Stone becomes **Zekrom**. (Black is the reverse.)
- Nacrene City trade: in White, a Lass gives **Cottonee** for a **Petilil**. Do **not** trade away the only
  Petilil you catch — Petilil is our Lilligant for the team. Cottonee is not needed.
- **Zorua is event-only** (needs a fateful-encounter Celebi). Victini and Zoroark are event-only too. Do not
  plan around them.

## 4. Controls and UI

| Action | Input / MCP tool |
|---|---|
| Move, talk, confirm | D-pad + A; `hold_up/down/left/right`, `press_a` |
| Cancel / back | B; `press_b` |
| Open / close main menu | **X** (`press_x`). START does not open the menu in this game. |
| Menu entries | Pokémon, Pokédex, Bag, Trainer Card, Save, Options |
| Ready button | Y (registered Key Items) |
| Battle: FIGHT | Touch bottom screen around (128, 80) |
| Battle: move slot 1 / slot 2 | Touch bottom screen around (64, 60) / (192, 60) |
| Save | X -> SAVE (touch ~192, 92) -> YES (touch ~232, 60). Wait 8+ seconds of game frames. |
| Bag cases | Left/Right switches case: Items, Medicine, TMs & HMs, Berries, Key Items |
| Catch a wild Pokémon | Battle -> BAG -> choose ball -> use on target (cannot catch trainer Pokémon) |
| Switch in battle | Choose POKéMON, pick replacement, then SHIFT (uses the turn) |
| Run from wild battle | RUN (can fail; never works vs a trainer) |
| Use TM | Bag -> TMs & HMs -> TM -> Use -> compatible Pokémon -> confirm replacement |
| Use HM in field | Party menu -> Pokémon -> field move (Cut, Fly, Surf, Strength, Waterfall, Dive) |

- **TMs are reusable** in Generation 5 (and so are HMs). TMs can be re-taught freely.
- HMs in White: **Cut, Fly, Surf, Strength, Waterfall, Dive**. Flash and Rock Smash are ordinary TMs here.
- **Only Cut is required for the main story** (one tree in the Dreamyard). Surf, Fly, Strength are optional
  convenience or optional areas. Do not waste team slots on extra HMs unless useful (Swanna learns Surf + Fly).
- After the Dreamyard episode you get the **C-Gear**. It stays on the bottom screen. Use **X** for the menu.
- When the game asks **"Launch C-Gear communications?"**, answer **No**. Single-player does not need wireless.
- The **Xtransceiver** is a Key Item from Mom. Story calls come automatically. Ignore manual use.

## 5. Saving and free healing

- Save only with **X -> SAVE**. There is no main-story autosave. Do not save during a battle or cutscene.
- Save confirmation takes some seconds. In our harness the game pauses between MCP calls, so wait with several
  `wait_long` actions until the bottom screen goes back to normal (C-Gear / overworld) and `Saving...` is gone.
- Free full healing (HP, PP, status, revives fainted Pokémon):
  - **Mom** in Nuvema Town (player's house).
  - **Pokémon Center nurse** in every city.
  - Route **Doctor / Nurse trainers** after you beat them (talk again). Example: Doctor Jerry in the Desert
    Resort, near the entrance.
  - Route 3 school assistant beside the Day Care.
  - **N's Castle 2F**: Anthea heals the party during the finale.
- Shop unlocks: Potion from start; **Super Potion after 1 badge**; **Hyper Potion and Revive after 3 badges**
  (after Burgh); Max Potion after 7 badges; Full Restore after 8 badges.
- Early free Revives: hidden in Wellspring Cave and Nacrene City, and a visible Revive on 47F of Castelia's
  Battle Company. Early healing items are cheaper than losing a battle.

## 6. Training and useful items

- **Lucky Egg** (held item, ×1.5 EXP): Professor Juniper gives it inside Chargestone Cave during the story.
- **Exp. Share** (held item, shares battle EXP with a non-fighter): 1st copy on Castelia City Battle Company
  55F (beat disguised President Geoff); 2nd copy from Icirrus City Pokémon Fan Club chairman (show a
  qualifying Pokémon; sources differ on the exact level condition, try a Pokémon you trained from a low level).
- **Audino grinding**: Audino appears in rustling/shaking grass after the first badge. It gives 390 base EXP and
  is 70–90% of shaking-grass encounters. A shaking patch appears about 10% per 20 steps in normal grass (15% per
  5 steps on bridges); it disappears after a battle, item, NPC talk or area change, and Repel does not remove it.
  Run next to grass, wait for a shake, step in. Do not use Repel if you want Audino.
- White-exclusive **Petilil** (Pinwheel Forest interior, Lv 14–17) evolves with a **Sun Stone**. One Sun Stone
  is in Nimbasa City, top floor of the building north of the Pokémon Center (talk to the man with blue hair).
  Another is in Relic Castle B4F (story visit). Petilil learns **Sleep Powder at Lv 10** and **Giga Drain at
  Lv 26**. Use the Sun Stone at Lv 26–27 so Lilligant learns **Quiver Dance at Lv 28**.
- **Tepig line**: Tepig learns Ember Lv 7, Flame Charge Lv 15, Smog Lv 19, Rollout Lv 21, Take Down Lv 25,
  Heat Crash Lv 27. Tepig -> **Pignite at Lv 17** (Flame Charge 15, Arm Thrust 17, Smog 20, Rollout 23,
  Take Down 28, Heat Crash 31). Pignite -> **Emboar at Lv 36**; Emboar learns Flamethrower Lv 43, Head Smash
  Lv 50, Roar Lv 55, Flare Blitz Lv 62. **Hammer Arm** is a level-1 Emboar move — use the Move Reminder if
  it did not come on evolution.
- Key pre-League TMs (all reusable):
  - **TM83 Work Up** — Striaton Gym reward.
  - **TM67 Retaliate** — Nacrene Gym reward.
  - **TM76 Struggle Bug** — Castelia Gym reward.
  - **TM72 Volt Switch** — Nimbasa Gym reward.
  - **TM78 Bulldoze** — from Clay at Chargestone Cave entrance (after Quake Badge).
  - **TM62 Acrobatics** — Mistralton Gym reward.
  - **TM79 Frost Breath** — Icirrus Gym reward (60 BP Ice, always a critical hit; good vs Iris).
  - **TM82 Dragon Tail** — Opelucid Gym reward.
  - **TM28 Dig** — Route 4 (needed for Krokorok/Sandile vs Elesa).
  - **TM39 Rock Tomb** — Desert Resort (south-west corner; good vs Elesa's Emolga).
  - **TM41 Torment** — Route 4. **TM46 Thief** and **TM47 Low Sweep** — Wellspring Cave.
  - **TM27 Return** — Nimbasa City PokéMart, $10,000 (strong Normal move with high friendship).
  - **TM80 Rock Slide** — Mistralton Cave (needs **Surf + Strength**; Surf comes from Alder in Stage G, so it
    cannot help against Skyla). **Dusk Stone** (Lampent -> Chandelure) is also in Mistralton Cave.
  - **TM84 Poison Jab** — Route 6. **TM86 Grass Knot** — Pinwheel Forest. **TM22 Solar Beam** — Pinwheel Forest.
  - **TM30 Shadow Ball** — Relic Castle B2F (during the story visit). **TM31 Brick Break** — Icirrus City.
    **TM43 Flame Charge** — Tubeline Bridge.
  - **TM36 Sludge Bomb** — Route 8. **TM42 Facade** — Route 8.
  - **TM40 Aerial Ace** — Mistralton City runway (after Skyla).
  - **TM02 Dragon Claw** — Victory Road 3F. **TM12 Taunt** — Victory Road.
  - **TM14 Blizzard** ($70,000), **TM25 Thunder** ($70,000), **TM38 Fire Blast** ($70,000) — Icirrus PokéMart.
    Money is tight; only buy if needed. **TM13 Ice Beam** and **TM24 Thunderbolt** are post-game only
    (Giant Chasm / P2 Laboratory). Use Vanillish's level-up Ice Beam (Lv 36) instead.
  - **Seven Sages gifts are post-game only**: TM75 Swords Dance (Dreamyard), TM01 Hone Claws (Cold Storage),
    and the other Sage TMs are not available before the Hall of Fame. Do not plan around them.
- **Master Ball**: Professor Juniper gives it at the north gate of Opelucid City after the 8th badge. Save it
  for Zekrom (guaranteed catch) unless you want to use Ultra/Dusk Balls and retry.

## 7. Missable things and warnings

- **Permanently missable items**: only five consumables inside **N's Castle** (it closes after Ghetsis):
  Max Potion (2F east room), Max Revive (3F center room), Ultra Ball (3F west room, from a Plasma Grunt),
  Rare Candy (4F, N's room), Full Restore (4F center room). Collect them before the throne.
- **No TMs are permanently missable** in Black/White. Only one starter and one fossil choice
  (Cover Fossil -> Tirtouga or Plume Fossil -> Archen) are mutually exclusive.
- **Do not KO or run from Zekrom** and expect to skip it: it respawns immediately until caught (or waits at
  Dragonspiral Tower post-game only if party AND all PC boxes are full). Keep a free party/PC slot.
- **No English-version main-story softlock is documented.** The known Gen 5 Triple Battle softlock only matters
  in optional Triple Battles (e.g., Charles in Driftveil) — save before optional battles and keep a reserve
  Pokémon that can hit the last foe. The Japanese-only Opelucid Surf trap is fixed in English.
- Save before gyms, rival battles, and N's Castle. If an MCP action gives "outcome unknown", read the screen
  before sending more input.

## 8. Level curve and boss reference

| Milestone | Boss ace / top level | Aim for |
|---|---:|---:|
| Striaton Gym (Cress: Lillipup 12, Panpour 14) | 14 | 12–14 |
| Lenora (Herdier 18, Watchog 20) | 20 | 18–20 |
| Burgh (Whirlipede 21, Dwebble 21, Leavanny 23) | 23 | 21–23 |
| Elesa (Emolga 25 ×2, Zebstrika 27) | 27 | 25–28 |
| Clay (Krokorok 29, Palpitoad 29, Excadrill 31) | 31 | 29–31 |
| Skyla (Swoobat 33, Unfezant 33, Swanna 35) | 35 | 33–36 |
| Brycen (Vanillish 37, Cryogonal 37, Beartic 39) | 39 | 37–39 |
| Iris (Fraxure 41, Druddigon 41, Haxorus 43) | 43 | 41–44 |
| Elite Four (4 members, any order) | 48–50 | 48–52 (mid-50s is safe) |
| N (Reshiram 52, four Lv 50, one Lv 50) | 52 | 50–55 |
| Ghetsis (Hydreigon 54, five Lv 52) | 54 | 52–55 |

Mandatory rival battles: Cheren Lv 5 (Nuvema), Cheren Lv 8 twice (Striaton), Cheren Lv 12/14 (Route 3),
Cheren Lv 20s/22 (Route 4), Cheren Lv 24s/26 (Route 5), Cheren Lv 33s/35 (Twist Mountain), Cheren Lv 43s/45
(Route 10). Bianca battles at Castelia exit, Driftveil exit, and Tubeline Bridge.

## 9. Sources

- Bulbapedia walkthrough: https://bulbapedia.bulbagarden.net/wiki/Walkthrough:Pok%C3%A9mon_Black_and_White
  (Parts 1–12, especially Part 12 for N's Castle and the finale)
- Bulbapedia: N's Castle, Hall of Fame, Credits, Sun Stone, Bag, Pokémon Storage System, Exp. Share, Lucky Egg,
  Audino, List of permanently missable items, HM, Player's house
- Pokémon Database: https://pokemondb.net/black-white/gymleaders-elitefour and
  https://pokemondb.net/black-white/tms and move pages (Tepig, Pignite, Emboar, Vanillish, Galvantula,
  Lilligant, Krookodile, Swanna, Chandelure)
- Serebii: https://www.serebii.net/blackwhite/gyms.shtml ,
  https://www.serebii.net/blackwhite/elitefour.shtml , https://www.serebii.net/blackwhite/plasma.shtml ,
  https://www.serebii.net/blackwhite/trade.shtml , https://www.serebii.net/blackwhite/gift.shtml ,
  https://www.serebii.net/blackwhite/exclusives.shtml , https://www.serebii.net/blackwhite/tmhm.shtml ,
  https://www.serebii.net/blackwhite/items.shtml
- Official Nintendo DS manual (Pokémon Black/White): controls, bag, saving, C-Gear, Xtransceiver
- IGN / Gamer Guides / Pokémon-France walkthrough pages for N/Ghetsis automatic-heal claims (sources disagree:
  plan to bring healing items and do not depend on an automatic heal between N and Ghetsis).
