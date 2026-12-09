# Supplier Certificate Slice Scope

Governed by [ADR 0011](adr/0011-supplier-certificate-document-type.md) and the domain-pack design
in [ADR 0009](adr/0009-campaign-brief-document-type-and-domain-packs.md). The constitution and
earlier scopes still apply unless this document says otherwise.

## Outcome

A supplier's certificate of analysis or conformance for an incoming lot at the fictional
manufacturer Ridgeway Components crosses the same durable graph as the other document types:
segmentation, extraction of the certificate with its measurements and evidence, a purchase-order
lookup, deterministic SC rules that compute conformance against the released specification, a
versioned queue assignment, and application-owned human review. Every certificate requires a human
decision. On approval the outbox carries a lot decision: release or hold.

## Pipeline flow

```
upload (or SharePoint intake) → inspect → classify (SUPPLIER_CERTIFICATE)
       → segment_certificate_packet        page labels
       → extract_certificate_from_text | extract_certificate_from_visual_content
       → lookup_po_line                    (optional, advisory)
       → validate_candidate                SC rules, advisory
       → submit_recommendation
parent graph → authoritative SC rules → certificate-routing-v1 decision → review task
review → approve → lot_decision outbox event (RELEASE or HOLD, with any nonconformance)
```

## Page segments

`CERTIFICATE`, `TEST_REPORT`, `PACKING_LIST`, `CORRESPONDENCE`, `OTHER`; one label per page, at
most 20 pages.

## Certificate contract (`supplier-certificate-v1`)

Header fields, each an `ExtractedField`:

| Field | Type | Notes |
|---|---|---|
| `supplier_name` | str | As printed on the certificate |
| `certificate_number` | str | |
| `certificate_type` | `COA` or `COC` | Analysis (measured values) or conformance (statement, often with dimensions) |
| `issue_date` | date | |
| `po_number` | str | The buyer's purchase order as printed |
| `part_number` | str | The buyer's part number, not the supplier's catalog number |
| `part_revision` | str | |
| `lot_number` | str | Lot, batch, or heat number |
| `quantity` | decimal | Quantity certified |
| `quantity_unit` | str | |
| `manufacture_date` | date | |
| `expiry_date` | date | Shelf-life expiry, when printed |
| `signatory` | str | Name and title of the person who signed; null when the signature line is blank |
| `deviation_requested_in_correspondence` | bool | True only when a separate email asks the buyer to accept material outside specification |

Measurements: up to 60 items, each with `characteristic` (as printed), `value` (decimal),
`comparator` (`EQ`, `LT` for "< x", `GT` for "> x"), `unit` (as printed), `method`,
`stated_result` (`PASS`, `FAIL`, or null when the certificate states none), source page, evidence,
and confidence.

## Reference data

| Table | Source system | Contents |
|---|---|---|
| Purchase-order lines | ERP | PO number, line, supplier, part number, revision ordered, quantity, unit, status |
| Goods receipts | ERP | Receipt number, PO, part, lot, quantity received, unit, received date, status |
| Part revisions | PLM | Part number, revision, status (`RELEASED` or `SUPERSEDED`), description, minimum remaining shelf life in days |
| Specification characteristics | PLM | Part, revision, characteristic, aliases, unit, lower limit, upper limit |
| Approved suppliers | Quality | Supplier, part, status (`APPROVED`, `CONDITIONAL`, `DISQUALIFIED`) |

Matching is forgiving about formatting and strict about meaning:

- PO numbers match on their digits ("PO 48001", "48001", and "PO-48001" are the same PO).
- Part numbers, lots, and revisions match case-insensitively without spaces; "Rev. C" is "C".
- Supplier names match after dropping case, punctuation, and legal suffixes (Inc, LLC, Ltd, Co,
  Corp, GmbH).
