"""Reference SC-001..SC-020 rules and certificate-routing-v1 for ground truth.

Kept independent of the production rules so they can be tested against it. Works on the fixture
definitions, which are exact: no confidence or segment uncertainty.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from scripts.certificate_fixtures.data import (
    APPROVED_SUPPLIERS,
    BUSINESS_DATE,
    PART_REVISIONS,
    PO_LINES,
    SPECS,
    Certificate,
    PoLine,
    Reading,
    SpecCharacteristic,
    receipts,
)

QUALITY = {
    "SUPPLIER_NOT_APPROVED",
    "UNIT_MISMATCH",
    "OUT_OF_SPEC",
    "STATED_RESULT_CONFLICT",
    "SHELF_LIFE_SHORT",
    "DEVIATION_REQUESTED",
}
PURCHASING = {
    "PO_NOT_FOUND",
    "SUPPLIER_MISMATCH",
    "PART_NOT_ON_PO",
    "NO_MATCHING_RECEIPT",
    "QUANTITY_MISMATCH",
}
SUPPLIER_INFO = {"CERTIFICATE_INCOMPLETE", "NOT_SIGNED", "CHARACTERISTIC_MISSING"}
RECEIVING = {"DATES_INVALID", "UNSUPPORTED_SEGMENT"}
UNIT_ALIASES = {"micron": "um", "microns": "um", "cps": "cp", "mpa·s": "cp", "mpa.s": "cp"}
SUFFIXES = {"inc", "llc", "ltd", "co", "corp", "corporation", "company", "gmbh", "the"}


@dataclass(frozen=True)
class Expectation:
    flags: tuple[str, ...]
    queue: str
    reason: str


def digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def supplier_key(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", name.casefold()).split()
    return " ".join(word for word in words if word not in SUFFIXES)


def unit_key(unit: str) -> str:
    text = unit.replace("µ", "u").replace("μ", "u").replace("Ω", "ohm").replace(" ", "")
    return UNIT_ALIASES.get(text.casefold(), text.casefold())


def name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def po_line(certificate: Certificate) -> PoLine | None:
    return next(
        (
            line
            for line in PO_LINES
            if digits(line.po_number) == digits(certificate.po_number)
            and line.part_number == certificate.part_number
        ),
        None,
    )


def spec_revision(certificate: Certificate, line: PoLine | None) -> str | None:
    if line is not None:
        return line.revision
    released = [
        r.revision
        for r in PART_REVISIONS
        if r.part_number == certificate.part_number and r.status == "RELEASED"
    ]
    return max(released) if released else None


def match_spec(reading: Reading, specs: list[SpecCharacteristic]) -> SpecCharacteristic | None:
    key = name_key(reading.characteristic)
    for spec in specs:
        names = [name_key(spec.characteristic), *(name_key(alias) for alias in spec.aliases)]
        if key in names or any(key.startswith(name) for name in names):
            return spec
    return None


def within(reading: Reading, spec: SpecCharacteristic) -> bool:
    value = reading.value
    if reading.comparator == "LT":
        return spec.lower is None and spec.upper is not None and value <= spec.upper
    if reading.comparator == "GT":
        return spec.upper is None and spec.lower is not None and value >= spec.lower
    low_ok = spec.lower is None or value >= spec.lower
    high_ok = spec.upper is None or value <= spec.upper
    return low_ok and high_ok


def expect(certificate: Certificate, segments: list[str], seen: list[Certificate]) -> Expectation:
    flags: list[str] = []
    line = po_line(certificate)
    po_exists = any(digits(p.po_number) == digits(certificate.po_number) for p in PO_LINES)
    if not po_exists:
        flags.append("PO_NOT_FOUND")
    else:
        po_supplier = next(
            p.supplier for p in PO_LINES if digits(p.po_number) == digits(certificate.po_number)
        )
        if supplier_key(po_supplier) != supplier_key(certificate.supplier):
            flags.append("SUPPLIER_MISMATCH")
        if line is None:
            flags.append("PART_NOT_ON_PO")
    receipt = None
    if line is not None and certificate.lot_number:
        receipt = next(
            (
                r
                for r in receipts()
                if digits(r.po_number) == digits(certificate.po_number)
                and r.part_number == certificate.part_number
                and r.lot_number == certificate.lot_number
            ),
            None,
        )
        if receipt is None:
            flags.append("NO_MATCHING_RECEIPT")
        elif receipt.unit == certificate.unit and certificate.quantity < receipt.quantity:
            flags.append("QUANTITY_MISMATCH")
    revision = spec_revision(certificate, line)
    if line is not None and certificate.part_revision != line.revision:
        flags.append("REVISION_MISMATCH")
    elif line is None and not any(
        r.part_number == certificate.part_number
        and r.revision == certificate.part_revision
        and r.status == "RELEASED"
        for r in PART_REVISIONS
    ):
        flags.append("REVISION_NOT_RELEASED")
    approval = next(
        (
            a.status
            for a in APPROVED_SUPPLIERS
            if supplier_key(a.supplier) == supplier_key(certificate.supplier)
            and a.part_number == certificate.part_number
        ),
        None,
    )
    if approval not in ("APPROVED", "CONDITIONAL"):
        flags.append("SUPPLIER_NOT_APPROVED")
    if not certificate.lot_number or not certificate.readings:
        flags.append("CERTIFICATE_INCOMPLETE")
    if not certificate.signatory:
        flags.append("NOT_SIGNED")
    specs = [
        s for s in SPECS if s.part_number == certificate.part_number and s.revision == revision
    ]
    matched = {id(match_spec(reading, specs)): reading for reading in certificate.readings}
    if any(id(spec) not in matched for spec in specs):
        flags.append("CHARACTERISTIC_MISSING")
    unit_mismatch = out = conflict = False
    for reading in certificate.readings:
        spec = match_spec(reading, specs)
        if spec is None:
            continue
        if unit_key(reading.unit) != unit_key(spec.unit):
            unit_mismatch = True
            continue
        passed = within(reading, spec)
        out = out or not passed
        if reading.stated is not None and (reading.stated == "PASS") != passed:
            conflict = True
    if unit_mismatch:
        flags.append("UNIT_MISMATCH")
    if out:
        flags.append("OUT_OF_SPEC")
    if conflict:
        flags.append("STATED_RESULT_CONFLICT")
    part = next(
        (
            r
            for r in PART_REVISIONS
            if r.part_number == certificate.part_number and r.revision == revision
        ),
        None,
    )
    if (
        part is not None
        and part.min_shelf_life_days is not None
        and receipt is not None
        and certificate.expiry_date is not None
        and (certificate.expiry_date - receipt.received).days < part.min_shelf_life_days
    ):
        flags.append("SHELF_LIFE_SHORT")
    if certificate.deviation_email:
        flags.append("DEVIATION_REQUESTED")
    if any(
        (
            supplier_key(earlier.supplier) == supplier_key(certificate.supplier)
            and earlier.certificate_number == certificate.certificate_number
        )
        or (
            certificate.lot_number
            and digits(earlier.po_number) == digits(certificate.po_number)
            and earlier.part_number == certificate.part_number
            and earlier.lot_number == certificate.lot_number
        )
        for earlier in seen
    ):
        flags.append("DUPLICATE_CERTIFICATE")
    if (
        certificate.manufacture_date is not None
        and certificate.manufacture_date > certificate.issue_date
    ) or certificate.issue_date > BUSINESS_DATE:
        flags.append("DATES_INVALID")
    if "OTHER" in segments:
        flags.append("UNSUPPORTED_SEGMENT")
    queue, reason = route(set(flags))
    return Expectation(tuple(flags), queue, reason)


def route(flags: set[str]) -> tuple[str, str]:
    if flags & QUALITY:
        return "QUALITY_REVIEW", "Quality hold"
    if "DUPLICATE_CERTIFICATE" in flags:
        return "DUPLICATE_REVIEW", "Possible duplicate certificate"
    if flags & {"REVISION_MISMATCH", "REVISION_NOT_RELEASED"}:
        return "ENGINEERING_REVIEW", "Revision does not match"
    if flags & PURCHASING:
        return "PURCHASING_REVIEW", "Does not match the order or receipt"
    if flags & SUPPLIER_INFO:
        return "NEEDS_SUPPLIER_INFO", "Certificate is missing information"
    if flags & RECEIVING:
        return "RECEIVING_REVIEW", "Needs reconciling"
    return "READY_TO_RELEASE", "Conforms and matches the order"


def measurement_matches(readings: tuple[Reading, ...]) -> list[dict[str, str | None]]:
    return [
        {
            "characteristic": r.characteristic,
            "value": str(r.value),
            "comparator": r.comparator,
            "unit": r.unit,
            "stated_result": r.stated,
        }
        for r in readings
    ]


def decimal_text(value: Decimal | None) -> str:
    return "" if value is None else str(value)
