"""Normalized matching keys for the supplier-certificate slice (ADR 0011).

Forgiving about formatting, strict about meaning: the same keys are written by the reference loader
and read by the SC rules, so a certificate that prints "PO 48001" finds the ERP's "PO-48001".
"""

from __future__ import annotations

import re

_LEGAL_SUFFIXES = frozenset(
    {"inc", "llc", "ltd", "limited", "co", "corp", "corporation", "company", "gmbh", "the", "plc"}
)
_UNIT_ALIASES = {
    "micron": "um",
    "microns": "um",
    "cps": "cp",
    "mpa·s": "cp",
    "mpa.s": "cp",
    "mpas": "cp",
}
_REVISION_PREFIX = re.compile(r"^(?:REVISION|REV)\.?\s*", re.IGNORECASE)


def po_key(value: str) -> str:
    """Digits identify a PO ("PO 48001", "48001", "PO-48001"); otherwise the compact text."""
    digits = "".join(character for character in value if character.isdigit())
    return digits if digits else compact_key(value)


def compact_key(value: str) -> str:
    """Upper case without whitespace, for part numbers, lots, and certificate numbers."""
    return "".join(value.split()).upper()


def revision_key(value: str) -> str:
    return compact_key(_REVISION_PREFIX.sub("", value.strip()))


def supplier_key(value: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", value.casefold()).split()
    return " ".join(word for word in words if word not in _LEGAL_SUFFIXES)


def suppliers_match(first: str, second: str) -> bool:
    left, right = supplier_key(first), supplier_key(second)
    if not left or not right:
        return False
    return left == right or left.startswith(f"{right} ") or right.startswith(f"{left} ")


def unit_key(value: str) -> str:
    """Spelling only, never conversion: case, spaces, micro signs, and ohm signs."""
    text = "".join(value.split()).casefold()
    # casefold() turns the micro sign into Greek mu and the ohm sign into omega.
    text = text.replace("µ", "u").replace("μ", "u").replace("ω", "ohm")
    return _UNIT_ALIASES.get(text, text)


def characteristic_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())
