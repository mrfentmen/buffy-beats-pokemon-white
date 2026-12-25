"""Fail-closed, offline Pokémon White (IRAO) shop and MyItem decoding.

Layouts come from the matched ov021 shop C, arm9 MyItem/BmpMenuList C, and
the proven White addresses in gen5ram.py. RAM is always dependency-injected;
this module never opens an emulator, MCP session, save, or ROM.

Pure decoders accept synthetic bytes. ``read_shop`` follows ScriptWork.userWork
(+0x3C) only when the normalized wait function is White's 0x021B3178.
Malformed pointers, states, rows, and short reads raise ValueError. No purchase
or screen_state integration is provided.
"""
import struct

RAM_BASE = 0x02000000
RAM_SIZE = 0x400000
SCRIPT_WORK_SIZE = 0x14C
SCRIPT_WORK_MAGIC = 0x3643F
USER_WORK_OFFSET = 0x3C
SHOP_WAIT = 0x021B3178
SHOP_TASK_SIZE = 0x214
SHOP_WORK_OFFSET = 0x08
MAX_SHOP_ITEMS = 40
ITEM_LAST = 626
LIST_MENU_SIZE = 0x50
LIST_ENTRY_SIZE = 8
LIST_VISIBLE_ROWS = 7
LIST_CANCEL_VALUE = 0xFFFFFFFE
LIST_TERMINATOR = 0xFFFFFFFF
SHOP_QUANTITY_MAX = 99

TASK_STATES = (
    "CAMERA_END_DELAY", "CAMERA_DELAY", "CAMERA_PREPARE", "CAMERA_MOVE",
    "SHOP", "CAMERA_RETURN", "CAMERA_RESUME", "FREE",
)
SHOP_STATES = (
    "INIT", "LIST_POLL", "QUANTITY_ENTER", "QUANTITY_STEP", "LIST_RESUME",
    "YESNO_OPEN", "YESNO_OPEN_NOICON", "YESNO_POLL", "PURCHASE",
    "BONUS_ITEM", "MESSAGE_WAIT", "EXIT",
)
SPECIAL_SHOP_KINDS = frozenset((0xF7, 0xF8, 0xF9, 0xFA, 0xFB, 0xFD, 0xFE, 0xFF))

MONEY = 0x0223CDCC
BAG_BASE = 0x02233FCC
BAG_SIZE = 0x9C0
BAG_STACK_MAX = 999
# name: (offset from MyItem base, slots). Pocket numbers are items=0,
# medicine=1, tmhm=2, berries=3, key_items=4 in MYITEM_SAVEDATA_GetPocket.
POCKET_LAYOUT = {
    "items": (0x000, 0x136),
    "key_items": (0x4D8, 0x53),
    "tmhm": (0x624, 0x6D),
    "medicine": (0x7D8, 0x30),
    "berries": (0x898, 0x40),
}


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _u32(raw, offset):
    return struct.unpack_from("<I", raw, offset)[0]


def _s32(raw, offset):
    return struct.unpack_from("<i", raw, offset)[0]


def _exact_size(raw, size, label):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != size:
        length = len(raw) if isinstance(raw, (bytes, bytearray)) else "non-bytes"
        raise ValueError("%s must be 0x%X bytes, got %s" % (label, size, length))


def _integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("invalid %s" % label)
    return value


def _item_id(value):
    return _integer(value, "item id", 1, ITEM_LAST)


def valid_ptr(address, size=4):
    return (type(address) is int and type(size) is int and size >= 0 and
            RAM_BASE <= address and address + size <= RAM_BASE + RAM_SIZE)


def _pointer(address, size, label):
    if not valid_ptr(address, size) or address & 3:
        raise ValueError("invalid %s pointer" % label)
    return address


def _read(ram, address, size, label):
    _pointer(address, size, label)
    try:
        raw = ram.bytes(address, size)
    except Exception as exc:
        raise ValueError("unreadable %s at 0x%08X" % (label, address)) from exc
    _exact_size(raw, size, label)
    return raw


