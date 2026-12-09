from datetime import date
from decimal import Decimal

import pytest

from intake_api.domain.certificate_keys import (
    po_key,
    revision_key,
    suppliers_match,
    unit_key,
)
from intake_orchestrator.certificate_validation import (
    CertificateCandidateData,
    CertificateValidationContext,
    MeasurementData,
    PoLineFacts,
    ReceiptFacts,
    RevisionFacts,
    SpecFacts,
    match_characteristic,
    route_certificate,
    specification_revision,
    validate_certificate_rules,
    within_limits,
)

MOISTURE = SpecFacts("Moisture content", ("Moisture",), "%", None, Decimal("0.20"))
MFI = SpecFacts("Melt flow index", ("MFI",), "g/10min", Decimal("30"), Decimal("40"))
LINE = PoLineFacts(
    "PO-48001", 1, "Calder Polymers Inc.", "RC-1042", "C", Decimal("5000"), "KG", "OPEN"
)
RECEIPT = ReceiptFacts(
    "GR-77001", "CP-2611-07", Decimal("5000"), "KG", date(2026, 11, 10), "QUARANTINE"
)


def _data(**overrides: object) -> CertificateCandidateData:
    values: dict[str, object] = {
        "supplier_name": "Calder Polymers",
        "certificate_number": "CP-C-26-1187",
        "issue_date": date(2026, 11, 5),
        "po_number": "PO 48001",
        "part_number": "RC-1042",
        "part_revision": "Rev. C",
        "lot_number": "CP-2611-07",
        "quantity": Decimal("5000"),
        "quantity_unit": "KG",
        "manufacture_date": date(2026, 11, 3),
        "expiry_date": date(2027, 11, 3),
        "signatory": "Dana Whitfield, QA Manager",
        "deviation_requested_in_correspondence": False,
        "measurements": [
            {
                "characteristic": "Melt Flow Index (275 °C/5 kg)",
                "value": "34.2",
                "unit": "g/10 min",
            },
            {"characteristic": "Moisture", "value": "0.11", "unit": "%", "stated_result": "PASS"},
        ],
    }
    values.update(overrides)
    return CertificateCandidateData.model_validate(values)


def _context(**overrides: object) -> CertificateValidationContext:
    values: dict[str, object] = {
        "business_date": date(2026, 11, 24),
        "po_exists": True,
        "po_supplier": "Calder Polymers Inc.",
        "po_line": LINE,
        "receipt": RECEIPT,
        "part_revisions": (RevisionFacts("C", "RELEASED", 180),),
        "specs": (MFI, MOISTURE),
        "spec_revision": "C",
        "supplier_approval": "APPROVED",
        "segment_labels": ("CERTIFICATE",),
    }
    values.update(overrides)
    return CertificateValidationContext(**values)  # type: ignore[arg-type]


def _route(
    data: CertificateCandidateData, context: CertificateValidationContext
) -> tuple[str, list[str]]:
    route = route_certificate(validate_certificate_rules(data, context))
    return route.queue, route.flags


def test_a_conforming_certificate_that_matches_the_order_is_ready_to_release() -> None:
    assert _route(_data(), _context()) == ("READY_TO_RELEASE", [])


def test_the_supplier_saying_pass_does_not_make_an_out_of_spec_value_pass() -> None:
    data = _data(
        measurements=[
            {"characteristic": "MFI", "value": "34", "unit": "g/10min"},
            {"characteristic": "Moisture", "value": "0.27", "unit": "%", "stated_result": "PASS"},
        ]
    )

    assert _route(data, _context()) == (
        "QUALITY_REVIEW",
        ["OUT_OF_SPEC", "STATED_RESULT_CONFLICT"],
    )


def test_a_supplier_fail_on_a_conforming_value_is_also_a_conflict() -> None:
    data = _data(
        measurements=[
            {"characteristic": "MFI", "value": "34", "unit": "g/10min", "stated_result": "FAIL"},
            {"characteristic": "Moisture", "value": "0.10", "unit": "%"},
        ]
    )

    assert _route(data, _context()) == ("QUALITY_REVIEW", ["STATED_RESULT_CONFLICT"])


def test_a_different_unit_is_never_converted_or_compared() -> None:
    data = _data(
        measurements=[
            {"characteristic": "MFI", "value": "34", "unit": "g/10min"},
            {"characteristic": "Moisture", "value": "1100", "unit": "ppm"},
        ]
    )

    assert _route(data, _context()) == ("QUALITY_REVIEW", ["UNIT_MISMATCH"])


def test_quality_outranks_a_duplicate_so_a_resent_failure_still_reaches_quality() -> None:
    failing = _data(
        measurements=[
            {"characteristic": "MFI", "value": "41", "unit": "g/10min"},
            {"characteristic": "Moisture", "value": "0.1", "unit": "%"},
        ]
    )

    assert _route(failing, _context(duplicate_of_earlier_certificate=True)) == (
        "QUALITY_REVIEW",
        ["OUT_OF_SPEC", "DUPLICATE_CERTIFICATE"],
    )
    assert _route(_data(), _context(duplicate_of_earlier_certificate=True))[0] == (
        "DUPLICATE_REVIEW"
    )


