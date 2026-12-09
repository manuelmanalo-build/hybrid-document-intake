"""Supplier-certificate extractors and page segmenters (ADR 0011)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal, Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from intake_orchestrator.agent.certificate_contracts import (
    CertificatePacketSegmentation,
    CertificatePageLabels,
    SupplierCertificateCandidate,
    page_labels_schema,
)
from intake_orchestrator.agent.extraction import (
    BoundedExtractionContent,
    _human_content,  # pyright: ignore[reportPrivateUsage]
    _normalized_candidate,  # pyright: ignore[reportPrivateUsage]
)
from intake_orchestrator.agent.prompts import (
    CERTIFICATE_EXTRACTION_SYSTEM_PROMPT,
    CERTIFICATE_SEGMENTATION_SYSTEM_PROMPT,
)

CERTIFICATE_EXTRACTION_SCHEMA_VERSION = "supplier-certificate-v1"


class StructuredCertificateExtractor(Protocol):
    async def extract(
        self, *, strategy: Literal["TEXT", "VISUAL"], bounded_content: BoundedExtractionContent
    ) -> SupplierCertificateCandidate: ...


class StructuredCertificateSegmenter(Protocol):
    async def segment(
        self, *, page_count: int, bounded_content: BoundedExtractionContent
    ) -> CertificatePacketSegmentation: ...


class StubStructuredCertificateExtractor:
    """Deterministic certificate double for the ordinary suite; values mirror fixture C01."""

    def __init__(self, *, model: str, prompt_version: str) -> None:
        self._model = model
        self._prompt_version = prompt_version

    async def extract(
        self, *, strategy: Literal["TEXT", "VISUAL"], bounded_content: BoundedExtractionContent
    ) -> SupplierCertificateCandidate:
        del bounded_content
        values: dict[str, object] = {
            "supplier_name": "Calder Polymers Inc.",
            "certificate_number": "CP-C-26-1187",
            "certificate_type": "COA",
            "issue_date": date(2026, 11, 5),
            "po_number": "PO-48001",
            "part_number": "RC-1042",
            "part_revision": "C",
            "lot_number": "CP-2611-07",
            "quantity": Decimal("5000"),
            "quantity_unit": "KG",
            "manufacture_date": date(2026, 11, 3),
            "expiry_date": date(2027, 11, 3),
            "signatory": "Dana Whitfield, QA Manager",
            "deviation_requested_in_correspondence": False,
        }
        payload: dict[str, object] = {
            name: {
                "value": value,
                "confidence": Decimal("0.95"),
                "source_page": 1,
                "evidence_excerpt": f"Bounded evidence for {name}",
                "extraction_strategy": strategy,
                "provider": "stub",
                "model": self._model,
                "schema_version": CERTIFICATE_EXTRACTION_SCHEMA_VERSION,
                "prompt_version": self._prompt_version,
            }
            for name, value in values.items()
        }
        payload["measurements"] = [
            _measurement("Melt Flow Index (275 °C/5 kg)", "34.2", "g/10 min", "ISO 1133"),
            _measurement("Moisture", "0.11", "%", "ISO 15512"),
            _measurement("Tensile Strength", "81", "MPa", "ISO 527-2"),
        ]
        return SupplierCertificateCandidate.model_validate(payload)


class StubStructuredCertificateSegmenter:
    """Labels page 1 as the certificate and every later page as a test report."""

    async def segment(
        self, *, page_count: int, bounded_content: BoundedExtractionContent
    ) -> CertificatePacketSegmentation:
        del bounded_content
        return CertificatePacketSegmentation.model_validate(
            {
                "segments": [
                    {
                        "page_number": page,
                        "label": "CERTIFICATE" if page == 1 else "TEST_REPORT",
                        "confidence": Decimal("0.95"),
                    }
                    for page in range(1, page_count + 1)
                ]
            }
        )


class LangChainStructuredCertificateExtractor:
    def __init__(
        self, *, model: BaseChatModel, provider: str, model_name: str, prompt_version: str
    ) -> None:
        self._runnable = model.with_structured_output(SupplierCertificateCandidate)
        self._provider = provider
        self._model_name = model_name
        self._prompt_version = prompt_version

    async def extract(
        self, *, strategy: Literal["TEXT", "VISUAL"], bounded_content: BoundedExtractionContent
    ) -> SupplierCertificateCandidate:
        raw = await self._runnable.ainvoke(
            [
                SystemMessage(content=CERTIFICATE_EXTRACTION_SYSTEM_PROMPT),
                HumanMessage(content=_human_content(strategy, bounded_content)),
            ]
        )
        return _normalized_candidate(
            SupplierCertificateCandidate,
            raw,
            strategy=strategy,
            provider=self._provider,
            model_name=self._model_name,
            schema_version=CERTIFICATE_EXTRACTION_SCHEMA_VERSION,
            prompt_version=self._prompt_version,
        )


class LangChainStructuredCertificateSegmenter:
    def __init__(self, *, model: BaseChatModel) -> None:
        self._model = model

    async def segment(
        self, *, page_count: int, bounded_content: BoundedExtractionContent
    ) -> CertificatePacketSegmentation:
        schema = page_labels_schema(page_count)
        raw = await self._model.with_structured_output(schema).ainvoke(
            [
                SystemMessage(content=CERTIFICATE_SEGMENTATION_SYSTEM_PROMPT),
                HumanMessage(
                    content=_human_content(
                        "VISUAL",
                        bounded_content,
                        preamble=f"The packet has exactly {page_count} pages.",
                    )
                ),
            ]
        )
        # Validated without the length bounds so a wrong count gets a plain message.
        labels = CertificatePageLabels.model_validate(raw)
        if len(labels.pages) != page_count:
            raise ValueError(
                f"Segmentation returned {len(labels.pages)} labels for {page_count} pages"
            )
        return labels.segmentation()


def _measurement(characteristic: str, value: str, unit: str, method: str) -> dict[str, object]:
    return {
        "characteristic": characteristic,
        "value": Decimal(value),
        "comparator": "EQ",
        "unit": unit,
        "method": method,
        "stated_result": "PASS",
        "confidence": Decimal("0.93"),
        "source_page": 1,
        "evidence_excerpt": f"{characteristic} {value} {unit} PASS",
    }
