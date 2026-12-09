import asyncio
from decimal import Decimal
from typing import Any, cast

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableLambda
from pydantic import ValidationError

from intake_orchestrator.agent.certificate_contracts import (
    CertificatePageLabels,
    page_labels_schema,
)
from intake_orchestrator.agent.certificate_extraction import (
    LangChainStructuredCertificateSegmenter,
)
from intake_orchestrator.agent.extraction import BoundedExtractionContent

CONTENT = BoundedExtractionContent(text="[page 1]\ncertificate\n[page 2]\npacking list")


def _labels(*labels: str) -> dict[str, Any]:
    return {"pages": [{"label": label, "confidence": Decimal("0.9")} for label in labels]}


class FakeStructuredModel:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.schemas: list[object] = []

    def with_structured_output(self, schema: object) -> RunnableLambda[object, dict[str, Any]]:
        self.schemas.append(schema)
        return RunnableLambda(lambda _messages: self.payload)


def _segment(model: FakeStructuredModel, page_count: int):  # noqa: ANN202
    segmenter = LangChainStructuredCertificateSegmenter(model=cast(BaseChatModel, model))
    return asyncio.run(segmenter.segment(page_count=page_count, bounded_content=CONTENT))


def test_the_schema_asks_for_exactly_one_label_per_page() -> None:
    schema = page_labels_schema(3)
    pages = schema.model_json_schema()["properties"]["pages"]

    assert pages["minItems"] == pages["maxItems"] == 3
    with pytest.raises(ValidationError):
        schema.model_validate(_labels("CERTIFICATE", "OTHER"))


def test_the_platform_numbers_the_pages_in_order() -> None:
    model = FakeStructuredModel(_labels("CERTIFICATE", "PACKING_LIST"))

    segmentation = _segment(model, 2)

    assert [(s.page_number, s.label) for s in segmentation.segments] == [
        (1, "CERTIFICATE"),
        (2, "PACKING_LIST"),
    ]
    schema = cast(type[CertificatePageLabels], model.schemas[0])
    assert schema.model_json_schema()["properties"]["pages"]["maxItems"] == 2


def test_a_wrong_label_count_fails_with_a_plain_message() -> None:
    model = FakeStructuredModel(_labels("CERTIFICATE"))

    with pytest.raises(ValueError, match="returned 1 labels for 2 pages"):
        _segment(model, 2)
