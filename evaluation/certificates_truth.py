"""Adapters from `test-data/certificates` to certificate expectations and offline rule context.

`offline_context` mirrors `intake_orchestrator.certificate_facts` over the reference CSV files, so
the evaluation routes with the production rules without a database.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from intake_api.application.certificates_reference import (
    REFERENCE_TABLES,
    CertificateReferenceSet,
    parse_reference_csv,
)
from intake_api.domain.certificate_keys import (
    compact_key,
    po_key,
    revision_key,
    suppliers_match,
)
from intake_orchestrator.agent.certificate_contracts import CertificateSegmentLabel
from intake_orchestrator.certificate_facts import CertificateKeys, certificate_keys
from intake_orchestrator.certificate_validation import (
    CertificateCandidateData,
    CertificateValidationContext,
    PoLineFacts,
    ReceiptFacts,
    RevisionFacts,
    SpecFacts,
    specification_revision,
)

# The evaluation's fixed "today", matching scripts/certificate_fixtures/data.py.
BUSINESS_DATE = date(2026, 11, 24)
SCORED_FIELDS = (
    "supplier_name",
    "certificate_number",
    "certificate_type",
    "issue_date",
    "po_number",
    "part_number",
    "part_revision",
    "lot_number",
    "quantity",
    "quantity_unit",
    "expiry_date",
    "signatory",
    "deviation_requested_in_correspondence",
)


class ExpectedMeasurement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    characteristic: str
    value: Decimal
    comparator: str
    unit: str
    stated_result: str | None


class CertificateTruth(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    certificate_id: str
    packet_file: str
    scanned: bool
    segment_labels: list[CertificateSegmentLabel]
    expected_fields: dict[str, object]
    measurements: list[ExpectedMeasurement]
    expected_queue: str
    flags: list[str]

    def candidate_data(self) -> CertificateCandidateData:
        """The certificate exactly as printed, as a reviewer would confirm it."""
        values = {name: value for name, value in self.expected_fields.items() if value != ""}
        return CertificateCandidateData.model_validate(
            {**values, "measurements": [item.model_dump() for item in self.measurements]}
        )


def load_certificate_truth(path: Path) -> list[CertificateTruth]:
    with path.open(newline="") as stream:
        return [_truth(row) for row in csv.DictReader(stream)]


def _truth(row: dict[str, str]) -> CertificateTruth:
    def optional_date(text: str) -> date | None:
        return date.fromisoformat(text) if text else None

    return CertificateTruth(
        certificate_id=row["certificate_id"],
        packet_file=row["packet_file"],
        scanned=row["scan_quality"] == "degraded_image_only",
        segment_labels=row["segments"].split(";"),  # pyright: ignore[reportArgumentType]
        expected_fields={
            "supplier_name": row["supplier_name"],
            "certificate_number": row["certificate_number"],
            "certificate_type": row["certificate_type"],
            "issue_date": date.fromisoformat(row["issue_date"]),
            "po_number": row["po_number"],
            "part_number": row["part_number"],
            "part_revision": row["part_revision"],
            "lot_number": row["lot_number"] or None,
            "quantity": Decimal(row["quantity"]),
            "quantity_unit": row["quantity_unit"],
            "manufacture_date": optional_date(row["manufacture_date"]),
            "expiry_date": optional_date(row["expiry_date"]),
            "signatory": row["signatory"] or None,
            "deviation_requested_in_correspondence": row["deviation_requested_in_correspondence"]
            == "true",
        },
        measurements=[
            ExpectedMeasurement.model_validate(item) for item in json.loads(row["measurements"])
        ],
        expected_queue=row["expected_queue"],
        flags=[flag for flag in row["flags"].split(";") if flag],
    )


def load_reference(root: Path) -> CertificateReferenceSet:
    return parse_reference_csv(
        {name: (root / f"{name}.csv").read_text() for name in REFERENCE_TABLES}
    )


@dataclass(slots=True)
class SeenCertificates:
    """Keys of certificates already processed, in arrival order, for SC-016."""

    keys: list[CertificateKeys] = field(default_factory=lambda: list[CertificateKeys]())

    def duplicate(self, data: CertificateCandidateData) -> bool:
        keys = certificate_keys(data)
        if keys is None:
            return False
        return any(
            (
                seen.supplier_key == keys.supplier_key
                and seen.certificate_key == keys.certificate_key
            )
            or (
                keys.lot_key is not None
                and (seen.po_key, seen.part_key, seen.lot_key)
                == (keys.po_key, keys.part_key, keys.lot_key)
            )
            for seen in self.keys
        )

    def add(self, data: CertificateCandidateData) -> None:
        keys = certificate_keys(data)
        if keys is not None:
            self.keys.append(keys)


def offline_context(
    data: CertificateCandidateData,
    *,
    reference: CertificateReferenceSet,
    seen: SeenCertificates,
    segment_labels: list[str],
    business_date: date = BUSINESS_DATE,
) -> CertificateValidationContext:
    lines = (
        tuple(
            PoLineFacts(
                po_number=r.po_number,
                line_number=r.line_number,
                supplier_name=r.supplier,
                part_number=r.part_number,
                revision=r.revision,
                quantity=r.quantity,
                unit=r.unit,
                status=r.status,
            )
            for r in reference.po_lines
            if po_key(r.po_number) == po_key(data.po_number)
        )
        if data.po_number
        else ()
    )
    part = compact_key(data.part_number) if data.part_number else None
    matching = [
        line for line in lines if part is not None and compact_key(line.part_number) == part
    ]
    line = next(
        (item for item in matching if item.status == "OPEN"), matching[0] if matching else None
    )
    revisions = tuple(
        RevisionFacts(revision_key(r.revision), r.status, r.min_shelf_life_days)
        for r in reference.revisions
        if part is not None and compact_key(r.part_number) == part
    )
    receipt = next(
        (
            ReceiptFacts(
                receipt_number=r.receipt_number,
                lot_number=r.lot_number,
                quantity=r.quantity,
                unit=r.unit,
                received_date=r.received_date,
                status=r.status,
            )
            for r in reference.receipts
            if line is not None
            and data.lot_number
            and data.po_number
            and po_key(r.po_number) == po_key(data.po_number)
            and compact_key(r.part_number) == part
            and compact_key(r.lot_number) == compact_key(data.lot_number)
        ),
        None,
    )
    revision = specification_revision(data, line, revisions)
    specs = tuple(
        SpecFacts(r.characteristic, r.aliases, r.unit, r.lower_limit, r.upper_limit)
        for r in sorted(reference.specs, key=lambda item: item.characteristic)
        if part is not None
        and compact_key(r.part_number) == part
        and revision_key(r.revision) == revision
    )
    approval = next(
        (
            r.status
            for r in reference.approved_suppliers
            if part is not None
            and data.supplier_name
            and compact_key(r.part_number) == part
            and suppliers_match(r.supplier, data.supplier_name)
        ),
        None,
    )
    return CertificateValidationContext(
        business_date=business_date,
        po_exists=bool(lines),
        po_supplier=lines[0].supplier_name if lines else None,
        po_line=line,
        receipt=receipt,
        part_revisions=revisions,
        specs=specs,
        spec_revision=revision,
        supplier_approval=approval,
        duplicate_of_earlier_certificate=seen.duplicate(data),
        segment_labels=tuple(segment_labels),
    )
