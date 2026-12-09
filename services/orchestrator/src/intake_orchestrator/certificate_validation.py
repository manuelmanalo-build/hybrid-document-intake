"""Deterministic supplier-certificate rules SC-001..SC-020 and `certificate-routing-v1` (ADR 0011).

Pure functions: callers load PO lines, receipts, part revisions, specifications, the approved
supplier list, duplicates, and segments and pass them in. Conformance is computed here from the
measured values and the buyer's specification; the supplier's stated PASS or FAIL is only compared.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from intake_api.domain.certificate_keys import (
    characteristic_key,
    compact_key,
    po_key,
    revision_key,
    suppliers_match,
    unit_key,
)
from intake_orchestrator.validation import RuleResult

CERTIFICATE_RULESET_VERSION = "certificate-rules-v1"
CERTIFICATE_ROUTING_VERSION = "certificate-routing-v1"
CERTIFICATE_RULE_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    ("SC-001", "The purchase order exists", "ERROR"),
    ("SC-002", "The certificate's supplier is the PO's supplier", "ERROR"),
    ("SC-003", "The certified part is on the PO", "ERROR"),
    ("SC-004", "A goods receipt exists for this PO, part, and lot", "REVIEW"),
    ("SC-005", "The certified quantity covers the received quantity", "REVIEW"),
    ("SC-006", "The revision is the PO line's revision and is released", "REVIEW"),
    ("SC-007", "The supplier is approved for the part", "REVIEW"),
    ("SC-008", "Certificate number, issue date, PO, part, lot, quantity, and readings", "REVIEW"),
    ("SC-009", "The certificate is signed", "REVIEW"),
    ("SC-010", "Every specified characteristic is reported", "REVIEW"),
    ("SC-011", "Every reported unit matches the specification", "REVIEW"),
    ("SC-012", "Every reported value is within its limits (computed)", "ERROR"),
    ("SC-013", "The supplier's stated result agrees with the computed result", "REVIEW"),
    ("SC-014", "Remaining shelf life at receipt meets the minimum", "REVIEW"),
    ("SC-015", "No correspondence asks to accept material outside specification", "REVIEW"),
    ("SC-016", "No earlier non-rejected certificate for the same certificate or lot", "REVIEW"),
    ("SC-017", "Manufacture, issue, and expiry dates are in order", "ERROR"),
    ("SC-018", "Supplier, PO, part, and lot are extracted with sufficient confidence", "REVIEW"),
    ("SC-019", "Every measurement is extracted with sufficient confidence", "REVIEW"),
    ("SC-020", "Every page has a supported segment label", "REVIEW"),
)
CertificateQueue = Literal[
    "READY_TO_RELEASE",
    "QUALITY_REVIEW",
    "ENGINEERING_REVIEW",
    "PURCHASING_REVIEW",
    "NEEDS_SUPPLIER_INFO",
    "RECEIVING_REVIEW",
    "DUPLICATE_REVIEW",
]
QUALITY_RULES = ("SC-007", "SC-011", "SC-012", "SC-013", "SC-014", "SC-015", "SC-019")
ORDER_RULES = ("SC-001", "SC-002", "SC-003", "SC-004", "SC-005")
CONFORMANCE_RULES = ("SC-010", "SC-011", "SC-012", "SC-013", "SC-014")
SPEC_FAILURE_CODES = frozenset(
    {"OUT_OF_SPEC", "UNIT_MISMATCH", "STATED_RESULT_CONFLICT", "SHELF_LIFE_SHORT"}
)


class MeasurementData(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    characteristic: str
    value: Decimal
    comparator: Literal["EQ", "LT", "GT"] = "EQ"
    unit: str = ""
    method: str | None = None
    stated_result: Literal["PASS", "FAIL"] | None = None


class CertificateCandidateData(BaseModel):
    """Business values of a certificate candidate or reviewed version; unknown keys are ignored."""

    model_config = ConfigDict(extra="ignore", frozen=True)
    supplier_name: str | None = None
    certificate_number: str | None = None
    certificate_type: str | None = None
    issue_date: date | None = None
    po_number: str | None = None
    part_number: str | None = None
    part_revision: str | None = None
    lot_number: str | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    manufacture_date: date | None = None
    expiry_date: date | None = None
    signatory: str | None = None
    deviation_requested_in_correspondence: bool | None = None
    measurements: list[MeasurementData] = Field(default_factory=lambda: list[MeasurementData]())
    field_confidence: dict[str, Decimal] = Field(default_factory=lambda: dict[str, Decimal]())


@dataclass(frozen=True, slots=True)
class PoLineFacts:
    po_number: str
    line_number: int
    supplier_name: str
    part_number: str
    revision: str
    quantity: Decimal
    unit: str
    status: str


@dataclass(frozen=True, slots=True)
class ReceiptFacts:
    receipt_number: str
    lot_number: str
    quantity: Decimal
    unit: str
    received_date: date
    status: str


@dataclass(frozen=True, slots=True)
class RevisionFacts:
    revision: str
    status: str
    min_shelf_life_days: int | None


@dataclass(frozen=True, slots=True)
class SpecFacts:
    characteristic: str
    aliases: tuple[str, ...]
    unit: str
    lower: Decimal | None
    upper: Decimal | None

    def names(self) -> tuple[str, ...]:
        return tuple(characteristic_key(name) for name in (self.characteristic, *self.aliases))


@dataclass(frozen=True, slots=True)
class CertificateValidationContext:
    business_date: date
    po_exists: bool = False
    po_supplier: str | None = None
    po_line: PoLineFacts | None = None
    receipt: ReceiptFacts | None = None
    part_revisions: tuple[RevisionFacts, ...] = ()
    # Specification characteristics of `spec_revision` (see `specification_revision`).
    specs: tuple[SpecFacts, ...] = ()
    spec_revision: str | None = None
    supplier_approval: str | None = None
    duplicate_of_earlier_certificate: bool = False
    segment_labels: tuple[str, ...] = ()
    critical_confidence_threshold: Decimal = Decimal("0.70")
    critical_fields: tuple[str, ...] = ("supplier_name", "po_number", "part_number", "lot_number")


@dataclass(frozen=True, slots=True)
class MeasurementCheck:
    """A reading beside the characteristic it was matched to and the computed result."""

    index: int
    characteristic: str
    value: Decimal
    comparator: str
    unit: str
    stated_result: str | None
    spec: SpecFacts | None
    unit_matches: bool
    within_spec: bool | None


@dataclass(frozen=True, slots=True)
class CertificateRoute:
    queue: CertificateQueue
    reason_code: str
    flags: list[str] = field(default_factory=lambda: list[str]())


def safe_certificate_data(value: object) -> CertificateCandidateData:
    try:
        return CertificateCandidateData.model_validate(value)
    except (ValidationError, InvalidOperation, ValueError):
        return CertificateCandidateData()


def specification_revision(
    data: CertificateCandidateData,
    po_line: PoLineFacts | None,
    revisions: tuple[RevisionFacts, ...],
) -> str | None:
    """Compare with what was ordered: the PO line's revision, else the latest released one."""
    if po_line is not None:
        return revision_key(po_line.revision)
    released = sorted(revision_key(r.revision) for r in revisions if r.status == "RELEASED")
    if released:
        return released[-1]
    return revision_key(data.part_revision) if data.part_revision else None


