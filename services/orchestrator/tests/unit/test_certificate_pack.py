import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from evaluation.certificates_truth import (
    SeenCertificates,
    load_certificate_truth,
    load_reference,
    offline_context,
)
from pydantic import BaseModel

from intake_orchestrator.agent.backend import InMemoryAgentBackend
from intake_orchestrator.agent.certificate_contracts import SegmentCertificatePacketInput
from intake_orchestrator.agent.certificate_extraction import (
    StubStructuredCertificateExtractor,
    StubStructuredCertificateSegmenter,
)
from intake_orchestrator.agent.claim_contracts import ExtractClaimInput
from intake_orchestrator.agent.extraction import BoundedExtractionContent
from intake_orchestrator.agent.graph import compile_agent_subgraph, run_agent
from intake_orchestrator.agent.models import StubChatModel
from intake_orchestrator.agent.pdf_content import read_bounded_pdf_content
from intake_orchestrator.agent.policy import AgentLimits
from intake_orchestrator.certificate_validation import validate_certificate_rules
from intake_orchestrator.packs.base import ToolEffectContext
from intake_orchestrator.packs.certificates import CertificateAgentEffects, lot_decision

ROOT = Path("test-data/certificates")
C03 = ROOT / "packets" / "C03_certificate.pdf"


class FakeSession:
    def __init__(self) -> None:
        self.added: list[object] = []

    def add(self, item: object) -> None:
        self.added.append(item)


class FakeServices:
    provider = "anthropic"
    graph_run_id = uuid4()

    def __init__(self) -> None:
        self.persisted: list[BaseModel] = []

    async def stored_document_path(
        self, session: object, *, tenant_id: UUID, document_id: UUID
    ) -> Path:
        del session, tenant_id, document_id
        return C03

    async def bounded_document_content(
        self, session: object, *, tenant_id: UUID, document_id: UUID, include_images: bool
    ) -> BoundedExtractionContent:
        del session, tenant_id, document_id
        return read_bounded_pdf_content(C03, include_images=include_images)

    async def persist_candidate(
        self, session: object, *, candidate: BaseModel, **_: object
    ) -> None:
        del session
        self.persisted.append(candidate)


def _effects() -> CertificateAgentEffects:
    return CertificateAgentEffects(
        extractor=StubStructuredCertificateExtractor(model="m", prompt_version="p"),
        segmenter=StubStructuredCertificateSegmenter(),
    )


def _context(session: FakeSession) -> ToolEffectContext:
    return ToolEffectContext(session, uuid4(), uuid4(), uuid4(), "op-key")  # type: ignore[arg-type]


def test_segmentation_labels_every_page_and_extraction_persists_the_readings() -> None:
    session, services = FakeSession(), FakeServices()
    effects = _effects()

    segmented = asyncio.run(
        effects.execute(
            services,  # type: ignore[arg-type]
            _context(session),
            "segment_certificate_packet",
            SegmentCertificatePacketInput.model_validate(
                {
                    "tenant_id": uuid4(),
                    "document_id": uuid4(),
                    "agent_run_id": uuid4(),
                    "inspection_completed": True,
                }
            ),
        )
    )
    extracted = asyncio.run(
        effects.execute(
            services,  # type: ignore[arg-type]
            _context(session),
            "extract_certificate_from_text",
            ExtractClaimInput.model_validate(
                {
                    "tenant_id": uuid4(),
                    "document_id": uuid4(),
                    "agent_run_id": uuid4(),
                    "attempt_number": 1,
                }
            ),
        )
    )

    assert segmented["labels"] == ["CERTIFICATE", "TEST_REPORT"]
    assert len(session.added) == 2
    assert extracted["reason_codes"] == []
    assert len(services.persisted) == 1


@pytest.mark.asyncio
async def test_the_agent_segments_extracts_and_validates_a_certificate() -> None:
    backend = InMemoryAgentBackend(document_type="SUPPLIER_CERTIFICATE")
    graph = compile_agent_subgraph(
        model=StubChatModel(model_name="unit-stub", decision_plan=[]),
        backend=backend,
        limits=AgentLimits(),
        model_timeout_seconds=2,
        tool_timeout_seconds=2,
        total_timeout_seconds=30,
    )
    outcome = await run_agent(
        graph,
        graph_run_id=uuid4(),
        tenant_id=uuid4(),
        document_id=uuid4(),
        correlation_id="certificate-unit",
        agent_run_id=uuid4(),
    )

    assert outcome["incomplete"] is False
    assert [name for name, _ in backend.calls] == [
        "inspect_document",
        "classify_document",
        "segment_certificate_packet",
        "extract_certificate_from_text",
        "validate_candidate",
        "submit_recommendation",
    ]


def _decision(certificate_id: str) -> dict[str, object]:
    reference = load_reference(ROOT)
    truth = next(
        t
        for t in load_certificate_truth(ROOT / "ground_truth.csv")
        if t.certificate_id == certificate_id
    )
    data = truth.candidate_data()
    context = offline_context(
        data,
        reference=reference,
        seen=SeenCertificates(),
        segment_labels=list(truth.segment_labels),
        business_date=date(2026, 11, 24),
    )
    return lot_decision(data, context, validate_certificate_rules(data, context), event_key="k")


def test_a_conforming_lot_is_released_with_every_reading_beside_its_limits() -> None:
    decision = _decision("C01")

    assert decision["decision"] == "RELEASE"
    assert decision["nonconformance"] is None
    assert decision["receipt_number"] == "GR-77001"
    moisture = next(
        item
        for item in decision["measurements"]  # type: ignore[union-attr]
        if item["characteristic"] == "Moisture"  # type: ignore[index]
    )
    assert moisture == {
        "characteristic": "Moisture",
        "value": "0.11",
        "comparator": "EQ",
        "unit": "%",
        "specification": "Moisture content",
        "lower_limit": None,
        "upper_limit": "0.20",
        "specification_unit": "%",
        "within_spec": True,
        "stated_result": "PASS",
    }


def test_approving_an_out_of_spec_certificate_holds_the_lot_with_a_nonconformance() -> None:
    decision = _decision("C04")
    nonconformance = decision["nonconformance"]

    assert decision["decision"] == "HOLD"
    assert decision["reason_codes"] == ["OUT_OF_SPEC", "STATED_RESULT_CONFLICT"]
    assert isinstance(nonconformance, dict)
    assert [item["characteristic"] for item in nonconformance["characteristics"]] == ["Moisture"]
    assert "Moisture 0.27 %" in str(nonconformance["summary"])


def test_a_purchasing_problem_holds_the_lot_without_a_nonconformance() -> None:
    decision = _decision("C12")

    assert decision["decision"] == "HOLD"
    assert decision["reason_codes"] == ["NO_MATCHING_RECEIPT"]
    assert decision["nonconformance"] is None
    assert Decimal(str(decision["quantity"])) == Decimal("5000")
