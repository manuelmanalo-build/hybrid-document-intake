"""Per-document-type API behavior (ADR 0009). AP invoices use the built-in defaults."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from intake_api.application.brief_corrections import normalize_brief_correction
from intake_api.application.cdp_corrections import normalize_cdp_correction
from intake_api.application.certificate_corrections import normalize_certificate_correction
from intake_api.application.claim_corrections import normalize_claim_correction
from intake_api.application.problems import ResourceNotFound
from intake_api.domain.certificate_keys import compact_key, po_key, revision_key
from intake_api.domain.enums import ReviewQueue
from intake_api.domain.models import (
    CanonicalAttribute,
    ExtractionCandidate,
    PartRevision,
    PiiScanFinding,
    PoLine,
    ReviewedDocumentVersion,
    ReviewTask,
    SpecCharacteristic,
)
from intake_api.infrastructure.config import Settings

CorrectionNormalizer = Callable[[str, str | None], object]

CORRECTION_NORMALIZERS: Mapping[str, CorrectionNormalizer] = {
    "CLAIM_PACKET": normalize_claim_correction,
    "CAMPAIGN_BRIEF": normalize_brief_correction,
    "CDP_ONBOARDING": normalize_cdp_correction,
    "SUPPLIER_CERTIFICATE": normalize_certificate_correction,
}


class ItemSummary(BaseModel):
    """Type-neutral queue-row summary; each pack decides what fills each slot."""

    reference: str | None
    party: str | None
    subject: str | None
    event_label: str
    event_date: str | None
    context: str | None
    amount: str | None
    item_count: int | None


@dataclass(frozen=True, slots=True)
class ReviewDisplay:
    rule_version: str
    queues: frozenset[ReviewQueue]
    summary: Callable[[Mapping[str, object]], ItemSummary]
    target_hours: Callable[[Settings, ReviewQueue], int]
    # Extra read-only facts for the workbench (for example the canonical schema and scan findings).
    workbench_context: Callable[[Session, ReviewTask], dict[str, object]] | None = None


def _text(value: object) -> str | None:
    return None if value is None or value == "" else str(value)


def _claim_summary(data: Mapping[str, object]) -> ItemSummary:
    vehicle = " ".join(
        str(part)
        for part in (data.get("vehicle_year"), data.get("vehicle_make"), data.get("vehicle_model"))
        if part
    )
    return ItemSummary(
        reference=_text(data.get("policy_number")),
        party=_text(data.get("named_insured")),
        subject=vehicle or None,
        event_label="Loss",
        event_date=_text(data.get("loss_date")),
        context=_text(data.get("cause_of_loss")),
        amount=_text(data.get("estimate_total")),
        item_count=None,
    )


def _brief_summary(data: Mapping[str, object]) -> ItemSummary:
    client, brand = _text(data.get("client_name")), _text(data.get("brand"))
    deliverables = data.get("deliverables")
    return ItemSummary(
        reference=_text(data.get("sow_number_stated")),
        party=" · ".join(part for part in (client, brand) if part) or None,
        subject=_text(data.get("campaign_name")),
        event_label="Launch",
        event_date=_text(data.get("launch_date")),
        context=_text(data.get("primary_kpi")),
        amount=_text(data.get("budget_total")),
        item_count=len(cast(list[object], deliverables))
        if isinstance(deliverables, list)
        else None,
    )


def _cdp_summary(data: Mapping[str, object]) -> ItemSummary:
    mappings = data.get("mappings")
    connector = _text(data.get("connector_type"))
    return ItemSummary(
        reference=_text(data.get("agreement_number_stated")),
        party=_text(data.get("client_name")),
        subject=_text(data.get("source_name")),
        event_label="Go-live",
        event_date=_text(data.get("go_live_in_correspondence") or data.get("requested_go_live")),
        context=connector.replace("_", " ").title() if connector else None,
        amount=None,
        item_count=len(cast(list[object], mappings)) if isinstance(mappings, list) else None,
    )


def _certificate_summary(data: Mapping[str, object]) -> ItemSummary:
    measurements = data.get("measurements")
    part, lot = _text(data.get("part_number")), _text(data.get("lot_number"))
    revision = _text(data.get("part_revision"))
    subject = " · ".join(
        part_text
        for part_text in (
            f"{part} rev. {revision}" if part and revision else part,
            lot and f"lot {lot}",
        )
        if part_text
    )
    return ItemSummary(
        reference=_text(data.get("po_number")),
        party=_text(data.get("supplier_name")),
        subject=subject or None,
        event_label="Issued",
        event_date=_text(data.get("issue_date")),
        context=_text(data.get("certificate_number")),
        amount=None,
        item_count=len(cast(list[object], measurements))
        if isinstance(measurements, list)
        else None,
    )


def _certificate_context(session: Session, task: ReviewTask) -> dict[str, object]:
    """The specification the readings are compared with: the ordered revision's limits."""
    reviewed = session.scalar(
        select(ReviewedDocumentVersion.business_data)
        .where(
            ReviewedDocumentVersion.tenant_id == task.tenant_id,
            ReviewedDocumentVersion.review_task_id == task.id,
        )
        .order_by(ReviewedDocumentVersion.review_cycle.desc())
        .limit(1)
    )
    data: Mapping[str, object] = reviewed or (
        session.scalar(
            select(ExtractionCandidate.candidate_data).where(
                ExtractionCandidate.tenant_id == task.tenant_id,
                ExtractionCandidate.id == task.extraction_candidate_id,
            )
        )
        or {}
    )
    part_text, po_text = _text(data.get("part_number")), _text(data.get("po_number"))
    if part_text is None:
        return {"specification": None}
    part = compact_key(part_text)
    ordered = (
        session.scalar(
            select(PoLine.revision)
            .where(
                PoLine.tenant_id == task.tenant_id,
                PoLine.po_key == po_key(po_text),
                PoLine.part_key == part,
            )
            .order_by(PoLine.line_number)
            .limit(1)
        )
        if po_text
        else None
    )
    released = sorted(
        session.scalars(
            select(PartRevision.revision).where(
                PartRevision.tenant_id == task.tenant_id,
                PartRevision.part_key == part,
                PartRevision.status == "RELEASED",
            )
        )
    )
    revision = ordered or (released[-1] if released else None)
    if revision is None:
        return {"specification": None}
    characteristics = [
        {
            "characteristic": row.characteristic,
            "aliases": list(row.aliases),
            "unit": row.unit,
            "lower_limit": None if row.lower_limit is None else str(row.lower_limit.normalize()),
            "upper_limit": None if row.upper_limit is None else str(row.upper_limit.normalize()),
        }
        for row in session.scalars(
            select(SpecCharacteristic)
            .where(
                SpecCharacteristic.tenant_id == task.tenant_id,
                SpecCharacteristic.part_key == part,
                SpecCharacteristic.revision == revision_key(revision),
            )
            .order_by(SpecCharacteristic.characteristic)
        )
    ]
    return {
        "specification": {
            "part_number": part_text,
            "revision": revision,
            "source": "PO_LINE" if ordered else "LATEST_RELEASED",
            "characteristics": characteristics,
        }
    }


