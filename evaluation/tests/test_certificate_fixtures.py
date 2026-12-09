import csv
from collections import Counter
from pathlib import Path

from evaluation.certificates_truth import (
    SeenCertificates,
    load_certificate_truth,
    load_reference,
    offline_context,
)
from pypdf import PdfReader
from scripts.certificate_fixtures.data import CERTIFICATES, Certificate
from scripts.certificate_fixtures.expected import expect

from intake_orchestrator.agent.pdf_content import read_bounded_pdf_content
from intake_orchestrator.certificate_validation import (
    route_certificate,
    validate_certificate_rules,
)

ROOT = Path("test-data/certificates")


def _rows() -> list[dict[str, str]]:
    with (ROOT / "ground_truth.csv").open(newline="") as stream:
        return list(csv.DictReader(stream))


def test_ground_truth_covers_twenty_packets_with_matching_pages() -> None:
    truth = _rows()

    assert [row["certificate_id"] for row in truth] == [f"C{n:02d}" for n in range(1, 21)]
    for row in truth:
        reader = PdfReader(ROOT / "packets" / row["packet_file"], strict=True)
        assert len(reader.pages) == int(row["page_count"]) == len(row["segments"].split(";"))


def test_queue_mix_matches_the_scope() -> None:
    assert Counter(row["expected_queue"] for row in _rows()) == Counter(
        READY_TO_RELEASE=4,
        QUALITY_REVIEW=7,
        PURCHASING_REVIEW=3,
        NEEDS_SUPPLIER_INFO=3,
        ENGINEERING_REVIEW=1,
        DUPLICATE_REVIEW=1,
        RECEIVING_REVIEW=1,
    )


def test_ground_truth_matches_the_reference_rules() -> None:
    truth = {row["certificate_id"]: row for row in _rows()}
    seen: list[Certificate] = []
    for certificate in sorted(
        CERTIFICATES, key=lambda item: (item.issue_date, item.certificate_id)
    ):
        row = truth[certificate.certificate_id]
        expected = expect(certificate, row["segments"].split(";"), seen)
        seen.append(certificate)
        assert row["expected_queue"] == expected.queue, certificate.certificate_id
        assert row["flags"] == ";".join(expected.flags), certificate.certificate_id


def test_the_production_rules_reproduce_every_route_from_the_printed_values() -> None:
    reference = load_reference(ROOT)
    seen = SeenCertificates()
    truths = load_certificate_truth(ROOT / "ground_truth.csv")
    for truth in sorted(
        truths, key=lambda t: (str(t.expected_fields["issue_date"]), t.certificate_id)
    ):
        data = truth.candidate_data()
        context = offline_context(
            data, reference=reference, seen=seen, segment_labels=list(truth.segment_labels)
        )
        route = route_certificate(validate_certificate_rules(data, context))
        seen.add(data)
        assert route.queue == truth.expected_queue, truth.certificate_id
        assert sorted(route.flags) == sorted(truth.flags), truth.certificate_id


def test_digital_packets_carry_every_reading_in_their_text_layer() -> None:
    for truth in load_certificate_truth(ROOT / "ground_truth.csv"):
        content = read_bounded_pdf_content(
            ROOT / "packets" / truth.packet_file, include_images=True
        )
        if truth.scanned:
            assert content.image_data_urls, truth.certificate_id
            continue
        for measurement in truth.measurements:
            printed = (
                f"{measurement.value:,}" if measurement.unit == "psi" else str(measurement.value)
            )
            assert printed in content.text, (truth.certificate_id, measurement.characteristic)
