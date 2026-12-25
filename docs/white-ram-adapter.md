# Pokémon White RAM-only adapter

`tools/agent/w5ram.py` reads typed RAM/ROM data for Pokémon White (US, `IRAO`). It does not use OCR, Vision, screenshots, cheats, RAM writes, save edits, or save states. Raw screen outcome integers are data, not proof of battle outcome.

**Current status: autonomous battle/farm/legacy automation is disabled.** Independent reviews rejected the capture-touch and strict-outcome prototypes. Do not restore files from `/tmp/white-captureinput-rejected` or `/tmp/white-outcome-integration-rejected`.

## Read-only use

```bash
cd /Users/test/Desktop/pokemon-white
MCP_URL=http://127.0.0.1:3335/mcp \
MCP_SESSION_FILE=/tmp/white-ram-adapter.wdqkEE/session \
PYTHONPATH=tools/agent:tools \
python3 tools/agent/w5ram.py state
python3 tools/agent/w5ram.py bag
python3 tools/agent/w5ram.py storage
python3 tools/agent/w5ram.py encounters
python3 tools/agent/w5ram.py trainers
python3 tools/agent/w5ram.py battle_kind
python3 tools/agent/w5ram.py shop
python3 tools/agent/w5ram.py capture
```

Live port `3333` remains untouched and Zelda port `3334` remains closed. Any live RAM read or input requires fresh explicit bounded authorization and serialization on isolated port `3335`; never run `read_memory` concurrently with `act`. Offline build increments must not run these live commands.

`state()` returns party, money, badges, position, ROM exits/objects, active NPCs, options, and a typed screen. Full 24-box storage is read only by the explicit `storage()` command, never by ordinary state polls.

## Automation guards

| Path | Current result |
|---|---|
| `attack()`, `run()` | `BATTLE_AUTOMATION_DISABLED` before RAM or input |
| `farm_iteration()`, `w5loop.run_iteration()`, legacy `w5farm` | `FARM_AUTOMATION_DISABLED` before adapters, RAM, routing, or input |
| Generic battle `choose()`, `advance_dialogue()`, `settle()` | Disabled before A, touch, or wait; field-menu choice remains |
| `w5battle.BattleInput` input methods | `BATTLE_AUTOMATION_DISABLED` before reader or touch |
| Legacy w5game/w5bot/w5dpad/w5fast/w5walk/g5nav/gen5map/white/skip/g5skip/OCR entry points | `LEGACY_AUTOMATION_DISABLED` before input, OCR, Vision, or network |
| Capture input | `CAPTURE_BLOCKED` |

Battle action metadata advertises only read-only `battle_kind`. `settle()` also returns `INPUT_NOT_CONFIRMED` rather than pressing A again when a field-dialogue read is unchanged. Farm adapter metadata reports `battle.supported == False` and validator rejection.

Top-level `run.sh` now returns `WHITE_LAUNCH_BLOCKED` before data-directory writes or Java execution. The block has no environment override, including `WHITE_LIVE_AUTHORIZED=1`. Kotlin `ControlPanel`/`ReaderPlayer`, direct Gradle tasks, other launchers, `dev/*Probe.kt`, and direct Java retain conditional autonomous paths. They have not been built, modified, or verified against the prebuilt jar. Do not start them; direct-entry guards and source/jar verification remain open gates.

Explicit low-level primitives such as `go_to`, `interact`, `set_options`, `shop_buy`, `save_game`, `wait`, `step`, `press`, `hold`, `touch`, and raw `mcp_client` still exist for separately authorized supervised verification. Their existence is not live verification or permission for offline/automatic use.

## Shadow dialogue planner (offline only)

`tools/agent/w5dialogue.py` adds an endpoint-aware `advance_dialogue()` / `advance()` / `settle()` planning API. It is **shadow-only**: there is no act sender, enable flag, or environment override, and every result keeps `input_sent=False`, `completed=False`, and `ok=False`. It plans A only for decoded dialogue/save/report text awaiting `printing` or `a`, plans a 30-frame wait for animation, and never auto-selects a choice. `observed_overworld` is reported separately and is not success.

The helper validates the real hex-string read request, full RAM hash, idle/input evidence, run envelope, and endpoint continuity. It does not call full `w5atomic.validate_capture` or `gen5ram.screen_state`: `0x021D07B8` is proven overlay code, not battle-status storage. Root provenance and encounter-window coverage remain unproven, so unknown events, broken chains, decoder failures, active battle evidence, and mixed capture provenance all fail closed. Future `build_act_arguments()` output is pure data and is never sent.

Real compressed RAM fixtures and their provenance are in `evidence/white-dialogue-*.gz`, `evidence/white-dialogue-fixtures.json`, and `evidence/white-dialogue-fixtures.sha256`. Focused result: **74 tests passed, zero skips**. Independent review cleared this exact version for **offline shadow use only**, not live input or production enabling. A native Kotlin Gen5 `advance_dialogue` recipe remains unimplemented; the generic SoulSilver recipe cannot be reused without a White generation layer and proven addresses.

