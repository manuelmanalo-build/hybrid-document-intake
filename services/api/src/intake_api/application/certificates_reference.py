"""Tenant-scoped ERP, PLM, and quality reference data for the certificate slice (ADR 0011).

Rows arrive as string mappings, from CSV files or from a Fabric SQL analytics endpoint, and are
validated the same way. The loader upserts by business key, never deletes, and appends one audit
event per load, mirroring the other reference loaders.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from intake_api.application.claims_reference import ReferenceDataError
from intake_api.domain.certificate_keys import compact_key, po_key, revision_key, supplier_key
from intake_api.domain.enums import ActorType, AuditEventType
from intake_api.domain.models import (
    ApprovedSupplier,
    AuditEvent,
    Base,
    GoodsReceipt,
    PartRevision,
    PoLine,
    SpecCharacteristic,
)

MAX_REFERENCE_ROWS = 50_000
Text40 = Annotated[str, Field(min_length=1, max_length=40)]
Text60 = Annotated[str, Field(min_length=1, max_length=60)]
Unit = Annotated[str, Field(min_length=1, max_length=24)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=19, decimal_places=4)]
Row = Mapping[str, str]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PoLineRecord(_Record):
    po_number: Text40
    line_number: Annotated[int, Field(ge=1, le=100_000)]
    supplier: Annotated[str, Field(min_length=1, max_length=200)]
    part_number: Text60
    revision: Annotated[str, Field(min_length=1, max_length=16)]
    quantity: Quantity
    unit: Unit
    status: Literal["OPEN", "CLOSED", "CANCELLED"]


class ReceiptRecord(_Record):
    receipt_number: Text40
    po_number: Text40
    part_number: Text60
    lot_number: Text60
    quantity: Quantity
    unit: Unit
    received_date: date
    status: Literal["QUARANTINE", "RELEASED", "REJECTED"]


class PartRevisionRecord(_Record):
    part_number: Text60
    revision: Annotated[str, Field(min_length=1, max_length=16)]
    status: Literal["RELEASED", "SUPERSEDED"]
    description: Annotated[str, Field(min_length=1, max_length=200)]
    min_shelf_life_days: Annotated[int | None, Field(ge=0, le=36_500)]


class SpecRecord(_Record):
    part_number: Text60
    revision: Annotated[str, Field(min_length=1, max_length=16)]
    characteristic: Annotated[str, Field(min_length=1, max_length=120)]
    aliases: tuple[Annotated[str, Field(min_length=1, max_length=120)], ...]
    unit: Unit
    lower_limit: Decimal | None
    upper_limit: Decimal | None

    @model_validator(mode="after")
    def validate_limits(self) -> Self:
        if self.lower_limit is None and self.upper_limit is None:
            raise ValueError("A specification characteristic needs at least one limit")
        if (
            self.lower_limit is not None
            and self.upper_limit is not None
            and self.lower_limit > self.upper_limit
        ):
            raise ValueError("The lower limit cannot exceed the upper limit")
        return self


class ApprovedSupplierRecord(_Record):
    supplier: Annotated[str, Field(min_length=1, max_length=200)]
    part_number: Text60
    status: Literal["APPROVED", "CONDITIONAL", "DISQUALIFIED"]


@dataclass(frozen=True, slots=True)
class CertificateReferenceSet:
    po_lines: list[PoLineRecord]
    receipts: list[ReceiptRecord]
    revisions: list[PartRevisionRecord]
    specs: list[SpecRecord]
    approved_suppliers: list[ApprovedSupplierRecord]


@dataclass(frozen=True, slots=True)
class CertificateLoadSummary:
    po_lines: int
    receipts: int
    revisions: int
    spec_characteristics: int
    approved_suppliers: int


# File (or view) name and column list per table, shared by the CSV and Fabric sources.
REFERENCE_TABLES: Mapping[str, tuple[str, ...]] = {
    "po_lines": (
        "po_number",
        "line_number",
        "supplier",
        "part_number",
        "revision",
        "quantity",
        "unit",
        "status",
    ),
    "goods_receipts": (
        "receipt_number",
        "po_number",
        "part_number",
        "lot_number",
        "quantity",
        "unit",
        "received_date",
        "status",
    ),
    "part_revisions": ("part_number", "revision", "status", "description", "min_shelf_life_days"),
    "spec_characteristics": (
        "part_number",
        "revision",
        "characteristic",
        "aliases",
        "unit",
        "lower_limit",
        "upper_limit",
    ),
    "approved_suppliers": ("supplier", "part_number", "status"),
}


def _optional_decimal(text: str) -> Decimal | None:
    return Decimal(text) if text.strip() else None


def _parse[RecordT: BaseModel](
    name: str, rows: Iterable[Row], build: Callable[[Row], RecordT]
) -> list[RecordT]:
    records: list[RecordT] = []
    for line, row in enumerate(rows, start=2):
        if line - 1 > MAX_REFERENCE_ROWS:
            raise ReferenceDataError(f"{name} exceeds the bounded row count")
        try:
            records.append(build({key: (value or "").strip() for key, value in row.items()}))
        except (KeyError, ValueError, ArithmeticError, ValidationError) as error:
            raise ReferenceDataError(f"Invalid {name} row at line {line}") from error
    return records


def parse_reference_rows(tables: Mapping[str, Iterable[Row]]) -> CertificateReferenceSet:
    """Validate every table before anything is written; raise on the first bad row."""
    reference = CertificateReferenceSet(
        po_lines=_parse(
            "po_lines",
            tables["po_lines"],
            lambda r: PoLineRecord(
                po_number=r["po_number"],
                line_number=int(r["line_number"]),
                supplier=r["supplier"],
                part_number=r["part_number"],
                revision=r["revision"],
                quantity=Decimal(r["quantity"]),
                unit=r["unit"],
                status=r["status"].upper(),  # pyright: ignore[reportArgumentType]
            ),
        ),
        receipts=_parse(
            "goods_receipts",
            tables["goods_receipts"],
            lambda r: ReceiptRecord(
                receipt_number=r["receipt_number"],
                po_number=r["po_number"],
                part_number=r["part_number"],
                lot_number=r["lot_number"],
                quantity=Decimal(r["quantity"]),
                unit=r["unit"],
                received_date=date.fromisoformat(r["received_date"][:10]),
                status=r["status"].upper(),  # pyright: ignore[reportArgumentType]
            ),
        ),
        revisions=_parse(
            "part_revisions",
            tables["part_revisions"],
            lambda r: PartRevisionRecord(
                part_number=r["part_number"],
                revision=r["revision"],
                status=r["status"].upper(),  # pyright: ignore[reportArgumentType]
                description=r["description"],
                min_shelf_life_days=int(r["min_shelf_life_days"])
                if r["min_shelf_life_days"]
                else None,
            ),
        ),
        specs=_parse(
            "spec_characteristics",
            tables["spec_characteristics"],
            lambda r: SpecRecord(
                part_number=r["part_number"],
                revision=r["revision"],
                characteristic=r["characteristic"],
                aliases=tuple(alias.strip() for alias in r["aliases"].split(";") if alias.strip()),
                unit=r["unit"],
                lower_limit=_optional_decimal(r["lower_limit"]),
                upper_limit=_optional_decimal(r["upper_limit"]),
            ),
        ),
        approved_suppliers=_parse(
            "approved_suppliers",
            tables["approved_suppliers"],
            lambda r: ApprovedSupplierRecord(
                supplier=r["supplier"],
                part_number=r["part_number"],
                status=r["status"].upper(),  # pyright: ignore[reportArgumentType]
            ),
        ),
    )
    _check_consistency(reference)
    return reference


def parse_reference_csv(texts: Mapping[str, str]) -> CertificateReferenceSet:
    return parse_reference_rows(
        {name: list(csv.DictReader(io.StringIO(text))) for name, text in texts.items()}
    )


def _check_consistency(reference: CertificateReferenceSet) -> None:
    lines = [(po_key(r.po_number), r.line_number) for r in reference.po_lines]
    if len(set(lines)) != len(lines):
        raise ReferenceDataError("Duplicate PO line in reference input")
    revisions = {
        (compact_key(r.part_number), revision_key(r.revision)) for r in reference.revisions
    }
    if len(revisions) != len(reference.revisions):
        raise ReferenceDataError("Duplicate part revision in reference input")
    for spec in reference.specs:
        if (compact_key(spec.part_number), revision_key(spec.revision)) not in revisions:
            raise ReferenceDataError(
                f"A specification references unknown part revision {spec.part_number} "
                f"{spec.revision}"
            )


def load_certificate_reference_data(
    session: Session,
    *,
    tenant_id: UUID,
    reference: CertificateReferenceSet,
    actor_id: str,
    correlation_id: str,
    source: str,
    source_sha256: str,
) -> CertificateLoadSummary:
    _upsert(
        session,
        PoLine,
        tenant_id,
        lambda row: (row.po_key, row.line_number),
        {
            (po_key(r.po_number), r.line_number): {
                "po_number": r.po_number,
                "po_key": po_key(r.po_number),
                "line_number": r.line_number,
                "supplier_name": r.supplier,
                "part_number": r.part_number,
                "part_key": compact_key(r.part_number),
                "revision": revision_key(r.revision),
                "ordered_quantity": r.quantity,
                "unit": r.unit,
                "status": r.status,
            }
            for r in reference.po_lines
        },
    )
    _upsert(
        session,
        GoodsReceipt,
        tenant_id,
        lambda row: (row.receipt_number, row.part_key, row.lot_key),
        {
            (r.receipt_number, compact_key(r.part_number), compact_key(r.lot_number)): {
                "receipt_number": r.receipt_number,
                "po_number": r.po_number,
                "po_key": po_key(r.po_number),
                "part_number": r.part_number,
                "part_key": compact_key(r.part_number),
                "lot_number": r.lot_number,
                "lot_key": compact_key(r.lot_number),
                "received_quantity": r.quantity,
                "unit": r.unit,
                "received_date": r.received_date,
                "status": r.status,
            }
            for r in reference.receipts
        },
    )
    _upsert(
        session,
        PartRevision,
        tenant_id,
        lambda row: (row.part_key, row.revision),
        {
            (compact_key(r.part_number), revision_key(r.revision)): {
                "part_number": r.part_number,
                "part_key": compact_key(r.part_number),
                "revision": revision_key(r.revision),
                "status": r.status,
                "description": r.description,
                "min_shelf_life_days": r.min_shelf_life_days,
            }
            for r in reference.revisions
        },
    )
    _upsert(
        session,
        SpecCharacteristic,
        tenant_id,
        lambda row: (row.part_key, row.revision, row.characteristic),
        {
            (compact_key(r.part_number), revision_key(r.revision), r.characteristic): {
                "part_number": r.part_number,
                "part_key": compact_key(r.part_number),
                "revision": revision_key(r.revision),
                "characteristic": r.characteristic,
                "aliases": list(r.aliases),
                "unit": r.unit,
                "lower_limit": r.lower_limit,
                "upper_limit": r.upper_limit,
            }
            for r in reference.specs
        },
    )
    _upsert(
        session,
        ApprovedSupplier,
        tenant_id,
        lambda row: (row.supplier_key, row.part_key),
        {
            (supplier_key(r.supplier), compact_key(r.part_number)): {
                "supplier_name": r.supplier,
                "supplier_key": supplier_key(r.supplier),
                "part_number": r.part_number,
                "part_key": compact_key(r.part_number),
                "status": r.status,
            }
            for r in reference.approved_suppliers
        },
    )
    summary = CertificateLoadSummary(
        po_lines=len(reference.po_lines),
        receipts=len(reference.receipts),
        revisions=len(reference.revisions),
        spec_characteristics=len(reference.specs),
        approved_suppliers=len(reference.approved_suppliers),
    )
    session.add(
        AuditEvent(
            tenant_id=tenant_id,
            event_type=AuditEventType.CERTIFICATE_REFERENCE_DATA_LOADED,
            actor_type=ActorType.SYSTEM,
            actor_id=actor_id,
            correlation_id=correlation_id,
            after_values={
                "po_lines_upserted": summary.po_lines,
                "receipts_upserted": summary.receipts,
                "revisions_upserted": summary.revisions,
                "spec_characteristics_upserted": summary.spec_characteristics,
                "approved_suppliers_upserted": summary.approved_suppliers,
            },
            sanitized_metadata={"source": source, "source_sha256": source_sha256},
        )
    )
    session.flush()
    return summary


def _upsert[ModelT: Base](
    session: Session,
    model: type[ModelT],
    tenant_id: UUID,
    key_of: Callable[[ModelT], tuple[object, ...]],
    values_by_key: Mapping[tuple[object, ...], dict[str, object]],
) -> None:
    current = {
        key_of(row): row
        for row in session.scalars(
            select(model).where(model.tenant_id == tenant_id)  # type: ignore[attr-defined]
        )
    }
    for key, values in values_by_key.items():
        row = current.get(key)
        if row is None:
            session.add(model(tenant_id=tenant_id, **values))
            continue
        for name, value in values.items():
            if getattr(row, name) != value:
                setattr(row, name, value)
