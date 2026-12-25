"""Shared capture identity and freshness contract.

Only the five top-level FRESH_FIELDS are excluded from checkpoint identity.
All other fields, including generation and script_timing, are deep-copied.
In facing_identity only, nested list/tuple containers become tuples in their
original order; freshness copies preserve their original containers. Digests use
the domain-separated ``w5facing-canonical-v2`` format: compact UTF-8 JSON with
explicit type tags for every value and key. Bytes-like values use lowercase
hexadecimal inside their type tag. List/tuple sequence equivalence is unchanged.
No input, RAM, ROM, or timing source is read.
"""
import copy
import hashlib
import json

FRESH_FIELDS = (
    "capture_seq",
    "before_ram_sha256",
    "after_ram_sha256",
    "before_frame_sha256",
    "after_frame_sha256",
)

__all__ = (
    "FRESH_FIELDS",
    "facing_identity",
    "validate_capture_freshness",
    "identity_digest",
    "capture_digest",
)


def _record_copy(record):
    if not isinstance(record, dict):
        raise TypeError("record must be a dict")
    return copy.deepcopy(record)


def _normalize_containers(value):
    """Convert nested list/tuple values to tuples without changing order."""
    if isinstance(value, dict):
        return {key: _normalize_containers(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return tuple(_normalize_containers(item) for item in value)
    return value


def facing_identity(record):
    """Deep-copy non-fresh fields and normalize nested sequences to tuples."""
    if not isinstance(record, dict):
        raise TypeError("record must be a dict")
    return {
        key: _normalize_containers(copy.deepcopy(value))
        for key, value in record.items()
        if key not in FRESH_FIELDS
    }


def validate_capture_freshness(record, ram_sha256, frame_sha256, capture_seq):
    """Validate all fresh fields against the current sample and deep-copy record.

    Hash values are compared directly, as supplied. Missing fields, null hash
    values, non-integer/bool sequence values, and every mismatch raise
    ValueError. The input record is never modified.
    """
    copied = _record_copy(record)
    for field in FRESH_FIELDS:
        if field not in copied:
            raise ValueError("missing fresh field: %s" % field)

    if type(copied["capture_seq"]) is not int or type(capture_seq) is not int:
        raise ValueError("capture_seq must be an integer")
    if copied["capture_seq"] != capture_seq:
        raise ValueError("capture_seq does not match the current sample")

    for field in FRESH_FIELDS[1:]:
        if copied[field] is None:
            raise ValueError("missing hash value: %s" % field)
    if not (copied["before_ram_sha256"]
            == copied["after_ram_sha256"]
            == ram_sha256):
        raise ValueError("RAM hash does not match the current sample")
    if not (copied["before_frame_sha256"]
            == copied["after_frame_sha256"]
            == frame_sha256):
        raise ValueError("frame hash does not match the current sample")
    return copied


_CANONICAL_DOMAIN = b"w5facing-canonical-v2\0"


def _json(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _canonical_key(key):
    if isinstance(key, (bytes, bytearray, memoryview)):
        return ["bytes", bytes(key).hex()]
    if isinstance(key, str):
        return ["str", key]
    raise TypeError("canonical JSON object keys must be strings or bytes-like")


def _canonical_value(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return ["bytes", bytes(value).hex()]
    if value is None:
        return ["null"]
    if type(value) is bool:
        return ["bool", value]
    if type(value) is int:
        return ["int", value]
    if type(value) is float:
        return ["float", value]
    if isinstance(value, str):
        return ["str", value]
    if isinstance(value, dict):
        items = {}
        for key, item in value.items():
            tagged_key = _canonical_key(key)
            encoded_key = _json(tagged_key)
            if encoded_key in items:
                raise ValueError("duplicate canonical JSON object key")
            items[encoded_key] = (tagged_key, _canonical_value(item))
        return ["dict", [[items[encoded][0], items[encoded][1]]
                         for encoded in sorted(items)]]
    if isinstance(value, (list, tuple)):
        return ["seq", [_canonical_value(item) for item in value]]
    raise TypeError("unsupported canonical value type: " + type(value).__name__)


def _digest(value):
    payload = _json(_canonical_value(value)).encode("utf-8")
    return hashlib.sha256(_CANONICAL_DOMAIN + payload).hexdigest()


def identity_digest(record):
    """Hash canonical facing_identity(record), excluding freshness fields."""
    return _digest(facing_identity(record))


def capture_digest(record):
    """Hash the complete record canonically for per-capture journaling."""
    if not isinstance(record, dict):
        raise TypeError("record must be a dict")
    return _digest(record)
