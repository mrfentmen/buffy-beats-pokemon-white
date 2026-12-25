"""Injected, read-only preflight for the existing w5options decoder.

``ram`` is required; this module never constructs a live RAM or input driver.
Default readers are only w5options.options_screen and gen5ram.options on that
supplied object. No set-options function is accepted or called. A successful
result is evidence for a later, separately authorized integration, not permission
to send input.
"""
from collections.abc import Mapping
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import gen5ram  # noqa: E402
import w5options  # noqa: E402

TARGET_SPECS = tuple(
    (field, wanted, choice, gen5ram.OPTION_CHOICES[choice][2])
    for field, wanted, choice, _valid in w5options.TARGETS
)
EXPECTED_FIELDS = {
    "game_system", "proc_sys", "proc", "proc_work", "work", "config_address",
    "overlay", "proc_data", "seq", "sub_seq",
}
STATE_BLOCKERS = {
    w5options.STATE_FADE_IN: "OPTIONS_FADE_IN_UNSUPPORTED",
    w5options.STATE_FADE_OUT: "OPTIONS_FADE_OUT_UNSUPPORTED",
    w5options.STATE_DISCARD: "OPTIONS_DISCARD_PROMPT_UNSUPPORTED",
    w5options.STATE_KEEP_SAVED: "OPTIONS_KEEP_SAVED_UNSUPPORTED",
    w5options.STATE_APPLY: "OPTIONS_APPLY_UNSUPPORTED",
}
IDENTITY_KEYS = (
    "game_system", "proc_sys", "proc", "overlay", "proc_data", "seq", "sub_seq",
    "proc_work", "work", "push_pending", "replace_pending", "next_proc",
    "config_address",
)
SCREEN_KEYS = (
    "kind", "ready", "reason", "callback", "runner_state", "finished",
    "print_job", "choice", "decided", "command", "touching", "scroll_y",
    "result", "values", "config", "config_address",
)


def _blocker(code, message, **evidence):
    return {"code": code, "message": message, "evidence": evidence}


def _block(ram, address, size):
    if type(address) is not int or not gen5ram.valid_ptr(address, size):
        return None
    try:
        return ram.bytes(address, size)
    except (AttributeError, RuntimeError, ValueError, struct.error):
        return None


def _u32(ram, address):
    raw = _block(ram, address, 4)
    return struct.unpack("<I", raw)[0] if raw is not None else None


def _pointer(value, size=4):
    return (type(value) is int and value > 0 and not value & 3 and
            gen5ram.valid_ptr(value, size))


def _read_identity(ram):
    identity = {key: None for key in IDENTITY_KEYS}
    blockers = []
    if ram is None:
        return identity, [_blocker("RAM_READER_MISSING", "an injected RAM reader is required")], False

    def require(field, value, size, missing_code, stale_code):
        identity[field] = value
        if value == 0:
            blockers.append(_blocker(missing_code, field + " is null", field=field, value=value))
            return False
        if not _pointer(value, size):
            blockers.append(_blocker(
                stale_code, field + " is invalid or unreadable", field=field, value=value,
            ))
            return False
        return True

    gs = _u32(ram, gen5ram.GAME_SYSTEM_GLOBAL)
    if not require("game_system", gs, 0x24,
                   "GAME_SYSTEM_POINTER_MISSING", "GAME_SYSTEM_POINTER_STALE"):
        return identity, blockers, False
    proc_sys = _u32(ram, gs + 0x08)
    if not require("proc_sys", proc_sys, 0x14,
                   "PROC_SYS_POINTER_MISSING", "PROC_SYS_POINTER_STALE"):
        return identity, blockers, False
    raw = _block(ram, proc_sys, 0x14)
    if raw is None:
        blockers.append(_blocker(
            "PROC_SYS_POINTER_STALE", "ProcSys pointer could not be read",
            field="proc_sys", value=proc_sys,
        ))
        return identity, blockers, False
    proc, push, replace = struct.unpack_from("<3I", raw, 8)
    identity.update(push_pending=push, replace_pending=replace)
    if push or replace:
        blockers.append(_blocker(
            "OPTIONS_PROC_TRANSITION_UNSUPPORTED", "a proc transition is pending",
            push_pending=push, replace_pending=replace,
        ))
    if not require("proc", proc, 0x20,
                   "ACTIVE_PROC_POINTER_MISSING", "ACTIVE_PROC_POINTER_STALE"):
        return identity, blockers, False
    raw = _block(ram, proc, 0x20)
    if raw is None:
        blockers.append(_blocker(
            "ACTIVE_PROC_POINTER_STALE", "active Proc pointer could not be read",
            field="proc", value=proc,
        ))
        return identity, blockers, False

    data, overlay, seq, sub_seq, proc_work, work, _prev, next_proc = struct.unpack(
        "<8I", raw
    )
    identity.update(
        proc_data=data, overlay=overlay, seq=seq, sub_seq=sub_seq,
        proc_work=proc_work, work=work, next_proc=next_proc,
    )
    if overlay != w5options.OPTIONS_OVERLAY:
        blockers.append(_blocker(
            "OPTIONS_OVERLAY_MISMATCH", "active Proc is not ov068",
            expected=w5options.OPTIONS_OVERLAY, actual=overlay,
        ))
    if data != w5options.OPTIONS_PROC_DATA:
        blockers.append(_blocker(
            "OPTIONS_PROC_DATA_MISMATCH", "active ProcData is not the options table",
            expected=w5options.OPTIONS_PROC_DATA, actual=data,
        ))
    if seq != 2 or sub_seq != 0 or next_proc:
        blockers.append(_blocker(
            "OPTIONS_PROC_STATE_UNSUPPORTED", "active Proc is not in options main",
            seq=seq, sub_seq=sub_seq, next_proc=next_proc,
        ))
    require("work", work, 0x270,
            "OPTIONS_WORK_POINTER_MISSING", "OPTIONS_WORK_POINTER_STALE")
    return identity, blockers, True


