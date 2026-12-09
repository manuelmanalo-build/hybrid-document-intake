"""Typed reviewer corrections for supplier certificates (ADR 0011).

Header fields and individual readings: `measurements[2].value`, `measurements[2].unit`,
`measurements[2].comparator`, and `measurements[2].characteristic`. The supplier's stated result is
evidence of what the certificate says and is not corrected.
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from intake_api.application.problems import InvalidUpload

CERTIFICATE_STRING_FIELDS = {
    "supplier_name",
    "certificate_number",
    "po_number",
    "part_number",
    "part_revision",
    "lot_number",
    "quantity_unit",
    "signatory",
}
CERTIFICATE_DATE_FIELDS = {"issue_date", "manufacture_date", "expiry_date"}
CERTIFICATE_DECIMAL_FIELDS = {"quantity"}
CERTIFICATE_BOOLEAN_FIELDS = {"deviation_requested_in_correspondence"}
CERTIFICATE_CHOICES = {"certificate_type": {"COA", "COC"}}
CERTIFICATE_REVIEW_FIELDS = (
    CERTIFICATE_STRING_FIELDS
    | CERTIFICATE_DATE_FIELDS
    | CERTIFICATE_DECIMAL_FIELDS
    | CERTIFICATE_BOOLEAN_FIELDS
    | set(CERTIFICATE_CHOICES)
)
MEASUREMENT_PATH = re.compile(r"^measurements\[\d{1,2}\]\.(value|unit|comparator|characteristic)$")


def normalize_certificate_correction(field: str, value: str | None) -> object:
    measurement = MEASUREMENT_PATH.match(field)
    if measurement is not None:
        return _measurement_value(measurement.group(1), value)
    if field not in CERTIFICATE_REVIEW_FIELDS:
        raise InvalidUpload(
            f"Unsupported certificate correction field: {field}", "invalid-correction"
        )
    if value is None:
        return None
    text = value.strip()
    if field in CERTIFICATE_DATE_FIELDS:
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError as exc:
            raise InvalidUpload(f"{field} must be an ISO date.", "invalid-correction") from exc
    if field in CERTIFICATE_DECIMAL_FIELDS:
        return _decimal(field, text, allow_negative=False)
    if field in CERTIFICATE_BOOLEAN_FIELDS:
        if text.casefold() not in {"true", "false"}:
            raise InvalidUpload(f"{field} must be true or false.", "invalid-correction")
        return text.casefold() == "true"
    if field in CERTIFICATE_CHOICES:
        if text.upper() not in CERTIFICATE_CHOICES[field]:
            raise InvalidUpload(f"{field} is not a supported value.", "invalid-correction")
        return text.upper()
    if not text or len(text) > 200:
        raise InvalidUpload(f"{field} must contain 1 to 200 characters.", "invalid-correction")
    return text


def _measurement_value(attribute: str, value: str | None) -> object:
    text = (value or "").strip()
    if attribute == "value":
        return _decimal("value", text, allow_negative=True)
    if attribute == "comparator":
        if text.upper() not in {"EQ", "LT", "GT"}:
            raise InvalidUpload("comparator must be EQ, LT, or GT.", "invalid-correction")
        return text.upper()
    limit = 24 if attribute == "unit" else 120
    if not text or len(text) > limit:
        raise InvalidUpload(
            f"{attribute} must contain 1 to {limit} characters.", "invalid-correction"
        )
    return text


def _decimal(field: str, text: str, *, allow_negative: bool) -> str:
    try:
        amount = Decimal(text.replace(",", ""))
    except InvalidOperation as exc:
        raise InvalidUpload(f"{field} must be a number.", "invalid-correction") from exc
    if not amount.is_finite() or (amount < 0 and not allow_negative):
        raise InvalidUpload(f"{field} must be a valid number.", "invalid-correction")
    return str(amount)