def _bag_slot(raw, pocket, index):
    _exact_size(raw, 4, "bag slot")
    item_id, quantity = struct.unpack("<HH", raw)
    where = "%s slot %d" % (pocket, index)
    if item_id == 0 and quantity == 0:
        return None
    if item_id == 0 or quantity == 0:
        raise ValueError("inconsistent " + where)
    _item_id(item_id)
    _integer(quantity, where + " quantity", 1, BAG_STACK_MAX)
    if pocket == "tmhm" and quantity != 1:
        raise ValueError("TM/HM stack exceeds one")
    return item_id, quantity


def decode_bag(raw):
    """Decode an exact 0x9C0 MyItem block into occupied {slot,id,qty} rows."""
    _exact_size(raw, BAG_SIZE, "MyItem")
    bag = {}
    seen = set()
    for pocket, (offset, capacity) in POCKET_LAYOUT.items():
        rows = []
        for index in range(capacity):
            start = offset + index * 4
            slot = _bag_slot(raw[start:start + 4], pocket, index)
            if slot is None:
                continue
            item_id, quantity = slot
            if item_id in seen:
                raise ValueError("duplicate item id %d across MyItem pockets" % item_id)
            seen.add(item_id)
            rows.append({"slot": index, "id": item_id, "qty": quantity})
        bag[pocket] = rows
    return bag


def read_bag(ram, address=BAG_BASE):
    """Read MyItem at the proven White base (or an explicit synthetic base)."""
    return decode_bag(_read(ram, address, BAG_SIZE, "MyItem"))


def _validate_bag(bag):
    if type(bag) is not dict or set(bag) != set(POCKET_LAYOUT):
        raise ValueError("invalid MyItem pockets")
    owners = {}
    used = {}
    for pocket, (_offset, capacity) in POCKET_LAYOUT.items():
        rows = bag[pocket]
        if type(rows) is not list or len(rows) > capacity:
            raise ValueError("invalid %s pocket" % pocket)
        used[pocket] = len(rows)
        previous = -1
        for row in rows:
            if type(row) is not dict or set(row) != {"slot", "id", "qty"}:
                raise ValueError("invalid bag row")
            slot = _integer(row["slot"], "bag slot", 0, capacity - 1)
            if slot <= previous:
                raise ValueError("unsorted or duplicate bag slots")
            previous = slot
            item_id = _item_id(row["id"])
            quantity = _integer(row["qty"], "bag quantity", 1, BAG_STACK_MAX)
            if pocket == "tmhm" and quantity != 1:
                raise ValueError("TM/HM stack exceeds one")
            if item_id in owners:
                raise ValueError("duplicate item id across MyItem pockets")
            owners[item_id] = (pocket, row)
    return owners, used


def owned_quantity(bag, item_id):
    """Return owned quantity, or a valid zero; reject ambiguous/malformed bags."""
    item_id = _item_id(item_id)
    owners, _used = _validate_bag(bag)
    owner = owners.get(item_id)
    return owner[1]["qty"] if owner is not None else 0