def match_characteristic(name: str, specs: tuple[SpecFacts, ...]) -> SpecFacts | None:
    key = characteristic_key(name)
    if not key:
        return None
    for spec in specs:
        names = spec.names()
        if key in names or any(name and key.startswith(name) for name in names):
            return spec
    return None


def within_limits(value: Decimal, comparator: str, spec: SpecFacts) -> bool:
    """Inclusive limits. A '< x' or '> x' reading passes only when it settles every limit."""
    if comparator == "LT":
        return spec.lower is None and spec.upper is not None and value <= spec.upper
    if comparator == "GT":
        return spec.upper is None and spec.lower is not None and value >= spec.lower
    return (spec.lower is None or value >= spec.lower) and (
        spec.upper is None or value <= spec.upper
    )


def check_measurements(
    measurements: list[MeasurementData], specs: tuple[SpecFacts, ...]
) -> list[MeasurementCheck]:
    checks: list[MeasurementCheck] = []
    for index, item in enumerate(measurements):
        spec = match_characteristic(item.characteristic, specs)
        unit_matches = spec is not None and unit_key(item.unit) == unit_key(spec.unit)
        checks.append(
            MeasurementCheck(
                index=index,
                characteristic=item.characteristic,
                value=item.value,
                comparator=item.comparator,
                unit=item.unit,
                stated_result=item.stated_result,
                spec=spec,
                unit_matches=unit_matches,
                within_spec=within_limits(item.value, item.comparator, spec)
                if spec is not None and unit_matches
                else None,
            )
        )
    return checks