COMPATIBLE_TYPES: Mapping[str, tuple[str, ...]] = {
    "STRING": ("STRING", "EMAIL", "PHONE"),
    "INTEGER": ("NUMBER",),
    "DECIMAL": ("NUMBER",),
    "DATE": ("DATE",),
    "TIMESTAMP": ("TIMESTAMP", "DATE"),
    "BOOLEAN": ("BOOLEAN",),
}


def _cdp_context(session: Session, task: ReviewTask) -> dict[str, object]:
    """Canonical schema, type compatibility, and scanner findings (types and counts only)."""
    attributes = {
        row.attribute: {
            "entity": row.entity,
            "data_type": row.data_type,
            "personal_class": row.personal_class,
            "identity_key": row.identity_key,
        }
        for row in session.scalars(
            select(CanonicalAttribute)
            .where(CanonicalAttribute.tenant_id == task.tenant_id)
            .order_by(CanonicalAttribute.attribute)
        )
    }
    latest_run = session.scalar(
        select(PiiScanFinding.agent_run_id)
        .where(
            PiiScanFinding.tenant_id == task.tenant_id,
            PiiScanFinding.document_id == task.document_id,
        )
        .order_by(PiiScanFinding.created_at.desc())
        .limit(1)
    )
    findings = (
        [
            {
                "page_number": row.page_number,
                "identifier_type": row.identifier_type,
                "occurrences": row.occurrences,
                "scanner_version": row.scanner_version,
            }
            for row in session.scalars(
                select(PiiScanFinding)
                .where(
                    PiiScanFinding.tenant_id == task.tenant_id,
                    PiiScanFinding.agent_run_id == latest_run,
                )
                .order_by(PiiScanFinding.page_number, PiiScanFinding.identifier_type)
            )
        ]
        if latest_run is not None
        else []
    )
    return {
        "attributes": attributes,
        "compatible_types": {key: list(value) for key, value in COMPATIBLE_TYPES.items()},
        "scan_findings": findings,
    }


