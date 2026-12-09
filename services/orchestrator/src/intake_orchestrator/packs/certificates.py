"""Supplier-certificate domain pack for manufacturing receiving inspection (ADR 0011).

The certificate tools' effects, advisory and authoritative SC validation, certificate-routing-v1
decisions, duplicate keys, certificate decision confidence, releasing a duplicate key on rejection,
and the lot decision (release or hold) emitted on approval.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from intake_api.domain.enums import AuditEventType, ClaimKeyStatus, PageSegmentLabel, ReviewQueue
from intake_api.domain.models import (
    AgentRecommendation,
    AgentRun,
    CertificateIntakeKey,
    ClaimRoutingDecision,
    DocumentPageSegment,
    ExternalDocumentSource,
    ExtractionCandidate,
    ExtractionFieldEvidence,
    ReviewedDocumentVersion,
    ReviewTask,
    RuleDefinition,
    ValidationResult,
    ValidationRun,
)
from intake_api.infrastructure.config import Settings
from intake_orchestrator.agent.certificate_contracts import LookupPoLineInput
from intake_orchestrator.agent.certificate_extraction import (
    CERTIFICATE_EXTRACTION_SCHEMA_VERSION,
    LangChainStructuredCertificateExtractor,
    LangChainStructuredCertificateSegmenter,
    StructuredCertificateExtractor,
    StructuredCertificateSegmenter,
    StubStructuredCertificateExtractor,
    StubStructuredCertificateSegmenter,
)
from intake_orchestrator.agent.claim_contracts import ExtractClaimInput
from intake_orchestrator.agent.extraction import candidate_completeness
from intake_orchestrator.agent.pdf_content import pdf_page_count
from intake_orchestrator.agent.prompts import CERTIFICATE_PROMPT_VERSION
from intake_orchestrator.audit_events import workflow_audit
from intake_orchestrator.certificate_facts import (
    certificate_keys,
    line_for_part,
    load_certificate_context,
    po_lines,
)
from intake_orchestrator.certificate_validation import (
    CERTIFICATE_ROUTING_VERSION,
    CERTIFICATE_RULE_DEFINITIONS,
    CERTIFICATE_RULESET_VERSION,
    CONFORMANCE_RULES,
    ORDER_RULES,
    SPEC_FAILURE_CODES,
    CertificateCandidateData,
    CertificateValidationContext,
    check_measurements,
    route_certificate,
    safe_certificate_data,
    validate_certificate_rules,
)
from intake_orchestrator.identifiers import stable_id
from intake_orchestrator.packs.base import (
    DomainPack,
    LookupLimit,
    PackAgentSpec,
    PackBackendServices,
    ToolEffectContext,
)
from intake_orchestrator.validation import RuleResult, failing_reason_codes

CERTIFICATE_SCHEMA_RULES = frozenset({"SC-008", "SC-017", "SC-018", "SC-020"})
CERTIFICATE_REQUIRED_FIELDS = (
    "supplier_name",
    "certificate_number",
    "issue_date",
    "po_number",
    "part_number",
    "part_revision",
    "lot_number",
    "quantity",
    "quantity_unit",
)
CERTIFICATE_CRITICAL_FIELDS = frozenset({"supplier_name", "po_number", "part_number", "lot_number"})
CERTIFICATE_ALGORITHM_VERSION = "decision-confidence-certificates-v1"
CERTIFICATE_WEIGHTS: Mapping[str, Decimal] = {
    "classification_confidence": Decimal("0.10"),
    "required_field_completeness": Decimal("0.15"),
    "critical_field_confidence": Decimal("0.15"),
    "evidence_coverage": Decimal("0.10"),
    "order_match": Decimal("0.15"),
    "specification_conformance": Decimal("0.25"),
    "deterministic_rule_score": Decimal("0.10"),
}
LOT_DECISION_SCHEMA = "lot-decision-v1"

CERTIFICATE_AGENT_SPEC = PackAgentSpec(
    document_type="SUPPLIER_CERTIFICATE",
    segmentation_tool="segment_certificate_packet",
    text_extraction_tool="extract_certificate_from_text",
    visual_extraction_tool="extract_certificate_from_visual_content",
    lookups=(
        LookupLimit(
            "lookup_po_line",
            "po_line_lookups",
            "max_po_line_lookups",
            "PO-line lookup limit reached",
        ),
    ),
    human_action="Verify the certificate readings before releasing the lot",
    deterministic_results={
        "segment_certificate_packet": {
            "page_count": 1,
            "labels": ["CERTIFICATE"],
            "reason_codes": [],
        },
        "lookup_po_line": {
            "matched": False,
            "po_line_reference": None,
            "supplier_name": None,
            "revision": None,
            "status": None,
        },
    },
    stub_arguments={"lookup_po_line": {"po_number": "PO-48001", "part_number": "RC-1042"}},
)


class CertificateAgentEffects:
    def __init__(
        self,
        *,
        extractor: StructuredCertificateExtractor,
        segmenter: StructuredCertificateSegmenter,
    ) -> None:
        self._extractor = extractor
        self._segmenter = segmenter

    async def execute(
        self,
        services: PackBackendServices,
        context: ToolEffectContext,
        tool_name: str,
        arguments: BaseModel,
    ) -> dict[str, object]:
        session = context.session
        tenant_id, document_id = context.tenant_id, context.document_id
        agent_run_id, operation_key = context.agent_run_id, context.operation_key
        if tool_name == CERTIFICATE_AGENT_SPEC.segmentation_tool:
            path = await services.stored_document_path(
                session, tenant_id=tenant_id, document_id=document_id
            )
            page_count = pdf_page_count(path)
            segmentation = await self._segmenter.segment(
                page_count=page_count,
                bounded_content=await services.bounded_document_content(
                    session, tenant_id=tenant_id, document_id=document_id, include_images=True
                ),
            )
            for segment in segmentation.segments:
                session.add(
                    DocumentPageSegment(
                        id=stable_id("page-segment", f"{agent_run_id}:{segment.page_number}"),
                        tenant_id=tenant_id,
                        document_id=document_id,
                        agent_run_id=agent_run_id,
                        page_number=segment.page_number,
                        segment_label=PageSegmentLabel(segment.label),
                        confidence=segment.confidence,
                    )
                )
            labels = [segment.label for segment in segmentation.segments]
            return {
                "page_count": page_count,
                "labels": labels,
                "reason_codes": ["UNSUPPORTED_SEGMENT"] if "OTHER" in labels else [],
            }
        if tool_name in CERTIFICATE_AGENT_SPEC.extraction_tools:
            parsed = cast(ExtractClaimInput, arguments)
            strategy: Literal["TEXT", "VISUAL"] = (
                "TEXT" if tool_name == CERTIFICATE_AGENT_SPEC.text_extraction_tool else "VISUAL"
            )
            certificate = await self._extractor.extract(
                strategy=strategy,
                bounded_content=await services.bounded_document_content(
                    session,
                    tenant_id=tenant_id,
                    document_id=document_id,
                    include_images=strategy == "VISUAL",
                ),
            )
            completeness = candidate_completeness(certificate)
            reasons = [] if completeness == Decimal("1.0000") else ["EXTRACTION_INCOMPLETE"]
            if not certificate.measurements:
                reasons.append("NO_MEASUREMENTS_EXTRACTED")
            result: dict[str, object] = {
                "extraction_run_id": str(stable_id("extraction-run", operation_key)),
                "extraction_candidate_id": str(stable_id("candidate", operation_key)),
                "strategy": strategy,
                "completeness_score": float(completeness),
                "reason_codes": reasons,
            }
            await services.persist_candidate(
                session,
                candidate=certificate,
                document_type=CERTIFICATE_AGENT_SPEC.document_type,
                schema_version=CERTIFICATE_EXTRACTION_SCHEMA_VERSION,
                prompt_version=CERTIFICATE_PROMPT_VERSION,
                attempt_number=parsed.attempt_number,
                result=result,
                identity=(tenant_id, document_id, agent_run_id),
                operation_key=operation_key,
            )
            return result
        if tool_name == "lookup_po_line":
            lookup = cast(LookupPoLineInput, arguments)
            lines = await po_lines(session, tenant_id=tenant_id, po_number=lookup.po_number)
            line = line_for_part(lines, lookup.part_number) if lookup.part_number else None
            line = line or (lines[0] if lines else None)
            return {
                "matched": line is not None,
                "po_line_reference": str(
                    stable_id("po-line", f"{tenant_id}:{line.po_number}:{line.line_number}")
                )
                if line
                else None,
                "supplier_name": line.supplier_name if line else None,
                "revision": line.revision if line else None,
                "status": line.status if line else None,
            }
        raise PermissionError(f"{tool_name} is not a certificate-pack tool")

    async def advisory_validation(
        self,
        services: PackBackendServices,
        context: ToolEffectContext,
        candidate: ExtractionCandidate,
    ) -> dict[str, object]:
        session = context.session
        data = await _candidate_data(session, context.tenant_id, candidate)
        results = validate_certificate_rules(
            data,
            await load_certificate_context(
                session,
                tenant_id=context.tenant_id,
                document_id=context.document_id,
                data=data,
                business_date=datetime.now(UTC).date(),
            ),
        )
        reasons = failing_reason_codes(results)
        validation_id = stable_id("agent-validation", context.operation_key)
        run = ValidationRun(
            id=validation_id,
            tenant_id=context.tenant_id,
            document_id=context.document_id,
            graph_run_id=services.graph_run_id,
            extraction_candidate_id=candidate.id,
            phase=f"AGENT_{context.operation_key[:20]}",
            authoritative=False,
            reason_codes=reasons,
        )
        session.add(run)
        await session.flush([run])
        _add_results(session, context.tenant_id, validation_id, results)
        retry_codes = {"CRITICAL_FIELD_LOW_CONFIDENCE", "MEASUREMENT_LOW_CONFIDENCE"}
        return {
            "valid": not reasons,
            "retry_recommended": any(result.reason_code in retry_codes for result in results),
            "reason_codes": reasons,
        }


def build_certificate_effects(
    *, settings: Settings | None, model: BaseChatModel | None, model_name: str
) -> CertificateAgentEffects:
    """Model-backed components for live providers; deterministic stubs otherwise."""
    if settings is not None and settings.agent_provider != "stub" and model is not None:
        return CertificateAgentEffects(
            extractor=LangChainStructuredCertificateExtractor(
                model=model,
                provider=settings.agent_provider,
                model_name=settings.agent_model,
                prompt_version=CERTIFICATE_PROMPT_VERSION,
            ),
            segmenter=LangChainStructuredCertificateSegmenter(model=model),
        )
    return CertificateAgentEffects(
        extractor=StubStructuredCertificateExtractor(
            model=model_name, prompt_version=CERTIFICATE_PROMPT_VERSION
        ),
        segmenter=StubStructuredCertificateSegmenter(),
    )


class CertificateWorkflow:
    confidence_weights: Mapping[str, Decimal] = CERTIFICATE_WEIGHTS
    confidence_algorithm: str = CERTIFICATE_ALGORITHM_VERSION

    async def validate(
        self,
        session: AsyncSession,
        *,
        candidate: ExtractionCandidate,
        review_task: ReviewTask | None,
        phase: str,
        stored_phase: str,
        run_id: UUID,
        graph_run_id: UUID,
        tenant_id: UUID,
        document_id: UUID,
    ) -> list[str]:
        """Authoritative SC rules, duplicate key, and certificate-routing-v1 decision."""
        if phase == "REVIEWED":
            if review_task is None:
                raise RuntimeError("Reviewed validation requires a review task")
            reviewed = await session.scalar(
                select(ReviewedDocumentVersion).where(
                    ReviewedDocumentVersion.tenant_id == tenant_id,
                    ReviewedDocumentVersion.review_task_id == review_task.id,
                    ReviewedDocumentVersion.review_cycle == review_task.cycle,
                )
            )
            if reviewed is None:
                raise RuntimeError("Reviewed business-data version is unavailable")
            data = safe_certificate_data(reviewed.business_data)
        else:
            data = await _candidate_data(session, tenant_id, candidate)
        context = await load_certificate_context(
            session,
            tenant_id=tenant_id,
            document_id=document_id,
            data=data,
            business_date=datetime.now(UTC).date(),
        )
        results = validate_certificate_rules(data, context)
        selected = (
            [result for result in results if result.rule_id in CERTIFICATE_SCHEMA_RULES]
            if phase == "SCHEMA"
            else results
        )
        reasons = failing_reason_codes(selected)
        session.add(
            ValidationRun(
                id=run_id,
                tenant_id=tenant_id,
                document_id=document_id,
                graph_run_id=graph_run_id,
                extraction_candidate_id=candidate.id,
                phase=stored_phase,
                authoritative=True,
                reason_codes=reasons,
            )
        )
        await session.flush()
        for rule_id, name, severity in CERTIFICATE_RULE_DEFINITIONS:
            definition_id = stable_id(
                "rule-definition", f"{tenant_id}:{CERTIFICATE_RULESET_VERSION}:{rule_id}"
            )
            if not await session.scalar(
                select(RuleDefinition.id).where(
                    RuleDefinition.id == definition_id, RuleDefinition.tenant_id == tenant_id
                )
            ):
                session.add(
                    RuleDefinition(
                        id=definition_id,
                        tenant_id=tenant_id,
                        rule_id=rule_id,
                        version=CERTIFICATE_RULESET_VERSION,
                        name=name,
                        severity=severity,
                        configuration={},
                    )
                )
        _add_results(session, tenant_id, run_id, results)
        metadata: dict[str, object] = {"phase": stored_phase, "reason_codes": reasons}
        if phase != "SCHEMA":
            route = route_certificate(results)
            session.add(
                ClaimRoutingDecision(
                    id=stable_id("certificate-routing", str(run_id)),
                    tenant_id=tenant_id,
                    document_id=document_id,
                    graph_run_id=graph_run_id,
                    validation_run_id=run_id,
                    review_queue=ReviewQueue(route.queue),
                    routing_version=CERTIFICATE_ROUTING_VERSION,
                    reason_code=route.reason_code,
                    flags=route.flags,
                )
            )
            await _upsert_certificate_key(
                session,
                tenant_id=tenant_id,
                document_id=document_id,
                graph_run_id=graph_run_id,
                data=data,
            )
            metadata.update(
                {
                    "review_queue": route.queue,
                    "routing_version": CERTIFICATE_ROUTING_VERSION,
                    "routing_reason": route.reason_code,
                }
            )
        session.add(
            workflow_audit(
                kind=f"validation-{stored_phase}",
                tenant_id=tenant_id,
                document_id=document_id,
                graph_run_id=graph_run_id,
                event_type=AuditEventType.AUTHORITATIVE_VALIDATION_COMPLETED,
                metadata=metadata,
            )
        )
        return reasons

    async def confidence_components(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        graph_run_id: UUID,
        candidate_id: UUID | None,
        validation_run_id: UUID,
    ) -> dict[str, Decimal | None]:
        recommendation = await session.scalar(
            select(AgentRecommendation)
            .join(AgentRun, AgentRun.id == AgentRecommendation.agent_run_id)
            .where(
                AgentRecommendation.tenant_id == tenant_id, AgentRun.graph_run_id == graph_run_id
            )
        )
        candidate = await session.scalar(
            select(ExtractionCandidate).where(
                ExtractionCandidate.id == candidate_id, ExtractionCandidate.tenant_id == tenant_id
            )
        )
        raw: dict[str, object] = dict(candidate.candidate_data) if candidate is not None else {}
        evidence = (
            list(
                await session.scalars(
                    select(ExtractionFieldEvidence).where(
                        ExtractionFieldEvidence.tenant_id == tenant_id,
                        ExtractionFieldEvidence.candidate_id == candidate_id,
                    )
                )
            )
            if candidate_id
            else []
        )
        critical = [
            item.confidence for item in evidence if item.field_name in CERTIFICATE_CRITICAL_FIELDS
        ]
        populated = {name for name, value in raw.items() if value not in (None, [], "")}
        covered = {item.field_name.split("[")[0] for item in evidence if item.evidence_excerpt}
        results = {
            result.rule_id: result.outcome
            for result in await session.scalars(
                select(ValidationResult).where(
                    ValidationResult.tenant_id == tenant_id,
                    ValidationResult.validation_run_id == validation_run_id,
                )
            )
        }
        applicable = [outcome for outcome in results.values() if outcome != "NOT_APPLICABLE"]
        return {
            "classification_confidence": recommendation.classification_confidence
            if recommendation
            else Decimal("0"),
            "required_field_completeness": Decimal(
                sum(raw.get(name) not in (None, "") for name in CERTIFICATE_REQUIRED_FIELDS)
            )
            / Decimal(len(CERTIFICATE_REQUIRED_FIELDS)),
            "critical_field_confidence": sum(critical, Decimal("0")) / Decimal(len(critical))
            if critical
            else Decimal("0"),
            "evidence_coverage": Decimal(len(populated & covered)) / Decimal(len(populated))
            if populated
            else Decimal("0"),
            "order_match": _passed(results, *ORDER_RULES),
            "specification_conformance": _passed(results, *CONFORMANCE_RULES),
            "deterministic_rule_score": Decimal(sum(outcome == "PASS" for outcome in applicable))
            / Decimal(len(applicable))
            if applicable
            else Decimal("0"),
        }

    async def on_rejection(
        self, session: AsyncSession, *, tenant_id: UUID, document_id: UUID
    ) -> None:
        key = await session.scalar(
            select(CertificateIntakeKey)
            .where(
                CertificateIntakeKey.tenant_id == tenant_id,
                CertificateIntakeKey.document_id == document_id,
            )
            .with_for_update()
        )
        # A rejected certificate must not block a later legitimate one as a duplicate (SC-016).
        if key is not None:
            key.status = ClaimKeyStatus.REJECTED

    async def outbox_payload(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        document_id: UUID,
        event_key: str,
        business_data: Mapping[str, object],
    ) -> dict[str, object]:
        """The approved lot decision: rules on the reviewed data decide release or hold."""
        data = safe_certificate_data(business_data)
        context = await load_certificate_context(
            session,
            tenant_id=tenant_id,
            document_id=document_id,
            data=data,
            business_date=datetime.now(UTC).date(),
        )
        results = validate_certificate_rules(data, context)
        payload: dict[str, object] = {
            "document_type": CERTIFICATE_AGENT_SPEC.document_type,
            "lot_decision": lot_decision(data, context, results, event_key=event_key),
        }
        source = await session.scalar(
            select(ExternalDocumentSource).where(
                ExternalDocumentSource.tenant_id == tenant_id,
                ExternalDocumentSource.document_id == document_id,
            )
        )
        if source is not None:
            payload["source_file"] = {
                "system": source.source_system,
                "drive_id": source.drive_id,
                "item_id": source.item_id,
                "name": source.item_name,
                "web_url": source.web_url,
            }
        return payload


def lot_decision(
    data: CertificateCandidateData,
    context: CertificateValidationContext,
    results: list[RuleResult],
    *,
    event_key: str,
) -> dict[str, object]:
    """`lot-decision-v1`: RELEASE only when every rule passes on the reviewed data."""
    failing = [result for result in results if result.outcome in {"FAIL", "REVIEW"}]
    codes = [result.reason_code for result in failing if result.reason_code]
    checks = check_measurements(data.measurements, context.specs)
    measurements: list[dict[str, object]] = [
        {
            "characteristic": check.characteristic,
            "value": str(check.value),
            "comparator": check.comparator,
            "unit": check.unit,
            "specification": check.spec.characteristic if check.spec else None,
            "lower_limit": _limit(check.spec.lower if check.spec else None),
            "upper_limit": _limit(check.spec.upper if check.spec else None),
            "specification_unit": check.spec.unit if check.spec else None,
            "within_spec": check.within_spec,
            "stated_result": check.stated_result,
        }
        for check in checks
    ]
    spec_codes = [code for code in codes if code in SPEC_FAILURE_CODES]
    nonconforming = [
        item
        for item, check in zip(measurements, checks, strict=True)
        if check.within_spec is False or (check.spec is not None and not check.unit_matches)
    ]
    receipt = context.receipt
    decision: dict[str, object] = {
        "schema_version": LOT_DECISION_SCHEMA,
        "event_key": event_key,
        "decision": "RELEASE" if not failing else "HOLD",
        "reason_codes": codes,
        "supplier_name": data.supplier_name,
        "certificate_number": data.certificate_number,
        "certificate_type": data.certificate_type,
        "issue_date": data.issue_date.isoformat() if data.issue_date else None,
        "po_number": context.po_line.po_number if context.po_line else data.po_number,
        "part_number": data.part_number,
        "part_revision": data.part_revision,
        "specification_revision": context.spec_revision,
        "lot_number": data.lot_number,
        "quantity": str(data.quantity) if data.quantity is not None else None,
        "quantity_unit": data.quantity_unit,
        "receipt_number": receipt.receipt_number if receipt else None,
        "received_date": receipt.received_date.isoformat() if receipt else None,
        "expiry_date": data.expiry_date.isoformat() if data.expiry_date else None,
        "measurements": measurements,
        "nonconformance": {
            "required": True,
            "reason_codes": spec_codes,
            "characteristics": nonconforming,
            "summary": _nonconformance_summary(data, nonconforming, spec_codes),
        }
        if spec_codes
        else None,
    }
    return decision


def _limit(value: Decimal | None) -> str | None:
    """Limits print the same whether they came from a CSV file or a NUMERIC column."""
    return None if value is None else format(value.normalize(), "f")


def _nonconformance_summary(
    data: CertificateCandidateData, items: list[dict[str, object]], codes: list[str]
) -> str:
    parts = [
        f"{item['characteristic']} {item['value']} {item['unit']}"
        + (
            f" (limits {item['lower_limit'] or '-'} to {item['upper_limit'] or '-'} "
            f"{item['specification_unit']})"
        )
        for item in items
    ]
    subject = f"Lot {data.lot_number or 'unknown'} of {data.part_number or 'unknown part'}"
    detail = (
        "; ".join(parts) if parts else ", ".join(code.replace("_", " ").lower() for code in codes)
    )
    return f"{subject}: {detail}"[:1000]


async def _candidate_data(
    session: AsyncSession, tenant_id: UUID, candidate: ExtractionCandidate
) -> CertificateCandidateData:
    confidences = dict(
        (
            await session.execute(
                select(
                    ExtractionFieldEvidence.field_name, ExtractionFieldEvidence.confidence
                ).where(
                    ExtractionFieldEvidence.tenant_id == tenant_id,
                    ExtractionFieldEvidence.candidate_id == candidate.id,
                )
            )
        )
        .tuples()
        .all()
    )
    return safe_certificate_data(candidate.candidate_data).model_copy(
        update={"field_confidence": confidences}
    )


def _add_results(
    session: AsyncSession, tenant_id: UUID, validation_id: UUID, results: list[RuleResult]
) -> None:
    for result in results:
        session.add(
            ValidationResult(
                id=stable_id("validation-result", f"{validation_id}:{result.rule_id}"),
                tenant_id=tenant_id,
                validation_run_id=validation_id,
                rule_id=result.rule_id,
                rule_version=CERTIFICATE_RULESET_VERSION,
                outcome=result.outcome,
                reason_code=result.reason_code,
                sanitized_details={},
            )
        )


def _passed(results: Mapping[str, str], *rule_ids: str) -> Decimal | None:
    outcomes = [
        results[rule_id]
        for rule_id in rule_ids
        if results.get(rule_id) not in (None, "NOT_APPLICABLE")
    ]
    if not outcomes:
        return None
    return Decimal("1") if all(outcome == "PASS" for outcome in outcomes) else Decimal("0")


async def _upsert_certificate_key(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    document_id: UUID,
    graph_run_id: UUID,
    data: CertificateCandidateData,
) -> None:
    keys = certificate_keys(data)
    if keys is None:
        return
    key = await session.scalar(
        select(CertificateIntakeKey)
        .where(
            CertificateIntakeKey.tenant_id == tenant_id,
            CertificateIntakeKey.document_id == document_id,
        )
        .with_for_update()
    )
    values = {
        "graph_run_id": graph_run_id,
        "supplier_key": keys.supplier_key,
        "certificate_key": keys.certificate_key,
        "po_key": keys.po_key,
        "part_key": keys.part_key,
        "lot_key": keys.lot_key,
        "status": ClaimKeyStatus.ACTIVE,
    }
    if key is None:
        session.add(
            CertificateIntakeKey(
                id=stable_id("certificate-intake-key", f"{tenant_id}:{document_id}"),
                tenant_id=tenant_id,
                document_id=document_id,
                **values,
            )
        )
    else:
        for name, value in values.items():
            setattr(key, name, value)


CERTIFICATES_PACK = DomainPack(
    agent=CERTIFICATE_AGENT_SPEC,
    build_effects=build_certificate_effects,
    workflow=CertificateWorkflow(),
)
