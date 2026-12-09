"""Typed contracts for the supplier-certificate document type (ADR 0011)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from intake_orchestrator.agent.contracts import (
    ExtractedField,
    ReasonCode,
    StrictContract,
    ToolIdentity,
)

CertificateSegmentLabel = Literal[
    "CERTIFICATE", "TEST_REPORT", "PACKING_LIST", "CORRESPONDENCE", "OTHER"
]
CertificateType = Literal["COA", "COC"]
Comparator = Literal["EQ", "LT", "GT"]
StatedResult = Literal["PASS", "FAIL"]
MAX_CERTIFICATE_PAGES = 20
MAX_MEASUREMENTS = 60


class CertificatePageSegment(StrictContract):
    page_number: Annotated[int, Field(ge=1, le=MAX_CERTIFICATE_PAGES)]
    label: CertificateSegmentLabel
    confidence: Annotated[Decimal, Field(ge=0, le=1)]


class CertificatePacketSegmentation(StrictContract):
    segments: Annotated[
        list[CertificatePageSegment], Field(min_length=1, max_length=MAX_CERTIFICATE_PAGES)
    ]

    @model_validator(mode="after")
    def validate_page_sequence(self) -> Self:
        pages = [segment.page_number for segment in self.segments]
        if pages != list(range(1, len(pages) + 1)):
            raise ValueError("Segments must label pages 1..n exactly once, in order")
        return self


class ExtractedMeasurement(StrictContract):
    """One reading as printed. Whether it conforms is computed by the rules, never extracted."""

    characteristic: Annotated[
        str,
        Field(
            min_length=1,
            max_length=120,
            description="The characteristic exactly as printed, for example 'Moisture'.",
        ),
    ]
    value: Annotated[
        Decimal,
        Field(description="The measured value as a number, without its unit or a < or > sign."),
    ]
    comparator: Annotated[
        Comparator,
        Field(description="EQ for a plain value, LT when printed as '< x', GT when '> x'."),
    ]
    unit: Annotated[str, Field(max_length=24, description="The unit exactly as printed.")]
    method: Annotated[str | None, Field(max_length=80)]
    stated_result: Annotated[
        StatedResult | None,
        Field(description="The supplier's printed PASS or FAIL for this row; null when none."),
    ]
    confidence: Annotated[Decimal, Field(ge=0, le=1)]
    source_page: Annotated[int | None, Field(ge=1, le=MAX_CERTIFICATE_PAGES)]
    evidence_excerpt: Annotated[str, Field(max_length=500)]


class SupplierCertificateCandidate(StrictContract):
    """A supplier certificate. Supplier claims and buyer facts stay separate fields."""

    supplier_name: ExtractedField[str]
    certificate_number: ExtractedField[str]
    certificate_type: ExtractedField[CertificateType]
    issue_date: ExtractedField[date]
    po_number: Annotated[
        ExtractedField[str],
        Field(description="The buyer's purchase-order number as printed on the certificate."),
    ]
    part_number: Annotated[
        ExtractedField[str],
        Field(
            description=(
                "The buyer's (customer's) part number, not the supplier's catalog or product code."
            )
        ),
    ]
    part_revision: ExtractedField[str]
    lot_number: Annotated[
        ExtractedField[str],
        Field(description="Lot, batch, or heat number. Null when the field is blank."),
    ]
    quantity: ExtractedField[Decimal]
    quantity_unit: ExtractedField[str]
    manufacture_date: ExtractedField[date]
    expiry_date: ExtractedField[date]
    signatory: Annotated[
        ExtractedField[str],
        Field(
            description=(
                "Name and title of the person who signed. Null when the signature line is blank."
            )
        ),
    ]
    deviation_requested_in_correspondence: Annotated[
        ExtractedField[bool],
        Field(
            description=(
                "True only when a separate email or note in the packet asks the buyer to accept "
                "material outside specification (a deviation or concession). False otherwise."
            )
        ),
    ]
    measurements: Annotated[
        list[ExtractedMeasurement],
        Field(
            max_length=MAX_MEASUREMENTS,
            description=(
                "Every measured characteristic reported on the certificate and any test report."
            ),
        ),
    ]


class SegmentCertificatePacketInput(ToolIdentity):
    inspection_completed: Literal[True]


class SegmentCertificatePacketOutput(StrictContract):
    page_count: Annotated[int, Field(ge=1, le=MAX_CERTIFICATE_PAGES)]
    labels: Annotated[
        list[CertificateSegmentLabel], Field(min_length=1, max_length=MAX_CERTIFICATE_PAGES)
    ]
    reason_codes: Annotated[list[ReasonCode], Field(max_length=20)] = []

    @model_validator(mode="after")
    def validate_label_count(self) -> Self:
        if len(self.labels) != self.page_count:
            raise ValueError("Exactly one segment label is required per page")
        return self


class LookupPoLineInput(ToolIdentity):
    po_number: Annotated[str, Field(min_length=1, max_length=40)]
    part_number: Annotated[str | None, Field(max_length=60)] = None


class LookupPoLineOutput(StrictContract):
    matched: bool
    po_line_reference: UUID | None
    supplier_name: str | None
    revision: str | None
    status: Literal["OPEN", "CLOSED", "CANCELLED"] | None

    @model_validator(mode="after")
    def validate_match_consistency(self) -> Self:
        if self.matched != (self.po_line_reference is not None):
            raise ValueError("A matched PO line requires a reference; no match has none")
        return self