def validate_certificate_rules(
    data: CertificateCandidateData, context: CertificateValidationContext
) -> list[RuleResult]:
    checks = check_measurements(data.measurements, context.specs)
    return [
        _result("SC-001", "PASS")
        if context.po_exists
        else _result("SC-001", "NOT_APPLICABLE")
        if not data.po_number
        else _result("SC-001", "FAIL", "PO_NOT_FOUND"),
        _supplier(data, context),
        _part_on_po(data, context),
        _receipt(data, context),
        _quantity(data, context),
        _revision(data, context),
        _approval(data, context),
        _complete(data),
        _result("SC-009", "PASS")
        if data.signatory and data.signatory.strip()
        else _result("SC-009", "REVIEW", "NOT_SIGNED"),
        _characteristics(checks, context),
        _units(checks),
        _limits(checks),
        _stated(checks),
        _shelf_life(data, context),
        _result("SC-015", "REVIEW", "DEVIATION_REQUESTED")
        if data.deviation_requested_in_correspondence
        else _result("SC-015", "PASS"),
        _result("SC-016", "REVIEW", "DUPLICATE_CERTIFICATE")
        if context.duplicate_of_earlier_certificate
        else _result("SC-016", "PASS"),
        _dates(data, context),
        _critical(data, context),
        _measurement_confidence(data, context),
        _segments(context.segment_labels),
    ]


def route_certificate(results: list[RuleResult]) -> CertificateRoute:
    """certificate-routing-v1: first matching row of the table in certificate-intake-scope.md."""
    outcome = {result.rule_id: result.outcome for result in results}
    flags = list(dict.fromkeys(result.reason_code for result in results if result.reason_code))

    def flagged(*rule_ids: str) -> bool:
        return any(outcome.get(rule_id) in {"FAIL", "REVIEW"} for rule_id in rule_ids)

    table: tuple[tuple[bool, CertificateQueue, str], ...] = (
        (flagged(*QUALITY_RULES), "QUALITY_REVIEW", "QUALITY_HOLD"),
        (flagged("SC-016"), "DUPLICATE_REVIEW", "DUPLICATE_CERTIFICATE"),
        (flagged("SC-006"), "ENGINEERING_REVIEW", "REVISION_DOES_NOT_MATCH"),
        (flagged(*ORDER_RULES), "PURCHASING_REVIEW", "ORDER_OR_RECEIPT_MISMATCH"),
        (flagged("SC-008", "SC-009", "SC-010"), "NEEDS_SUPPLIER_INFO", "CERTIFICATE_INCOMPLETE"),
        (flagged("SC-017", "SC-018", "SC-020"), "RECEIVING_REVIEW", "NEEDS_RECONCILING"),
    )
    for matched, queue, reason in table:
        if matched:
            return CertificateRoute(queue=queue, reason_code=reason, flags=flags)
    return CertificateRoute(
        queue="READY_TO_RELEASE", reason_code="CONFORMS_AND_MATCHES", flags=flags
    )


