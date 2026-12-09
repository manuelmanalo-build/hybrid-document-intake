# Supplier certificate evaluation set

Twenty synthetic supplier certificates for the fictional manufacturer Ridgeway Components, used by
the supplier-certificate slice ([ADR 0011](../../docs/adr/0011-supplier-certificate-document-type.md),
[scope](../../docs/certificate-intake-scope.md)). Every supplier, person, part, lot, and value is
invented.

Regenerate from the repository root (needs poppler's `pdftoppm` for the two scanned packets):

```bash
uv run --with reportlab==5.0.1 --with pillow==12.3.0 python -m scripts.generate_certificate_fixtures
```

| File | Contents |
|---|---|
| `packets/C01_certificate.pdf` … `C20_certificate.pdf` | Certificates of analysis and conformance, with some test reports, packing lists, emails, and one flyer |
| `po_lines.csv` | 19 purchase-order lines (ERP): supplier, part, revision ordered, quantity, status |
| `goods_receipts.csv` | 17 receipts into quarantine (ERP): PO, part, lot, quantity, date |
| `part_revisions.csv` | 8 part revisions (PLM) with release status and minimum remaining shelf life |
| `spec_characteristics.csv` | 22 specification characteristics (PLM) with aliases, unit, and limits |
| `approved_suppliers.csv` | 6 approved-supplier entries (quality), one disqualified |
| `ground_truth.csv` | Printed header fields, readings (JSON), flags, expected queue, and edge case |

Evaluation runs with a fixed "today" of 2026-11-24.

## Edge cases

| Certificate | Tests | Expected queue |
|---|---|---|
| C01 | Clean resin certificate of analysis | READY_TO_RELEASE |
| C02 | Conformance letter with a packing list; PO printed as digits only | READY_TO_RELEASE |
| C03 | Mechanical results on a separate test report page | READY_TO_RELEASE |
| C04 | Moisture over the limit, marked PASS against the supplier's looser limit | QUALITY_REVIEW |
| C05 | Viscosity out of specification; an email asks for a deviation | QUALITY_REVIEW |
| C06 | Strength reported in psi; the specification is in MPa | QUALITY_REVIEW |
| C07 | Supplier marks ESR FAIL against an internal limit; the value meets the specification | QUALITY_REVIEW |
| C08 | Old stock: 91 days of shelf life left at receipt, 120 required | QUALITY_REVIEW |
| C09 | Certified to revision A; the PO orders revision B | ENGINEERING_REVIEW |
| C10 | Second-source supplier disqualified for the part | QUALITY_REVIEW |
| C11 | PO number on the certificate does not exist | PURCHASING_REVIEW |
| C12 | Certificate arrived before the lot was received | PURCHASING_REVIEW |
| C13 | Certifies 15,000 pieces; 20,000 were received | PURCHASING_REVIEW |
| C14 | Elongation not reported | NEEDS_SUPPLIER_INFO |
| C15 | Signature line left blank | NEEDS_SUPPLIER_INFO |
| C16 | Lot number missing | NEEDS_SUPPLIER_INFO |
| C17 | The C01 certificate sent again | DUPLICATE_REVIEW |
| C18 | Scanned copy; leakage reported as "< 1.0" | READY_TO_RELEASE |
| C19 | Scanned copy; hardness above the limit, no pass/fail column | QUALITY_REVIEW |
| C20 | A product flyer stapled to the certificate | RECEIVING_REVIEW |
