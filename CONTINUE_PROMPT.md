# Continue Prompt

Paste this into a new chat to continue the challenge:

---

Continue the Pokémon White AI challenge. Work in `/Users/test/Desktop/pokemon-white`.

1. Load the `caveman` and `ponytail` skills first (see `AGENTS.md` in the parent folder).
2. Read `CHANGELOG.md` first. Then read `docs/GAME_INFO.md`, `docs/BEAT_PLAN.md`, and `notes/NOTES.md`.
   Pick up at "Next step" in `CHANGELOG.md`. Do not start over.
3. If the app is not running, start it: `cd /Users/test/Desktop/pokemon-white && ./run.sh rom/white.nds`
   (app data is in `~/.ai-plays-online/`; MCP server: `http://127.0.0.1:3333/mcp`,
   tools: `get_state`, `act`, `screenshot`). If port 3333 is down, build the patched app with `tools/build_app.sh`.
4. Play only through the MCP tools. No cheats, no RAM edits, no save edits, no save-state rewinds.
   `python3 tools/mcp_client.py call get_state '{}'` saves both screens to `tools/.mcp_images/`.
   OCR: `tools/ocr.py` needs Pillow + pyobjc-framework-Vision. On this Mac system `python3` has no Vision;
   run it with the local venv: `"/Users/test/Desktop/little-brother/neural networks/pokemon black neural network/venv/bin/python" tools/ocr.py tools/.mcp_images/get_state_top.png`
   (or `python3 -m pip install pillow pyobjc-framework-Vision` once).
   `act` takes `{"action":"press_a"}` or `{"action":{"type":"press","button":"x","hold":8}}` or
   `{"action":{"type":"touch","x":128,"y":80}}`; optional `then` chain (max 8) and `reasoning`.
   - Dialogue: send one `press_a` per `act` call and check the screen. Fast press chains can be dropped.
   - Walking: `hold_up/down/left/right` chains work.
   - Menu: X. Battle: touch FIGHT (128,80), then move slot 1 (64,60) or slot 2 (192,60).
   - C-Gear prompt "Launch C-Gear communications?": answer No.
   - Save: X -> SAVE (touch 192,92) -> YES (touch 232,60), then `wait_long` x8 until `Saving...` is gone.
   - Follow `docs/BEAT_PLAN.md` for the route, catches, team, and boss counters.
   Update `notes/NOTES.md` as you play. Save in-game often and after each badge copy the save to `evidence/`.
5. When you stop for any reason (finished, paused, blocked), update `CHANGELOG.md`:
   add a new entry at the TOP of the log, update "Current status", and write the next step.
   Then tell me in one or two lines what changed and what is left.

Trust `CHANGELOG.md` for progress, not memory or this prompt.

---
