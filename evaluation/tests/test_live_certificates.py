import asyncio
import io
from decimal import Decimal
from pathlib import Path
from typing import Literal

from evaluation.certificates_truth import CertificateTruth, load_certificate_truth
from evaluation.live_certificates_extraction import run_live_certificates

from intake_orchestrator.agent.certificate_contracts import (
    CertificatePacketSegmentation,
    SupplierCertificateCandidate,
)
from intake_orchestrator.agent.extraction import BoundedExtractionContent

ROOT = Path("test-data/certificates")


def _ordered() -> list[CertificateTruth]:
    return sorted(
        load_certificate_truth(ROOT / "ground_truth.csv"),
        key=lambda t: (str(t.expected_fields["issue_date"]), t.certificate_id),
    )


def _field(value: object) -> dict[str, object]:
    return {
        "value": value,
        "confidence": Decimal("0.9"),
        "source_page": 1,
        "evidence_excerpt": "printed",
        "extraction_strategy": "TEXT",
        "provider": "stub",
        "model": "oracle",
        "schema_version": "supplier-certificate-v1",
        "prompt_version": "p",
    }


def _candidate(
    truth: CertificateTruth, *, misread: dict[str, str] | None = None
) -> SupplierCertificateCandidate:
    fields = {name: _field(value) for name, value in truth.expected_fields.items()}
    measurements = [
        {
            "characteristic": m.characteristic,
            "value": Decimal((misread or {}).get(m.characteristic, str(m.value))),
            "comparator": m.comparator,
            "unit": m.unit,
            "method": None,
            "stated_result": m.stated_result,
            "confidence": Decimal("0.9"),
            "source_page": 1,
            "evidence_excerpt": m.characteristic,
        }
        for m in truth.measurements
    ]
    return SupplierCertificateCandidate.model_validate({**fields, "measurements": measurements})


class OracleExtractor:
    """Returns each certificate exactly as printed, in the evaluation's processing order."""

    def __init__(self, misreads: dict[str, dict[str, str]] | None = None) -> None:
        self._queue = list(_ordered())
        self._misreads = misreads or {}

    async def extract(
        self, *, strategy: Literal["TEXT", "VISUAL"], bounded_content: BoundedExtractionContent
    ) -> SupplierCertificateCandidate:
        del strategy, bounded_content
        truth = self._queue.pop(0)
        return _candidate(truth, misread=self._misreads.get(truth.certificate_id))


class OracleSegmenter:
    def __init__(self) -> None:
        self._queue = list(_ordered())

    async def segment(
        self, *, page_count: int, bounded_content: BoundedExtractionContent
    ) -> CertificatePacketSegmentation:
        del bounded_content
        truth = self._queue.pop(0)
        assert page_count == len(truth.segment_labels)
        return CertificatePacketSegmentation.model_validate(
            {
                "segments": [
                    {"page_number": index, "label": label, "confidence": Decimal("0.9")}
                    for index, label in enumerate(truth.segment_labels, start=1)
                ]
            }
        )


def _run(extractor: OracleExtractor, progress: io.StringIO | None = None):  # noqa: ANN202
    return asyncio.run(
        run_live_certificates(
            load_certificate_truth(ROOT / "ground_truth.csv"),
            root=ROOT,
            extractor=extractor,
            segmenter=OracleSegmenter(),
            strategy="TEXT",
            provider="stub",
            model="oracle",
            timeout_seconds=5,
            progress=progress,
        )
    )


def test_perfect_readings_route_every_certificate_as_the_ground_truth_says() -> None:
    progress = io.StringIO()
    report = _run(OracleExtractor(), progress)

    assert report.extraction.measurement == "STUB_NOT_A_MEASUREMENT"
    assert report.extraction.field_accuracy == Decimal("1.0000")
    assert report.queue_accuracy == Decimal("1.0000")
    assert report.measurement_precision == report.measurement_recall == Decimal("1.0000")
    assert report.segment_page_accuracy == Decimal("1.0000")
    assert report.false_release_count == 0
    assert report.out_of_spec_misrouted_count == 0
    lines = progress.getvalue().splitlines()
    assert len(lines) == 20
    assert lines[0].startswith("[ 1/20] C08")
    assert lines[-1].endswith("RECEIVING_REVIEW")


def test_a_misread_value_that_hides_a_failure_trips_both_gates() -> None:
    # C19's hardness is 34 HRC against a 32 maximum; reading it as 24 would release bad bolts.
    report = _run(OracleExtractor({"C19": {"Hardness (Rockwell C)": "24"}}))

    c19 = next(item for item in report.certificates if item.certificate_id == "C19")
    assert c19.observed_queue == "READY_TO_RELEASE"
    assert report.false_release_count == 1
    assert report.out_of_spec_misrouted_count == 1
    assert report.measurement_recall < Decimal("1.0000")


def test_the_report_shows_each_reading_beside_its_limits_and_the_rules_it_tripped() -> None:
    report = _run(OracleExtractor({"C19": {"Hardness (Rockwell C)": "24"}}))

    c19 = next(item for item in report.certificates if item.certificate_id == "C19")
    hardness = next(r for r in c19.readings if r.characteristic == "Hardness (Rockwell C)")
    assert hardness.value == "24"
    assert hardness.limits is not None
    assert hardness.limits.endswith("HRC")
    assert hardness.within_spec is True
    assert c19.error_message is None
    c08 = next(item for item in report.certificates if item.certificate_id == "C08")
    assert c08.signed is True
    assert c08.failing_rules  # the shelf-life finding names its rule
    assert all(rule.startswith("SC-") for rule in c08.failing_rules)


class FailingSegmenter(OracleSegmenter):
    async def segment(
        self, *, page_count: int, bounded_content: BoundedExtractionContent
    ) -> CertificatePacketSegmentation:
        del bounded_content
        raise ValueError(f"Segmentation returned 1 labels for {page_count} pages\nsecond line")


def test_an_error_records_its_message_not_just_its_type() -> None:
    progress = io.StringIO()
    report = asyncio.run(
        run_live_certificates(
            load_certificate_truth(ROOT / "ground_truth.csv")[:1],
            root=ROOT,
            extractor=OracleExtractor(),
            segmenter=FailingSegmenter(),
            strategy="TEXT",
            provider="stub",
            model="oracle",
            timeout_seconds=5,
            progress=progress,
        )
    )

    case = report.certificates[0]
    assert case.status == "ERROR"
    assert case.error_code == "ValueError"
    assert case.error_message is not None
    assert case.error_message.startswith("Segmentation returned 1 labels for")
    assert "second line" not in case.error_message
    assert "ValueError: Segmentation returned" in progress.getvalue()