def decode_shop_task(raw):
    """Decode and validate one exact 0x214-byte ShopTask, including signed prices."""
    _exact_size(raw, SHOP_TASK_SIZE, "ShopTask")
    task_state, sub_state, shop_kind, shop_variant = raw[:4]
    shop_state, next_state = raw[8], raw[9]
    _integer(task_state, "task state", 0, len(TASK_STATES) - 1)
    _integer(shop_state, "shop state", 0, len(SHOP_STATES) - 1)
    _integer(next_state, "next shop state", 0, len(SHOP_STATES) - 1)
    if sub_state != 0:
        raise ValueError("invalid shop task subState")
    if task_state < 4 and shop_state != 0:
        raise ValueError("shop initialized before camera completion")
    if task_state > 4 and shop_state != SHOP_STATES.index("EXIT"):
        raise ValueError("shop task exit without SHOP_STATE_EXIT")
    if shop_kind in SPECIAL_SHOP_KINDS:
        if shop_variant != 0:
            raise ValueError("special shopKind requires zero shopVariant")
    elif shop_variant != shop_kind:
        raise ValueError("ordinary shopKind must equal shopVariant")

    item_count = _u16(raw, 0x168)
    _integer(item_count, "shop itemCount", 0, MAX_SHOP_ITEMS)
    is_tm_raw, bp_raw = raw[0x16A], raw[0x16B]
    if is_tm_raw not in (0, 1) or bp_raw not in (0, 1):
        raise ValueError("invalid shop flag byte")
    is_tm_shop, uses_bp = bool(is_tm_raw), bool(bp_raw)
    initialized = task_state > 4 or (task_state == 4 and shop_state > 0)
    if initialized:
        if uses_bp != (shop_kind in (0xFE, 0xFD)):
            raise ValueError("shopKind/currency mismatch")
        if shop_kind == 0xFD and not is_tm_shop:
            raise ValueError("0xFD shop must be a TM shop")
        if shop_kind in (0xF7, 0xF8, 0xF9, 0xFA, 0xFB, 0xFE) and is_tm_shop:
            raise ValueError("shopKind/TM flag mismatch")
    elif is_tm_shop or uses_bp:
        raise ValueError("shop flags set before initialization")

    money_data = _pointer(_u32(raw, 0x14), 4, "moneyData")
    bag_data = _pointer(_u32(raw, 0x18), BAG_SIZE, "bagData")
    battle_point_data = _pointer(_u32(raw, 0x20), 2, "battlePointData")
    if money_data != MONEY or bag_data != BAG_BASE:
        raise ValueError("shop save pointers do not match proven White bases")
    item_slots = _u32(raw, 0x188)
    list_menu = _u32(raw, 0x1AC)
    list_active = task_state == 4 and shop_state > 0
    if list_active:
        _pointer(item_slots, (item_count + 2) * LIST_ENTRY_SIZE, "itemSlots")
        _pointer(list_menu, LIST_MENU_SIZE, "listMenu")
    elif not initialized:
        if item_count != 0 or item_slots != 0 or list_menu != 0:
            raise ValueError("shop list exists before initialization")

    quantity = _u16(raw, 0x210)
    max_quantity = _u32(raw, 0x20C)
    _integer(quantity, "shop quantity", 0, SHOP_QUANTITY_MAX)
    _integer(max_quantity, "shop maxQuantity", 0, SHOP_QUANTITY_MAX)
    if shop_state in (2, 3) and not 1 <= quantity <= max_quantity:
        raise ValueError("invalid quantity-select state")
    if _u16(raw, 0x212) not in (0, 1):
        raise ValueError("invalid introShown")
    current_item = _u16(raw, 0x204)
    if current_item:
        _item_id(current_item)

    items = []
    for index in range(item_count):
        offset = 0x28 + index * 8
        item_id = _item_id(_u16(raw, offset))
        items.append({"id": item_id, "price": _s32(raw, offset + 4)})
    return {
        "task_state": task_state, "task_state_name": TASK_STATES[task_state],
        "sub_state": sub_state, "shop_kind": shop_kind, "shop_variant": shop_variant,
        "field_region_arg": _u32(raw, 0x04),
        "shop_state": shop_state, "shop_state_name": SHOP_STATES[shop_state],
        "next_state": next_state, "heap_id": _u16(raw, 0x0C),
        "money_data": money_data, "bag_data": bag_data,
        "battle_point_data": battle_point_data,
        "item_count": item_count, "items": items,
        "is_tm_shop": is_tm_shop, "uses_battle_points": uses_bp,
        "item_slots": item_slots, "list_menu": list_menu,
        "item_id": current_item, "price": _u32(raw, 0x208),
        "max_quantity": max_quantity, "quantity": quantity,
        "intro_shown": _u16(raw, 0x212),
        "initialized": initialized, "list_active": list_active, "cursor": None,
    }