def _claim_hours(settings: Settings, queue: ReviewQueue) -> int:
    return {
        ReviewQueue.FAST_TRACK: settings.claims_sla_fast_track_hours,
        ReviewQueue.BODILY_INJURY_ADJUSTER: settings.claims_sla_bodily_injury_hours,
        ReviewQueue.BELOW_DEDUCTIBLE_NOTICE: settings.claims_sla_notice_hours,
    }.get(queue, settings.claims_sla_standard_hours)


def _brief_hours(settings: Settings, queue: ReviewQueue) -> int:
    return {
        ReviewQueue.RUSH_REVIEW: settings.briefs_sla_rush_hours,
        ReviewQueue.NEEDS_CLIENT_INFO: settings.briefs_sla_needs_info_hours,
        ReviewQueue.READY_FOR_PLANNING: settings.briefs_sla_ready_hours,
    }.get(queue, settings.briefs_sla_standard_hours)


CLAIM_QUEUES = frozenset(
    {
        ReviewQueue.FAST_TRACK,
        ReviewQueue.DESK_ADJUSTER,
        ReviewQueue.COVERAGE_REVIEW,
        ReviewQueue.SIU_REFERRAL,
        ReviewQueue.BODILY_INJURY_ADJUSTER,
        ReviewQueue.TOTAL_LOSS_REVIEW,
        ReviewQueue.BELOW_DEDUCTIBLE_NOTICE,
        ReviewQueue.DUPLICATE_REVIEW,
    }
)
BRIEF_QUEUES = frozenset(
    {
        ReviewQueue.READY_FOR_PLANNING,
        ReviewQueue.NEEDS_CLIENT_INFO,
        ReviewQueue.SCOPE_REVIEW,
        ReviewQueue.LEGAL_REVIEW,
        ReviewQueue.RUSH_REVIEW,
        ReviewQueue.TRAFFIC_REVIEW,
        ReviewQueue.DUPLICATE_REVIEW,
    }
)


def _cdp_hours(settings: Settings, queue: ReviewQueue) -> int:
    return {
        ReviewQueue.PRIVACY_REVIEW: settings.cdp_sla_privacy_hours,
        ReviewQueue.RUSH_REVIEW: settings.cdp_sla_rush_hours,
        ReviewQueue.READY_TO_BUILD: settings.cdp_sla_ready_hours,
    }.get(queue, settings.cdp_sla_standard_hours)


CDP_QUEUES = frozenset(
    {
        ReviewQueue.READY_TO_BUILD,
        ReviewQueue.NEEDS_CLIENT_INFO,
        ReviewQueue.AGREEMENT_REVIEW,
        ReviewQueue.PRIVACY_REVIEW,
        ReviewQueue.MAPPING_REVIEW,
        ReviewQueue.RUSH_REVIEW,
        ReviewQueue.ONBOARDING_REVIEW,
        ReviewQueue.DUPLICATE_REVIEW,
    }
)


def _certificate_hours(settings: Settings, queue: ReviewQueue) -> int:
    return {
        ReviewQueue.QUALITY_REVIEW: settings.certificates_sla_quality_hours,
        ReviewQueue.READY_TO_RELEASE: settings.certificates_sla_ready_hours,
    }.get(queue, settings.certificates_sla_standard_hours)


CERTIFICATE_QUEUES = frozenset(
    {
        ReviewQueue.READY_TO_RELEASE,
        ReviewQueue.QUALITY_REVIEW,
        ReviewQueue.ENGINEERING_REVIEW,
        ReviewQueue.PURCHASING_REVIEW,
        ReviewQueue.NEEDS_SUPPLIER_INFO,
        ReviewQueue.RECEIVING_REVIEW,
        ReviewQueue.DUPLICATE_REVIEW,
    }
)

REVIEW_DISPLAYS: Mapping[str, ReviewDisplay] = {
    "CLAIM_PACKET": ReviewDisplay("claim-rules-v1", CLAIM_QUEUES, _claim_summary, _claim_hours),
    "CAMPAIGN_BRIEF": ReviewDisplay("brief-rules-v1", BRIEF_QUEUES, _brief_summary, _brief_hours),
    "CDP_ONBOARDING": ReviewDisplay(
        "cdp-rules-v1", CDP_QUEUES, _cdp_summary, _cdp_hours, _cdp_context
    ),
    "SUPPLIER_CERTIFICATE": ReviewDisplay(
        "certificate-rules-v1",
        CERTIFICATE_QUEUES,
        _certificate_summary,
        _certificate_hours,
        _certificate_context,
    ),
}


def display_for(document_type: str) -> ReviewDisplay:
    display = REVIEW_DISPLAYS.get(document_type)
    if display is None:
        raise ResourceNotFound("That document type has no review queues.")
    return display