def _values(mapping, prefix):
    blockers = []
    if not isinstance(mapping, Mapping):
        return {}, [_blocker(prefix + "_UNDECODED", prefix + " did not decode")], False
    values = {}
    for field in w5options.VALUE_FIELDS:
        value = mapping.get(field)
        if type(value) is not int:
            blockers.append(_blocker(
                prefix + "_FIELD_UNDECODED", field + " is missing or not an integer",
                field=field, value=value,
            ))
        elif value not in w5options.VALID_VALUES[field]:
            blockers.append(_blocker(
                prefix + "_VALUE_UNSUPPORTED", field + " has an unsupported value",
                field=field, value=value, allowed=w5options.VALID_VALUES[field],
            ))
        else:
            values[field] = value
    return values, blockers, not blockers


def _target_evidence(config):
    targets = []
    for field, wanted, choice, label in TARGET_SPECS:
        current = config.get(field) if isinstance(config, Mapping) else None
        supported = type(current) is int and current in w5options.VALID_VALUES[field]
        targets.append({
            "field": field, "current": current, "desired": wanted,
            "choice": choice, "label": label, "supported": supported,
            "matches": supported and current == wanted,
        })
    return targets


def _pending_evidence(config, blockers):
    try:
        pending = w5options.pending_changes(config)
    except (TypeError, ValueError, w5options.OptionsError) as exc:
        blockers.append(_blocker(
            "CONFIG_UNDECODED", "w5options rejected current Config", error=str(exc),
        ))
        return []
    return [{
        "field": item["field"], "current": item["current"],
        "desired": item["value"], "choice": item["choice"], "label": item["label"],
    } for item in pending]


def _identity_mismatches(expected, identity, screen):
    mismatches = {}
    if expected is not None:
        if not isinstance(expected, Mapping) or set(expected) - EXPECTED_FIELDS:
            return {"expected": {"error": "unsupported identity fields or container"}}
        actual = dict(identity)
        if isinstance(screen, Mapping):
            for field in ("game_system", "proc", "work", "config_address", "overlay", "proc_data"):
                if field in screen:
                    actual[field] = screen[field]
        for field, wanted in expected.items():
            current = actual.get(field)
            if type(wanted) is not int:
                mismatches[field] = {"expected": wanted, "actual": current, "error": "TYPE"}
            elif current is not None and current != wanted:
                mismatches[field] = {"expected": wanted, "actual": current}
    if isinstance(screen, Mapping) and screen.get("kind") == "options":
        for field in ("game_system", "proc", "work", "overlay", "proc_data"):
            if field in screen and identity.get(field) is not None:
                if screen[field] != identity[field]:
                    mismatches["decoder." + field] = {
                        "decoder": screen[field], "proc": identity[field],
                    }
    return mismatches


def _check_readiness(screen, blockers):
    integer_fields = (
        "callback", "runner_state", "finished", "print_job", "choice", "decided",
        "command", "touching", "scroll_y", "result",
    )
    if any(type(screen.get(field)) is not int for field in integer_fields):
        blockers.append(_blocker(
            "OPTIONS_READINESS_UNDECODED", "one or more readiness fields are missing or invalid",
            fields={field: screen.get(field) for field in integer_fields},
        ))
        return
    if type(screen.get("ready")) is not bool:
        blockers.append(_blocker(
            "OPTIONS_READINESS_UNDECODED", "ready is not boolean", ready=screen.get("ready"),
        ))
        return

    before = len(blockers)
    callback = screen["callback"]
    if callback in STATE_BLOCKERS:
        blockers.append(_blocker(
            STATE_BLOCKERS[callback], "options callback does not accept new input",
            callback=callback,
        ))
    elif callback != w5options.STATE_MAIN:
        blockers.append(_blocker(
            "OPTIONS_STATE_UNSUPPORTED", "unknown options callback", callback=callback,
        ))
    checks = (
        (screen["scroll_y"] != gen5ram.OPTION_SCROLL_Y,
         "OPTIONS_SCROLL_UNSUPPORTED", "options scroll layout changed",
         {"scroll_y": screen["scroll_y"], "expected": gen5ram.OPTION_SCROLL_Y}),
        (bool(screen["runner_state"]),
         "OPTIONS_RUNNER_STATE_UNSUPPORTED", "options runner state is not zero",
         {"runner_state": screen["runner_state"]}),
        (bool(screen["finished"]),
         "OPTIONS_RUNNER_FINISHED_UNSUPPORTED", "options runner is finished",
         {"finished": screen["finished"]}),
        (bool(screen["print_job"]),
         "OPTIONS_PRINT_BUSY", "options print queue is busy", {"print_job": screen["print_job"]}),
        (screen["choice"] != 3 or bool(screen["decided"]),
         "OPTIONS_BUTTON_PENDING", "an options button is pending",
         {"choice": screen["choice"], "decided": screen["decided"]}),
        (bool(screen["command"] or screen["touching"]),
         "OPTIONS_INPUT_PENDING", "options input is still active",
         {"command": screen["command"], "touching": screen["touching"]}),
        (bool(screen["result"]),
         "OPTIONS_RESULT_UNSUPPORTED", "options return result is not zero",
         {"result": screen["result"]}),
    )
    for condition, code, message, evidence in checks:
        if condition:
            blockers.append(_blocker(code, message, **evidence))
    if screen["ready"] and screen.get("reason") is not None:
        blockers.append(_blocker(
            "OPTIONS_READINESS_INCONSISTENT", "ready screen has a blocker reason",
            reason=screen["reason"],
        ))
    elif not screen["ready"] and len(blockers) == before:
        blockers.append(_blocker(
            "OPTIONS_NOT_READY", "options decoder reports not ready", reason=screen.get("reason"),
        ))


