import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_00_offline  # noqa: F401,E402
import gen5ram as g
import g5rom


class SparseRam(g.Ram):
    def __init__(self):
        self.data = bytearray(g.RAM_SIZE)
        super().__init__(self.read)

    def read(self, address, size):
        off = address - g.RAM_BASE
        if off < 0 or off + size > len(self.data):
            raise ValueError("bad synthetic read %x/%x" % (address, size))
        return bytes(self.data[off:off + size])

    def write(self, address, fmt, *values):
        struct.pack_into("<" + fmt, self.data, address - g.RAM_BASE, *values)

    def bytes_at(self, address, raw):
        off = address - g.RAM_BASE
        self.data[off:off + len(raw)] = raw


def strbuf(ram, address, text):
    units = [ord(c) for c in text]
    raw = struct.pack("<HHI", max(64, len(units) + 1), len(units), g.STRBUF_MAGIC)
    raw += struct.pack("<%dH" % len(units), *units) if units else b""
    raw += b"\xff\xff"
    ram.bytes_at(address, raw)


def make_pk5(pp_ups=(0, 0, 0, 0), status=0, egg=False,
             moves=(33, 33, 33, 33), pp_values=None):
    pid = 0
    A, B, C, D = (bytearray(32) for _ in range(4))
    struct.pack_into("<H", A, 0, 498)
    struct.pack_into("<4H", B, 0, *moves)
    B[8:12] = bytes(pp_values or (35, 35, 35, 35))
    B[12:16] = bytes(pp_ups)
    B[19] = 0x40 if egg else 0
    plain = bytes(A + B + C + D)
    checksum = sum(struct.unpack("<64H", plain)) & 0xFFFF
    raw = bytearray(g.PK5_SIZE)
    struct.pack_into("<I", raw, 0, pid)
    struct.pack_into("<H", raw, 6, checksum)
    # The XOR stream is symmetric, so the decrypt helper also encrypts.
    raw[8:136] = struct.pack("<64H", *g._decrypt_words(plain, checksum))
    stats = [0] * 42
    stats[0], stats[1] = status & 0xFFFF, status >> 16
    stats[2:5] = [11, 35, 35]
    raw[0x88:] = struct.pack("<42H", *g._decrypt_words(struct.pack("<42H", *stats), pid))
    return bytes(raw)


def base_field():
    ram = SparseRam()
    gs, fm = 0x02240000, 0x02250000
    player, core, mmdl = 0x02260000, 0x02260100, 0x02260200
    ram.write(g.GAME_SYSTEM_GLOBAL, "I", gs)
    ram.write(gs + g.GS_EVENT, "I", 0)
    ram.write(gs + g.GS_FIELD_MAP, "I", fm)
    ram.write(g.PARENT_ZONE, "H", 319)
    ram.write(fm + g.FM_LOCATION_ZONE, "H", 319)
    ram.write(fm + g.FM_ZONE_ID, "H", 319)
    ram.write(fm + g.FM_MAIN_STATE, "i", 1)
    ram.write(fm + g.FM_PLAYER, "I", player)
    ram.write(player + g.PLAYER_CORE, "I", core)
    ram.write(core + g.CORE_MMDL, "I", mmdl)
    ram.write(mmdl + 0x00, "I", 0x23)
    ram.write(mmdl + 0x08, "H", 255)
    ram.write(mmdl + 0x18, "H", 1)
    ram.write(mmdl + 0x3C, "hhh", 768, 0, 647)
    ram.write(mmdl + 0x44, "iii", 768 * 0x10000 + 0x8000, 0, 647 * 0x10000 + 0x8000)
    return ram, {"address": gs, "field_map": fm, "zone": 319, "event": 0,
                 "player": player, "mmdl_sys": 0, "subscreen": 0, "msg_bg": 0,
                 "main_state": 1, "parent_zone": 319}


def base_options(bits=0x0201, reserved=0, block_id=0x1B, block_size=0x68):
    ram = SparseRam()
    save_control, main_save, table, layout, svwk = (
        0x02210000, 0x02210100, 0x02210200, 0x02210300, 0x02220000)
    ram.write(g.SAVE_CONTROL, "I", save_control)
    ram.write(save_control + 0x10, "I", main_save)
    ram.write(main_save + 0x2C, "I", table)
    ram.write(main_save + 0x34, "I", svwk)
    ram.write(table + 0x14, "I", layout)
    entry = layout + 0x1B * 12
    ram.write(entry, "III", block_id, block_size, 0x19400)
    ram.bytes_at(svwk + 0x19400, struct.pack("<HH", bits, reserved))
    return ram


