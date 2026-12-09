"""Live, opt-in supplier-certificate diagnostic (ADR 0011).

Runs the production certificate segmenter and extractor over `test-data/certificates`, then
applies the real SC rules and certificate-routing-v1 to what was extracted, using the reference CSVs
offline. It reports page-label accuracy, header-field accuracy, measurement precision and recall,
queue agreement with ground truth, and two hard gates: zero false READY_TO_RELEASE assignments, and
every certificate with a value out of specification routed to QUALITY_REVIEW.

Diagnostic only, with the same cost-approval gate and stub labeling as the other live runners. It
prints one progress line per certificate to standard error while it runs.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Literal, TextIO, cast

from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader

from evaluation.certificates_truth import (
    SCORED_FIELDS,
    CertificateTruth,
    ExpectedMeasurement,
    SeenCertificates,
    load_certificate_truth,
    load_reference,
    offline_context,
)
from evaluation.live_extraction import (
    CaseResult,
    FieldResult,
    LiveExtractionReport,
    Strategy,
    build_report,
    normalize_value,
    require_cost_approval,
)
from intake_api.domain.certificate_keys import (
    characteristic_key,
    compact_key,
    po_key,
    revision_key,
    supplier_key,
    unit_key,
)
from intake_api.infrastructure.config import Settings
from intake_orchestrator.agent.certificate_contracts import (
    CertificateSegmentLabel,
    SupplierCertificateCandidate,
)
from intake_orchestrator.agent.certificate_extraction import (
    CERTIFICATE_EXTRACTION_SCHEMA_VERSION,
    LangChainStructuredCertificateExtractor,
    LangChainStructuredCertificateSegmenter,
    StructuredCertificateExtractor,
    StructuredCertificateSegmenter,
    StubStructuredCertificateExtractor,
    StubStructuredCertificateSegmenter,
)
from intake_orchestrator.agent.extraction import candidate_business_data
from intake_orchestrator.agent.models import create_chat_model
from intake_orchestrator.agent.pdf_content import read_bounded_pdf_content
from intake_orchestrator.agent.prompts import CERTIFICATE_PROMPT_VERSION
from intake_orchestrator.certificate_validation import (
    MeasurementData,
    SpecFacts,
    check_measurements,
    route_certificate,
    safe_certificate_data,
    validate_certificate_rules,
)

READY = "READY_TO_RELEASE"
QUALITY = "QUALITY_REVIEW"
# How each scored field is compared: by the same keys the rules use, so formatting is not an error.
FIELD_KEYS: dict[str, Callable[[str], str]] = {
    "supplier_name": supplier_key,
    "certificate_number": compact_key,
    "po_number": po_key,
    "part_number": compact_key,
    "part_revision": revision_key,
    "lot_number": compact_key,
    "quantity_unit": compact_key,
}


class ReadingCheck(BaseModel):
    """One reading as the model returned it, beside what the rules made of it."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    characteristic: str
    value: str
    comparator: str
    unit: str
    stated_result: str | None
    specification: str | None
    limits: str | None
    unit_matches: bool
    within_spec: bool | None


class CertificateCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    certificate_id: str
    status: Literal["SCORED", "ERROR"]
    error_code: str | None = None
    error_message: str | None = None
    expected_segments: list[CertificateSegmentLabel]
    observed_segments: list[CertificateSegmentLabel]
    expected_measurements: int
    observed_measurements: int
    matched_measurements: int
    out_of_spec: bool
    expected_queue: str
    observed_queue: str | None
    observed_flags: list[str]
    failing_rules: list[str] = []
    signed: bool | None = None
    readings: list[ReadingCheck] = []


class LiveCertificatesReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    extraction: LiveExtractionReport
    segment_page_accuracy: Decimal
    measurement_precision: Decimal
    measurement_recall: Decimal
    queue_accuracy: Decimal
    false_release_count: int
    out_of_spec_misrouted_count: int
    queue_confusion: dict[str, dict[str, int]]
    scanned_field_accuracy: Decimal
    digital_field_accuracy: Decimal
    certificates: list[CertificateCaseResult]