def preflight(*, ram, expected=None, decode_options=None, read_config=None):
    """Return read-only evidence and typed blockers; never send or authorize input."""
    blockers = []
    identity, identity_blockers, proc_decoded = _read_identity(ram)
    blockers.extend(identity_blockers)
    decode = w5options.options_screen if decode_options is None else decode_options
    read_cfg = gen5ram.options if read_config is None else read_config

    screen = None
    decoder_called = False
    if ram is not None and proc_decoded:
        if not callable(decode):
            blockers.append(_blocker(
                "OPTIONS_DECODER_UNSUPPORTED", "decode_options is not callable",
            ))
        else:
            decoder_called = True
            try:
                screen = decode(ram)
            except Exception as exc:
                blockers.append(_blocker(
                    "OPTIONS_DECODER_ERROR", "options decoder failed",
                    error_type=type(exc).__name__, error=str(exc),
                ))
    if decoder_called and screen is None:
        blockers.append(_blocker(
            "OPTIONS_SCREEN_UNDECODED", "active ov068 work or its internal pointers did not decode",
            identity=identity,
        ))
    if screen is not None and (not isinstance(screen, Mapping) or screen.get("kind") != "options"):
        blockers.append(_blocker(
            "OPTIONS_SCREEN_UNSUPPORTED", "decoder did not return an options screen",
            screen=screen if not isinstance(screen, Mapping) else dict(screen),
        ))
        screen = None

    mismatches = _identity_mismatches(expected, identity, screen)
    if mismatches:
        blockers.append(_blocker(
            "OPTIONS_IDENTITY_STALE", "active proc/work/Config identity is stale or inconsistent",
            mismatches=mismatches,
        ))
    options_evidence = None
    if isinstance(screen, Mapping):
        identity["config_address"] = screen.get("config_address")
        options_evidence = {key: screen.get(key) for key in SCREEN_KEYS}
        _check_readiness(screen, blockers)

    config = None
    if ram is not None:
        if not callable(read_cfg):
            blockers.append(_blocker("CONFIG_READER_UNSUPPORTED", "read_config is not callable"))
        else:
            try:
                config = read_cfg(ram)
            except Exception as exc:
                blockers.append(_blocker(
                    "CONFIG_READ_ERROR", "Config readback failed",
                    error_type=type(exc).__name__, error=str(exc),
                ))
    config_values, config_blockers, config_valid = _values(config, "CONFIG")
    blockers.extend(config_blockers)
    pending = _pending_evidence(config, blockers) if config_valid else []

    if isinstance(screen, Mapping):
        screen_values, screen_value_blockers, screen_values_valid = _values(
            screen.get("values"), "OPTIONS_VALUES"
        )
        decoder_values, decoder_value_blockers, decoder_values_valid = _values(
            screen.get("config"), "OPTIONS_CONFIG"
        )
        blockers.extend(screen_value_blockers)
        blockers.extend(decoder_value_blockers)
        if config_valid and screen_values_valid and decoder_values_valid:
            if not (config_values == screen_values == decoder_values):
                blockers.append(_blocker(
                    "CONFIG_SCREEN_MISMATCH", "independent, unpacked, and packed Config values differ",
                    independent=config_values, unpacked=screen_values, packed=decoder_values,
                ))

    return {
        "ok": not blockers,
        "input_enabled": False,
        "set_options_called": False,
        "authorization_required": True,
        "blockers": blockers,
        "pending_fields": [item["field"] for item in pending],
        "evidence": {
            "identity": identity,
            "options": options_evidence,
            "config": dict(config) if isinstance(config, Mapping) else config,
            "targets": _target_evidence(config),
            "pending_changes": pending,
        },
    }