def test_a_low_confidence_reading_goes_to_quality_because_it_could_hide_a_failure() -> None:
    data = _data().model_copy(update={"field_confidence": {"measurements[1]": Decimal("0.4")}})

    assert _route(data, _context()) == ("QUALITY_REVIEW", ["MEASUREMENT_LOW_CONFIDENCE"])


@pytest.mark.parametrize(
    ("comparator", "value", "spec", "expected"),
    [
        ("LT", "0.05", MOISTURE, True),
        ("LT", "0.25", MOISTURE, False),
        ("LT", "35", MFI, False),  # "< 35" could be below the lower limit of 30
        ("GT", "31", MFI, False),  # "> 31" could be above the upper limit of 40
        ("EQ", "30", MFI, True),  # limits are inclusive
        ("EQ", "40.01", MFI, False),
    ],
)
def test_comparators_pass_only_when_they_settle_every_limit(
    comparator: str, value: str, spec: SpecFacts, expected: bool
) -> None:
    assert within_limits(Decimal(value), comparator, spec) is expected


def test_characteristics_match_by_name_alias_or_prefix_and_units_by_spelling() -> None:
    assert match_characteristic("Melt Flow Index (275 °C/5 kg)", (MFI, MOISTURE)) is MFI
    assert match_characteristic("MFI", (MFI, MOISTURE)) is MFI
    assert match_characteristic("Density", (MFI, MOISTURE)) is None
    assert unit_key("µm") == unit_key("um") == unit_key("micron")
    assert unit_key("mΩ") == unit_key("mOhm")
    assert unit_key("µF") == unit_key("uF")
    assert unit_key("mPa·s") == unit_key("cP")
    assert unit_key("MPa") != unit_key("psi")


def test_order_references_match_on_meaning_not_formatting() -> None:
    assert po_key("PO 48001") == po_key("48001") == po_key("PO-48001")
    assert revision_key("Rev. C") == revision_key("c") == "C"
    assert suppliers_match("Calder Polymers", "Calder Polymers Inc.")
    assert not suppliers_match("Halvard Plastics", "Calder Polymers Inc.")


def test_values_are_compared_with_the_ordered_revision_not_the_certified_one() -> None:
    revisions = (RevisionFacts("C", "RELEASED", None), RevisionFacts("B", "SUPERSEDED", None))

    assert specification_revision(_data(part_revision="B"), LINE, revisions) == "C"
    assert specification_revision(_data(), None, revisions) == "C"
    queue, flags = _route(_data(part_revision="B"), _context())
    assert (queue, flags) == ("ENGINEERING_REVIEW", ["REVISION_MISMATCH"])


def test_order_mismatches_go_to_purchasing() -> None:
    assert _route(_data(), _context(po_exists=False, po_supplier=None, po_line=None, receipt=None))[
        1
    ] == ["PO_NOT_FOUND"]
    assert _route(_data(), _context(receipt=None)) == (
        "PURCHASING_REVIEW",
        ["NO_MATCHING_RECEIPT"],
    )
    assert _route(_data(quantity=Decimal("4000")), _context()) == (
        "PURCHASING_REVIEW",
        ["QUANTITY_MISMATCH"],
    )
    assert _route(_data(supplier_name="Halvard Plastics"), _context(supplier_approval="APPROVED"))[
        1
    ] == ["SUPPLIER_MISMATCH"]


def test_missing_information_asks_the_supplier() -> None:
    assert _route(_data(signatory=None), _context()) == ("NEEDS_SUPPLIER_INFO", ["NOT_SIGNED"])
    assert _route(_data(lot_number=None), _context()) == (
        "NEEDS_SUPPLIER_INFO",
        ["CERTIFICATE_INCOMPLETE"],
    )
    one_reading = _data(measurements=[{"characteristic": "MFI", "value": "35", "unit": "g/10min"}])
    assert _route(one_reading, _context()) == ("NEEDS_SUPPLIER_INFO", ["CHARACTERISTIC_MISSING"])


def test_shelf_life_deviation_and_dates() -> None:
    assert _route(_data(expiry_date=date(2027, 3, 1)), _context())[1] == ["SHELF_LIFE_SHORT"]
    assert _route(_data(deviation_requested_in_correspondence=True), _context())[1] == [
        "DEVIATION_REQUESTED"
    ]
    assert _route(_data(issue_date=date(2026, 12, 25)), _context()) == (
        "RECEIVING_REVIEW",
        ["DATES_INVALID"],
    )
    assert _route(_data(), _context(segment_labels=("CERTIFICATE", "OTHER"))) == (
        "RECEIVING_REVIEW",
        ["UNSUPPORTED_SEGMENT"],
    )


def test_unparseable_business_data_becomes_an_empty_certificate() -> None:
    from intake_orchestrator.certificate_validation import safe_certificate_data

    assert safe_certificate_data({"quantity": "lots"}) == CertificateCandidateData()
    assert MeasurementData(characteristic="x", value=Decimal("1")).comparator == "EQ"
