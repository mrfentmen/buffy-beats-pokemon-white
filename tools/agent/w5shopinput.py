"""Fail-closed, dependency-injected Pokémon White shop button input.

The caller supplies a fresh ``read_shop()`` mapping and a synchronous
``press(button)`` callable.  A snapshot contains the mapping returned by
``g5shop.read_shop`` plus ``bag`` (from ``g5shop.read_bag``) and, in
``YESNO_POLL``, ``yesno``.  ``from_ram`` wires those readers and the proven
ov021 YES/NO menu decoder; it never supplies a live button callable itself.

Only LIST_POLL, QUANTITY_ENTER, QUANTITY_STEP, and YESNO_POLL are input
states.  QUANTITY_ENTER is an automatic/busy state, so it never receives a
button.  Every button is preceded by a new decode and followed immediately by
another decode.  There are no touch regions, retries, implicit row choices,
or claims of a completed purchase without independent before/after evidence.
"""
import copy
import os
import struct
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Callable, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import g5items  # noqa: E402
import g5shop  # noqa: E402

LIST_POLL = "LIST_POLL"
QUANTITY_ENTER = "QUANTITY_ENTER"
QUANTITY_STEP = "QUANTITY_STEP"
YESNO_POLL = "YESNO_POLL"
INPUT_STATES = frozenset((LIST_POLL, QUANTITY_ENTER, QUANTITY_STEP, YESNO_POLL))
BUTTONS = frozenset(("up", "down", "left", "right", "a", "b"))

# ShopWork.yesNoMenu is at ShopTask+0x18C (ShopWork starts at +8).  BmpMenu
# and its two BmpMenuWork entries are decoded from the matched ov021/arm9 C.
YESNO_MENU_OFFSET = 0x18C
YESNO_MENU_SIZE = 0x38
YESNO_ITEMS_SIZE = 0x10

# Stable machine-readable error codes.
READ_FAILED = "READ_FAILED"
INPUT_FAILED = "INPUT_FAILED"
UNSUPPORTED_STATE = "UNSUPPORTED_STATE"
BUSY = "BUSY"
SCREEN_CHANGED = "SCREEN_CHANGED"
AMBIGUOUS_TRANSITION = "AMBIGUOUS_TRANSITION"
MISSING_CURSOR = "MISSING_CURSOR"
INVALID_CURSOR = "INVALID_CURSOR"
MISSING_ITEMS = "MISSING_ITEMS"
INVALID_ITEMS = "INVALID_ITEMS"
INVALID_ROW = "INVALID_ROW"
INVALID_PRICE = "INVALID_PRICE"
INVALID_CURRENCY = "INVALID_CURRENCY"
MISSING_BAG = "MISSING_BAG"
INVALID_BAG = "INVALID_BAG"
MISSING_METADATA = "MISSING_METADATA"
METADATA_MISMATCH = "METADATA_MISMATCH"
INVALID_QUANTITY = "INVALID_QUANTITY"
UNAFFORDABLE = "UNAFFORDABLE"
INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
POCKET_FULL = "POCKET_FULL"
INVALID_YESNO = "INVALID_YESNO"
YES_NOT_SELECTED = "YES_NOT_SELECTED"
INPUT_NOT_CONFIRMED = "INPUT_NOT_CONFIRMED"
CONFIRMATION_NOT_CONFIRMED = "CONFIRMATION_NOT_CONFIRMED"
PURCHASE_NOT_VERIFIED = "PURCHASE_NOT_VERIFIED"
CANCEL_NOT_CONFIRMED = "CANCEL_NOT_CONFIRMED"
MAX_POLLS = "MAX_POLLS"
WAIT_FAILED = "WAIT_FAILED"
PURCHASE_PENDING = "PURCHASE_PENDING"

# These states advance without a button.  Polling is always bounded and uses
# fresh reads; no automatic state is treated as permission to press A.
AUTOMATIC_STATES = frozenset((
    QUANTITY_ENTER, "LIST_RESUME", "YESNO_OPEN", "YESNO_OPEN_NOICON",
    "PURCHASE", "BONUS_ITEM", "MESSAGE_WAIT",
))
FINAL_AUTOMATIC_STATES = frozenset((
    "LIST_RESUME", "PURCHASE", "BONUS_ITEM", "MESSAGE_WAIT",
))


class ShopInputError(RuntimeError):
    """A stable fail-closed error; ``input_sent`` distinguishes readback failures."""

    def __init__(self, code, message, shop=None, input_sent=False):
        super().__init__(message)
        self.code = code
        self.shop = shop
        self.input_sent = input_sent


@dataclass(frozen=True)
class ShopResult:
    """One verified input operation, not necessarily a completed purchase.

    ``pending`` means the decoded transition is proven but another automatic
    state must be left before more input.  Money/item fields are observations
    from independent reads.  ``purchase_verified`` is true only when the
    selected item and currency deltas exactly match the confirmed quantity.
    """

    action: str
    before: Mapping
    after: Mapping
    buttons: Tuple[str, ...] = ()
    row_index: Optional[int] = None
    quantity: Optional[int] = None
    pending: bool = False
    purchase_verified: bool = False
    money_before: Optional[int] = None
    money_after: Optional[int] = None
    item_before: Optional[int] = None
    item_after: Optional[int] = None
    blocker: Optional[str] = None

    @property
    def state(self):
        return self.after.get("shop_state_name")

    @property
    def money_delta(self):
        if self.money_before is None or self.money_after is None:
            return None
        return self.money_after - self.money_before

    @property
    def item_delta(self):
        if self.item_before is None or self.item_after is None:
            return None
        return self.item_after - self.item_before

    @property
    def bag_delta(self):
        """Selected-item delta, not an unexamined whole-bag delta."""
        return self.item_delta

    @property
    def changes_verified(self):
        return self.purchase_verified


@dataclass(frozen=True)
class _Context:
    state: str
    index: int
    row: Mapping
    metadata: Mapping
    bag: Mapping
    cap: int
    owned: int
    currency_kind: str
    currency: int
    price: int


def _fail(code, message, shop=None):
    raise ShopInputError(code, message, shop)


def _raw(ram, address, size, *, aligned=True):
    if (not g5shop.valid_ptr(address, size) or
            (aligned and (type(address) is not int or address & 3))):
        raise ValueError("invalid shop input pointer")
    try:
        raw = ram.bytes(address, size)
    except Exception as exc:
        raise ValueError("unreadable shop input structure") from exc
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != size:
        raise ValueError("short shop input structure")
    return bytes(raw)