- A reported characteristic matches a specification characteristic when its normalized name equals
  the specification name or an alias, or begins with it ("Melt Flow Index (230 °C/2.16 kg)" is "Melt
  flow index").
- Units are compared after normalizing spelling only: case, spaces, `µ`→`u`, `micron`→`um`,
  `cps` and `mPa·s`→`cP`, `Ω`→`ohm`. There is no unit conversion.

The **specification revision** is the revision on the purchase-order line when the line is found;
otherwise the latest released revision of the certified part. Values are always compared with what
was ordered.

## Certificate rules v1

| ID | Rule | Outcome when violated |
|---|---|---|
| SC-001 | The purchase order exists. | FAIL `PO_NOT_FOUND` |
| SC-002 | The certificate's supplier is the PO's supplier. | FAIL `SUPPLIER_MISMATCH` |
| SC-003 | The certified part is on the PO. | FAIL `PART_NOT_ON_PO` |
| SC-004 | A goods receipt exists for this PO, part, and lot. | REVIEW `NO_MATCHING_RECEIPT` |
| SC-005 | The certified quantity covers the received quantity (same unit). | REVIEW `QUANTITY_MISMATCH` |
| SC-006 | The certificate's revision is the PO line's revision, and that revision is released. | REVIEW `REVISION_MISMATCH` or `REVISION_NOT_RELEASED` |
| SC-007 | The supplier is approved (or conditionally approved) for the part. | REVIEW `SUPPLIER_NOT_APPROVED` |
| SC-008 | Certificate number, issue date, PO, part, lot, quantity, and at least one measurement are present. | REVIEW `CERTIFICATE_INCOMPLETE` |
| SC-009 | The certificate is signed. | REVIEW `NOT_SIGNED` |
| SC-010 | Every characteristic of the specification revision is reported. | REVIEW `CHARACTERISTIC_MISSING` |
| SC-011 | Every reported characteristic's unit matches the specification's unit. | REVIEW `UNIT_MISMATCH` |
| SC-012 | Every reported value with a matching unit is within its limits (computed). | FAIL `OUT_OF_SPEC` |
| SC-013 | The supplier's stated result agrees with the computed result. | REVIEW `STATED_RESULT_CONFLICT` |
| SC-014 | Remaining shelf life at receipt meets the part's minimum. | REVIEW `SHELF_LIFE_SHORT` |
| SC-015 | No correspondence asks to accept material outside specification. | REVIEW `DEVIATION_REQUESTED` |
| SC-016 | No earlier non-rejected certificate has the same supplier and certificate number, or the same PO, part, and lot. | REVIEW `DUPLICATE_CERTIFICATE` |
| SC-017 | Manufacture date ≤ issue date ≤ today, and expiry is after manufacture. | FAIL `DATES_INVALID` |
| SC-018 | Supplier, PO, part, and lot meet their confidence threshold (0.70). | REVIEW `CRITICAL_FIELD_LOW_CONFIDENCE` |
| SC-019 | Every measurement meets its confidence threshold (0.70). | REVIEW `MEASUREMENT_LOW_CONFIDENCE` |
| SC-020 | Every page has a supported segment label. | REVIEW `UNSUPPORTED_SEGMENT` |

A `LT` reading passes only against an upper limit at or above it and no lower limit; a `GT` reading
passes only against a lower limit at or below it and no upper limit. Limits are inclusive.

## Queue routing: `certificate-routing-v1` (first match wins)

| Priority | Condition | Queue |
|---|---|---|
| 1 | Any of SC-007, SC-011, SC-012, SC-013, SC-014, SC-015, SC-019 | `QUALITY_REVIEW` |
| 2 | SC-016 | `DUPLICATE_REVIEW` |
| 3 | SC-006 | `ENGINEERING_REVIEW` |
| 4 | Any of SC-001 to SC-005 | `PURCHASING_REVIEW` |
| 5 | Any of SC-008, SC-009, SC-010 | `NEEDS_SUPPLIER_INFO` |
| 6 | Any of SC-017, SC-018, SC-020 | `RECEIVING_REVIEW` |
| 7 | Otherwise | `READY_TO_RELEASE` |

Quality outranks duplicates on purpose. A resent certificate whose values are out of
specification still goes to the people who decide whether to hold the lot. A measurement the model
read with low confidence also goes to quality, because a misread value could hide a failure.

## Tools added to the registry

| Tool | Input | Output | Limits |
|---|---|---|---|
| `segment_certificate_packet` | identity; `inspection_completed=true` | one label per page | `SUPPLIER_CERTIFICATE` only; once per run |
| `extract_certificate_from_text` | identity; attempt 1–3 | extraction-run/candidate IDs, completeness, reasons | Requires segmentation; shares the extraction counter |
| `extract_certificate_from_visual_content` | identity; attempt 1–3 | as above, `VISUAL` | Same; for scanned certificates |
| `lookup_po_line` | identity; bounded PO number; optional part number | match flag, PO line reference, supplier, revision, status | Maximum two calls; read-only |

## Persistence

New tables: `po_lines`, `goods_receipts`, `part_revisions`, `spec_characteristics`,
`approved_suppliers`, `certificate_intake_keys`, `external_document_sources` (the SharePoint item a
document came from), and `integration_cursors` (the SharePoint delta link). Page segments, routing
decisions, re-routes, and review reuse the shared tables; their label and queue constraints widen to
include the certificate values. Reference data loads with an audited, idempotent loader and a local
Compose job.

## Decision confidence: `decision-confidence-certificates-v1`

Classification 0.10, required-field completeness 0.15, critical-field confidence 0.15, evidence
coverage 0.10, order match (SC-001 to SC-005 all passing) 0.15, specification conformance (SC-010 to
SC-014 all passing) 0.25, rule score 0.10.

## Review

The generic review API and screens serve the pack: queue rows summarize supplier, part and lot,
PO, issue date, and measurement count. The workbench shows the measurement table with each reading
beside its specification limits and unit, and marks out-of-specification values, unit mismatches,
stated-result conflicts, and missing characteristics. It receives the specification for the part's
revision as read-only context. Reviewers correct header fields and individual readings with
list-item paths: `measurements[2].value`, `measurements[2].unit`, `measurements[2].comparator`.
Service levels: `INTAKE_CERTIFICATES_SLA_QUALITY_HOURS` (4), `INTAKE_CERTIFICATES_SLA_READY_HOURS`
(8), and `INTAKE_CERTIFICATES_SLA_STANDARD_HOURS` (24).

## Approved lot decisions

Approval emits `DOCUMENT_APPROVED` with:

- `lot_decision` (`lot-decision-v1`): decision (`RELEASE` or `HOLD`), the failing reason codes,
  supplier, certificate number, PO, part, revision, lot, quantity and unit, goods receipt, every
  measurement with its limits and computed result, and a `nonconformance` block when any
  specification rule failed.
- `source_file`, when the certificate arrived through SharePoint: the drive and item to file back.

A lot is released only when every rule passes on the reviewed data. Approving a certificate in
`QUALITY_REVIEW` records the reviewed data and produces a hold with a nonconformance; it never
releases out-of-specification material.

## Microsoft adapters (optional)

| Adapter | Where it runs | What it does |
|---|---|---|
| SharePoint intake | `sharepoint-intake` worker | Polls a document library folder with Graph delta queries, downloads new or changed PDFs, and submits them through the intake service with an idempotency key per item version |
| Fabric reference data | `load_certificate_reference --source fabric` | Reads the five reference views from a Fabric SQL analytics endpoint and loads them with the same validation and audit as the CSV loader |
| SharePoint filing and Dynamics 365 | Integration worker | On approval, moves the certificate into a Released or On hold folder and sets metadata columns; posts the lot decision to a configured Dynamics 365 OData entity |

Setup is in [docs/microsoft-integration.md](microsoft-integration.md).

## Evaluation

`test-data/certificates`: 20 synthetic certificate packets with reference data and ground truth,
generated by `scripts/generate_certificate_fixtures.py`. The live diagnostic reports page labels,
header-field accuracy, measurement precision and recall (characteristic, value, unit), queue
agreement, and two hard gates: zero false `READY_TO_RELEASE`, and every certificate with a value out
of specification in `QUALITY_REVIEW`.

## Deliberately deferred

Unit conversion, sampling plans and skip-lot inspection, statistical process control, supplier
scorecards, automatic release in any system, and any automatic contact with a supplier.
