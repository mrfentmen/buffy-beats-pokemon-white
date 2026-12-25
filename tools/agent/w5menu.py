"""Pokémon White ov095 battle-menu regions and cursor transitions from ROM."""
from collections import deque
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import g5rom  # noqa: E402

OV095_BASE = 0x06898020
DIRECTIONS = {"up": 6, "down": 7, "left": 8, "right": 9}
CONFIG = {
    "action": {"table": 0x0689D8D4, "rows": 0x0689DF64, "buttons": 0x0689D828},
    "move": {"table": 0x0689D91C, "rows": 0x0689E054},
    "choice": {"table": 0x0689D88C, "rows": 0x0689DC48},
}


class Menu:
    def __init__(self, name, regions, rows, values=None, buttons=None, list_values=None):
        self.name = name
        self.regions = regions
        self.rows = rows
        self.values = values or []
        self.buttons = buttons
        self.list_values = list_values

    def touch(self, index):
        top, bottom, left, right = self.regions[index]
        return ((left + right) // 2, (top + bottom) // 2)

    def control(self, current, previous, control, restricted_choice=False):
        row = self.rows[current]
        if control == "a":
            return row[10]
        if control == "b":
            value = row[11]
            if value < 0:
                if not restricted_choice:
                    return None
                value = -value if value != -128 else -128  # signed-byte negation
        else:
            value = row[DIRECTIONS[control]]
        if value == -128:
            return None
        if value < 0:
            # The game returns to prevCursor unless the encoded value names it.
            value = previous if -value != previous and previous != 15 else -value
        elif value & 0x40:
            value &= ~0x40
            if self.list_values is None:
                raise ValueError("cursor edge requires a previous-cursor list")
            for candidate in self.list_values:
                if candidate == 0xFF:
                    break
                if previous == candidate:
                    value = previous
                    break
        return value

    def route(self, current, previous, target):
        """Shortest D-pad route; previous cursor is part of the graph state."""
        if not (0 <= current < len(self.rows) and 0 <= target < len(self.rows)):
            return None
        previous = 15 if previous is None else previous
        start = (current, previous)
        queue = deque([start])
        seen = {start: None}
        while queue:
            state = queue.popleft()
            cursor, prev = state
            if cursor == target:
                out = []
                while seen[state] is not None:
                    state, direction = seen[state]
                    out.append(direction)
                return out[::-1]
            for direction in DIRECTIONS:
                nxt = self.control(cursor, prev, direction)
                if nxt is None or not 0 <= nxt < len(self.rows):
                    continue
                new = (nxt, cursor)
                if new in seen:
                    continue
                seen[new] = (state, direction)
                queue.append(new)
        return None


class RomMenus:
    def __init__(self, rom=None):
        self.rom = rom or g5rom._Rom()
        self.data = self.rom.file(95)
        self.cache = {}

    def bytes(self, address, size):
        offset = address - OV095_BASE
        if offset < 0 or offset + size > len(self.data):
            raise ValueError("ov095 address outside file: %s" % hex(address))
        return self.data[offset:offset + size]

    def menu(self, name):
        if name in self.cache:
            return self.cache[name]
        cfg = CONFIG[name]
        key, _flags, values = struct.unpack("<III", self.bytes(cfg["table"], 12))
        regions = []
        for index in range(32):
            top, bottom, left, right = struct.unpack("<BBBB", self.bytes(key + index * 4, 4))
            if top == 0xFF:
                break
            if top in (0xFE, 0xFD):
                raise ValueError("circle/skip touch regions are not supported")
            if top > bottom or left > right or bottom > 192 or right > 255:
                raise ValueError("invalid ov095 touch region")
            regions.append((top, bottom, left, right))
        else:
            raise ValueError("unterminated ov095 touch regions")
        if not regions:
            raise ValueError("empty ov095 menu")
        rows = [struct.unpack("<12b", self.bytes(cfg["rows"] + i * 12, 12))
                for i in range(len(regions))]
        vals = list(struct.unpack("<%di" % len(regions), self.bytes(values, len(regions) * 4)))
        buttons = list(self.bytes(cfg["buttons"], len(regions))) if cfg.get("buttons") else None
        menu = Menu(name, regions, rows, vals, buttons)
        self.cache[name] = menu
        return menu


_RO_MENUS = None


def load():
    global _RO_MENUS
    if _RO_MENUS is None:
        _RO_MENUS = RomMenus()
    return _RO_MENUS


def menu(name):
    return load().menu(name)
