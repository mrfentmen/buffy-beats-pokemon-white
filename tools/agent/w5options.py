"""Fail-closed, offline-decoded Pokémon White options automation.

White IRAO addresses come from matched ov068/ov010 source and ROM tables.
Every touch requires a freshly decoded, ready options screen. Ambiguity aborts;
this module never retries a choice or confirmation blindly.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import gen5ram  # noqa: E402

TARGETS = (
    ("text_speed", 2, 2, (0, 1, 2)),
    ("battle_scene", 1, 4, (0, 1)),
    ("battle_style", 1, 6, (0, 1)),
)
VALUE_FIELDS = ("text_speed", "battle_scene", "battle_style", "sound_mode", "button_mode")
VALID_VALUES = {
    "text_speed": (0, 1, 2),
    "battle_scene": (0, 1),
    "battle_style": (0, 1),
    "sound_mode": (0, 1),
    "button_mode": (0, 1),
}

OPTIONS_OVERLAY = 68
OPTIONS_PROC_DATA = 0x021BB5E8
STATE_FADE_IN = 0x021BB168
STATE_FADE_OUT = 0x021BB1A8
STATE_MAIN = 0x021BB1E4
STATE_DISCARD = 0x021BB438
STATE_KEEP_SAVED = 0x021BB4C4
STATE_APPLY = 0x021BB4F4
KNOWN_STATES = {
    STATE_FADE_IN, STATE_FADE_OUT, STATE_MAIN,
    STATE_DISCARD, STATE_KEEP_SAVED, STATE_APPLY,
}

FIELD_MENU_POLLS = 60
OPEN_POLLS = 120
READY_POLLS = 240
CHOICE_POLLS = 60
CONFIRM_POLLS = 240
CLOSE_POLLS = 60
TRANSITION_SCREENS = {"event", "loading", "unknown", "field_menu", "overworld"}


class OptionsError(RuntimeError):
    def __init__(self, code, message, changes=()):
        super().__init__(message)
        self.code = code
        self.changes = list(changes)


def _config_values(config, code="CONFIG_UNDECODED"):
    if not isinstance(config, dict):
        raise OptionsError(code, "Config did not decode")
    out = {}
    for field in VALUE_FIELDS:
        value = config.get(field)
        if type(value) is not int or value not in VALID_VALUES[field]:
            raise OptionsError(code, "Config field %s is missing or invalid" % field)
        out[field] = value
    return out


def pending_changes(config):
    """Return verified pending choices, or reject an undecoded Config."""
    values = _config_values(config)
    changes = []
    for field, wanted, choice, _valid in TARGETS:
        current = values[field]
        if current == wanted:
            continue
        changes.append({
            "field": field,
            "current": current,
            "value": wanted,
            "choice": choice,
            "label": gen5ram.OPTION_CHOICES[choice][2],
            "touch": gen5ram.option_touch(choice),
        })
    return changes


def verify_readback(read_config):
    """Return decoded Config only when all three requested values are present."""
    config = read_config()
    changes = pending_changes(config)
    if changes:
        raise OptionsError(
            "READBACK_MISMATCH", "Config readback does not match FAST/OFF/SET", changes
        )
    return config


def _block(ram, address, size):
    if type(address) is not int or not gen5ram.valid_ptr(address, size):
        return None
    try:
        return ram.bytes(address, size)
    except (RuntimeError, ValueError, struct.error):
        return None


def _u32(ram, address):
    raw = _block(ram, address, 4)
    return struct.unpack("<I", raw)[0] if raw is not None else None


def _pointer(value, size=4):
    if type(value) is not int or not value or value & 3:
        return False
    return gen5ram.valid_ptr(value, size)


def _config_address(ram):
    """Resolve save block 0x1B exactly as gen5ram.options() does.

    SYSTEM_DATA_GetConfig returns this block's base, where packed Config sits.
    """
    save_control = _u32(ram, gen5ram.SAVE_CONTROL)
    if not _pointer(save_control):
        return None
    main_save = _u32(ram, save_control + 0x10)
    if not _pointer(main_save):
        return None
    table = _u32(ram, main_save + 0x2C)
    svwk = _u32(ram, main_save + 0x34)
    if not _pointer(table) or not _pointer(svwk):
        return None
    layout = _u32(ram, table + 0x14)
    if not _pointer(layout):
        return None
    entry = layout + 0x1B * 12
    if _u32(ram, entry) != 0x1B or _u32(ram, entry + 4) != 0x68:
        return None
    offset = _u32(ram, entry + 8)
    address = svwk + offset if type(offset) is int else 0
    return address if _pointer(address) else None


def options_screen(ram):
    """Decode active ov068 options work, or return None when unproven.

    Ready additionally requires main/idle runner, empty print queue, no pending
    button/input/result, and the initial scroll layout used by option_touch().
    """
    # GameSystem+0x08 -> ProcSys+0x08 -> Proc; Proc+0x14 owns the ov068 work.
    gs = _u32(ram, gen5ram.GAME_SYSTEM_GLOBAL)
    if not _pointer(gs, 0x24):
        return None
    gs_raw = _block(ram, gs, 0x24)
    if gs_raw is None:
        return None
    proc_sys = struct.unpack_from("<I", gs_raw, 0x08)[0]
    if not _pointer(proc_sys, 0x14):
        return None
    ps_raw = _block(ram, proc_sys, 0x14)
    if ps_raw is None:
        return None
    proc, push_pending, replace_pending = struct.unpack_from("<3I", ps_raw, 8)
    if push_pending or replace_pending or not _pointer(proc, 0x20):
        return None
    proc_raw = _block(ram, proc, 0x20)
    if proc_raw is None:
        return None
    data, overlay, seq, sub_seq, proc_work, work, _prev, next_proc = struct.unpack(
        "<8I", proc_raw
    )
    if (data != OPTIONS_PROC_DATA or overlay != OPTIONS_OVERLAY or seq != 2 or
            sub_seq != 0 or next_proc or not _pointer(work, 0x270)):
        return None
    work_raw = _block(ram, work, 0x270)
    if work_raw is None:
        return None
    callback_raw, finished, runner_state, runner_work = struct.unpack_from("<4I", work_raw, 0xD4)
    callback = callback_raw & ~1
    if (not callback_raw & 1 or callback not in KNOWN_STATES or runner_work != work):
        return None

    args = struct.unpack_from("<I", work_raw, 0x26C)[0]
    if proc_work != args or not _pointer(args, 8):
        return None
    args_raw = _block(ram, args, 8)
    if args_raw is None:
        return None
    result, args_gs = struct.unpack("<II", args_raw)
    if args_gs != gs:
        return None

    print_sys = struct.unpack_from("<I", work_raw, 0x258)[0]
    buttons_print = struct.unpack_from("<I", work_raw, 0x108)[0]
    if not _pointer(print_sys, 0x18) or buttons_print != print_sys:
        return None
    print_job = _u32(ram, print_sys + 0x10)
    if print_job is None:
        return None

    config_address = _config_address(ram)
    try:
        packed = gen5ram.options(ram) if config_address else None
    except (RuntimeError, ValueError, struct.error):
        return None
    edited_config = struct.unpack_from("<I", work_raw, 0x194)[0]
    saved_config = struct.unpack_from("<I", work_raw, 0x250)[0]
    if packed is None or edited_config != config_address or saved_config != config_address:
        return None

    edited = work_raw[0x18C:0x191]
    saved = work_raw[0x248:0x24D]
    values = dict(zip(VALUE_FIELDS, edited))
    saved_values = dict(zip(VALUE_FIELDS, saved))
    try:
        _config_values(values, "OPTIONS_UNDECODED")
        _config_values(saved_values, "OPTIONS_UNDECODED")
    except OptionsError:
        return None

    command, start_x, start_y = struct.unpack_from("<3i", work_raw, 0xE4)
    touching = struct.unpack_from("<i", work_raw, 0x100)[0]
    choice, decided = struct.unpack_from("<2i", work_raw, 0x110)
    scroll_y = struct.unpack_from("<i", work_raw, 0x17C)[0]
    reason = None
    if scroll_y != gen5ram.OPTION_SCROLL_Y:
        reason = "scroll"
    elif callback != STATE_MAIN:
        reason = "callback"
    elif finished:
        reason = "finished"
    elif runner_state:
        reason = "state"
    elif print_job:
        reason = "print"
    elif choice != 3 or decided:
        reason = "button"
    elif command or touching:
        reason = "input"
    elif result:
        reason = "result"
    return {
        "kind": "options", "game_system": gs, "proc": proc, "work": work,
        "config_address": config_address, "config": packed,
        "values": values, "saved_values": saved_values,
        "callback": callback, "runner_state": runner_state, "finished": finished,
        "print_job": print_job, "choice": choice, "decided": decided,
        "command": command, "touching": touching, "x": start_x, "y": start_y,
        "scroll_y": scroll_y, "result": result,
        "ready": reason is None, "reason": reason,
    }


def _option(screen):
    if not isinstance(screen, dict) or screen.get("kind") != "options":
        raise OptionsError("OPTIONS_UNDECODED", "active ov068 options screen did not decode")
    _config_values(screen.get("values"), "OPTIONS_UNDECODED")
    _config_values(screen.get("config"))
    for field in ("work", "config_address", "callback", "scroll_y", "result", "x", "y"):
        if type(screen.get(field)) is not int:
            raise OptionsError("OPTIONS_UNDECODED", "options field %s did not decode" % field)
    if type(screen.get("ready")) is not bool:
        raise OptionsError("OPTIONS_UNDECODED", "options readiness did not decode")
    return screen


def _identity(screen, work, config_address):
    if screen["work"] != work or screen["config_address"] != config_address:
        raise OptionsError("OPTIONS_WORK_CHANGED", "options work or Config pointer changed")


def _scroll(screen):
    if screen["scroll_y"] != gen5ram.OPTION_SCROLL_Y:
        raise OptionsError("OPTIONS_SCROLL_CHANGED", "options touch layout is not initial scroll")


def _mapping(screen, config):
    values = _config_values(config)
    if _config_values(screen["values"], "OPTIONS_UNDECODED") != values:
        raise OptionsError("CONFIG_SCREEN_MISMATCH", "unpacked and packed option values differ")
    if _config_values(screen["config"]) != values:
        raise OptionsError("CONFIG_SCREEN_MISMATCH", "options Config snapshots differ")
    return values


def _screen(read_screen):
    screen = read_screen()
    if not isinstance(screen, dict) or not isinstance(screen.get("kind"), str):
        raise OptionsError("SCREEN_UNDECODED", "screen did not decode")
    return screen


def _field_menu(screen):
    entries = screen.get("entries")
    return (screen.get("kind") == "field_menu" and screen.get("awaiting") == "choice" and
            isinstance(entries, list) and any(
                isinstance(entry, dict) and entry.get("button_id") == 6 for entry in entries
            ))


def _wait_field_menu(read_screen, wait):
    for _ in range(FIELD_MENU_POLLS):
        screen = _screen(read_screen)
        if _field_menu(screen):
            return screen
        if screen["kind"] not in TRANSITION_SCREENS:
            raise OptionsError("UNEXPECTED_SCREEN", "unexpected screen while opening field menu")
        wait(1)
    raise OptionsError("FIELD_MENU_NOT_READY", "field menu button 6 did not become ready")


def _wait_open(read_screen, read_options, read_config, wait):
    identity = None
    for _ in range(OPEN_POLLS):
        raw = read_options()
        if raw is None:
            screen = _screen(read_screen)
            if screen["kind"] not in TRANSITION_SCREENS:
                raise OptionsError("UNEXPECTED_SCREEN", "unexpected screen while opening options")
            wait(1)
            continue
        screen = _option(raw)
        if identity is None:
            identity = (screen["work"], screen["config_address"])
        _identity(screen, *identity)
        _scroll(screen)
        config = read_config()
        _mapping(screen, config)
        if screen["ready"]:
            if screen["callback"] != STATE_MAIN:
                raise OptionsError("OPTIONS_NOT_READY", "options readiness invariant is inconsistent")
            return screen, config
        wait(1)
    raise OptionsError("OPTIONS_NOT_OPEN", "options screen did not become decoded and ready")


def _wait_ready(read_options, read_config, wait, identity):
    for _ in range(READY_POLLS):
        screen = _option(read_options())
        _identity(screen, *identity)
        _scroll(screen)
        config = read_config()
        _mapping(screen, config)
        if screen["ready"]:
            if screen["callback"] != STATE_MAIN:
                raise OptionsError("OPTIONS_NOT_READY", "options readiness invariant is inconsistent")
            return screen, config
        wait(1)
    raise OptionsError("OPTIONS_NOT_READY", "options screen did not return to ready state")


def _await_choice(read_options, read_config, wait, identity, change, before):
    expected = dict(before)
    expected[change["field"]] = change["value"]
    for _ in range(CHOICE_POLLS):
        screen = _option(read_options())
        _identity(screen, *identity)
        _scroll(screen)
        config = read_config()
        values = _mapping(screen, config)
        if values == expected:
            return config
        allowed = dict(before)
        allowed[change["field"]] = values[change["field"]]
        if values != allowed or values[change["field"]] not in (
                before[change["field"]], change["value"]):
            raise OptionsError("CHOICE_MISMATCH", "choice changed unexpected option values")
        wait(1)
    raise OptionsError("CHOICE_NOT_ACCEPTED", "choice was not accepted; not retrying", [change])


def _confirm(read_screen, read_options, wait, identity):
    touch_xy = gen5ram.option_confirm_touch()
    saw_fade = False
    for _ in range(CONFIRM_POLLS):
        raw = read_options()
        screen = _screen(read_screen)
        if raw is not None:
            options = _option(raw)
            _identity(options, *identity)
            _scroll(options)
            if options["callback"] not in (STATE_MAIN, STATE_APPLY, STATE_FADE_OUT):
                raise OptionsError("CONFIRM_AMBIGUOUS", "confirmation entered an unexpected state")
            if options["result"] != 0:
                raise OptionsError("CONFIRM_AMBIGUOUS", "confirmation changed the return result")
            if options["callback"] == STATE_FADE_OUT:
                if (options["x"], options["y"]) != touch_xy:
                    raise OptionsError("CONFIRM_AMBIGUOUS", "fade-out has no decoded confirm touch")
                saw_fade = True
        else:
            if not saw_fade:
                raise OptionsError("CONFIRM_UNDECODED", "options exited without decoded confirmation")
            # Confirm leaves result 0; ov010 reopens the field menu for result 0.
            if _field_menu(screen):
                return screen
            if screen["kind"] not in ("event", "loading", "unknown"):
                raise OptionsError("UNEXPECTED_SCREEN", "confirm did not return to field menu")
        if screen["kind"] not in TRANSITION_SCREENS:
            raise OptionsError("UNEXPECTED_SCREEN", "unexpected screen during confirmation")
        wait(1)
    raise OptionsError("CONFIRM_TIMEOUT", "confirmed options screen did not return to field menu")


def _close_field_menu(read_screen, press, wait):
    press("b")
    for _ in range(CLOSE_POLLS):
        screen = _screen(read_screen)
        kind = screen["kind"]
        if kind == "overworld" and screen.get("awaiting") is None:
            return screen
        if kind == "field_menu" and screen.get("awaiting") in ("choice", "animation"):
            wait(1)
            continue
        if kind in ("event", "loading", "unknown"):
            wait(1)
            continue
        raise OptionsError("UNEXPECTED_SCREEN", "ambiguous screen while closing field menu")
    raise OptionsError("MENU_CLOSE_FAILED", "field menu did not close after one B press")


def set_options(*, read_screen, read_options, read_config, press, touch, wait, choose):
    """Set FAST/OFF/SET, close the field menu, and verify overworld/Config."""
    screen = _screen(read_screen)
    if screen["kind"] != "overworld":
        raise OptionsError("UNEXPECTED_SCREEN", "options requires overworld; got %s" % screen["kind"])
    config = read_config()
    remaining = pending_changes(config)
    if not remaining:
        return {"ok": True, "changed": [], "config": config, "screen": screen}

    press("x")
    _wait_field_menu(read_screen, wait)
    result = choose("button:6")
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise OptionsError("MENU_CHOICE_FAILED", "field-menu button 6 was not accepted")
    opened, config = _wait_open(read_screen, read_options, read_config, wait)
    identity = (opened["work"], opened["config_address"])
    changed = []

    while remaining:
        _opened, config = _wait_ready(read_options, read_config, wait, identity)
        current = pending_changes(config)
        if ([item["field"] for item in current] != [item["field"] for item in remaining] or
                any(a["current"] != b["current"] for a, b in zip(current, remaining))):
            raise OptionsError("CONFIG_CHANGED", "option values changed before a verified touch", current)
        change = remaining[0]
        before = _config_values(config)
        touch(*change["touch"])
        config = _await_choice(read_options, read_config, wait, identity, change, before)
        changed.append(change["field"])
        remaining = remaining[1:]

    _opened, config = _wait_ready(read_options, read_config, wait, identity)
    if pending_changes(config):
        raise OptionsError("READBACK_MISMATCH", "choices did not produce FAST/OFF/SET")
    expected_final = _config_values(config)
    touch(*gen5ram.option_confirm_touch())
    _confirm(read_screen, read_options, wait, identity)
    screen = _close_field_menu(read_screen, press, wait)
    config = verify_readback(read_config)
    if _config_values(config) != expected_final:
        raise OptionsError("READBACK_MISMATCH", "confirmation changed unexpected option values")
    return {"ok": True, "changed": changed, "config": config, "screen": screen}