def base_battle(screen=2, cursor_visible=1):
    ram = SparseRam()
    addresses = {
        "effect": 0x02240000, "main": 0x02241000, "core": 0x02242000,
        "aux": 0x02243000, "input": 0x02244000, "scu": 0x02245000,
        "poke": 0x02246000, "mon": 0x02246200, "action": 0x02246400,
        "cursor": 0x02246500, "msg": 0x02246600, "stream": 0x02246700,
        "enemy": 0x02246800, "enemy_mon": 0x02246A00, "server": 0x02246C00,
    }
    a = addresses
    ram.write(g.BATTLE_STATUS, "H", 0x2100)
    ram.write(g.BATTLE_EFFECT_GLOBAL, "I", a["effect"])
    ram.write(a["effect"] + 0x1E4, "I", a["main"])
    ram.write(a["main"] + 0x04, "I", a["core"])
    ram.write(a["main"] + 0x46C, "B", 0)
    ram.write(a["core"] + 0x180, "I", a["aux"])
    ram.write(a["core"] + 0x17C, "I", a["scu"])
    ram.write(a["core"] + 0xAC, "I", a["msg"])
    ram.write(a["aux"] + 0x9C, "II", a["core"], a["main"])
    ram.write(a["aux"] + 0xB0, "I", a["input"])
    ram.write(a["aux"] + 0x6C, "I", a["poke"])
    ram.write(a["aux"] + 0x70, "I", a["action"])
    ram.write(a["input"] + 0x58, "i", screen)
    ram.write(a["input"] + 0x68, "I", 0x1E00)
    ram.write(a["input"] + 0x6C, "I", 1)
    ram.write(a["input"] + 0x70, "i", -1)
    ram.write(a["input"] + 0x274, "I", a["cursor"])
    ram.write(a["cursor"], "B", cursor_visible)
    ram.bytes_at(a["input"] + 0x25A, bytes((1, 1, 1, 1, 1, 0, 0, 0)))
    ram.write(a["input"] + 0x26C, "4H", 33, 39, 52, 316)
    strbuf(ram, a["msg"], "What will TEPIG do?")
    ram.write(a["scu"] + 0x13F, "B", 7)
    ram.write(a["scu"] + 0x144, "I", 2)

    side = a["main"] + 0xC8
    ram.write(side, "I", a["main"])
    for client, poke, mon, species, hp, max_hp, level, moves in (
        (0, a["poke"], a["mon"], 498, 11, 33, 10, (33, 39, 52, 316)),
        (1, a["enemy"], a["enemy_mon"], 509, 17, 17, 4, (10, 45, 0, 0)),
    ):
        slot = side + 4 + client * 0x1C
        ram.write(slot, "I", poke)
        ram.write(slot + 0x18, "B", 1)
        ram.write(poke, "I", mon)
        ram.write(poke + 0x0C, "HHH", species, max_hp, hp)
        ram.write(poke + 0x18, "BB", level, 0 if client == 0 else 12)
        ram.write(poke + 0x140, "B", sum(bool(m) for m in moves))
        for i, move in enumerate(moves):
            off = poke + 0x104 + i * 14
            ram.write(off, "HBB", move, 30 if move else 0, 30 if move else 0)
        scene = a["scu"] + 0x48 + client * 12
        ram.write(scene, "I", poke)
        ram.write(scene + 8, "BBBB", 0, client, 1, 1)
    return ram, a