def _supplier(data: CertificateCandidateData, context: CertificateValidationContext) -> RuleResult:
    if context.po_supplier is None or not data.supplier_name:
        return _result("SC-002", "NOT_APPLICABLE")
    if suppliers_match(data.supplier_name, context.po_supplier):
        return _result("SC-002", "PASS")
    return _result("SC-002", "FAIL", "SUPPLIER_MISMATCH")


def _part_on_po(
    data: CertificateCandidateData, context: CertificateValidationContext
) -> RuleResult:
    if not context.po_exists or not data.part_number:
        return _result("SC-003", "NOT_APPLICABLE")
    if context.po_line is not None:
        return _result("SC-003", "PASS")
    return _result("SC-003", "FAIL", "PART_NOT_ON_PO")


def _receipt(data: CertificateCandidateData, context: CertificateValidationContext) -> RuleResult:
    if context.po_line is None or not data.lot_number:
        return _result("SC-004", "NOT_APPLICABLE")
    if context.receipt is not None:
        return _result("SC-004", "PASS")
    return _result("SC-004", "REVIEW", "NO_MATCHING_RECEIPT")


def _quantity(data: CertificateCandidateData, context: CertificateValidationContext) -> RuleResult:
    receipt = context.receipt
    if receipt is None or data.quantity is None:
        return _result("SC-005", "NOT_APPLICABLE")
    if data.quantity_unit and compact_key(data.quantity_unit) != compact_key(receipt.unit):
        return _result("SC-005", "REVIEW", "QUANTITY_MISMATCH")
    if data.quantity < receipt.quantity:
        return _result("SC-005", "REVIEW", "QUANTITY_MISMATCH")
    return _result("SC-005", "PASS")


def _revision(data: CertificateCandidateData, context: CertificateValidationContext) -> RuleResult:
    if not data.part_revision:
        return _result("SC-006", "NOT_APPLICABLE")
    stated = revision_key(data.part_revision)
    if context.po_line is not None:
        if stated != revision_key(context.po_line.revision):
            return _result("SC-006", "REVIEW", "REVISION_MISMATCH")
        return _result("SC-006", "PASS")
    if not context.part_revisions:
        return _result("SC-006", "NOT_APPLICABLE")
    released = {revision_key(r.revision) for r in context.part_revisions if r.status == "RELEASED"}
    if stated in released:
        return _result("SC-006", "PASS")
    return _result("SC-006", "REVIEW", "REVISION_NOT_RELEASED")


def _approval(data: CertificateCandidateData, context: CertificateValidationContext) -> RuleResult:
    if not data.supplier_name or not data.part_number:
        return _result("SC-007", "NOT_APPLICABLE")
    if context.supplier_approval in {"APPROVED", "CONDITIONAL"}:
        return _result("SC-007", "PASS")
    return _result("SC-007", "REVIEW", "SUPPLIER_NOT_APPROVED")


def _complete(data: CertificateCandidateData) -> RuleResult:
    present = (
        data.certificate_number,
        data.issue_date,
        data.po_number,
        data.part_number,
        data.lot_number,
        data.quantity,
    )
    if all(value not in (None, "") for value in present) and data.measurements:
        return _result("SC-008", "PASS")
    return _result("SC-008", "REVIEW", "CERTIFICATE_INCOMPLETE")


def _characteristics(
    checks: list[MeasurementCheck], context: CertificateValidationContext
) -> RuleResult:
    if not context.specs:
        return _result("SC-010", "NOT_APPLICABLE")
    reported = {id(check.spec) for check in checks if check.spec is not None}
    if all(id(spec) in reported for spec in context.specs):
        return _result("SC-010", "PASS")
    return _result("SC-010", "REVIEW", "CHARACTERISTIC_MISSING")


def _units(checks: list[MeasurementCheck]) -> RuleResult:
    matched = [check for check in checks if check.spec is not None]
    if not matched:
        return _result("SC-011", "NOT_APPLICABLE")
    if all(check.unit_matches for check in matched):
        return _result("SC-011", "PASS")
    return _result("SC-011", "REVIEW", "UNIT_MISMATCH")


