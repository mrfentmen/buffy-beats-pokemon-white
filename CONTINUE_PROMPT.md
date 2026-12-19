# Continue Prompt

Paste this into a new chat to continue the challenge:

---

Continue the Pokémon White AI challenge. Work in `/Users/test/Desktop/pokemon-white`.

1. Load the `caveman` and `ponytail` skills first (see `AGENTS.md` in the parent folder).
2. Read `CHANGELOG.md` first. Then read `docs/FARM_PLAN.md`, `docs/CATCH_KILL_PLAN.md`, `docs/GAME_INFO.md`, `docs/BEAT_PLAN.md`, `walkthroughs.md`, and `notes/NOTES.md`. **Speed mode is active (2026-12-19):** required battles only, skip optional trainers/areas/items, no Route 2 grass farm by default (0 KOs; 12 safety, 22 cap), Audino only after badge 1 — `docs/FARM_PLAN.md` §0/§2. `docs/THOROUGH_RUN_PLAN.md` is reference only.
   Pick up at "Next step" in `CHANGELOG.md`. Do not start over. The 2026-12-19 user override restarts the run
   as a new game named **BUFFY** under the thorough-run rules (all trainers, no wild grinding, collect Rare
   Candies and save them for the League, capture high-level/evolved Pokemon with Ultra/Master Balls, save
   before and after every battle/capture, save money).
3. If the app is not running, start it: `cd /Users/test/Desktop/pokemon-white && ./run.sh rom/white.nds`
   (app data is in `~/.ai-plays-online/`; MCP server: `http://127.0.0.1:3333/mcp`,
   tools: `get_state`, `act`, `screenshot`, `fast_forward`, `read_memory`). Fast-forward is on by default for the
   screen harness; `fast_forward` can toggle it. If port 3333 is down, build the patched app with `tools/build_app.sh`.
   - Gen 5 RAM state (no screenshot needed): `python3 tools/gen5ram.py state --pretty` — name, money, badges,
     zone + parent zone + X/Y, party (PK5 decrypt: species, nickname, level, HP/status, moves + PP, stats, nature).
4. Play only through the MCP tools. No cheats, no RAM edits, no save edits, no save-state rewinds.
   `python3 tools/mcp_client.py call get_state '{}'` saves both screens to `tools/.mcp_images/`.
   OCR: `tools/ocr.py` needs Pillow + pyobjc-framework-Vision. On this Mac system `python3` has no Vision;
   run it with the local venv: `"/Users/test/Desktop/little-brother/neural networks/pokemon black neural network/venv/bin/python" tools/ocr.py tools/.mcp_images/get_state_top.png`
   (or `python3 -m pip install pillow pyobjc-framework-Vision` once).
   `act` takes `{"action":"press_a"}` or `{"action":{"type":"press","button":"x","hold":8}}` or
   `{"action":{"type":"touch","x":128,"y":80}}`; optional `then` chain (max 8) and `reasoning`.
   - Dialogue: send one `press_a` per `act` call and check the screen. Fast press chains can be dropped.
   - Walking: `hold_up/down/left/right` chains work. After walking, check X/Y with `python3 tools/gen5ram.py state`.
   - Menu: X. Battle: touch FIGHT (128,80), then move slot 1 (64,60) or slot 2 (192,60).
   - C-Gear prompt "Launch C-Gear communications?": answer No.
   - Save: X -> SAVE (touch 192,92) -> YES (touch 232,60), then `wait_long` x8 until `Saving...` is gone.
   - Follow `docs/BEAT_PLAN.md` for the route, catches, team, and boss counters.
   Update `notes/NOTES.md` as you play. **Save in-game before and after every trainer/gym/rival battle and every
   capture; save before entering a new route/cave.** Copy the save to `evidence/` after each badge and before
   the League. Follow the Rare Candy checklist in `docs/THOROUGH_RUN_PLAN.md`; do not use candies before the
   League, do not farm wild Pokemon, clear every accessible trainer, keep the Master Ball for Zekrom, and
   spend money only on needed healing/balls.
5. When you stop for any reason (finished, paused, blocked), update `CHANGELOG.md`:
   add a new entry at the TOP of the log, update "Current status", and write the next step.
   Then tell me in one or two lines what changed and what is left.

Trust `CHANGELOG.md` for progress, not memory or this prompt.

---
