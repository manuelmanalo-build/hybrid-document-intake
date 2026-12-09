"""Synthetic supplier-certificate reference data and 20 certificate packets (ADR 0011).

Everything is invented: the manufacturer (Ridgeway Components), its suppliers, people, part
numbers, lots, and every measured value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

D = date.fromisoformat
N = Decimal
BUYER = "Ridgeway Components"
BUYER_SITE = "Ridgeway Components, Plant 2 Receiving"
# Fixed "today" for evaluation, so date rules replay identically.
BUSINESS_DATE = D("2026-11-24")


@dataclass(frozen=True)
class PartRevision:
    part_number: str
    revision: str
    status: str
    description: str
    min_shelf_life_days: int | None


@dataclass(frozen=True)
class SpecCharacteristic:
    part_number: str
    revision: str
    characteristic: str
    aliases: tuple[str, ...]
    unit: str
    lower: Decimal | None
    upper: Decimal | None


@dataclass(frozen=True)
class PoLine:
    po_number: str
    line_number: int
    supplier: str
    part_number: str
    revision: str
    quantity: Decimal
    unit: str
    status: str = "OPEN"


@dataclass(frozen=True)
class Receipt:
    receipt_number: str
    po_number: str
    part_number: str
    lot_number: str
    quantity: Decimal
    unit: str
    received: date
    status: str = "QUARANTINE"


@dataclass(frozen=True)
class ApprovedSupplier:
    supplier: str
    part_number: str
    status: str


@dataclass(frozen=True)
class Supplier:
    name: str
    short: str
    address: str
    color: str
    contact: str
    email: str


@dataclass(frozen=True)
class Reading:
    characteristic: str
    value: Decimal
    unit: str
    method: str = ""
    comparator: str = "EQ"
    stated: str | None = "PASS"
    supplier_limits: str = ""
    page: int = 1


@dataclass(frozen=True)
class Certificate:
    certificate_id: str
    supplier: str
    certificate_number: str
    certificate_type: str
    issue_date: date
    po_number: str
    part_number: str
    part_revision: str
    lot_number: str | None
    quantity: Decimal
    unit: str
    manufacture_date: date | None
    expiry_date: date | None
    signatory: str | None
    readings: tuple[Reading, ...]
    edge_case: str
    template: str = "COA_TABLE"
    extra_pages: tuple[str, ...] = ()
    deviation_email: str | None = None
    scanned: bool = False
    po_printed: str | None = None
    product: str = ""
    receipt: Receipt | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)


SUPPLIERS = {
    s.name: s
    for s in (
        Supplier(
            "Calder Polymers Inc.",
            "Calder",
            "418 Kiln Road, Akron, OH 44305",
            "#1F4E79",
            "Dana Whitfield",
            "quality@calderpolymers.example",
        ),
        Supplier(
            "Northgate Fasteners",
            "Northgate",
            "77 Foundry Lane, Rockford, IL 61104",
            "#7A3E00",
            "Ray Ostrowski",
            "qa@northgatefasteners.example",
        ),
        Supplier(
            "Bexley Alloys Ltd.",
            "Bexley",
            "Unit 9, Mill Park, Sheffield S9 3LD, UK",
            "#3D5A40",
            "Imogen Hale",
            "certs@bexleyalloys.example",
        ),
        Supplier(
            "Tamsin Coatings",
            "Tamsin",
            "2200 Harbor Drive, Wilmington, DE 19801",
            "#6B2D5C",
            "Victor Amari",
            "technical@tamsincoatings.example",
        ),
        Supplier(
            "Orrin Electronics",
            "Orrin",
            "51 Circuit Way, San Jose, CA 95134",
            "#0F5257",
            "Mei Lin Zhou",
            "quality@orrinelectronics.example",
        ),
        Supplier(
            "Halvard Plastics",
            "Halvard",
            "9 Quarry Street, Erie, PA 16501",
            "#5C4033",
            "Tom Brennan",
            "quality@halvardplastics.example",
        ),
    )
}

PART_REVISIONS = (
    PartRevision("RC-1042", "C", "RELEASED", "PA66 resin pellets, black", 180),
    PartRevision("RC-1042", "B", "SUPERSEDED", "PA66 resin pellets, black", 180),
    PartRevision("RC-2210", "B", "RELEASED", "M6 x 20 hex bolt, zinc plated", None),
    PartRevision("RC-2210", "A", "SUPERSEDED", "M6 x 20 hex bolt, zinc plated", None),
    PartRevision("RC-3307", "A", "RELEASED", "6061-T6 aluminum round bar, 25 mm", None),
    PartRevision("RC-4415", "D", "RELEASED", "Epoxy primer, gray", 120),
    PartRevision("RC-4415", "C", "SUPERSEDED", "Epoxy primer, gray", 120),
    PartRevision("RC-5120", "B", "RELEASED", "Capacitor, 10 uF 50 V", None),
)

SPECS = (
    SpecCharacteristic(
        "RC-1042",
        "C",
        "Melt flow index",
        ("MFI", "MFR", "Melt flow rate"),
        "g/10min",
        N("30"),
        N("40"),
    ),
    SpecCharacteristic("RC-1042", "C", "Moisture content", ("Moisture",), "%", None, N("0.20")),
    SpecCharacteristic("RC-1042", "C", "Tensile strength", (), "MPa", N("75"), None),
    SpecCharacteristic(
        "RC-1042",
        "B",
        "Melt flow index",
        ("MFI", "MFR", "Melt flow rate"),
        "g/10min",
        N("28"),
        N("40"),
    ),
    SpecCharacteristic("RC-1042", "B", "Moisture content", ("Moisture",), "%", None, N("0.25")),
    SpecCharacteristic("RC-2210", "B", "Length", ("Overall length",), "mm", N("19.6"), N("20.4")),
    SpecCharacteristic("RC-2210", "B", "Hardness", ("Rockwell hardness",), "HRC", N("22"), N("32")),
    SpecCharacteristic(
        "RC-2210",
        "B",
        "Coating thickness",
        ("Zinc thickness", "Plating thickness"),
        "um",
        N("8"),
        None,
    ),
    SpecCharacteristic("RC-2210", "A", "Length", ("Overall length",), "mm", N("19.5"), N("20.5")),
    SpecCharacteristic("RC-2210", "A", "Hardness", ("Rockwell hardness",), "HRC", N("22"), N("32")),
    SpecCharacteristic(
        "RC-3307",
        "A",
        "Tensile strength",
        ("UTS", "Ultimate tensile strength"),
        "MPa",
        N("290"),
        None,
    ),
    SpecCharacteristic("RC-3307", "A", "Yield strength", ("Proof stress",), "MPa", N("240"), None),
    SpecCharacteristic("RC-3307", "A", "Elongation", (), "%", N("8"), None),
    SpecCharacteristic(
        "RC-3307", "A", "Diameter", ("Outside diameter",), "mm", N("24.9"), N("25.1")
    ),
    SpecCharacteristic("RC-4415", "D", "Viscosity", (), "cP", N("900"), N("1400")),
    SpecCharacteristic(
        "RC-4415", "D", "Solids content", ("Solids", "Solids by weight"), "%", N("58"), N("64")
    ),
    SpecCharacteristic("RC-4415", "D", "Density", (), "g/cm3", N("1.30"), N("1.45")),
    SpecCharacteristic("RC-4415", "C", "Viscosity", (), "cP", N("850"), N("1400")),
    SpecCharacteristic(
        "RC-4415", "C", "Solids content", ("Solids", "Solids by weight"), "%", N("56"), N("64")
    ),
    SpecCharacteristic("RC-5120", "B", "Capacitance", (), "uF", N("9.0"), N("11.0")),
    SpecCharacteristic(
        "RC-5120", "B", "ESR", ("Equivalent series resistance",), "mohm", None, N("120")
    ),
    SpecCharacteristic("RC-5120", "B", "Leakage current", ("DC leakage",), "uA", None, N("5")),
)

APPROVED_SUPPLIERS = (
    ApprovedSupplier("Calder Polymers Inc.", "RC-1042", "APPROVED"),
    ApprovedSupplier("Northgate Fasteners", "RC-2210", "APPROVED"),
    ApprovedSupplier("Bexley Alloys Ltd.", "RC-3307", "APPROVED"),
    ApprovedSupplier("Tamsin Coatings", "RC-4415", "APPROVED"),
    ApprovedSupplier("Orrin Electronics", "RC-5120", "APPROVED"),
    ApprovedSupplier("Halvard Plastics", "RC-1042", "DISQUALIFIED"),
)

CALDER, NORTHGATE, BEXLEY, TAMSIN, ORRIN, HALVARD = (
    "Calder Polymers Inc.",
    "Northgate Fasteners",
    "Bexley Alloys Ltd.",
    "Tamsin Coatings",
    "Orrin Electronics",
    "Halvard Plastics",
)

PRODUCTS = {
    "RC-1042": "Nylon 66 compound, 30% glass, black (CP-6630-BK)",
    "RC-2210": "Hex cap screw M6-1.0 x 20, class 8.8, clear zinc (HX-0620-Z)",
    "RC-3307": "Aluminium bar 6061-T6, 25 mm round (BX-6061-25)",
    "RC-4415": "Two-part epoxy primer, gray (TC-EP-210G)",
    "RC-5120": "Aluminum electrolytic capacitor 10 uF 50 V (OE-C10-50)",
}


def _resin(
    mfi: str, moisture: str, tensile: str, *, moisture_stated: str = "PASS"
) -> tuple[Reading, ...]:
    return (
        Reading(
            "Melt Flow Index (275 °C/5 kg)",
            N(mfi),
            "g/10 min",
            "ISO 1133",
            supplier_limits="30 - 40",
        ),
        Reading(
            "Moisture",
            N(moisture),
            "%",
            "ISO 15512",
            stated=moisture_stated,
            supplier_limits="0.30 max",
        ),
        Reading("Tensile Strength", N(tensile), "MPa", "ISO 527-2", supplier_limits="75 min"),
    )


def _bolt(
    length: str, hardness: str, coating: str | None, *, stated: str | None = "PASS"
) -> tuple[Reading, ...]:
    readings = [
        Reading(
            "Overall length",
            N(length),
            "mm",
            "Caliper",
            stated=stated,
            supplier_limits="19.6 - 20.4",
        ),
        Reading(
            "Hardness (Rockwell C)",
            N(hardness),
            "HRC",
            "ASTM E18",
            stated=stated,
            supplier_limits="22 - 32",
        ),
    ]
    if coating is not None:
        readings.append(
            Reading(
                "Zinc thickness",
                N(coating),
                "µm",
                "ASTM B568",
                stated=stated,
                supplier_limits="8 min",
            )
        )
    return tuple(readings)


def _bar(
    tensile: str,
    yield_: str,
    elongation: str | None,
    diameter: str,
    *,
    unit: str = "MPa",
    page: int = 1,
) -> tuple[Reading, ...]:
    limits = {"MPa": ("290 min", "240 min"), "psi": ("42,000 min", "35,000 min")}[unit]
    readings = [
        Reading("Diameter", N(diameter), "mm", "Micrometer", supplier_limits="24.9 - 25.1"),
        Reading(
            "Ultimate tensile strength",
            N(tensile),
            unit,
            "ASTM B557",
            supplier_limits=limits[0],
            page=page,
        ),
        Reading(
            "Yield strength (0.2% offset)",
            N(yield_),
            unit,
            "ASTM B557",
            supplier_limits=limits[1],
            page=page,
        ),
    ]
    if elongation is not None:
        readings.append(
            Reading(
                "Elongation", N(elongation), "%", "ASTM B557", supplier_limits="8 min", page=page
            )
        )
    return tuple(readings)


def _primer(
    viscosity: str, solids: str, density: str, *, viscosity_stated: str = "PASS"
) -> tuple[Reading, ...]:
    return (
        Reading(
            "Viscosity (Brookfield, 25 °C)",
            N(viscosity),
            "cP",
            "ASTM D2196",
            stated=viscosity_stated,
            supplier_limits="900 - 1400",
        ),
        Reading("Solids by weight", N(solids), "%", "ASTM D2369", supplier_limits="58 - 64"),
        Reading("Density", N(density), "g/cm3", "ASTM D1475", supplier_limits="1.30 - 1.45"),
    )


def _capacitor(
    cap: str,
    esr: str,
    leakage: str,
    *,
    esr_stated: str = "PASS",
    esr_limit: str = "120 max",
    leakage_lt: bool = False,
) -> tuple[Reading, ...]:
    return (
        Reading("Capacitance @ 120 Hz", N(cap), "µF", "IEC 60384-4", supplier_limits="9.0 - 11.0"),
        Reading(
            "ESR @ 100 kHz",
            N(esr),
            "mOhm",
            "IEC 60384-4",
            stated=esr_stated,
            supplier_limits=esr_limit,
        ),
        Reading(
            "Leakage current (2 min)",
            N(leakage),
            "µA",
            "IEC 60384-4",
            comparator="LT" if leakage_lt else "EQ",
            supplier_limits="5 max",
        ),
    )


def _receipt(
    number: str, po: str, part: str, lot: str, qty: str, unit: str, received: str
) -> Receipt:
    return Receipt(number, po, part, lot, N(qty), unit, D(received))


CERTIFICATES: tuple[Certificate, ...] = (
    Certificate(
        "C01",
        CALDER,
        "CP-C-26-1187",
        "COA",
        D("2026-11-05"),
        "PO-48001",
        "RC-1042",
        "C",
        "CP-2611-07",
        N("5000"),
        "KG",
        D("2026-11-03"),
        D("2027-11-03"),
        "Dana Whitfield, QA Manager",
        _resin("34.2", "0.11", "81"),
        "Baseline: clean resin CoA",
        receipt=_receipt(
            "GR-77001", "PO-48001", "RC-1042", "CP-2611-07", "5000", "KG", "2026-11-10"
        ),
    ),
    Certificate(
        "C02",
        NORTHGATE,
        "NF-CC-55120",
        "COC",
        D("2026-10-29"),
        "PO-48002",
        "RC-2210",
        "B",
        "NF-0926-4471",
        N("20000"),
        "EA",
        D("2026-10-28"),
        None,
        "Ray Ostrowski, Quality Lead",
        _bolt("20.05", "27", "11"),
        "Baseline: conformance letter with a packing list",
        template="COC_LETTER",
        extra_pages=("PACKING_LIST",),
        po_printed="48002",
        receipt=_receipt(
            "GR-77002", "PO-48002", "RC-2210", "NF-0926-4471", "20000", "EA", "2026-11-09"
        ),
    ),
    Certificate(
        "C03",
        BEXLEY,
        "BA-8841",
        "COA",
        D("2026-11-02"),
        "PO-48003",
        "RC-3307",
        "A",
        "BX-H44190",
        N("400"),
        "EA",
        D("2026-10-30"),
        None,
        "Imogen Hale, Metallurgist",
        _bar("312", "276", "12.5", "25.02", page=2),
        "Baseline: mechanicals on a separate test report",
        extra_pages=("TEST_REPORT",),
        receipt=_receipt("GR-77003", "PO-48003", "RC-3307", "BX-H44190", "400", "EA", "2026-11-12"),
    ),
    Certificate(
        "C04",
        CALDER,
        "CP-C-26-1203",
        "COA",
        D("2026-11-09"),
        "PO-48006",
        "RC-1042",
        "C",
        "CP-2611-12",
        N("5000"),
        "KG",
        D("2026-11-06"),
        D("2027-11-06"),
        "Dana Whitfield, QA Manager",
        _resin("33.8", "0.27", "79"),
        "Moisture over the limit, but the supplier marks it PASS against its own looser limit",
        receipt=_receipt(
            "GR-77004", "PO-48006", "RC-1042", "CP-2611-12", "5000", "KG", "2026-11-13"
        ),
    ),
    Certificate(
        "C05",
        TAMSIN,
        "TC-QC-3390",
        "COA",
        D("2026-11-10"),
        "PO-48004",
        "RC-4415",
        "D",
        "TC-26-3390",
        N("300"),
        "L",
        D("2026-11-08"),
        D("2027-05-08"),
        "Victor Amari, Technical Manager",
        _primer("1480", "61.2", "1.38", viscosity_stated="FAIL"),
        "Viscosity out of specification; supplier email asks for a deviation",
        deviation_email=(
            "Hello Ridgeway receiving team,\n\nLot TC-26-3390 tested slightly above your "
            "viscosity limit "
            "(1,480 cP against 1,400 max). We believe it will spray normally after the standard "
            "5% thinning. Could you accept this lot under a one-time deviation? The full CoA is "
            "attached.\n\nBest regards,\nVictor Amari\nTechnical Manager, Tamsin Coatings"
        ),
        receipt=_receipt("GR-77005", "PO-48004", "RC-4415", "TC-26-3390", "300", "L", "2026-11-16"),
    ),
    Certificate(
        "C06",
        BEXLEY,
        "BA-8907",
        "COA",
        D("2026-11-11"),
        "PO-48007",
        "RC-3307",
        "A",
        "BX-H44235",
        N("400"),
        "EA",
        D("2026-11-06"),
        None,
        "Imogen Hale, Metallurgist",
        _bar("46400", "40000", "11", "25.00", unit="psi"),
        "Strength reported in psi; the specification is in MPa",
        receipt=_receipt("GR-77006", "PO-48007", "RC-3307", "BX-H44235", "400", "EA", "2026-11-17"),
    ),
    Certificate(
        "C07",
        ORRIN,
        "OE-QA-2645",
        "COA",
        D("2026-11-06"),
        "PO-48005",
        "RC-5120",
        "B",
        "OE-2645-A",
        N("50000"),
        "EA",
        D("2026-11-02"),
        None,
        "Mei Lin Zhou, Quality Engineer",
        _capacitor("10.1", "98", "2.1", esr_stated="FAIL", esr_limit="90 max (internal)"),
        "Supplier marks ESR FAIL against its internal limit; the value meets the specification",
        receipt=_receipt(
            "GR-77007", "PO-48005", "RC-5120", "OE-2645-A", "50000", "EA", "2026-11-12"
        ),
    ),
    Certificate(
        "C08",
        TAMSIN,
        "TC-QC-2201",
        "COA",
        D("2026-06-04"),
        "PO-48008",
        "RC-4415",
        "D",
        "TC-26-2201",
        N("200"),
        "L",
        D("2026-06-01"),
        D("2027-02-15"),
        "Victor Amari, Technical Manager",
        _primer("1210", "60.4", "1.36"),
        "Old stock: 91 days of shelf life left at receipt, 120 required",
        receipt=_receipt("GR-77008", "PO-48008", "RC-4415", "TC-26-2201", "200", "L", "2026-11-16"),
    ),
    Certificate(
        "C09",
        NORTHGATE,
        "NF-CC-55188",
        "COC",
        D("2026-11-04"),
        "PO-48009",
        "RC-2210",
        "A",
        "NF-1026-4490",
        N("20000"),
        "EA",
        D("2026-11-02"),
        None,
        "Ray Ostrowski, Quality Lead",
        _bolt("20.10", "26", "9"),
        "Certified to revision A; the PO orders revision B",
        template="COC_LETTER",
        receipt=_receipt(
            "GR-77009", "PO-48009", "RC-2210", "NF-1026-4490", "20000", "EA", "2026-11-11"
        ),
    ),
    Certificate(
        "C10",
        HALVARD,
        "HP-COA-77310",
        "COA",
        D("2026-11-07"),
        "PO-48020",
        "RC-1042",
        "C",
        "HP-77310",
        N("2500"),
        "KG",
        D("2026-11-05"),
        D("2027-11-05"),
        "Tom Brennan, Quality Supervisor",
        _resin("35.0", "0.09", "80"),
        "Second-source supplier is disqualified for this part",
        receipt=_receipt("GR-77010", "PO-48020", "RC-1042", "HP-77310", "2500", "KG", "2026-11-12"),
    ),
    Certificate(
        "C11",
        ORRIN,
        "OE-QA-2651",
        "COA",
        D("2026-11-09"),
        "PO-48999",
        "RC-5120",
        "B",
        "OE-2651-C",
        N("50000"),
        "EA",
        D("2026-11-05"),
        None,
        "Mei Lin Zhou, Quality Engineer",
        _capacitor("9.8", "102", "1.9"),
        "PO number on the certificate does not exist",
    ),
    Certificate(
        "C12",
        CALDER,
        "CP-C-26-1219",
        "COA",
        D("2026-11-12"),
        "PO-48010",
        "RC-1042",
        "C",
        "CP-2611-19",
        N("5000"),
        "KG",
        D("2026-11-10"),
        D("2027-11-10"),
        "Dana Whitfield, QA Manager",
        _resin("36.1", "0.12", "82"),
        "Certificate arrived before the lot was received",
    ),
    Certificate(
        "C13",
        NORTHGATE,
        "NF-CC-55201",
        "COC",
        D("2026-11-08"),
        "PO-48011",
        "RC-2210",
        "B",
        "NF-1026-4502",
        N("15000"),
        "EA",
        D("2026-11-06"),
        None,
        "Ray Ostrowski, Quality Lead",
        _bolt("19.95", "28", "10"),
        "Certifies 15,000 pieces; 20,000 were received",
        template="COC_LETTER",
        receipt=_receipt(
            "GR-77013", "PO-48011", "RC-2210", "NF-1026-4502", "20000", "EA", "2026-11-13"
        ),
    ),
    Certificate(
        "C14",
        BEXLEY,
        "BA-8952",
        "COA",
        D("2026-11-13"),
        "PO-48012",
        "RC-3307",
        "A",
        "BX-H44301",
        N("400"),
        "EA",
        D("2026-11-10"),
        None,
        "Imogen Hale, Metallurgist",
        _bar("305", "262", None, "24.98"),
        "Elongation not reported",
        receipt=_receipt("GR-77014", "PO-48012", "RC-3307", "BX-H44301", "400", "EA", "2026-11-18"),
    ),
    Certificate(
        "C15",
        ORRIN,
        "OE-QA-2660",
        "COA",
        D("2026-11-12"),
        "PO-48013",
        "RC-5120",
        "B",
        "OE-2660-B",
        N("50000"),
        "EA",
        D("2026-11-09"),
        None,
        None,
        _capacitor("10.3", "95", "2.4"),
        "Signature line left blank",
        receipt=_receipt(
            "GR-77015", "PO-48013", "RC-5120", "OE-2660-B", "50000", "EA", "2026-11-17"
        ),
    ),
    Certificate(
        "C16",
        TAMSIN,
        "TC-QC-3412",
        "COA",
        D("2026-11-13"),
        "PO-48014",
        "RC-4415",
        "D",
        None,
        N("300"),
        "L",
        D("2026-11-11"),
        D("2027-05-11"),
        "Victor Amari, Technical Manager",
        _primer("1150", "60.9", "1.37"),
        "Lot number missing from the certificate",
        receipt=_receipt("GR-77016", "PO-48014", "RC-4415", "TC-26-3412", "300", "L", "2026-11-18"),
    ),
    Certificate(
        "C17",
        CALDER,
        "CP-C-26-1187",
        "COA",
        D("2026-11-05"),
        "PO-48001",
        "RC-1042",
        "C",
        "CP-2611-07",
        N("5000"),
        "KG",
        D("2026-11-03"),
        D("2027-11-03"),
        "Dana Whitfield, QA Manager",
        _resin("34.2", "0.11", "81"),
        "The C01 certificate sent again",
        receipt=_receipt(
            "GR-77001", "PO-48001", "RC-1042", "CP-2611-07", "5000", "KG", "2026-11-10"
        ),
    ),
    Certificate(
        "C18",
        ORRIN,
        "OE-QA-2672",
        "COA",
        D("2026-11-14"),
        "PO-48015",
        "RC-5120",
        "B",
        "OE-2672-A",
        N("50000"),
        "EA",
        D("2026-11-11"),
        None,
        "Mei Lin Zhou, Quality Engineer",
        _capacitor("10.0", "91", "1.0", leakage_lt=True),
        "Scanned copy; leakage reported as below 1.0",
        scanned=True,
        receipt=_receipt(
            "GR-77018", "PO-48015", "RC-5120", "OE-2672-A", "50000", "EA", "2026-11-19"
        ),
    ),
    Certificate(
        "C19",
        NORTHGATE,
        "NF-CC-55240",
        "COC",
        D("2026-11-14"),
        "PO-48016",
        "RC-2210",
        "B",
        "NF-1026-4519",
        N("20000"),
        "EA",
        D("2026-11-12"),
        None,
        "Ray Ostrowski, Quality Lead",
        _bolt("20.00", "34", "10", stated=None),
        "Scanned copy; hardness above the limit, no pass/fail column",
        template="COC_LETTER",
        scanned=True,
        receipt=_receipt(
            "GR-77019", "PO-48016", "RC-2210", "NF-1026-4519", "20000", "EA", "2026-11-19"
        ),
    ),
    Certificate(
        "C20",
        CALDER,
        "CP-C-26-1236",
        "COA",
        D("2026-11-16"),
        "PO-48017",
        "RC-1042",
        "C",
        "CP-2611-25",
        N("5000"),
        "KG",
        D("2026-11-13"),
        D("2027-11-13"),
        "Dana Whitfield, QA Manager",
        _resin("35.6", "0.10", "83"),
        "A product flyer is stapled to the certificate",
        extra_pages=("OTHER",),
        receipt=_receipt(
            "GR-77020", "PO-48017", "RC-1042", "CP-2611-25", "5000", "KG", "2026-11-20"
        ),
    ),
)

PO_LINES = (
    PoLine("PO-48001", 1, CALDER, "RC-1042", "C", N("5000"), "KG"),
    PoLine("PO-48002", 1, NORTHGATE, "RC-2210", "B", N("20000"), "EA"),
    PoLine("PO-48003", 1, BEXLEY, "RC-3307", "A", N("400"), "EA"),
    PoLine("PO-48004", 1, TAMSIN, "RC-4415", "D", N("300"), "L"),
    PoLine("PO-48005", 1, ORRIN, "RC-5120", "B", N("50000"), "EA"),
    PoLine("PO-48006", 1, CALDER, "RC-1042", "C", N("5000"), "KG"),
    PoLine("PO-48007", 1, BEXLEY, "RC-3307", "A", N("400"), "EA"),
    PoLine("PO-48008", 1, TAMSIN, "RC-4415", "D", N("200"), "L"),
    PoLine("PO-48009", 1, NORTHGATE, "RC-2210", "B", N("20000"), "EA"),
    PoLine("PO-48010", 1, CALDER, "RC-1042", "C", N("5000"), "KG"),
    PoLine("PO-48011", 1, NORTHGATE, "RC-2210", "B", N("20000"), "EA"),
    PoLine("PO-48012", 1, BEXLEY, "RC-3307", "A", N("400"), "EA"),
    PoLine("PO-48013", 1, ORRIN, "RC-5120", "B", N("50000"), "EA"),
    PoLine("PO-48014", 1, TAMSIN, "RC-4415", "D", N("300"), "L"),
    PoLine("PO-48015", 1, ORRIN, "RC-5120", "B", N("50000"), "EA"),
    PoLine("PO-48016", 1, NORTHGATE, "RC-2210", "B", N("20000"), "EA"),
    PoLine("PO-48017", 1, CALDER, "RC-1042", "C", N("5000"), "KG"),
    PoLine("PO-48020", 1, HALVARD, "RC-1042", "C", N("2500"), "KG"),
    PoLine("PO-48021", 1, CALDER, "RC-1042", "C", N("5000"), "KG", "CLOSED"),
)


def receipts() -> tuple[Receipt, ...]:
    """Every distinct receipt referenced by a certificate (the C17 resend shares C01's)."""
    seen: dict[str, Receipt] = {}
    for certificate in CERTIFICATES:
        if certificate.receipt is not None:
            seen.setdefault(certificate.receipt.receipt_number, certificate.receipt)
    return tuple(seen.values())