def _word(raw, offset):
    return struct.unpack_from("<I", raw, offset)[0]


def decode_yesno(ram, shop):
    """Decode and validate the ov021 YES/NO menu for a YESNO_POLL snapshot.

    YES is entry zero/value 0; NO is entry one/value -2.  The selected byte is
    BmpMenu+0x2D.  Missing, stale, malformed, or ambiguous menus raise
    ValueError; no selection is inferred from screen text.
    """
    if not isinstance(shop, Mapping) or shop.get("shop_state_name") != YESNO_POLL:
        raise ValueError("YES/NO decode requires YESNO_POLL")
    task = shop.get("task_address")
    if not g5shop.valid_ptr(task, g5shop.SHOP_TASK_SIZE) or task & 3:
        raise ValueError("invalid ShopTask address")
    menu_address = _word(_raw(ram, task + YESNO_MENU_OFFSET, 4), 0)
    if not g5shop.valid_ptr(menu_address, YESNO_MENU_SIZE) or menu_address & 3:
        raise ValueError("invalid YES/NO menu pointer")
    menu = _raw(ram, menu_address, YESNO_MENU_SIZE)
    items_address = _word(menu, 0)
    if not g5shop.valid_ptr(items_address, YESNO_ITEMS_SIZE) or items_address & 3:
        raise ValueError("invalid YES/NO items pointer")
    items = _raw(ram, items_address, YESNO_ITEMS_SIZE)
    if menu[9] != 1 or menu[10] != 2 or _word(menu, 0x28) != 2:
        raise ValueError("unexpected YES/NO menu layout")
    selected = menu[0x2D]
    if selected not in (0, 1):
        raise ValueError("invalid YES/NO selected byte")
    if (_word(items, 4), _word(items, 12)) != (0, 0xFFFFFFFE):
        raise ValueError("YES/NO entry values are ambiguous")
    for offset in (0, 8):
        text = _word(items, offset)
        if text in (0, 0xFFFFFFFF) or not g5shop.valid_ptr(text, 1):
            raise ValueError("invalid YES/NO text pointer")
    return {
        "selected": selected,
        "selection": "YES" if selected == 0 else "NO",
        "values": (0, -2),
        "menu": menu_address,
        "items": items_address,
    }


def _state(shop, *, require_shop=True):
    if not isinstance(shop, Mapping):
        _fail(UNSUPPORTED_STATE, "shop state is not a typed mapping")
    name = shop.get("shop_state_name")
    number = shop.get("shop_state")
    if name is None and type(number) is int and 0 <= number < len(g5shop.SHOP_STATES):
        name = g5shop.SHOP_STATES[number]
    if name not in g5shop.SHOP_STATES:
        _fail(UNSUPPORTED_STATE, "unknown shop state %r" % (name,), shop)
    if number is not None and (type(number) is not int or
                               not 0 <= number < len(g5shop.SHOP_STATES) or
                               g5shop.SHOP_STATES[number] != name):
        _fail(UNSUPPORTED_STATE, "shop state name/number mismatch", shop)
    if require_shop:
        task = shop.get("task_state", 4)
        task_name = shop.get("task_state_name", "SHOP")
        if type(task) is not int or task != 4 or task_name != "SHOP":
            _fail(UNSUPPORTED_STATE, "shop task is not active SHOP", shop)
    elif "task_state" in shop and type(shop.get("task_state")) is not int:
        _fail(UNSUPPORTED_STATE, "invalid shop task state", shop)
    return name


def _next_state(shop):
    number = shop.get("next_state")
    name = shop.get("next_state_name")
    if number is None and name is None:
        return None
    if type(number) is not int or not 0 <= number < len(g5shop.SHOP_STATES):
        _fail(AMBIGUOUS_TRANSITION, "invalid next shop state", shop)
    decoded = g5shop.SHOP_STATES[number]
    if name is not None and name != decoded:
        _fail(AMBIGUOUS_TRANSITION, "next shop state name/number mismatch", shop)
    return decoded


def _busy(shop):
    if shop.get("busy") or shop.get("input_locked") or shop.get("choice_made"):
        return True
    if not shop.get("input_enabled", True) or shop.get("ready") is False:
        return True
    if shop.get("pending") not in (None, -1):
        return True
    if shop.get("printerBusy") not in (None, 0, False):
        return True
    awaiting = shop.get("awaiting")
    return awaiting is not None and awaiting not in ("choice", "input", "ready")


def _require_ready(shop, allowed):
    name = _state(shop)
    if name not in INPUT_STATES:
        _fail(UNSUPPORTED_STATE, "unsupported shop input state %s" % name, shop)
    if name == QUANTITY_ENTER or _busy(shop):
        _fail(BUSY, "shop is busy or not ready for input", shop)
    if name not in allowed:
        _fail(UNSUPPORTED_STATE, "%s does not accept this input" % name, shop)
    return name


def _rows(shop):
    items = shop.get("items")
    if not isinstance(items, (list, tuple)) or not items:
        _fail(MISSING_ITEMS, "shop has no decoded item rows", shop)
    count = shop.get("item_count", len(items))
    if (type(count) is not int or count != len(items) or
            not 0 < count <= g5shop.MAX_SHOP_ITEMS):
        _fail(INVALID_ITEMS, "shop item count is inconsistent", shop)
    for row in items:
        if not isinstance(row, Mapping):
            _fail(INVALID_ITEMS, "shop item row is not typed", shop)
        item_id = row.get("id")
        if type(item_id) is not int or not 1 <= item_id <= g5shop.ITEM_LAST:
            _fail(INVALID_ITEMS, "shop item row has invalid id", shop)
        if type(row.get("price")) is not int:
            _fail(INVALID_PRICE, "shop item row has invalid price", shop)
    return items


def _row_index(value, rows):
    if type(value) is not int or not 0 <= value < len(rows):
        _fail(INVALID_ROW, "explicit shop row is outside the decoded items")
    return value