def score_certificate(
    candidate: SupplierCertificateCandidate, truth: CertificateTruth
) -> list[FieldResult]:
    results: list[FieldResult] = []
    for name in SCORED_FIELDS:
        expected_value = truth.expected_fields.get(name)
        observed_value = getattr(candidate, name).value
        if name == "signatory":
            # Whether the certificate is signed matters to the rules; the exact wording does not.
            expected_value, observed_value = bool(expected_value), bool(observed_value)
        key = FIELD_KEYS.get(name)
        expected_text = (
            key(str(expected_value)) if key and expected_value else normalize_value(expected_value)
        )
        observed_text = (
            key(str(observed_value)) if key and observed_value else normalize_value(observed_value)
        )
        results.append(
            FieldResult(
                field=name,
                expected=expected_text,
                observed=observed_text,
                match=expected_text == observed_text,
            )
        )
    return results


def _measurement_key(characteristic: str, value: Decimal, unit: str) -> tuple[str, str, str]:
    return (characteristic_key(characteristic), format(value.normalize(), "f"), unit_key(unit))


def matched_measurements(
    expected: list[ExpectedMeasurement], candidate: SupplierCertificateCandidate
) -> int:
    remaining = [
        _measurement_key(m.characteristic, m.value, m.unit) for m in candidate.measurements
    ]
    matched = 0
    for item in expected:
        key = _measurement_key(item.characteristic, item.value, item.unit)
        if key in remaining:
            remaining.remove(key)
            matched += 1
    return matched


async def run_live_certificates(
    truths: list[CertificateTruth],
    *,
    root: Path,
    extractor: StructuredCertificateExtractor,
    segmenter: StructuredCertificateSegmenter,
    strategy: Strategy,
    provider: str,
    model: str,
    timeout_seconds: float,
    clock: Callable[[], float] = time.perf_counter,
    progress: TextIO | None = None,
) -> LiveCertificatesReport:
    if not truths:
        raise ValueError("At least one certificate truth row is required")
    reference = load_reference(root)
    seen = SeenCertificates()
    cases: list[CaseResult] = []
    certificates: list[CertificateCaseResult] = []
    ordered = sorted(
        truths, key=lambda item: (str(item.expected_fields["issue_date"]), item.certificate_id)
    )
    for position, truth in enumerate(ordered, start=1):
        started = clock()
        path = root / "packets" / truth.packet_file
        out_of_spec = "OUT_OF_SPEC" in truth.flags
        try:
            with path.open("rb") as stream:
                page_count = len(PdfReader(stream, strict=True).pages)
            async with asyncio.timeout(timeout_seconds):
                segmentation = await segmenter.segment(
                    page_count=page_count,
                    bounded_content=read_bounded_pdf_content(path, include_images=True),
                )
            async with asyncio.timeout(timeout_seconds):
                candidate = await extractor.extract(
                    strategy=strategy,
                    bounded_content=read_bounded_pdf_content(
                        path, include_images=strategy == "VISUAL"
                    ),
                )
        # Recorded by type and counted; see evaluation.live_extraction.run_fixture_cases.
        except Exception as error:
            elapsed = clock() - started
            cases.append(
                CaseResult(
                    case_id=truth.certificate_id,
                    fixture=truth.packet_file,
                    status="ERROR",
                    error_code=type(error).__name__,
                    latency_ms=int(elapsed * 1000),
                    fields=[],
                )
            )
            certificates.append(
                _error_case(truth, type(error).__name__, _message(error), out_of_spec)
            )
            _progress(
                progress,
                position,
                len(ordered),
                truth,
                elapsed,
                None,
                f"{type(error).__name__}: {_message(error)[:80]}",
            )
            continue
        elapsed = clock() - started
        cases.append(
            CaseResult(
                case_id=truth.certificate_id,
                fixture=truth.packet_file,
                status="SCORED",
                latency_ms=int(elapsed * 1000),
                fields=score_certificate(candidate, truth),
            )
        )
        labels: list[CertificateSegmentLabel] = [s.label for s in segmentation.segments]
        data = safe_certificate_data(candidate_business_data(candidate))
        context = offline_context(data, reference=reference, seen=seen, segment_labels=list(labels))
        results = validate_certificate_rules(data, context)
        route = route_certificate(results)
        seen.add(data)
        certificates.append(
            CertificateCaseResult(
                certificate_id=truth.certificate_id,
                status="SCORED",
                expected_segments=truth.segment_labels,
                observed_segments=labels,
                expected_measurements=len(truth.measurements),
                observed_measurements=len(candidate.measurements),
                matched_measurements=matched_measurements(truth.measurements, candidate),
                out_of_spec=out_of_spec,
                expected_queue=truth.expected_queue,
                observed_queue=route.queue,
                observed_flags=route.flags,
                failing_rules=[
                    result.rule_id for result in results if result.outcome in {"FAIL", "REVIEW"}
                ],
                signed=bool(data.signatory),
                readings=_reading_checks(data.measurements, context.specs),
            )
        )
        _progress(progress, position, len(ordered), truth, elapsed, route.queue, None)
    return _report(cases, certificates, truths, strategy=strategy, provider=provider, model=model)