## Data and routing evidence

- Bag/storage use the validated 69-block save table. Previous authorized read-only checks matched two party members, empty boxes, 4,612 money, key items 442 and 621, and zero balls.
- Encounter reads use zone encountId and a/1/2/6 rows. Route 2 zone 319 resolves encounter 78; the Pokémon Center reports `no_table`.
- Trainer reads join zone + object_id with event_id/event_flag confirmation and keep spawn eligibility, defeat state, and live presence distinct.
- Shop reads require the active White StepShopTask wait and validated ScriptWork/ShopTask pointers. `shop_buy` is explicit-only with fresh RAM reads, bounded polling, and final money/item checks; live timing and effects remain unverified.
- Offline ROM golden tests cover both directions of 319 ↔ 320 ↔ 397 ↔ 398: raw connect/exit ids, `exit_info`, arrivals, approach/facing/step geometry, and real collision decoding. Reverse 320 → 319 arrivals are `(761,647/648/649)`; all decoded approaches have zero blockers, and incomplete permissions still fail closed. This is offline geometry evidence only. Unsupported, special, rail, nonzero-height, and unproven multi-cell edges remain blocked. Live triggering and round trips remain unverified.

## Options and EventWork

`set_options()` has an offline FAST/OFF/SET flow with Config readback and bounded touches. Live pointer behavior, touch scaling, timing, and Config confirmation remain unverified.

`g5events.read_event_work_block()` validates the save-block and independent GameSystem/GameData chains. Previous authorized read-only validation matched both at `0x0223BCCC`. EventWork is `0x3EA` bytes with aligned size `0x3EC`. No trainer defeat clear → set transition has been observed.

## Rejected battle/capture designs

`g5battlekind` remains a read-only offline classifier with an independent BattleSetupParam outcome chain. The rejected `w5outcome` integration lacked competitor/chain identity, strict pending validation, atomic teardown binding, and safe production result payloads. It is quarantined and not imported.

Read-only `g5capture.classify_capture_with_outcome` requires supported final wild evidence and fresh same-attempt atomic snapshots before classifying party/box deltas. Temporal ordering, cached-view tearing, live outcome vectors, and occupied-box insertion remain unverified. Two capture-touch prototypes failed independent review and are quarantined outside the repo.

## Nurse evidence (offline, still blocked)

- `g5scripts.inspect_zone_npc()` resolves zone 398 event 2100 to script file `855`, entry `0`, offset `0x56`. Opcode 76 is now proven width `1`; the full trace has 132 instructions and six terminals. It observes `HealParty` at `0x14A` and recovery animation at `0x347`, but returns `unknown` with `conditional_heal` at `0x56`: unconditional healing is not proven. Ten reviewed widths still rely on heuristic body scans, so this is not nurse classification.
- `g5rom.permissions()` now exposes terrain and applies matched absent-terrain blocking. Negative FX-height conversion was corrected. An independent scan of 693,248 WB/GC/RD tiles found zero old/new blocking changes.
- `g5centers.derive_profiles()` requires explicit healing IDs, static move-code evidence, arrival tile, and height. ROM geometry confirms counter `(7,11)` with terrain `0xD4`, free approach `(7,12)`, and an eight-tile path from `(7,19)`.
- `g5move.inspect_move_code()` proves the White LDR → table base `0x021D5E1C` → slot `0x021D5E58` → proc `0x021D5C44` chain, so `linkage_valid=True`. Proc `word0=3` is metadata, not a lookup-validity gate. Only proven slot `15` is accepted; other codes fail before ROM open, and overlay errors name the requested ID. `position_static=None` and `static_move_code_authorized=False` remain because ACMD, event-type, and reposition paths are unevaluated. The default geometry call remains `MOVE_EVIDENCE`; `{15}` is not accepted. No nurse profile or healing automation is enabled.

## Verified and not verified

Previous separately authorized live checks verified controlled zone `397 → 398` movement with zero no-progress events and one bounded zone-398 nurse interaction with decoded YES plus HP/PP restoration. Read-only EventWork, bag, money, party, empty-box, encounter, and trainer-join commands also decoded live.

Not verified: autonomous options, routing round trips, Fight/Run, level-up recovery, farm → battle → heal → shop, captures, trainer defeat transitions, generalized status healing, double/trainer battles, story progression, and full-game completion. Do not treat this adapter as a completed game-beating AI.

## Tests

```bash
PYTHONPATH=tools/agent:tools python3 -m unittest discover -s tools -p 'test_*.py'
```

Last integrated run: **1322 tests passed**. `tools/test_00_offline.py` is imported first by discovery and imported before game drivers in every standalone test module. It hard-blocks `mcp_client._post`, urllib, DNS, listeners, and socket connect/send/receive; live-endpoint test settings were removed. The suite covers offline decoders, routing, data commands, disabled automation entry points, legacy OCR/controller guards, and the mocked Freebuff sender. Rejected prototypes are outside the repo and not in this suite.