def _cursor(shop, rows):
    cursor = shop.get("cursor")
    if not isinstance(cursor, Mapping):
        _fail(MISSING_CURSOR, "shop cursor is not decoded", shop)
    count = len(rows)
    index = cursor.get("index")
    kind = cursor.get("kind")
    if type(index) is not int or not 0 <= index <= count:
        _fail(INVALID_CURSOR, "shop cursor index is invalid", shop)
    if kind == "item":
        if (type(cursor.get("item_index")) is not int or
                cursor.get("item_index") != index or index >= count):
            _fail(INVALID_CURSOR, "item cursor is ambiguous", shop)
        if "value" in cursor and (type(cursor.get("value")) is not int or
                                  cursor.get("value") != index):
            _fail(INVALID_CURSOR, "item cursor value is ambiguous", shop)
    elif kind == "cancel":
        if index != count or cursor.get("item_index") is not None:
            _fail(INVALID_CURSOR, "cancel cursor is ambiguous", shop)
        if "value" in cursor and (type(cursor.get("value")) is not int or
                                  cursor.get("value") != -2):
            _fail(INVALID_CURSOR, "cancel cursor value is ambiguous", shop)
    else:
        _fail(INVALID_CURSOR, "unknown shop cursor kind", shop)
    scroll = cursor.get("scroll", 0)
    row = cursor.get("row", index)
    if (type(scroll) is not int or type(row) is not int or
            scroll < 0 or row < 0 or scroll + row != index):
        _fail(INVALID_CURSOR, "shop cursor scroll/row is inconsistent", shop)
    return cursor


def _signature(rows):
    return tuple((row["id"], row["price"]) for row in rows)


def _currency(shop):
    flag = shop.get("uses_battle_points")
    if type(flag) is not bool:
        _fail(INVALID_CURRENCY, "shop currency flag is not decoded", shop)
    currency = shop.get("currency")
    if not isinstance(currency, Mapping):
        _fail(INVALID_CURRENCY, "shop currency is not decoded", shop)
    expected = "battle_points" if flag else "money"
    kind = currency.get("kind")
    amount = currency.get("amount")
    maximum = 0xFFFF if flag else 0xFFFFFFFF
    if (kind != expected or type(amount) is not int or
            not 0 <= amount <= maximum or shop.get(expected) != amount):
        _fail(INVALID_CURRENCY, "shop currency is inconsistent", shop)
    return kind, amount


def _owned(bag, item_id, shop):
    if not isinstance(bag, Mapping):
        _fail(MISSING_BAG, "shop bag is not decoded", shop)
    try:
        owned = g5shop.owned_quantity(bag, item_id)
        owner = None
        for pocket, rows in bag.items():
            for row in rows:
                if row["id"] == item_id:
                    owner = (pocket, row)
        return owned, owner
    except (ValueError, KeyError, TypeError) as exc:
        raise ShopInputError(INVALID_BAG, "shop bag is malformed", shop) from exc


def _identity(shop, row):
    if (type(shop.get("item_id")) is not int or type(shop.get("price")) is not int or
            shop.get("item_id") != row["id"] or shop.get("price") != row["price"]):
        _fail(SCREEN_CHANGED, "selected shop item/price changed", shop)


def _quantity(shop, context):
    value = shop.get("quantity")
    if (type(value) is not int or not 1 <= value <= g5shop.SHOP_QUANTITY_MAX or
            value > context.cap):
        _fail(INVALID_QUANTITY, "decoded quantity is outside the proven bounds", shop)
    maximum = shop.get("max_quantity")
    if maximum is not None and (type(maximum) is not int or
                                not 0 <= maximum <= g5shop.SHOP_QUANTITY_MAX):
        _fail(INVALID_QUANTITY, "decoded maxQuantity is invalid", shop)
    if maximum and value > maximum:
        _fail(INVALID_QUANTITY, "decoded quantity exceeds shop maxQuantity", shop)
    if context.state in (QUANTITY_ENTER, QUANTITY_STEP):
        if (type(maximum) is not int or not 1 <= maximum <= g5shop.SHOP_QUANTITY_MAX or
                value > maximum):
            _fail(INVALID_QUANTITY, "decoded quantity exceeds shop maxQuantity", shop)
    return value


def _yesno(shop):
    value = shop.get("yesno")
    if value is None and shop.get("yesno_selection") is not None:
        value = {"selection": shop.get("yesno_selection")}
    if not isinstance(value, Mapping):
        _fail(INVALID_YESNO, "YES/NO selection is not decoded", shop)
    selected = value.get("selected", value.get("cursor"))
    selection = value.get("selection")
    values = value.get("values")
    if values is None and isinstance(value.get("entries"), (list, tuple)):
        entries = value["entries"]
        if len(entries) == 2 and all(isinstance(entry, Mapping) for entry in entries):
            values = tuple(entry.get("value") for entry in entries)
    if values is not None:
        if not isinstance(values, (list, tuple)) or len(values) != 2:
            _fail(INVALID_YESNO, "YES/NO entries are ambiguous", shop)
        if any(type(entry) is not int for entry in values):
            _fail(INVALID_YESNO, "YES/NO entry values are not integers", shop)
        normalized = tuple(-2 if entry == 0xFFFFFFFE else entry for entry in values)
        if normalized != (0, -2):
            _fail(INVALID_YESNO, "YES/NO entry values are ambiguous", shop)
    if selected is None and selection in ("YES", "NO"):
        selected = 0 if selection == "YES" else 1
    if type(selected) is not int or selected not in (0, 1):
        _fail(INVALID_YESNO, "YES/NO cursor is missing or invalid", shop)
    decoded = "YES" if selected == 0 else "NO"
    if selection is not None and selection != decoded:
        _fail(INVALID_YESNO, "YES/NO selection and cursor disagree", shop)
    return {"selected": selected, "selection": decoded, "values": values}