def decode_list_menu(raw, entries_raw, *, item_count, items_address, shop_address):
    """Decode BmpMenuList and its 8-byte rows; validate item and cancel entries.

    Matched C allocates itemCount+2 slots, exposes itemCount+1 list rows plus
    one terminator, clamps seven visible rows to count, and copies itemSlots
    and ShopWork into the list's items/userData back-pointers.
    """
    _exact_size(raw, LIST_MENU_SIZE, "BmpMenuList")
    _integer(item_count, "shop itemCount", 0, MAX_SHOP_ITEMS)
    _pointer(items_address, (item_count + 2) * LIST_ENTRY_SIZE, "itemSlots")
    _pointer(shop_address, 4, "ShopWork")
    _exact_size(entries_raw, (item_count + 2) * LIST_ENTRY_SIZE, "shop list entries")
    if _u32(raw, 0x00) != items_address or _u32(raw, 0x1C) != shop_address:
        raise ValueError("list items/userData do not match ShopTask")
    _pointer(_u32(raw, 0x3C), 1, "list cursor object")
    count = _u16(raw, 0x10)
    rows = _u16(raw, 0x12)
    if count != item_count + 1 or rows != min(LIST_VISIBLE_ROWS, count):
        raise ValueError("list count/visibleRows mismatch")
    template_cancelable = bool(_u16(raw, 0x1A) & 0x8000)
    if not template_cancelable:
        raise ValueError("shop list template is not cancelable")
    no_cancel = raw[0x4A]
    if no_cancel not in (0, 1):
        raise ValueError("invalid list noCancel byte")
    scroll, row = _u16(raw, 0x40), _u16(raw, 0x42)
    if row >= rows or scroll > count - rows:
        raise ValueError("list scroll/row outside visible window")
    index = scroll + row
    if index >= count:
        raise ValueError("list cursor outside entries")

    for index_in_list in range(item_count + 1):
        text, value = struct.unpack_from("<II", entries_raw, index_in_list * 8)
        if text in (0, LIST_TERMINATOR) or not valid_ptr(text, 1):
            raise ValueError("invalid shop list text pointer")
        expected = LIST_CANCEL_VALUE if index_in_list == item_count else index_in_list
        if value != expected:
            raise ValueError("shop list value mismatch at row %d" % index_in_list)
    terminator = _u32(entries_raw, (item_count + 1) * 8)
    if terminator != LIST_TERMINATOR:
        raise ValueError("missing shop list terminator")
    cancel = index == item_count
    return {
        "count": count, "visible_rows": rows, "scroll": scroll, "row": row,
        "index": index, "kind": "cancel" if cancel else "item",
        "value": -2 if cancel else index, "item_index": None if cancel else index,
        "cancelable": no_cancel == 0, "template_cancelable": template_cancelable,
    }


def read_shop(ram, script_work_address, wait_address):
    """Follow validated ScriptWork -> userWork -> ShopTask and active list pointers."""
    _integer(wait_address, "wait function", 0, 0xFFFFFFFF)
    wait = wait_address & ~1
    if wait != SHOP_WAIT:
        raise ValueError("wait function is not White StepShopTask")
    script = _read(ram, script_work_address, SCRIPT_WORK_SIZE, "ScriptWork")
    if _u32(script, 0) != SCRIPT_WORK_MAGIC:
        raise ValueError("invalid ScriptWork magic")
    task_address = _pointer(_u32(script, USER_WORK_OFFSET), SHOP_TASK_SIZE, "userWork")
    task = decode_shop_task(_read(ram, task_address, SHOP_TASK_SIZE, "ShopTask"))
    task.update(script_work=script_work_address, task_address=task_address, wait=wait)
    task["money"] = _u32(_read(ram, task["money_data"], 4, "money"), 0)
    task["battle_points"] = _u16(
        _read(ram, task["battle_point_data"], 2, "battle points"), 0)
    if task["task_state"] == 4 and 0 < task["shop_state"] < len(SHOP_STATES) - 1:
        kind = "battle_points" if task["uses_battle_points"] else "money"
        task["currency"] = {"kind": kind, "amount": task[kind]}
    else:
        task["currency"] = None
    if task["list_active"]:
        list_raw = _read(ram, task["list_menu"], LIST_MENU_SIZE, "BmpMenuList")
        entries_raw = _read(ram, task["item_slots"],
                            (task["item_count"] + 2) * LIST_ENTRY_SIZE, "shop list entries")
        task["cursor"] = decode_list_menu(
            list_raw, entries_raw, item_count=task["item_count"],
            items_address=task["item_slots"], shop_address=task_address + SHOP_WORK_OFFSET)
    return task