class Gen5RamTests(unittest.TestCase):
    def test_pk5_pp_ups_raw_status_and_egg_empty_behavior(self):
        mon = g.decode_mon(make_pk5((0, 1, 2, 3), 0x89ABCDEF, egg=True), 1)
        self.assertEqual(mon["pp_ups"], [0, 1, 2, 3])
        self.assertEqual(mon["status_raw"], 0x89ABCDEF)
        self.assertEqual([move["max_pp"] for move in mon["moves"]], [35, 42, 49, 56])
        self.assertTrue(mon["is_egg"])
        clamped = g.decode_mon(make_pk5((4, 255, 1, 2)), 1)
        self.assertEqual([move["max_pp"] for move in clamped["moves"]], [56, 56, 42, 49])
        self.assertIsNone(g.decode_mon(bytes(g.PK5_SIZE), 1))

    def test_pk5_sparse_moves_keep_original_slots_and_base_pp(self):
        mon = g.decode_mon(make_pk5(
            (1, 2, 3, 0), moves=(0, 33, 0, 52), pp_values=(0, 35, 0, 25)), 1)
        self.assertEqual([(move["slot"], move["id"], move["base_pp"], move["max_pp"])
                          for move in mon["moves"]], [(1, 33, 35, 49), (3, 52, 25, 25)])

    def test_strbuf_control_tags_and_line_breaks(self):
        units = [ord(c) for c in "Hi"] + [0xFFFE] + [ord(c) for c in "there"]
        units += [0xF000, 0xBE00, 0, 0xFFFE] + [ord(c) for c in "Next"] + [0xFFFF]
        raw = struct.pack("<HHI", 64, len(units), g.STRBUF_MAGIC)
        raw += struct.pack("<%dH" % len(units), *units)
        self.assertEqual(g.decode_strbuf(raw), ["Hi\nthere", "Next"])
        self.assertEqual(g.decode_strbuf(b"bad"), [])

    def test_bag_decodes_all_pockets_at_full_capacity(self):
        ram = SparseRam()
        cases = (
            ("items", g.BAG_ITEMS, 309, 2, 5),
            ("key_items", g.BAG_KEY, 82, 442, 1),
            ("tmhm", g.BAG_TMHM, 108, 100, 1),
            ("medicine", g.BAG_MEDICINE, 47, 17, 12),
            ("berries", g.BAG_BERRIES, 63, 150, 7),
        )
        for _pocket, address, slot, item_id, count in cases:
            ram.write(address + slot * 4, "I", item_id | (count << 16))
        decoded = g.bag(ram)
        for pocket, _address, _slot, item_id, count in cases:
            with self.subTest(pocket=pocket):
                self.assertEqual(len(decoded[pocket]), 1)
                self.assertEqual(decoded[pocket][0]["id"], item_id)
                self.assertEqual(decoded[pocket][0]["count"], count)

    def test_options_decodes_config_pointer_chain(self):
        bits = 2 | (1 << 4) | (1 << 6) | (1 << 7) | (1 << 8) | (1 << 9) | (1 << 10) | (5 << 11)
        self.assertEqual(g.options(base_options(bits, 0x1234)), {
            "text_speed": 2, "sound_mode": 1, "battle_style": 1,
            "battle_scene": 1, "text_language": 1, "button_mode": 1,
            "battle_flag": 1, "window_frame": 5, "reserved": 0x1234,
        })

    def test_options_rejects_invalid_block(self):
        for kwargs in ({"block_id": 0x1A}, {"block_size": 0x67}):
            with self.subTest(kwargs=kwargs):
                self.assertIsNone(g.options(base_options(**kwargs)))
        self.assertIsNone(g.options(SparseRam()))

    def test_option_touch_regions_and_wait_values(self):
        self.assertEqual(g.option_touch(2), (232, 36))   # FAST
        self.assertEqual(g.option_touch(4), (220, 60))   # battle scene OFF
        self.assertEqual(g.option_touch(6), (220, 84))   # battle style SET
        self.assertEqual(g.option_confirm_touch(), (148, 180))
        self.assertEqual(g.OPTION_TEXT_WAITS, (3, 1, -2, -4, 6))
        self.assertEqual([g.OPTION_CHOICES[i][2] for i in (0, 1, 2)], ["SLOW", "MID", "FAST"])

    def test_outdoor_position_uses_live_grid(self):
        ram, _field = base_field()
        self.assertEqual(g.position(ram), {
            "zone": 319, "zone_name": "Route 2", "parent_zone": 319,
            "x": 768, "y": 647, "height": 0, "facing": "down", "dir_disp": 1,
            "pos_fx": [768 * 0x10000 + 0x8000, 0, 647 * 0x10000 + 0x8000],
        })

    def test_field_menu_cursor_and_entries(self):
        ram, field = base_field()
        ss, menu = 0x02260300, 0x02260400
        field["subscreen"] = ss
        ram.write(field["field_map"] + g.FM_SUBSCREEN, "I", ss)
        ram.write(ss + 0x00, "I", 1)
        ram.write(ss + g.SUBSCREEN_CGEAR, "I", menu)
        ram.write(menu + 0x04, "I", field["field_map"])
        ram.write(menu + 0x0C, "i", 3)
        ram.write(menu + 0x1C, "H", 319)
        ram.write(menu + 0x1E, "BB", 0, 2)
        ram.write(menu + 0x21, "B", 0)
        ram.write(menu + 0x2C, "I", 1)
        for slot, button in enumerate((1, 2, 3, 4, 5, 6, 0)):
            off = menu + 0x34 + slot * 0x1C
            ram.write(off, "I", 1)
            ram.write(off + 8, "I", button)
        ram.write(g.GAME_SYSTEM_GLOBAL, "I", field["address"])
        actual_field = g.game_system(ram)
        screen = g.screen_state(ram, actual_field)
        self.assertEqual(screen["kind"], "field_menu")
        self.assertEqual(screen["cursor"], 4)
        self.assertEqual(screen["entries"][4]["label"], "Save")
        self.assertEqual(screen["entries"][4]["id"], "button:5")

    def test_script_yes_no_menu(self):
        ram, _field = base_field()
        work, menu = 0x02260500, 0x02260600
        items, menu_list = 0x02260700, 0x02260800
        yes, no = 0x02260900, 0x02260940
        ram.write(work + 8, "I", menu)
        ram.write(menu + 0x0C, "I", items)
        ram.write(menu + 0x10, "I", menu_list)
        ram.write(menu_list + 0x10, "H", 2)
        ram.write(menu_list + 0x40, "HH", 0, 1)
        ram.write(items, "II", yes, 0)
        ram.write(items + 8, "II", no, 1)
        strbuf(ram, yes, "Yes")
        strbuf(ram, no, "No")
        screen = g.script_menu_from_event(ram, {"work": work, "seq": 2}, True)
        self.assertEqual(screen["awaiting"], "choice")
        self.assertEqual(screen["cursor"], 1)
        self.assertEqual([e["id"] for e in screen["entries"]], ["option:yes", "option:no"])
        self.assertEqual([e["label"] for e in screen["entries"]], ["Yes", "No"])

    def test_yes_no_screen_includes_parent_script_id(self):
        ram, field = base_field()
        child, parent = 0x02260300, 0x02260340
        child_work, parent_work = 0x02260380, 0x022603C0
        menu, items, menu_list = 0x02260600, 0x02260700, 0x02260800
        yes, no = 0x02260900, 0x02260940
        sw, ss, vm = 0x02260A00, 0x02260A80, 0x02260B00
        field["event"] = child
        ram.write(field["address"] + g.GS_EVENT, "I", child)
        ram.write(child, "IIIII", parent, g.EVENT_SCRIPT_YES_NO | 1, 2, child_work, field["address"])
        ram.write(parent, "IIIII", 0, g.EVENT_SCRIPT | 1, 0, parent_work, field["address"])
        ram.write(child_work + 8, "I", menu)
        ram.write(parent_work, "II", sw, ss)
        ram.write(sw, "I", g.SCRIPT_WORK_MAGIC)
        ram.write(sw + 4, "H", 2100)
        ram.write(ss + 2, "B", 1)
        ram.write(ss + 4, "I", vm)
        ram.write(menu + 0x0C, "I", items)
        ram.write(menu + 0x10, "I", menu_list)
        ram.write(menu_list + 0x10, "H", 2)
        ram.write(menu_list + 0x40, "HH", 0, 0)
        ram.write(items, "II", yes, 0)
        ram.write(items + 8, "II", no, 1)
        strbuf(ram, yes, "Yes")
        strbuf(ram, no, "No")
        screen = g.screen_state(ram, g.game_system(ram))
        self.assertEqual(screen["kind"], "yes_no")
        self.assertEqual(screen["awaiting"], "choice")
        self.assertEqual(screen["script_id"], 2100)
        self.assertEqual([entry["id"] for entry in screen["entries"]], ["option:yes", "option:no"])

    def test_save_report_yes_no(self):
        ram, field = base_field()
        ss, event, work, res, task = 0x02260300, 0x02260400, 0x02260500, 0x02260600, 0x02260700
        msg, yes, no = 0x02260800, 0x02260900, 0x02260940
        field["subscreen"] = ss
        field["event"] = event
        ram.write(field["field_map"] + g.FM_SUBSCREEN, "I", ss)
        ram.write(ss, "I", 7)
        ram.write(field["address"] + g.GS_EVENT, "I", event)
        ram.write(event, "IIIII", 0, g.EVENT_REPORT | 1, 4, work, field["address"])
        ram.write(work + 4, "I", field["address"])
        ram.write(work + 8, "I", field["field_map"])
        ram.write(work + 0x18, "I", res)
        ram.write(res + 0x18, "I", msg)
        ram.write(res + 0x24, "I", yes)
        ram.write(res + 0x30, "I", no)
        ram.write(res + 0x40, "I", task)
        ram.write(task + 0x00, "B", 0)
        ram.write(task + 0x24, "B", 2)
        strbuf(ram, msg, "Would you like to save the game?")
        strbuf(ram, yes, "Yes")
        strbuf(ram, no, "No")
        screen = g.screen_state(ram, g.game_system(ram))
        self.assertEqual(screen["kind"], "save")
        self.assertEqual(screen["state_name"], "YES_NO")
        self.assertEqual(screen["awaiting"], "choice")
        self.assertEqual(screen["cursor"], 0)
        self.assertEqual(screen["text"], "Would you like to save the game?")

    def test_balloon_dialogue_waiting_for_a(self):
        ram, field = base_field()
        event, work = 0x02260300, 0x02260340
        sw, ss, vm, cmd, common = 0x02260400, 0x02260480, 0x02260500, 0x02260600, 0x02260700
        window, talk_sys, talk, printer, msg, msg_bg = (0x02260800, 0x02260900,
            0x02260900 + 0x18 + 0x64, 0x02260A00, 0x02260B00, 0x02260C00)
        field.update({"event": event, "msg_bg": msg_bg})
        ram.write(field["address"] + g.GS_EVENT, "I", event)
        ram.write(field["field_map"] + g.FM_MSG_BG, "I", msg_bg)
        ram.write(event, "IIIII", 0, g.EVENT_SCRIPT | 1, 0, work, field["address"])
        ram.write(work, "II", sw, ss)
        ram.write(sw, "I", g.SCRIPT_WORK_MAGIC)
        ram.write(sw + 4, "H", 1)
        ram.write(sw + 0x30, "I", msg)
        ram.write(ss + 2, "B", 1)
        ram.write(ss + 4, "I", vm)
        ram.write(vm + 0x0D, "B", 2)
        ram.write(vm + 0x10, "I", g.WAIT_BALLOON | 1)
        ram.write(vm + 0x20, "I", cmd)
        ram.write(cmd + 0x20, "I", common)
        ram.write(common + 0xFC, "I", window)
        ram.write(window + 1, "B", 1)
        ram.write(window + 8, "I", talk_sys)
        ram.write(talk, "H", 4)
        ram.write(talk + 8, "I", printer)
        ram.write(talk + 0x14, "I", msg)
        ram.write(printer, "II", 1, 1)
        ram.write(printer + 0x14, "I", msg + 8)
        strbuf(ram, msg, "Hello")
        screen = g.screen_state(ram, g.game_system(ram))
        self.assertEqual(screen["kind"], "dialogue")
        self.assertEqual(screen["awaiting"], "a")
        self.assertEqual(screen["wait"], "balloon")
        self.assertEqual(screen["text"], "Hello")
        self.assertEqual(screen["print_state"]["state"], 1)

    def test_battle_action_cursor_activation_state(self):
        ram, _a = base_battle(screen=1, cursor_visible=0)
        screen = g.battle_state(ram)
        self.assertEqual(screen["kind"], "battle_action")
        self.assertEqual(screen["awaiting"], "choice")
        self.assertFalse(screen["cursor_visible"])
        self.assertEqual([e["label"] for e in screen["entries"]], ["Fight", "Bag", "Pokémon", "Run"])
        self.assertEqual([(m["species"], m["hp"], m["active"]) for m in screen["pokemon"]],
                         [("Tepig", 11, True), ("Purrloin", 17, True)])

    def test_battle_run_enabled_flag_is_decoded(self):
        ram, a = base_battle(screen=1)
        ram.write(a["input"] + 0x25A + 3, "B", 0)
        screen = g.battle_state(ram)
        run = next(entry for entry in screen["entries"] if entry["id"] == "battle:run")
        self.assertFalse(run["enabled"])

    def test_battle_move_menu_decodes_pp_and_cursor(self):
        ram, a = base_battle(screen=2)
        ram.write(a["input"] + 0x68, "I", 0x1E20)
        screen = g.battle_state(ram)
        self.assertEqual(screen["kind"], "battle_move")
        self.assertEqual(screen["cursor"], 1)
        self.assertEqual(screen["entries"][1], {
            "id": "move:1", "index": 1, "move_id": 39, "label": "Tail Whip",
            "pp": 30, "max_pp": 30, "enabled": True,
        })
        self.assertEqual(screen["current_pokemon"]["species"], "Tepig")
        self.assertEqual(screen["active_pokemon"][1]["view_pos"], 1)

    def test_battle_message_paused_for_a(self):
        ram, a = base_battle(screen=0)
        strbuf(ram, a["msg"], "Purrloin used Scratch?")
        ram.write(a["scu"] + 0x13F, "B", 3)
        ram.write(a["scu"] + 0x30, "I", a["stream"])
        ram.write(a["scu"] + 0x144, "I", 1)
        ram.write(a["stream"], "I", 1)
        screen = g.battle_state(ram)
        self.assertEqual(screen["kind"], "battle_message")
        self.assertEqual(screen["awaiting"], "a")
        self.assertEqual(screen["text"], "Purrloin used Scratch?")

    def test_battle_end_waits_for_a(self):
        ram, a = base_battle(screen=0)
        ram.write(a["main"] + 0x08, "I", a["server"])
        ram.write(a["server"], "I", g.BATTLE_SERVER_WAIT_END | 1)
        ram.write(a["server"] + 0x04, "i", 0)
        screen = g.battle_state(ram)
        self.assertEqual(screen["kind"], "battle_end")
        self.assertEqual(screen["awaiting"], "a")
        self.assertEqual(screen["server_step"], 0)
        self.assertFalse(screen["effect_busy"])

    def test_battle_reply_wait_is_not_an_a_prompt(self):
        ram, a = base_battle(screen=0)
        ram.write(a["main"] + 0x08, "I", a["server"])
        ram.write(a["server"], "I", g.BATTLE_SERVER_SELECT_COMMANDS | 1)
        ram.write(a["server"] + 0x04, "i", 7)
        ram.write(a["server"] + 0x48, "i", 4)
        screen = g.battle_state(ram)
        self.assertEqual(screen["kind"], "battle_reply_wait")
        self.assertEqual(screen["awaiting"], "animation")
        self.assertEqual(screen["flow_result"], 4)
        self.assertEqual(screen["server_handler_name"], "select_commands")

    def test_battle_level_up_window_waits_for_a_only_when_ready(self):
        for state in (8, 9, 10):
            with self.subTest(state=state):
                ram, a = base_battle(screen=0)
                client = 0x02246E00
                ram.write(a["main"] + 0x10, "I", client)
                ram.write(client + 0x54, "I", a["core"])
                ram.write(client + 0x17C, "I", g.BTL_CLIENT_STEP_GIVE_EXP | 1)
                ram.write(client + 0x180, "i", state)
                ram.write(a["scu"] + 0xE4, "I", g.BTLV_SCU_STEP_BALL_WINDOW_OPEN | 1)
                screen = g.battle_state(ram)
                self.assertEqual(screen["kind"], "battle_level_up")
                self.assertEqual(screen["level_up"]["state"], state)
                self.assertEqual(screen["awaiting"], "a" if state == 8 else "animation")
                ram.write(a["scu"] + 0xE0, "II", 0, 0)
                ram._pages.clear()
                screen = g.battle_state(ram)
                self.assertEqual(screen["kind"], "battle_level_up")
                self.assertEqual(screen["awaiting"], "a")
                self.assertTrue(screen["level_up"]["window"]["ready"])

    def test_rom_interactable_layout(self):
        game = g5rom.GameData.__new__(g5rom.GameData)
        record = struct.pack("<HHHHiii", 7, 2, 4, 0, 753, 646, 0)
        game.zone_events = [b"\0" * 4 + b"\x01\0\0\0" + record]
        self.assertEqual(game.interactables(0), [{
            "id": "bg:0", "script_id": 7, "type": 2, "dir": 4,
            "pos_type": 0, "x": 753, "y": 646, "height": 0,
        }])


if __name__ == "__main__":
    unittest.main()