def _progress(
    stream: TextIO | None,
    position: int,
    total: int,
    truth: CertificateTruth,
    elapsed: float,
    queue: str | None,
    error: str | None,
) -> None:
    if stream is None:
        return
    if error is not None:
        outcome = f"ERROR {error} (expected {truth.expected_queue})"
    elif queue == truth.expected_queue:
        outcome = queue
    else:
        outcome = f"{queue} (expected {truth.expected_queue})"
    stream.write(f"[{position:>2}/{total}] {truth.certificate_id}  {elapsed:6.1f}s  {outcome}\n")
    stream.flush()


def _message(error: Exception) -> str:
    """The first line of the error, bounded; provider errors carry no credentials."""
    lines = str(error).strip().splitlines()
    return (lines[0] if lines else type(error).__name__)[:300]


def _decimal(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _limits(spec: SpecFacts) -> str:
    low = "-" if spec.lower is None else _decimal(spec.lower)
    high = "-" if spec.upper is None else _decimal(spec.upper)
    return f"{low} to {high} {spec.unit}"


def _reading_checks(
    measurements: list[MeasurementData], specs: tuple[SpecFacts, ...]
) -> list[ReadingCheck]:
    """Every reading the model returned, beside the spec it matched and the computed result."""
    return [
        ReadingCheck(
            characteristic=check.characteristic,
            value=_decimal(check.value),
            comparator=check.comparator,
            unit=check.unit,
            stated_result=check.stated_result,
            specification=check.spec.characteristic if check.spec else None,
            limits=_limits(check.spec) if check.spec else None,
            unit_matches=check.unit_matches,
            within_spec=check.within_spec,
        )
        for check in check_measurements(measurements, specs)
    ]


def _error_case(
    truth: CertificateTruth, error_code: str, error_message: str, out_of_spec: bool
) -> CertificateCaseResult:
    return CertificateCaseResult(
        certificate_id=truth.certificate_id,
        status="ERROR",
        error_code=error_code,
        error_message=error_message,
        expected_segments=truth.segment_labels,
        observed_segments=[],
        expected_measurements=len(truth.measurements),
        observed_measurements=0,
        matched_measurements=0,
        out_of_spec=out_of_spec,
        expected_queue=truth.expected_queue,
        observed_queue=None,
        observed_flags=[],
    )


def _report(
    cases: list[CaseResult],
    certificates: list[CertificateCaseResult],
    truths: list[CertificateTruth],
    *,
    strategy: Strategy,
    provider: str,
    model: str,
) -> LiveCertificatesReport:
    scanned = {truth.certificate_id for truth in truths if truth.scanned}
    pages = sum(len(item.expected_segments) for item in certificates)
    correct_pages = sum(
        expected == observed
        for item in certificates
        for expected, observed in zip(item.expected_segments, item.observed_segments, strict=False)
    )
    confusion: dict[str, dict[str, int]] = {}
    for item in certificates:
        row = confusion.setdefault(item.expected_queue, {})
        observed = item.observed_queue or "ERROR"
        row[observed] = row.get(observed, 0) + 1
    return LiveCertificatesReport(
        extraction=build_report(
            cases,
            strategy=strategy,
            provider=provider,
            model=model,
            prompt_version=CERTIFICATE_PROMPT_VERSION,
            schema_version=CERTIFICATE_EXTRACTION_SCHEMA_VERSION,
        ),
        segment_page_accuracy=_ratio(correct_pages, pages),
        measurement_precision=_ratio(
            sum(item.matched_measurements for item in certificates),
            sum(item.observed_measurements for item in certificates),
        ),
        measurement_recall=_ratio(
            sum(item.matched_measurements for item in certificates),
            sum(item.expected_measurements for item in certificates),
        ),
        queue_accuracy=_ratio(
            sum(item.observed_queue == item.expected_queue for item in certificates),
            len(certificates),
        ),
        false_release_count=sum(
            item.observed_queue == READY and item.expected_queue != READY for item in certificates
        ),
        out_of_spec_misrouted_count=sum(
            item.out_of_spec and item.observed_queue not in (QUALITY, None) for item in certificates
        ),
        queue_confusion=confusion,
        scanned_field_accuracy=_field_ratio(cases, scanned, scanned=True),
        digital_field_accuracy=_field_ratio(cases, scanned, scanned=False),
        certificates=certificates,
    )


def build_certificate_components(
    settings: Settings,
) -> tuple[StructuredCertificateExtractor, StructuredCertificateSegmenter]:
    if settings.agent_provider == "stub":
        return (
            StubStructuredCertificateExtractor(
                model=settings.agent_model, prompt_version=CERTIFICATE_PROMPT_VERSION
            ),
            StubStructuredCertificateSegmenter(),
        )
    model = create_chat_model(settings)
    return (
        LangChainStructuredCertificateExtractor(
            model=model,
            provider=settings.agent_provider,
            model_name=settings.agent_model,
            prompt_version=CERTIFICATE_PROMPT_VERSION,
        ),
        LangChainStructuredCertificateSegmenter(model=model),
    )


def main() -> None:
    settings = Settings()
    environ = dict(os.environ)
    require_cost_approval(settings, environ)
    strategy = cast(Strategy, environ.get("EVALUATION_LIVE_STRATEGY", "VISUAL").upper())
    if strategy not in ("TEXT", "VISUAL"):
        raise ValueError("EVALUATION_LIVE_STRATEGY must be TEXT or VISUAL")
    root = Path(environ.get("EVALUATION_CERTIFICATES_ROOT", "test-data/certificates"))
    extractor, segmenter = build_certificate_components(settings)
    report = asyncio.run(
        run_live_certificates(
            load_certificate_truth(root / "ground_truth.csv"),
            root=root,
            extractor=extractor,
            segmenter=segmenter,
            strategy=strategy,
            provider=settings.agent_provider,
            model=settings.agent_model,
            timeout_seconds=float(settings.agent_model_timeout_seconds),
            progress=sys.stderr,
        )
    )
    output = Path(environ.get("EVALUATION_LIVE_REPORT", "evaluation-live-certificates-report.json"))
    output.write_text(f"{report.model_dump_json(indent=2)}\n")
    summary = report.model_dump_json(
        indent=2, exclude={"certificates": True, "extraction": {"cases"}}
    )
    sys.stdout.write(f"{summary}\nFull report: {output}\n")
    if (
        report.extraction.error_count
        or report.false_release_count
        or report.out_of_spec_misrouted_count
    ):
        raise SystemExit(1)


def _field_ratio(cases: list[CaseResult], scanned_ids: set[str], *, scanned: bool) -> Decimal:
    matches = [
        field.match
        for case in cases
        if case.status == "SCORED" and (case.case_id in scanned_ids) == scanned
        for field in case.fields
    ]
    return _ratio(sum(matches), len(matches))


def _ratio(numerator: int, denominator: int) -> Decimal:
    if denominator == 0:
        return Decimal("0.0000")
    return (Decimal(numerator) / Decimal(denominator)).quantize(Decimal("0.0001"))


if __name__ == "__main__":
    main()