def _shop_row(shop, row_index):
    if type(shop) is not dict or shop.get("task_state") != 4 or shop.get("shop_state") not in (1, 2, 3):
        raise ValueError("affordable quantity requires list/quantity shop state")
    items = shop.get("items")
    item_count = shop.get("item_count")
    if type(items) is not list or type(item_count) is not int or item_count != len(items) \
            or not 0 <= item_count <= MAX_SHOP_ITEMS:
        raise ValueError("invalid shop items")
    if row_index is None:
        cursor = shop.get("cursor")
        if type(cursor) is not dict or cursor.get("kind") != "item":
            raise ValueError("shop cursor is not on an item row")
        row_index = cursor.get("item_index")
    _integer(row_index, "shop row", 0, item_count - 1)
    row = items[row_index]
    if type(row) is not dict or set(row) != {"id", "price"}:
        raise ValueError("invalid shop row")
    item_id = _item_id(row["id"])
    price = _integer(row["price"], "shop price", -0x80000000, 0x7FFFFFFF)
    if price <= 0:
        raise ValueError("shop price must be positive")
    return item_id, price


def _shop_currency(shop):
    flag = shop.get("uses_battle_points")
    if type(flag) is not bool:
        raise ValueError("invalid shop currency flag")
    currency = shop.get("currency")
    if type(currency) is not dict or set(currency) != {"kind", "amount"}:
        raise ValueError("shop currency is not initialized")
    expected = "battle_points" if flag else "money"
    if currency["kind"] != expected:
        raise ValueError("shop currency kind mismatch")
    amount = _integer(currency["amount"], "shop currency", 0, 0xFFFFFFFF)
    if expected == "battle_points":
        _integer(amount, "battle points", 0, 0xFFFF)
    if shop.get(expected) != amount:
        raise ValueError("shop currency amount mismatch")
    return amount


def affordable_quantity(shop, bag, pocket=None, row_index=None, *, max_stack=None):
    """Return the capped affordable quantity (0..99), or reject bad state.

    ``max_stack`` is mandatory on every call and must come from proven item
    metadata. It is never inferred from the pocket. Only LIST_POLL,
    QUANTITY_ENTER, and QUANTITY_STEP are accepted. Zero and negative signed
    prices are invalid. An unowned non-TM item also needs its proven pocket.
    """
    max_stack = _integer(max_stack, "item max_stack", 1, BAG_STACK_MAX)
    item_id, price = _shop_row(shop, row_index)
    currency = _shop_currency(shop)
    owners, used = _validate_bag(bag)
    owner = owners.get(item_id)
    if pocket is not None and pocket not in POCKET_LAYOUT:
        raise ValueError("invalid MyItem pocket")
    if owner is not None:
        actual_pocket, row = owner
        if pocket is not None and pocket != actual_pocket:
            raise ValueError("item pocket mismatch")
        pocket = actual_pocket
        owned = row["qty"]
    else:
        owned = 0
        if pocket is None:
            if not shop.get("is_tm_shop"):
                raise ValueError("pocket required for unowned non-TM item")
            pocket = "tmhm"
    if shop.get("is_tm_shop") is not True and shop.get("is_tm_shop") is not False:
        raise ValueError("invalid TM shop flag")
    if shop["is_tm_shop"] and pocket != "tmhm":
        raise ValueError("TM shop item is outside TM/HM pocket")
    if owned > max_stack:
        raise ValueError("owned quantity exceeds item max_stack")
    if owned == max_stack:
        return 0
    if owner is None and used[pocket] >= POCKET_LAYOUT[pocket][1]:
        return 0
    return max(0, min(currency // price, SHOP_QUANTITY_MAX, max_stack - owned))
