import pytest

from intake_api.application.certificate_corrections import normalize_certificate_correction
from intake_api.application.problems import InvalidUpload


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("lot_number", "  CP-2611-07 ", "CP-2611-07"),
        ("issue_date", "2026-11-05", "2026-11-05"),
        ("quantity", "5,000", "5000"),
        ("certificate_type", "coa", "COA"),
        ("deviation_requested_in_correspondence", "True", True),
        ("measurements[1].value", "0.27", "0.27"),
        ("measurements[1].value", "-40", "-40"),
        ("measurements[1].unit", "µm", "µm"),
        ("measurements[0].comparator", "lt", "LT"),
        ("signatory", None, None),
    ],
)
def test_reviewers_correct_header_fields_and_individual_readings(
    field: str, value: str | None, expected: object
) -> None:
    assert normalize_certificate_correction(field, value) == expected


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("measurements[1].stated_result", "PASS"),
        ("measurements[1].value", "about 3"),
        ("measurements[0].comparator", "<="),
        ("quantity", "-5"),
        ("issue_date", "11/05/2026"),
        ("review_queue", "READY_TO_RELEASE"),
    ],
)
def test_the_supplier_result_routing_and_malformed_values_cannot_be_corrected(
    field: str, value: str
) -> None:
    with pytest.raises(InvalidUpload):
        normalize_certificate_correction(field, value)
