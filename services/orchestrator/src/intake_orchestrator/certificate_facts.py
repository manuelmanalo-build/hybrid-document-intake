"""Tenant facts for certificate rules: PO lines, receipts, specifications, approvals, duplicates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from intake_api.domain.certificate_keys import (
    compact_key,
    po_key,
    supplier_key,
    suppliers_match,
)
from intake_api.domain.enums import ClaimKeyStatus
from intake_api.domain.models import (
    ApprovedSupplier,
    CertificateIntakeKey,
    GoodsReceipt,
    PartRevision,
    PoLine,
    SpecCharacteristic,
)
from intake_orchestrator.certificate_validation import (
    CertificateCandidateData,
    CertificateValidationContext,
    PoLineFacts,
    ReceiptFacts,
    RevisionFacts,
    SpecFacts,
    specification_revision,
)
from intake_orchestrator.claim_facts import latest_segment_labels


@dataclass(frozen=True, slots=True)
class CertificateKeys:
    supplier_key: str
    certificate_key: str
    po_key: str
    part_key: str
    lot_key: str | None


def certificate_keys(data: CertificateCandidateData) -> CertificateKeys | None:
    """SC-016 keys; a certificate without supplier, number, PO, and part gets none."""
    if not (data.supplier_name and data.certificate_number and data.po_number and data.part_number):
        return None
    return CertificateKeys(
        supplier_key=supplier_key(data.supplier_name)[:200],
        certificate_key=compact_key(data.certificate_number)[:80],
        po_key=po_key(data.po_number)[:40],
        part_key=compact_key(data.part_number)[:60],
        lot_key=compact_key(data.lot_number)[:60] if data.lot_number else None,
    )


async def po_lines(
    session: AsyncSession, *, tenant_id: UUID, po_number: str | None
) -> tuple[PoLineFacts, ...]:
    if not po_number:
        return ()
    rows = await session.scalars(
        select(PoLine)
        .where(PoLine.tenant_id == tenant_id, PoLine.po_key == po_key(po_number))
        .order_by(PoLine.line_number)
    )
    return tuple(
        PoLineFacts(
            po_number=row.po_number,
            line_number=row.line_number,
            supplier_name=row.supplier_name,
            part_number=row.part_number,
            revision=row.revision,
            quantity=row.ordered_quantity,
            unit=row.unit,
            status=row.status,
        )
        for row in rows
    )


def line_for_part(lines: tuple[PoLineFacts, ...], part_number: str | None) -> PoLineFacts | None:
    if not part_number:
        return None
    matching = [line for line in lines if compact_key(line.part_number) == compact_key(part_number)]
    open_lines = [line for line in matching if line.status == "OPEN"]
    return (open_lines or matching or [None])[0]


async def load_certificate_context(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    document_id: UUID,
    data: CertificateCandidateData,
    business_date: date,
) -> CertificateValidationContext:
    lines = await po_lines(session, tenant_id=tenant_id, po_number=data.po_number)
    line = line_for_part(lines, data.part_number)
    part = compact_key(data.part_number) if data.part_number else None
    revisions: tuple[RevisionFacts, ...] = ()
    receipt: ReceiptFacts | None = None
    approval: str | None = None
    specs: tuple[SpecFacts, ...] = ()
    if part is not None:
        revisions = tuple(
            RevisionFacts(row.revision, row.status, row.min_shelf_life_days)
            for row in await session.scalars(
                select(PartRevision).where(
                    PartRevision.tenant_id == tenant_id, PartRevision.part_key == part
                )
            )
        )
        if data.supplier_name:
            approval = next(
                (
                    row.status
                    for row in await session.scalars(
                        select(ApprovedSupplier).where(
                            ApprovedSupplier.tenant_id == tenant_id,
                            ApprovedSupplier.part_key == part,
                        )
                    )
                    if suppliers_match(row.supplier_name, data.supplier_name)
                ),
                None,
            )
        if line is not None and data.lot_number and data.po_number:
            row = await session.scalar(
                select(GoodsReceipt)
                .where(
                    GoodsReceipt.tenant_id == tenant_id,
                    GoodsReceipt.po_key == po_key(data.po_number),
                    GoodsReceipt.part_key == part,
                    GoodsReceipt.lot_key == compact_key(data.lot_number),
                )
                .order_by(GoodsReceipt.received_date.desc())
                .limit(1)
            )
            if row is not None:
                receipt = ReceiptFacts(
                    receipt_number=row.receipt_number,
                    lot_number=row.lot_number,
                    quantity=row.received_quantity,
                    unit=row.unit,
                    received_date=row.received_date,
                    status=row.status,
                )
    revision = specification_revision(data, line, revisions)
    if part is not None and revision is not None:
        specs = tuple(
            SpecFacts(
                characteristic=row.characteristic,
                aliases=tuple(row.aliases),
                unit=row.unit,
                lower=row.lower_limit,
                upper=row.upper_limit,
            )
            for row in await session.scalars(
                select(SpecCharacteristic)
                .where(
                    SpecCharacteristic.tenant_id == tenant_id,
                    SpecCharacteristic.part_key == part,
                    SpecCharacteristic.revision == revision,
                )
                .order_by(SpecCharacteristic.characteristic)
            )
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
        duplicate_of_earlier_certificate=await duplicate_certificate_exists(
            session, tenant_id=tenant_id, document_id=document_id, data=data
        ),
        segment_labels=await latest_segment_labels(
            session, tenant_id=tenant_id, document_id=document_id
        ),
    )


async def duplicate_certificate_exists(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    document_id: UUID,
    data: CertificateCandidateData,
) -> bool:
    """SC-016: an EARLIER certificate holds an active key for the same certificate or lot."""
    keys = certificate_keys(data)
    if keys is None:
        return False
    own_created_at = await session.scalar(
        select(CertificateIntakeKey.created_at).where(
            CertificateIntakeKey.tenant_id == tenant_id,
            CertificateIntakeKey.document_id == document_id,
        )
    )
    same_certificate = (CertificateIntakeKey.supplier_key == keys.supplier_key) & (
        CertificateIntakeKey.certificate_key == keys.certificate_key
    )
    conditions = [same_certificate]
    if keys.lot_key is not None:
        conditions.append(
            (CertificateIntakeKey.po_key == keys.po_key)
            & (CertificateIntakeKey.part_key == keys.part_key)
            & (CertificateIntakeKey.lot_key == keys.lot_key)
        )
    statement = select(CertificateIntakeKey.id).where(
        CertificateIntakeKey.tenant_id == tenant_id,
        CertificateIntakeKey.document_id != document_id,
        CertificateIntakeKey.status == ClaimKeyStatus.ACTIVE,
        or_(*conditions),
    )
    if own_created_at is not None:
        statement = statement.where(CertificateIntakeKey.created_at < own_created_at)
    return await session.scalar(statement.limit(1)) is not None