class ShopInput:
    """Small button-only shop primitive with all external effects injected.

    ``read_shop`` and ``read_bag`` take no arguments and must perform fresh
    decodes.  ``lookup`` may be a callable or an object with ``lookup(id)``.
    ``read_yesno(shop)`` is called only for YESNO_POLL snapshots.  No argument
    defaults to a live controller, emulator, MCP port, or touch implementation.
    """

    def __init__(self, read_shop: Callable[[], Mapping], press: Callable[[str], Any],
                 read_bag: Optional[Callable[[], Mapping]] = None,
                 lookup: Any = None, read_yesno: Optional[Callable[[Mapping], Any]] = None):
        if not callable(read_shop) or not callable(press):
            raise TypeError("read_shop and press must be callable")
        if read_bag is not None and not callable(read_bag):
            raise TypeError("read_bag must be callable")
        if read_yesno is not None and not callable(read_yesno):
            raise TypeError("read_yesno must be callable")
        self._reader = read_shop
        self._press = press
        self._bag_reader = read_bag
        self._lookup = g5items.lookup if lookup is None else lookup
        self._yesno_reader = read_yesno

    @classmethod
    def from_ram(cls, ram, script_work_address, wait_address, press, *, lookup=None):
        """Wire readers from a RAM object or a zero-argument RAM factory.

        A factory is called separately for every shop, bag, and YES/NO read so
        no cached page can survive into the next snapshot.  Non-callable RAM
        objects retain the original object-caller behavior.
        """
        factory = ram if callable(ram) else lambda: ram
        return cls(
            lambda: g5shop.read_shop(factory(), script_work_address, wait_address),
            press,
            read_bag=lambda: g5shop.read_bag(factory()),
            lookup=lookup,
            read_yesno=lambda shop: decode_yesno(factory(), shop),
        )

    def _read(self):
        try:
            raw = self._reader()
        except ShopInputError:
            raise
        except Exception as exc:
            raise ShopInputError(READ_FAILED, "fresh shop read failed") from exc
        if not isinstance(raw, Mapping):
            raise ShopInputError(READ_FAILED, "shop reader returned no typed mapping")
        try:
            shop = copy.deepcopy(dict(raw))
        except Exception as exc:
            raise ShopInputError(READ_FAILED, "shop snapshot could not be isolated") from exc
        if self._bag_reader is not None:
            try:
                shop["bag"] = copy.deepcopy(self._bag_reader())
            except Exception as exc:
                raise ShopInputError(READ_FAILED, "fresh bag read failed", shop) from exc
        if self._yesno_reader is not None and shop.get("shop_state_name") == YESNO_POLL:
            try:
                shop["yesno"] = copy.deepcopy(self._yesno_reader(shop))
            except ShopInputError:
                raise
            except Exception as exc:
                raise ShopInputError(INVALID_YESNO, "YES/NO menu did not decode", shop) from exc
        return shop

    def _attempt(self, plan, after_plan=None):
        """Run one plan; every actual button has fresh before/after reads."""
        before = self._read()
        try:
            decision = plan(before)
        except ShopInputError:
            raise
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            raise ShopInputError(AMBIGUOUS_TRANSITION, "invalid shop snapshot", before) from exc
        if decision is None:
            return before, before, None, None, None
        button, context = decision
        if button not in BUTTONS:
            _fail(INPUT_FAILED, "unsupported button requested", before)
        try:
            receipt = self._press(button)
        except Exception as exc:
            try:
                after = self._read()
            except Exception:
                after = before
            raise ShopInputError(INPUT_FAILED, "button injection failed", after, True) from exc
        try:
            after = self._read()
        except ShopInputError as exc:
            exc.input_sent = True
            raise
        if receipt is False or (isinstance(receipt, Mapping) and receipt.get("ok") is False):
            raise ShopInputError(INPUT_FAILED, "button injection reported failure", after, True)
        after_context = None
        if after_plan is not None:
            try:
                after_context = after_plan(before, after, context)
            except ShopInputError as exc:
                exc.input_sent = True
                raise
            except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
                raise ShopInputError(AMBIGUOUS_TRANSITION,
                                     "invalid post-input shop snapshot", after, True) from exc
        return before, after, button, context, after_context

    def _metadata(self, item_id, shop):
        try:
            provider = self._lookup
            meta = provider.lookup(item_id) if hasattr(provider, "lookup") else provider(item_id)
        except Exception as exc:
            raise ShopInputError(MISSING_METADATA, "item metadata could not be read", shop) from exc
        if not isinstance(meta, Mapping) or meta.get("supported") is not True:
            _fail(MISSING_METADATA, "item metadata is unsupported or missing", shop)
        if "id" in meta and (type(meta.get("id")) is not int or meta.get("id") != item_id):
            _fail(METADATA_MISMATCH, "item metadata id mismatch", shop)
        pocket = meta.get("pocket")
        if (not isinstance(pocket, str) or pocket not in g5shop.POCKET_LAYOUT or
                type(meta.get("max_stack")) is not int or
                not 1 <= meta["max_stack"] <= g5shop.BAG_STACK_MAX):
            _fail(MISSING_METADATA, "item pocket/max_stack is not proven", shop)
        return meta

    def _context(self, shop, row_index=None):
        state = _state(shop)
        rows = _rows(shop)
        cursor = _cursor(shop, rows)
        if row_index is None:
            if cursor["kind"] != "item":
                _fail(MISSING_CURSOR, "shop cursor is not on an item row", shop)
            index = cursor["item_index"]
        else:
            index = _row_index(row_index, rows)
        row = rows[index]
        meta = self._metadata(row["id"], shop)
        bag = shop.get("bag")
        owned, owner = _owned(bag, row["id"], shop)
        price = row["price"]
        if price <= 0:
            _fail(INVALID_PRICE, "final shop price must be positive", shop)
        currency_kind, currency = _currency(shop)
        pocket = meta["pocket"]
        max_stack = meta["max_stack"]
        if owner is not None and owner[0] != pocket:
            _fail(METADATA_MISMATCH, "item pocket disagrees with the bag", shop)
        if type(shop.get("is_tm_shop")) is not bool:
            _fail(UNSUPPORTED_STATE, "TM shop flag is not decoded", shop)
        if shop["is_tm_shop"] and pocket != "tmhm":
            _fail(METADATA_MISMATCH, "TM shop item is outside the TM/HM pocket", shop)
        if owned > max_stack:
            _fail(INVALID_QUANTITY, "owned quantity exceeds proven max_stack", shop)
        # Pocket capacity is a new-slot gate, not a divisor of stack quantity.
        if owner is None and len(bag[pocket]) >= g5shop.POCKET_LAYOUT[pocket][1]:
            _fail(POCKET_FULL, "proven item pocket has no free slot", shop)
        if owned == max_stack:
            _fail(UNAFFORDABLE, "item has reached its proven max_stack", shop)
        if currency < price:
            _fail(INSUFFICIENT_FUNDS, "currency cannot buy one at the final shop price", shop)
        manual_cap = min(g5shop.SHOP_QUANTITY_MAX, max_stack - owned, currency // price)
        if state in (LIST_POLL, QUANTITY_ENTER, QUANTITY_STEP):
            try:
                cap = g5shop.affordable_quantity(
                    shop, bag, pocket=pocket, row_index=index, max_stack=max_stack)
            except ValueError as exc:
                raise ShopInputError(INVALID_QUANTITY, "shop quantity proof failed", shop) from exc
            if cap != manual_cap:
                _fail(AMBIGUOUS_TRANSITION, "independent quantity proofs disagree", shop)
        else:
            cap = manual_cap
        if cap < 1:
            _fail(UNAFFORDABLE, "row has no affordable quantity", shop)
        if state in (QUANTITY_ENTER, QUANTITY_STEP, YESNO_POLL):
            _identity(shop, row)
        return _Context(state, index, row, meta, bag, cap, owned,
                        currency_kind, currency, price)

    def affordable_quantity(self, row_index):
        """Read-only fresh proven cap for an explicit row; emits no input."""
        shop = self._read()
        if _state(shop) not in INPUT_STATES:
            _fail(UNSUPPORTED_STATE, "quantity proof requires an input state", shop)
        return self._context(shop, row_index).cap

    def _navigate(self, row_index, required_quantity=None):
        first_before = None
        buttons = []

        def after_plan(before, after, context):
            if _state(after, require_shop=False) != LIST_POLL:
                _fail(SCREEN_CHANGED, "list changed during cursor movement", after)
            _require_ready(after, {LIST_POLL})
            rows = _rows(after)
            cursor = _cursor(after, rows)
            if _signature(rows) != context["signature"]:
                _fail(SCREEN_CHANGED, "shop rows changed during cursor movement", after)
            if cursor["index"] != context["expected"]:
                _fail(INPUT_NOT_CONFIRMED, "cursor did not move exactly one row", after)
            self._context(after, context["index"])

        for _ in range(g5shop.MAX_SHOP_ITEMS + 1):
            def plan(shop):
                nonlocal first_before
                if first_before is None:
                    first_before = shop
                _require_ready(shop, {LIST_POLL})
                rows = _rows(shop)
                index = _row_index(row_index, rows)
                cursor = _cursor(shop, rows)
                context = self._context(shop, index)
                if (required_quantity is not None and
                        required_quantity > context.cap):
                    _fail(INVALID_QUANTITY,
                          "requested quantity exceeds the proven affordable cap", shop)
                if cursor["index"] == index:
                    return None
                direction = "down" if index > cursor["index"] else "up"
                expected = cursor["index"] + (1 if direction == "down" else -1)
                return direction, {
                    "index": index, "expected": expected, "signature": _signature(rows),
                }

            try:
                before, after, button, context, _after = self._attempt(plan, after_plan)
            except ShopInputError as exc:
                if buttons:
                    exc.input_sent = True
                raise
            if button is None:
                return ShopResult("move_to_row", first_before or before, before,
                                  tuple(buttons), row_index=row_index)
            buttons.append(button)
        error = ShopInputError(AMBIGUOUS_TRANSITION, "explicit row navigation did not converge")
        error.input_sent = bool(buttons)
        raise error

    def move_to_row(self, row_index):
        """Move to an explicit affordable row with verified one-step input only."""
        return self._navigate(row_index)

    def select_row(self, row_index, required_quantity=None):
        """Move to an explicit affordable row, then press A once and verify it."""
        navigation = self._navigate(row_index, required_quantity)
        expected_signature = _signature(_rows(navigation.after))

        def plan(shop):
            _require_ready(shop, {LIST_POLL})
            rows = _rows(shop)
            index = _row_index(row_index, rows)
            cursor = _cursor(shop, rows)
            if _signature(rows) != expected_signature or cursor["index"] != index:
                _fail(SCREEN_CHANGED, "row changed before A confirmation", shop)
            context = self._context(shop, index)
            if (required_quantity is not None and
                    required_quantity > context.cap):
                _fail(INVALID_QUANTITY,
                      "requested quantity exceeds the proven affordable cap", shop)
            return "a", {"context": context, "signature": expected_signature}

        def after_plan(before, after, context):
            return self._selection_after(after, context)

        try:
            _before, after, _button, context, after_context = self._attempt(plan, after_plan)
        except ShopInputError as exc:
            if navigation.buttons:
                exc.input_sent = True
            raise
        return ShopResult(
            "select_row", navigation.before, after, navigation.buttons + ("a",),
            row_index=row_index, quantity=after_context["quantity"],
            pending=after_context["pending"])

    def _selection_after(self, after, plan):
        context = plan["context"]
        name = _state(after, require_shop=False)
        if name == LIST_POLL:
            _fail(INPUT_NOT_CONFIRMED, "A did not leave the shop list", after)
        allowed = (QUANTITY_ENTER, QUANTITY_STEP, YESNO_POLL,
                   "MESSAGE_WAIT", "YESNO_OPEN", "YESNO_OPEN_NOICON")
        if name not in allowed:
            _fail(AMBIGUOUS_TRANSITION, "row selection entered an ambiguous state", after)
        if name in (QUANTITY_STEP, YESNO_POLL):
            _require_ready(after, {name})
        rows = _rows(after)
        cursor = _cursor(after, rows)
        if _signature(rows) != plan["signature"] or cursor["index"] != context.index:
            _fail(AMBIGUOUS_TRANSITION, "row selection changed item identity", after)
        _identity(after, context.row)
        after_context = self._context(after, context.index)
        quantity = _quantity(after, after_context)
        if name == "MESSAGE_WAIT" and _next_state(after) not in (
                QUANTITY_ENTER, "YESNO_OPEN", "YESNO_OPEN_NOICON"):
            _fail(AMBIGUOUS_TRANSITION, "row selection has an ambiguous next state", after)
        if name == YESNO_POLL:
            _yesno(after)
        return {
            "quantity": quantity,
            "pending": name in (QUANTITY_ENTER, "MESSAGE_WAIT", "YESNO_OPEN", "YESNO_OPEN_NOICON"),
        }

    def _change_quantity(self, delta, expected=None):
        if type(delta) is not int or delta not in (-1, 1):
            raise ShopInputError(INVALID_QUANTITY, "quantity step must be exactly +1 or -1")

        def plan(shop):
            _require_ready(shop, {QUANTITY_STEP})
            context = self._context(shop)
            current = _quantity(shop, context)
            if expected is not None and current != expected:
                _fail(SCREEN_CHANGED, "quantity changed before the verified step", shop)
            maximum = shop.get("max_quantity")
            limit = min(context.cap, maximum)
            if (delta == 1 and current >= limit) or (delta == -1 and current <= 1):
                _fail(INVALID_QUANTITY, "quantity step would leave the proven bounds", shop)
            return ("up" if delta == 1 else "down"), {
                "context": context, "current": current, "expected": current + delta,
                "signature": _signature(_rows(shop)),
            }

        def after_plan(before, after, context):
            if _state(after, require_shop=False) != QUANTITY_STEP:
                _fail(SCREEN_CHANGED, "quantity input changed shop state", after)
            _require_ready(after, {QUANTITY_STEP})
            after_context = self._context(after)
            if (after_context.index != context["context"].index or
                    _signature(_rows(after)) != context["signature"]):
                _fail(SCREEN_CHANGED, "quantity input changed the selected row", after)
            current = _quantity(after, after_context)
            if current != context["expected"]:
                _fail(INPUT_NOT_CONFIRMED, "quantity did not change by exactly one", after)
            return {"context": after_context, "quantity": current}

        before, after, button, context, after_context = self._attempt(plan, after_plan)
        return ShopResult(
            "increment" if delta == 1 else "decrement", before, after, (button,),
            row_index=context["context"].index, quantity=after_context["quantity"])

    def change_quantity(self, delta, expected=None):
        """Change quantity by one; boundary and malformed steps send nothing."""
        return self._change_quantity(delta, expected)

    def increment_quantity(self, expected=None):
        return self._change_quantity(1, expected)

    def decrement_quantity(self, expected=None):
        return self._change_quantity(-1, expected)

    def _confirm_context(self, shop, row_index=None, expected_quantity=None):
        context = self._context(shop, row_index)
        if row_index is not None:
            cursor = _cursor(shop, _rows(shop))
            if cursor["kind"] != "item" or cursor["item_index"] != row_index:
                _fail(SCREEN_CHANGED, "confirmation cursor changed the explicit row", shop)
        quantity = _quantity(shop, context)
        if expected_quantity is not None and quantity != expected_quantity:
            _fail(INPUT_NOT_CONFIRMED,
                  "quantity changed before confirmation", shop)
        return context, quantity

    def _quantity_confirm_plan(self, shop, expected_quantity=None, row_index=None):
        _require_ready(shop, {QUANTITY_STEP})
        context, quantity = self._confirm_context(shop, row_index, expected_quantity)
        return "a", {
            "kind": "quantity", "context": context, "quantity": quantity,
            "signature": _signature(_rows(shop)),
        }

    def _yes_confirm_plan(self, shop, expected_quantity=None, row_index=None,
                          allow_pending=False):
        _require_ready(shop, {YESNO_POLL})
        context, quantity = self._confirm_context(shop, row_index, expected_quantity)
        yesno = _yesno(shop)
        if yesno["selection"] != "YES":
            _fail(YES_NOT_SELECTED, "A confirmation requires decoded YES, not NO", shop)
        return "a", {
            "kind": "yes", "context": context, "quantity": quantity,
            "signature": _signature(_rows(shop)), "yesno": yesno,
            "allow_pending": allow_pending,
        }

    def _quantity_confirm_after(self, after, plan):
        name = _state(after, require_shop=False)
        if name == QUANTITY_STEP:
            _fail(INPUT_NOT_CONFIRMED, "quantity A did not advance the shop", after)
        if name not in (YESNO_POLL, "MESSAGE_WAIT", "YESNO_OPEN", "YESNO_OPEN_NOICON"):
            _fail(AMBIGUOUS_TRANSITION, "quantity confirmation entered an ambiguous state", after)
        if name == YESNO_POLL:
            _require_ready(after, {YESNO_POLL})
        rows = _rows(after)
        cursor = _cursor(after, rows)
        context = plan["context"]
        if _signature(rows) != plan["signature"] or cursor["index"] != context.index:
            _fail(AMBIGUOUS_TRANSITION, "quantity confirmation changed the row", after)
        _identity(after, context.row)
        after_context = self._context(after, context.index)
        quantity = _quantity(after, after_context)
        if quantity != plan["quantity"]:
            _fail(AMBIGUOUS_TRANSITION, "quantity changed during A confirmation", after)
        if name == "MESSAGE_WAIT" and _next_state(after) not in (
                "YESNO_OPEN", "YESNO_OPEN_NOICON"):
            _fail(AMBIGUOUS_TRANSITION, "quantity confirmation has an ambiguous next state", after)
        if name == YESNO_POLL:
            _yesno(after)
        return {"quantity": quantity, "pending": name != YESNO_POLL}

    def _post_confirm_context(self, shop, row_index):
        """Validate post-input identity without requiring another affordable purchase."""
        state = _state(shop, require_shop=False)
        rows = _rows(shop)
        cursor = _cursor(shop, rows)
        index = _row_index(row_index, rows)
        if cursor["kind"] != "item" or cursor["item_index"] != index:
            _fail(AMBIGUOUS_TRANSITION, "post-input cursor changed the selected row", shop)
        row = rows[index]
        owned, owner = _owned(shop.get("bag"), row["id"], shop)
        currency_kind, currency = _currency(shop)
        return {"state": state, "index": index, "row": row, "owned": owned,
                "owner": owner, "currency_kind": currency_kind, "currency": currency}

    def _yes_confirm_after(self, after, plan):
        name = _state(after, require_shop=False)
        if name == YESNO_POLL:
            _fail(CONFIRMATION_NOT_CONFIRMED, "YES confirmation did not leave YESNO_POLL", after)
        if name not in ("PURCHASE", "MESSAGE_WAIT", "BONUS_ITEM", "LIST_RESUME", LIST_POLL):
            _fail(AMBIGUOUS_TRANSITION, "YES confirmation entered an ambiguous state", after)
        if name == LIST_POLL:
            _require_ready(after, {LIST_POLL})
        context = plan["context"]
        rows = _rows(after)
        cursor = _cursor(after, rows)
        if _signature(rows) != plan["signature"] or cursor["index"] != context.index:
            _fail(AMBIGUOUS_TRANSITION, "YES confirmation changed the selected row", after)
        after_context = self._post_confirm_context(after, context.index)
        after_owned = after_context["owned"]
        after_kind = after_context["currency_kind"]
        after_currency = after_context["currency"]
        if after_kind != context.currency_kind:
            _fail(AMBIGUOUS_TRANSITION, "shop currency changed during confirmation", after)
        money_delta = after_currency - context.currency
        item_delta = after_owned - context.owned
        expected_cost = context.price * plan["quantity"]
        verified = money_delta == -expected_cost and item_delta == plan["quantity"]
        if name == "MESSAGE_WAIT" and _next_state(after) not in ("BONUS_ITEM", "LIST_RESUME"):
            _fail(AMBIGUOUS_TRANSITION, "purchase has an ambiguous next state", after)
        if name == "PURCHASE":
            # PURCHASE is the proven A transition, but payment/addition may not
            # have run yet.  Never turn that into a completed-purchase claim.
            if not verified and (money_delta != 0 or item_delta != 0):
                _fail(AMBIGUOUS_TRANSITION, "PURCHASE has inconsistent independent deltas", after)
            pending = True
        elif not verified:
            # The high-level buy flow may poll an automatic state while the
            # independent deltas are still zero.  The primitive's default stays
            # fail-closed for callers that do not explicitly allow that wait.
            if not (plan.get("allow_pending") and
                    name in FINAL_AUTOMATIC_STATES and
                    money_delta == 0 and item_delta == 0):
                _fail(PURCHASE_NOT_VERIFIED,
                      "independent money/item reads do not prove the confirmed purchase", after)
            pending = True
        else:
            pending = name != LIST_POLL
        return {
            "quantity": plan["quantity"], "pending": pending,
            "purchase_verified": verified,
            "money_before": context.currency, "money_after": after_currency,
            "item_before": context.owned, "item_after": after_owned,
        }

    def _confirm(self, requested=None, expected_quantity=None, row_index=None,
                 allow_pending=False):
        def plan(shop):
            name = _state(shop)
            if requested == "quantity" or (requested is None and name == QUANTITY_STEP):
                return self._quantity_confirm_plan(shop, expected_quantity, row_index)
            if requested == "yes" or (requested is None and name == YESNO_POLL):
                return self._yes_confirm_plan(
                    shop, expected_quantity, row_index, allow_pending)
            if name == QUANTITY_ENTER:
                _fail(BUSY, "QUANTITY_ENTER is automatic; wait for QUANTITY_STEP", shop)
            _fail(UNSUPPORTED_STATE, "A confirm requires quantity or YESNO_POLL", shop)

        def after_plan(before, after, context):
            if context["kind"] == "quantity":
                return self._quantity_confirm_after(after, context)
            return self._yes_confirm_after(after, context)

        before, after, button, context, after_context = self._attempt(plan, after_plan)
        return ShopResult(
            "confirm_quantity" if context["kind"] == "quantity" else "confirm_yes",
            before, after, (button,), row_index=context["context"].index,
            quantity=after_context["quantity"], pending=after_context["pending"],
            purchase_verified=after_context.get("purchase_verified", False),
            money_before=after_context.get("money_before"),
            money_after=after_context.get("money_after"),
            item_before=after_context.get("item_before"),
            item_after=after_context.get("item_after"))

    def confirm(self):
        """Confirm quantity or decoded YES, based only on a fresh state."""
        return self._confirm()

    def confirm_quantity(self, expected_quantity=None, row_index=None):
        return self._confirm("quantity", expected_quantity, row_index)

    def confirm_yes(self, expected_quantity=None, row_index=None, allow_pending=False):
        return self._confirm("yes", expected_quantity, row_index, allow_pending)

    def _poll_buy(self, shop, *, wait, wait_frames, budget, buttons, validate):
        """Poll only automatic states, with one fresh read per budget unit."""
        while True:
            name = _state(shop, require_shop=False)
            if name not in AUTOMATIC_STATES:
                return shop
            if budget[0] <= 0:
                raise ShopInputError(
                    MAX_POLLS, "automatic shop polling budget exhausted", shop,
                    bool(buttons))
            if wait_frames:
                try:
                    receipt = wait(wait_frames)
                except Exception as exc:
                    raise ShopInputError(
                        WAIT_FAILED, "shop polling wait failed", shop,
                        bool(buttons)) from exc
                if receipt is False or (isinstance(receipt, Mapping) and
                                        receipt.get("ok") is False):
                    raise ShopInputError(
                        WAIT_FAILED, "shop polling wait reported failure", shop,
                        bool(buttons))
            budget[0] -= 1
            shop = self._read()
            validate(shop)

    def buy(self, row_index, quantity, *, max_polls=240, wait_frames=30, wait=None):
        """Buy one explicit row/quantity through verified ShopInput transitions.

        ``wait`` is an injected public wait callable.  It is called only while
        an automatic state is being polled, never as a substitute for input
        readback.  The returned ShopResult is pending unless a fresh LIST_POLL
        read proves both exact currency and selected-item deltas.
        """
        buttons = []
        try:
            return self._buy(row_index, quantity, max_polls=max_polls,
                             wait_frames=wait_frames, wait=wait, buttons=buttons)
        except ShopInputError as exc:
            if buttons:
                exc.input_sent = True
            raise

    def _buy(self, row_index, quantity, *, max_polls, wait_frames, wait, buttons):
        if type(row_index) is not int or not 0 <= row_index < g5shop.MAX_SHOP_ITEMS:
            raise ShopInputError(INVALID_ROW, "row_index is outside 0..39")
        if type(quantity) is not int or not 1 <= quantity <= g5shop.SHOP_QUANTITY_MAX:
            raise ShopInputError(INVALID_QUANTITY, "quantity is outside 1..99")
        if type(max_polls) is not int or not 1 <= max_polls <= 240:
            raise ShopInputError(MAX_POLLS, "max_polls is outside 1..240")
        if type(wait_frames) is not int or not 0 <= wait_frames <= 30:
            raise ShopInputError(WAIT_FAILED, "wait_frames is outside 0..30")
        if not callable(wait):
            raise ShopInputError(WAIT_FAILED, "an injected public wait is required")
        budget = [max_polls]

        def perform(fn, *args, **kwargs):
            result = fn(*args, **kwargs)
            buttons.extend(result.buttons)
            return result

        first = self._read()
        name = _state(first)
        if name in AUTOMATIC_STATES:
            # Do not resume an unknown mid-transaction.  Automatic states may
            # only settle back to a fresh list before a new explicit purchase.
            first = self._poll_buy(
                first, wait=wait, wait_frames=wait_frames, budget=budget,
                buttons=buttons,
                validate=lambda snap: _state(snap, require_shop=False))
            name = _state(first)
        if name != LIST_POLL:
            raise ShopInputError(
                UNSUPPORTED_STATE, "shop_buy requires a fresh LIST_POLL", first,
                bool(buttons))
        context = self._context(first, row_index)
        if quantity > context.cap:
            raise ShopInputError(
                INVALID_QUANTITY, "requested quantity exceeds the proven affordable cap",
                first, bool(buttons))
        signature = _signature(_rows(first))

        def identity(shop):
            state = _state(shop, require_shop=False)
            rows = _rows(shop)
            cursor = _cursor(shop, rows)
            if (_signature(rows) != signature or cursor["kind"] != "item" or
                    cursor["item_index"] != row_index):
                _fail(SCREEN_CHANGED, "explicit shop row changed during purchase", shop)
            if state in (QUANTITY_ENTER, QUANTITY_STEP, YESNO_POLL):
                _identity(shop, rows[row_index])
            return state

        def poll(shop):
            return self._poll_buy(
                shop, wait=wait, wait_frames=wait_frames, budget=budget,
                buttons=buttons, validate=identity)

        selected = perform(self.select_row, row_index, required_quantity=quantity)
        current = selected.after
        name = identity(current)
        if name in AUTOMATIC_STATES:
            current = poll(current)
            name = identity(current)
        if name not in (QUANTITY_STEP, YESNO_POLL):
            raise ShopInputError(
                UNSUPPORTED_STATE, "row selection did not reach quantity or YES/NO",
                current, bool(buttons))

        if name == QUANTITY_STEP:
            current_quantity = _quantity(current, self._context(current, row_index))
            while current_quantity != quantity:
                delta = 1 if current_quantity < quantity else -1
                fn = self.increment_quantity if delta == 1 else self.decrement_quantity
                step = perform(fn, expected=current_quantity)
                current = step.after
                identity(current)
                if step.quantity != current_quantity + delta:
                    raise ShopInputError(
                        INPUT_NOT_CONFIRMED, "quantity step did not reach its verified target",
                        current, bool(buttons))
                current_quantity = step.quantity
            confirmed = perform(
                self.confirm_quantity, expected_quantity=quantity, row_index=row_index)
            current = confirmed.after
            name = identity(current)
            if name in AUTOMATIC_STATES:
                current = poll(current)
                name = identity(current)
            if name != YESNO_POLL:
                raise ShopInputError(
                    UNSUPPORTED_STATE, "quantity confirmation did not reach YES/NO",
                    current, bool(buttons))
        else:
            current_quantity = _quantity(current, self._context(current, row_index))
            if current_quantity != quantity:
                raise ShopInputError(
                    INVALID_QUANTITY, "YES/NO quantity differs from the explicit target",
                    current, bool(buttons))

        yesno = _yesno(current)
        if yesno["selection"] != "YES":
            # NO is a terminal blocker for this command; never press A on it.
            raise ShopInputError(
                YES_NOT_SELECTED, "decoded shop selection is NO; purchase stopped",
                current, bool(buttons))
        confirmed = perform(
            self.confirm_yes, expected_quantity=quantity, row_index=row_index,
            allow_pending=True)
        identity(confirmed.before)
        before_evidence = self._post_confirm_context(confirmed.before, row_index)
        current = confirmed.after
        expected_cost = before_evidence["row"]["price"] * quantity

        def final_evidence(shop):
            state = identity(shop)
            evidence = self._post_confirm_context(shop, row_index)
            if evidence["currency_kind"] != before_evidence["currency_kind"]:
                _fail(AMBIGUOUS_TRANSITION, "shop currency changed after confirmation", shop)
            money_delta = evidence["currency"] - before_evidence["currency"]
            item_delta = evidence["owned"] - before_evidence["owned"]
            exact = money_delta == -expected_cost and item_delta == quantity
            return state, evidence, exact, money_delta, item_delta

        def result(pending, evidence, exact, blocker=None):
            return ShopResult(
                "buy", first, current, tuple(buttons), row_index=row_index,
                quantity=quantity, pending=pending, purchase_verified=exact,
                money_before=before_evidence["currency"],
                money_after=evidence["currency"],
                item_before=before_evidence["owned"],
                item_after=evidence["owned"], blocker=blocker)

        while True:
            name, evidence, exact, money_delta, item_delta = final_evidence(current)
            if name == LIST_POLL:
                _require_ready(current, {LIST_POLL})
                if not exact:
                    _fail(PURCHASE_NOT_VERIFIED,
                          "final money and selected-item reads do not prove the purchase",
                          current)
                return result(False, evidence, True)
            if name not in FINAL_AUTOMATIC_STATES:
                raise ShopInputError(
                    AMBIGUOUS_TRANSITION, "YES confirmation entered an ambiguous state",
                    current, bool(buttons))
            if not exact and (money_delta != 0 or item_delta != 0):
                raise ShopInputError(
                    AMBIGUOUS_TRANSITION,
                    "automatic purchase state has inconsistent independent deltas",
                    current, bool(buttons))
            try:
                current = poll(current)
            except ShopInputError as exc:
                if exc.code != MAX_POLLS:
                    raise
                current = exc.shop
                _name, evidence, exact, _money_delta, _item_delta = final_evidence(current)
                return result(True, evidence, exact, MAX_POLLS)

    def cancel(self):
        """Press B once in quantity/YESNO and require a unchanged LIST_POLL."""
        def plan(shop):
            name = _state(shop)
            if name not in (QUANTITY_STEP, YESNO_POLL):
                if name == QUANTITY_ENTER:
                    _fail(BUSY, "QUANTITY_ENTER is automatic", shop)
                _fail(UNSUPPORTED_STATE, "B cancel requires quantity or YESNO_POLL", shop)
            _require_ready(shop, {name})
            context = self._context(shop)
            quantity = _quantity(shop, context)
            if name == YESNO_POLL:
                _yesno(shop)
            return "b", {
                "context": context, "quantity": quantity,
                "signature": _signature(_rows(shop)),
            }

        def after_plan(before, after, context):
            if _state(after, require_shop=False) != LIST_POLL:
                _fail(CANCEL_NOT_CONFIRMED, "B did not verify return to LIST_POLL", after)
            _require_ready(after, {LIST_POLL})
            rows = _rows(after)
            cursor = _cursor(after, rows)
            previous = context["context"]
            if _signature(rows) != context["signature"] or cursor["index"] != previous.index:
                _fail(AMBIGUOUS_TRANSITION, "cancel changed the shop row or cursor", after)
            after_bag = after.get("bag")
            _owned(after_bag, previous.row["id"], after)
            after_kind, after_currency = _currency(after)
            if (after_kind != previous.currency_kind or after_currency != previous.currency or
                    after_bag != previous.bag):
                _fail(AMBIGUOUS_TRANSITION, "cancel changed money or bag contents", after)
            return {"quantity": context["quantity"]}

        before, after, button, context, after_context = self._attempt(plan, after_plan)
        return ShopResult("cancel", before, after, (button,),
                          row_index=context["context"].index,
                          quantity=after_context["quantity"])


__all__ = [
    "ShopInput", "ShopInputError", "ShopResult", "decode_yesno", "INPUT_STATES",
    "LIST_POLL", "QUANTITY_ENTER", "QUANTITY_STEP", "YESNO_POLL",
    "AUTOMATIC_STATES", "FINAL_AUTOMATIC_STATES", "MAX_POLLS", "WAIT_FAILED",
    "PURCHASE_PENDING",
]
