"""Generate the synthetic supplier-certificate evaluation set in test-data/certificates (ADR 0011).

Run from the repository root (needs poppler's pdftoppm on PATH for the two scanned packets):

    uv run --with reportlab==5.0.1 --with pillow==12.3.0 \
        python -m scripts.generate_certificate_fixtures [output-directory]
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from scripts.certificate_fixtures.data import (
    APPROVED_SUPPLIERS,
    BUYER,
    BUYER_SITE,
    CERTIFICATES,
    PART_REVISIONS,
    PO_LINES,
    PRODUCTS,
    SPECS,
    SUPPLIERS,
    Certificate,
    Reading,
    receipts,
)
from scripts.certificate_fixtures.expected import decimal_text, expect, measurement_matches
from scripts.generate_brief_fixtures import boxed, degrade, mdy, wrap, write_csv

GRAY = colors.HexColor("#5A6472")
LIGHT = colors.HexColor("#EEF1F4")


def letterhead(pdf: canvas.Canvas, certificate: Certificate, title: str) -> float:
    width, height = letter
    supplier = SUPPLIERS[certificate.supplier]
    pdf.setFillColor(colors.HexColor(supplier.color))
    pdf.rect(0, height - 70, width, 70, fill=1, stroke=0)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 17)
    pdf.drawString(36, height - 36, supplier.name.upper())
    pdf.setFont("Helvetica", 8.5)
    pdf.drawString(36, height - 52, f"{supplier.address}  ·  {supplier.email}")
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(36, height - 98, title)
    return height - 110


def header_fields(pdf: canvas.Canvas, certificate: Certificate, top: float) -> float:
    po = certificate.po_printed or certificate.po_number
    rows = (
        (
            ("Certificate no.", certificate.certificate_number, 180),
            ("Date of issue", mdy(certificate.issue_date), 180),
            ("Customer", BUYER, 180),
        ),
        (
            ("Customer PO", po, 180),
            (
                "Customer part no. / rev.",
                f"{certificate.part_number}  Rev. {certificate.part_revision}",
                180,
            ),
            ("Lot / batch", certificate.lot_number or "", 180),
        ),
        (
            ("Product", PRODUCTS[certificate.part_number], 360),
            ("Quantity", f"{certificate.quantity:,} {certificate.unit}", 180),
        ),
        (
            ("Date of manufacture", mdy(certificate.manufacture_date), 180),
            (
                "Expiry date",
                mdy(certificate.expiry_date) if certificate.expiry_date else "N/A",
                180,
            ),
            ("Ship to", BUYER_SITE, 180),
        ),
    )
    y = top
    for row in rows:
        y -= 30
        x = 36.0
        for label, value, w in row:
            boxed(pdf, x, y, w, 30, label, value)
            x += w
    return y


def results_table(pdf: canvas.Canvas, readings: list[Reading], top: float, heading: str) -> float:
    width, _ = letter
    pdf.setFont("Helvetica-Bold", 10.5)
    pdf.drawString(36, top - 22, heading)
    columns = (0, 170, 260, 345, 430, 490)
    titles = ("Characteristic", "Method", "Specification", "Result", "Units", "Pass/Fail")
    show_stated = any(reading.stated is not None for reading in readings)
    y = top - 42
    pdf.setFillColor(LIGHT)
    pdf.rect(36, y - 4, width - 72, 15, fill=1, stroke=0)
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 8.5)
    for offset, title in zip(columns, titles, strict=True):
        if title == "Pass/Fail" and not show_stated:
            continue
        pdf.drawString(40 + offset, y, title)
    pdf.setFont("Helvetica", 9)
    for reading in readings:
        y -= 17
        value = f"< {reading.value}" if reading.comparator == "LT" else str(reading.value)
        if reading.comparator == "GT":
            value = f"> {reading.value}"
        if reading.unit == "psi":
            value = f"{reading.value:,}"
        cells = (
            reading.characteristic,
            reading.method,
            reading.supplier_limits,
            value,
            reading.unit,
            reading.stated or "",
        )
        for offset, cell in zip(columns, cells, strict=True):
            pdf.drawString(40 + offset, y, cell)
    return y


def signature(pdf: canvas.Canvas, certificate: Certificate, y: float, statement: str) -> None:
    y = wrap(pdf, statement, 36, y - 34, 104, 9)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(36, y - 26, "Authorized by:")
    pdf.line(110, y - 28, 330, y - 28)
    if certificate.signatory:
        pdf.setFont("Helvetica-Oblique", 11)
        pdf.drawString(116, y - 24, certificate.signatory.split(",")[0])
        pdf.setFont("Helvetica", 8.5)
        pdf.drawString(110, y - 40, certificate.signatory)
    pdf.setFont("Helvetica", 7)
    pdf.setFillColor(GRAY)
    pdf.drawString(
        36, 36, "SYNTHETIC TEST DATA: fictional manufacturer, suppliers, people, and values."
    )
    pdf.setFillColor(colors.black)


def page_coa(pdf: canvas.Canvas, certificate: Certificate) -> None:
    top = letterhead(pdf, certificate, "CERTIFICATE OF ANALYSIS")
    y = header_fields(pdf, certificate, top)
    here = [reading for reading in certificate.readings if reading.page == 1]
    y = results_table(pdf, here, y, "Test results")
    if any(reading.page == 2 for reading in certificate.readings):
        pdf.setFont("Helvetica-Oblique", 9)
        pdf.drawString(
            36,
            y - 20,
            f"Mechanical properties: see attached test report TR-{certificate.certificate_number}.",
        )
        y -= 20
    signature(
        pdf,
        certificate,
        y,
        "We certify that the material described above was manufactured and tested in accordance "
        "with the applicable specifications and that the results shown are those obtained on the "
        "lot supplied.",
    )


def page_coc_letter(pdf: canvas.Canvas, certificate: Certificate) -> None:
    _, height = letter
    top = letterhead(pdf, certificate, "Certificate of Conformance")
    po = certificate.po_printed or certificate.po_number
    body = (
        f"Date: {mdy(certificate.issue_date)}    Certificate {certificate.certificate_number}\n\n"
        f"To: {BUYER}, Receiving Inspection\n\n"
        f"This certifies that {certificate.quantity:,} {certificate.unit} of "
        f"{PRODUCTS[certificate.part_number]}, your part number {certificate.part_number} revision "
        f"{certificate.part_revision}, shipped against your purchase order {po}, lot "
        f"{certificate.lot_number or '(see label)'}, manufactured "
        f"{mdy(certificate.manufacture_date)}, "
        "conform to the drawing and purchase order requirements. Dimensional and hardness results "
        "for the lot are summarized below."
    )
    y = wrap(pdf, body, 36, top - 16, 100, 9.5)
    y = results_table(pdf, list(certificate.readings), y, "Inspection summary")
    signature(
        pdf, certificate, y, "Records are retained for ten years and are available on request."
    )
    del height


def page_test_report(pdf: canvas.Canvas, certificate: Certificate) -> None:
    _, height = letter
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(36, height - 54, f"Mechanical test report TR-{certificate.certificate_number}")
    pdf.setFont("Helvetica", 9)
    pdf.drawString(
        36,
        height - 70,
        f"{certificate.supplier} test laboratory · Heat/lot {certificate.lot_number} · "
        f"Tested {mdy(certificate.issue_date - timedelta(days=1))}",
    )
    readings = [reading for reading in certificate.readings if reading.page == 2]
    y = results_table(
        pdf, readings, height - 80, "Tensile test, longitudinal (specimen 1 of 2, average shown)"
    )
    pdf.setFont("Helvetica", 9)
    pdf.drawString(36, y - 26, "Laboratory accredited to ISO/IEC 17025 (certificate 4421.01).")


def page_packing_list(pdf: canvas.Canvas, certificate: Certificate) -> None:
    _, height = letter
    supplier = SUPPLIERS[certificate.supplier]
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(
        36, height - 54, f"{supplier.short} packing list PL-{certificate.certificate_number[-5:]}"
    )
    rows = (
        ("Ship date", mdy(certificate.issue_date + timedelta(days=2))),
        ("Customer PO", certificate.po_printed or certificate.po_number),
        ("Item", f"{certificate.part_number} Rev. {certificate.part_revision}"),
        ("Lot", certificate.lot_number or ""),
        ("Cartons", "8 x 2,500 EA"),
        ("Total", f"{certificate.quantity:,} {certificate.unit}"),
        ("Carrier", "Midland Freight, PRO 5531-0947"),
    )
    y = height - 84
    for label, value in rows:
        pdf.setFont("Helvetica-Bold", 9.5)
        pdf.drawString(36, y, label)
        pdf.setFont("Helvetica", 9.5)
        pdf.drawString(150, y, value)
        y -= 16


def page_email(pdf: canvas.Canvas, certificate: Certificate, sent: date) -> None:
    width, height = letter
    supplier = SUPPLIERS[certificate.supplier]
    subject = f"Deviation request: lot {certificate.lot_number}, PO {certificate.po_number}"
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(40, height - 50, subject)
    pdf.line(40, height - 58, width - 40, height - 58)
    y = height - 76
    for label, value in (
        ("From:", f"{supplier.contact} <{supplier.email}>"),
        ("To:", "Receiving Inspection <receiving@ridgeway-components.example>"),
        ("Date:", sent.strftime("%a, %b %d, %Y").replace(" 0", " ")),
        ("Subject:", subject),
    ):
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(40, y, label)
        pdf.setFont("Helvetica", 9)
        pdf.drawString(100, y, value)
        y -= 13
    pdf.line(40, y + 3, width - 40, y + 3)
    wrap(pdf, certificate.deviation_email or "", 40, y - 14, 98, 10)


def page_flyer(pdf: canvas.Canvas, certificate: Certificate) -> None:
    width, height = letter
    supplier = SUPPLIERS[certificate.supplier]
    pdf.setFillColor(colors.HexColor(supplier.color))
    pdf.rect(0, height - 300, width, 300, fill=1, stroke=0)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 30)
    pdf.drawString(48, height - 140, "New for 2027:")
    pdf.drawString(48, height - 180, "low-warp PA66 grades")
    pdf.setFillColor(colors.black)
    wrap(
        pdf,
        f"Ask your {supplier.short} account manager about our new low-warp compounds for thin-wall "
        "housings, now available in black and natural. Free sample bags for qualified projects.",
        48,
        height - 340,
        90,
        12,
    )


def render(certificate: Certificate, path: Path) -> list[str]:
    pdf = canvas.Canvas(str(path), pagesize=letter)
    pdf.setTitle(f"Supplier certificate {certificate.certificate_id}")
    pdf.setAuthor("Synthetic test data")
    if certificate.template == "COC_LETTER":
        page_coc_letter(pdf, certificate)
    else:
        page_coa(pdf, certificate)
    pdf.showPage()
    segments = ["CERTIFICATE"]
    for extra in certificate.extra_pages:
        if extra == "TEST_REPORT":
            page_test_report(pdf, certificate)
        elif extra == "PACKING_LIST":
            page_packing_list(pdf, certificate)
        else:
            page_flyer(pdf, certificate)
        pdf.showPage()
        segments.append(extra)
    if certificate.deviation_email:
        page_email(pdf, certificate, certificate.issue_date + timedelta(days=3))
        pdf.showPage()
        segments.append("CORRESPONDENCE")
    pdf.save()
    if certificate.scanned:
        degrade(path, seed=int(certificate.certificate_id[1:]))
    return segments


def main(argv: list[str]) -> None:
    root = Path(argv[1] if len(argv) > 1 else "test-data/certificates")
    packets = root / "packets"
    packets.mkdir(parents=True, exist_ok=True)
    write_csv(
        root / "po_lines.csv",
        [
            "po_number",
            "line_number",
            "supplier",
            "part_number",
            "revision",
            "quantity",
            "unit",
            "status",
        ],
        [
            [
                p.po_number,
                p.line_number,
                p.supplier,
                p.part_number,
                p.revision,
                p.quantity,
                p.unit,
                p.status,
            ]
            for p in PO_LINES
        ],
    )
    write_csv(
        root / "goods_receipts.csv",
        [
            "receipt_number",
            "po_number",
            "part_number",
            "lot_number",
            "quantity",
            "unit",
            "received_date",
            "status",
        ],
        [
            [
                r.receipt_number,
                r.po_number,
                r.part_number,
                r.lot_number,
                r.quantity,
                r.unit,
                r.received,
                r.status,
            ]
            for r in receipts()
        ],
    )
    write_csv(
        root / "part_revisions.csv",
        ["part_number", "revision", "status", "description", "min_shelf_life_days"],
        [
            [r.part_number, r.revision, r.status, r.description, r.min_shelf_life_days or ""]
            for r in PART_REVISIONS
        ],
    )
    write_csv(
        root / "spec_characteristics.csv",
        [
            "part_number",
            "revision",
            "characteristic",
            "aliases",
            "unit",
            "lower_limit",
            "upper_limit",
        ],
        [
            [
                s.part_number,
                s.revision,
                s.characteristic,
                ";".join(s.aliases),
                s.unit,
                decimal_text(s.lower),
                decimal_text(s.upper),
            ]
            for s in SPECS
        ],
    )
    write_csv(
        root / "approved_suppliers.csv",
        ["supplier", "part_number", "status"],
        [[a.supplier, a.part_number, a.status] for a in APPROVED_SUPPLIERS],
    )
    seen: list[Certificate] = []
    rows: list[list[object]] = []
    for certificate in sorted(
        CERTIFICATES, key=lambda item: (item.issue_date, item.certificate_id)
    ):
        name = f"{certificate.certificate_id}_certificate.pdf"
        segments = render(certificate, packets / name)
        expected = expect(certificate, segments, seen)
        seen.append(certificate)
        rows.append(
            [
                certificate.certificate_id,
                name,
                len(segments),
                ";".join(segments),
                "degraded_image_only" if certificate.scanned else "clean_digital",
                certificate.template,
                certificate.supplier,
                certificate.certificate_number,
                certificate.certificate_type,
                certificate.issue_date,
                certificate.po_number,
                certificate.part_number,
                certificate.part_revision,
                certificate.lot_number or "",
                certificate.quantity,
                certificate.unit,
                certificate.manufacture_date or "",
                certificate.expiry_date or "",
                certificate.signatory or "",
                str(certificate.deviation_email is not None).lower(),
                json.dumps(measurement_matches(certificate.readings)),
                certificate.receipt.receipt_number if certificate.receipt else "",
                expected.queue,
                ";".join(expected.flags),
                expected.reason,
                certificate.edge_case,
            ]
        )
    rows.sort(key=lambda row: str(row[0]))
    write_csv(
        root / "ground_truth.csv",
        [
            "certificate_id",
            "packet_file",
            "page_count",
            "segments",
            "scan_quality",
            "template",
            "supplier_name",
            "certificate_number",
            "certificate_type",
            "issue_date",
            "po_number",
            "part_number",
            "part_revision",
            "lot_number",
            "quantity",
            "quantity_unit",
            "manufacture_date",
            "expiry_date",
            "signatory",
            "deviation_requested_in_correspondence",
            "measurements",
            "receipt_number",
            "expected_queue",
            "flags",
            "route_reason",
            "edge_case",
        ],
        rows,
    )
    sys.stdout.write(f"Wrote {len(rows)} certificates to {root}\n")


if __name__ == "__main__":
    main(sys.argv)
