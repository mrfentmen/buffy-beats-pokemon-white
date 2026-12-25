"""Injected, read-only Pokémon White shop purchase preflight.

The active-script locator is mandatory and must derive ``script_work`` and
``wait`` from the current event chain, or return None for another screen.
Caller-supplied addresses alone are not accepted as proof of an active shop.
``g5shop`` validates ScriptWork -> userWork -> ShopTask/list pointers; ROM
``g5items`` metadata supplies base price, pocket, machine flag, and max_stack.

``ShopPreflightAdapter.check`` returns a ``PreflightResult``. Success means
only that one requested row/quantity passed this snapshot's preflight. It is
not purchase authorization. This module has no input callable, purchase
method, emulator, MCP, live-RAM default, or write path.
"""
from dataclasses import dataclass, field
import os
import sys
from typing import Any, Mapping, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import g5items  # noqa: E402
import g5shop  # noqa: E402

INPUT_ENABLED = False
WRONG_SCREEN = "WRONG_SCREEN"
STALE_POINTER = "STALE_POINTER"
UNAFFORDABLE = "UNAFFORDABLE"
INVALID_STACK_METADATA = "INVALID_STACK_METADATA"
POCKET_FULL = "POCKET_FULL"
STACK_FULL = "STACK_FULL"
INVALID_ROW = "INVALID_ROW"
INVALID_QUANTITY = "INVALID_QUANTITY"
INVALID_PRICE = "INVALID_PRICE"
INVALID_CURRENCY = "INVALID_CURRENCY"
INVALID_ITEM_METADATA = "INVALID_ITEM_METADATA"
INVALID_BAG = "INVALID_BAG"
INVALID_PURCHASE_STATE = "INVALID_PURCHASE_STATE"


@dataclass(frozen=True)
class ShopBlocker:
    """Stable machine-readable reason why preflight did not pass."""

    code: str
    message: str
    row_index: Optional[int] = None
    item_id: Optional[int] = None


@dataclass(frozen=True)
class PreflightResult:
    """Preflight outcome plus freshly decoded evidence, never an input plan."""

    ok: bool
    blocker: Optional[ShopBlocker] = None
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def code(self):
        return self.blocker.code if self.blocker is not None else None


def _blocked(code, message, evidence):
    blocker = ShopBlocker(code, message, evidence.get("row_index"), evidence.get("item_id"))
    return PreflightResult(False, blocker, evidence)


def _currency_error(shop):
    flag = shop.get("uses_battle_points")
    currency = shop.get("currency")
    if type(flag) is not bool or not isinstance(currency, Mapping):
        return "shop currency is not decoded"
    expected = "battle_points" if flag else "money"
    kind, amount = currency.get("kind"), currency.get("amount")
    maximum = 0xFFFF if flag else 0xFFFFFFFF
    if (kind != expected or type(amount) is not int or
            not 0 <= amount <= maximum or shop.get(expected) != amount):
        return "shop currency kind/amount is inconsistent"
    return None


def _metadata_error(metadata, item_id):
    if not isinstance(metadata, Mapping):
        return INVALID_ITEM_METADATA, "item metadata is not a mapping"
    if metadata.get("supported") is not True:
        return INVALID_ITEM_METADATA, str(
            metadata.get("blocker") or "item metadata is unsupported")
    if metadata.get("id") != item_id or type(metadata.get("id")) is not int:
        return INVALID_ITEM_METADATA, "item metadata id does not match the shop row"
    base_price = metadata.get("price")
    if type(base_price) is not int or not 0 <= base_price <= 0xFFFF * 10:
        return INVALID_ITEM_METADATA, "item metadata base price is invalid"
    pocket = metadata.get("pocket")
    pocket_id = metadata.get("pocket_id")
    if (pocket not in g5shop.POCKET_LAYOUT or type(pocket_id) is not int or
            not 0 <= pocket_id < len(g5items.POCKET_NAMES) or
            g5items.POCKET_NAMES[pocket_id] != pocket):
        return INVALID_ITEM_METADATA, "item metadata pocket is missing or inconsistent"
    machine = metadata.get("machine")
    if type(machine) is not bool or machine != (pocket == "tmhm"):
        return INVALID_ITEM_METADATA, "item machine flag and pocket disagree"
    max_stack = metadata.get("max_stack")
    if type(max_stack) is not int or not 1 <= max_stack <= g5shop.BAG_STACK_MAX:
        return INVALID_STACK_METADATA, "item max_stack is missing or outside 1..999"
    return None