def _limits(checks: list[MeasurementCheck]) -> RuleResult:
    compared = [check for check in checks if check.within_spec is not None]
    if not compared:
        return _result("SC-012", "NOT_APPLICABLE")
    if all(check.within_spec for check in compared):
        return _result("SC-012", "PASS")
    return _result("SC-012", "FAIL", "OUT_OF_SPEC")


def _stated(checks: list[MeasurementCheck]) -> RuleResult:
    compared = [
        check
        for check in checks
        if check.within_spec is not None and check.stated_result is not None
    ]
    if not compared:
        return _result("SC-013", "NOT_APPLICABLE")
    if all((check.stated_result == "PASS") == check.within_spec for check in compared):
        return _result("SC-013", "PASS")
    return _result("SC-013", "REVIEW", "STATED_RESULT_CONFLICT")


def _shelf_life(
    data: CertificateCandidateData, context: CertificateValidationContext
) -> RuleResult:
    revision = next(
        (
            r
            for r in context.part_revisions
            if context.spec_revision is not None
            and revision_key(r.revision) == context.spec_revision
        ),
        None,
    )
    if (
        revision is None
        or revision.min_shelf_life_days is None
        or context.receipt is None
        or data.expiry_date is None
    ):
        return _result("SC-014", "NOT_APPLICABLE")
    remaining = (data.expiry_date - context.receipt.received_date).days
    if remaining >= revision.min_shelf_life_days:
        return _result("SC-014", "PASS")
    return _result("SC-014", "REVIEW", "SHELF_LIFE_SHORT")


def _dates(data: CertificateCandidateData, context: CertificateValidationContext) -> RuleResult:
    if data.issue_date is None:
        return _result("SC-017", "NOT_APPLICABLE")
    invalid = (
        data.issue_date > context.business_date
        or (data.manufacture_date is not None and data.manufacture_date > data.issue_date)
        or (
            data.manufacture_date is not None
            and data.expiry_date is not None
            and data.expiry_date <= data.manufacture_date
        )
    )
    return _result("SC-017", "FAIL", "DATES_INVALID") if invalid else _result("SC-017", "PASS")


def _critical(data: CertificateCandidateData, context: CertificateValidationContext) -> RuleResult:
    for name in context.critical_fields:
        if getattr(data, name, None) in (None, ""):
            continue
        confidence = data.field_confidence.get(name)
        if confidence is not None and confidence < context.critical_confidence_threshold:
            return _result("SC-018", "REVIEW", "CRITICAL_FIELD_LOW_CONFIDENCE")
    return _result("SC-018", "PASS")


def _measurement_confidence(
    data: CertificateCandidateData, context: CertificateValidationContext
) -> RuleResult:
    if not data.measurements:
        return _result("SC-019", "NOT_APPLICABLE")
    for index in range(len(data.measurements)):
        confidence = data.field_confidence.get(f"measurements[{index}]")
        if confidence is not None and confidence < context.critical_confidence_threshold:
            return _result("SC-019", "REVIEW", "MEASUREMENT_LOW_CONFIDENCE")
    return _result("SC-019", "PASS")


def _segments(labels: tuple[str, ...]) -> RuleResult:
    if not labels:
        return _result("SC-020", "NOT_APPLICABLE")
    if "OTHER" in labels:
        return _result("SC-020", "REVIEW", "UNSUPPORTED_SEGMENT")
    return _result("SC-020", "PASS")


def _result(
    rule_id: str,
    outcome: Literal["PASS", "FAIL", "REVIEW", "NOT_APPLICABLE"],
    reason_code: str | None = None,
) -> RuleResult:
    return RuleResult(rule_id=rule_id, outcome=outcome, reason_code=reason_code)


def normalized_po(value: str | None) -> str | None:
    return po_key(value) if value else None