class ShopPreflightAdapter:
    """Fresh read-only preflight over injected RAM and active-script lookup.

    ``ram`` may be a bytes-readable object or a zero-argument factory. A
    factory is called once per check and that one snapshot supplies script,
    shop, and bag reads. ``lookup`` may be a callable or expose ``lookup(id)``;
    the default is offline ``g5items.lookup``.
    """

    def __init__(self, ram, script_locator, *, lookup=None):
        if not callable(script_locator):
            raise TypeError("an active event-chain script_locator is required")
        if lookup is None:
            lookup = g5items.lookup
        elif not callable(lookup):
            lookup = getattr(lookup, "lookup", None)
        if not callable(lookup):
            raise TypeError("lookup must be callable or expose lookup(id)")
        self._factory = ram if callable(ram) else lambda: ram
        self._script_locator = script_locator
        self._lookup = lookup

    def _snapshot(self):
        ram = self._factory()
        if not callable(getattr(ram, "bytes", None)):
            raise ValueError("RAM snapshot has no bytes(address, size) reader")
        return ram

    def check(self, row_index, quantity=1):
        """Validate one row/quantity; return typed blockers instead of guessing."""
        evidence = {
            "row_index": row_index, "quantity": quantity,
            "preflight_only": True, "input_enabled": INPUT_ENABLED,
        }
        if type(row_index) is not int or row_index < 0:
            return _blocked(INVALID_ROW, "row_index must be a non-negative int", evidence)
        if (type(quantity) is not int or
                not 1 <= quantity <= g5shop.SHOP_QUANTITY_MAX):
            return _blocked(INVALID_QUANTITY, "quantity must be an int in 1..99", evidence)
        try:
            ram = self._snapshot()
        except Exception as exc:
            return _blocked(STALE_POINTER, "RAM snapshot is unavailable: %s" % exc, evidence)
        try:
            script = self._script_locator(ram)
        except Exception as exc:
            code = WRONG_SCREEN if getattr(exc, "code", None) in (
                "NOT_SHOP", WRONG_SCREEN) else STALE_POINTER
            return _blocked(code, "active script lookup failed: %s" % exc, evidence)
        if script is None:
            return _blocked(WRONG_SCREEN, "no active White shop script", evidence)
        if not isinstance(script, Mapping):
            return _blocked(STALE_POINTER, "active script locator returned no typed mapping", evidence)
        script = dict(script)
        evidence["script"] = script
        wait = script.get("wait")
        if type(wait) is not int or (wait & ~1) != g5shop.SHOP_WAIT:
            return _blocked(WRONG_SCREEN, "active wait is not White StepShopTask", evidence)
        script["wait"] = wait & ~1
        script_work = script.get("script_work")
        if type(script_work) is not int:
            return _blocked(STALE_POINTER, "active shop has no typed ScriptWork", evidence)
        try:
            shop = g5shop.read_shop(ram, script_work, script["wait"])
        except Exception as exc:
            return _blocked(STALE_POINTER, "ScriptWork/ShopTask chain is stale: %s" % exc, evidence)
        evidence["shop"] = shop
        if shop.get("task_state") != 4 or shop.get("shop_state") != 1:
            return _blocked(WRONG_SCREEN,
                            "shop is not in LIST_POLL: task=%r shop=%r" %
                            (shop.get("task_state"), shop.get("shop_state")), evidence)
        currency_error = _currency_error(shop)
        if currency_error is not None:
            return _blocked(INVALID_CURRENCY, currency_error, evidence)
        currency = dict(shop["currency"])
        evidence["currency"] = currency
        rows = shop.get("items")
        if not isinstance(rows, list) or row_index >= len(rows):
            return _blocked(INVALID_ROW, "row_index is outside the decoded shop rows", evidence)
        row = rows[row_index]
        if not isinstance(row, Mapping):
            return _blocked(INVALID_ROW, "shop row is not a mapping", evidence)
        item_id, price = row.get("id"), row.get("price")
        evidence["item_id"] = item_id
        evidence["row"] = dict(row)
        if type(item_id) is not int or not 1 <= item_id <= g5shop.ITEM_LAST:
            return _blocked(INVALID_ROW, "shop row item id is invalid", evidence)
        if type(price) is not int or not 1 <= price <= 0x7FFFFFFF:
            return _blocked(INVALID_PRICE, "final shop price must be a positive signed int", evidence)
        # ov021's final price can include GPOWER adjustment; do not require ROM base equality.
        try:
            metadata = self._lookup(item_id)
        except Exception as exc:
            return _blocked(INVALID_ITEM_METADATA, "item metadata lookup failed: %s" % exc, evidence)
        evidence["metadata"] = metadata
        metadata_error = _metadata_error(metadata, item_id)
        if metadata_error is not None:
            return _blocked(metadata_error[0], metadata_error[1], evidence)
        metadata = dict(metadata)
        evidence["metadata"] = metadata
        pocket, max_stack = metadata["pocket"], metadata["max_stack"]
        if shop.get("is_tm_shop") is True and pocket != "tmhm":
            return _blocked(INVALID_ITEM_METADATA, "TM shop row is outside the TM/HM pocket", evidence)
        try:
            bag = g5shop.read_bag(ram)
        except Exception as exc:
            return _blocked(STALE_POINTER, "MyItem read/decode failed: %s" % exc, evidence)
        evidence["bag"] = bag
        try:
            owned = g5shop.owned_quantity(bag, item_id)
            owner = next(((name, row) for name, rows in bag.items() for row in rows
                          if row["id"] == item_id), None)
            used = len(bag[pocket])
        except (ValueError, KeyError, TypeError) as exc:
            return _blocked(INVALID_BAG, "MyItem content is inconsistent: %s" % exc, evidence)
        if owner is not None and owner[0] != pocket:
            return _blocked(INVALID_BAG, "owned item pocket disagrees with item metadata", evidence)
        capacity = g5shop.POCKET_LAYOUT[pocket][1]
        evidence.update(owned=owned, pocket={
            "name": pocket, "used": used, "capacity": capacity, "free": capacity - used,
        })
        if owned > max_stack:
            return _blocked(INVALID_STACK_METADATA,
                            "owned quantity %d exceeds metadata max_stack %d" %
                            (owned, max_stack), evidence)
        if owned == max_stack:
            return _blocked(STACK_FULL, "owned item stack is already full", evidence)
        if owner is None and used >= capacity:
            return _blocked(POCKET_FULL, "%s pocket has no free slot" % pocket, evidence)
        try:
            affordable = g5shop.affordable_quantity(
                shop, bag, pocket=pocket, row_index=row_index, max_stack=max_stack)
        except ValueError as exc:
            return _blocked(INVALID_PURCHASE_STATE, "shop affordability rejected: %s" % exc, evidence)
        total = price * quantity
        evidence.update(affordable_quantity=affordable, total_price=total)
        if total > currency["amount"] or affordable < quantity:
            return _blocked(UNAFFORDABLE,
                            "requested quantity %d exceeds currency/stack limits (affordable %d)" %
                            (quantity, affordable), evidence)
        enriched = dict(row)
        enriched.update(base_price=metadata["price"], pocket=pocket,
                        max_stack=max_stack, name=metadata.get("name"))
        evidence["row"] = enriched
        return PreflightResult(True, None, evidence)


def preflight(ram, script_locator, row_index, quantity=1, *, lookup=None):
    """One-shot convenience wrapper around ``ShopPreflightAdapter.check``."""
    return ShopPreflightAdapter(ram, script_locator, lookup=lookup).check(row_index, quantity)
