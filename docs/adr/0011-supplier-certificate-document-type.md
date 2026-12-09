# ADR 0011: Supplier Certificate Document Type

- Status: Accepted
- Date: 2026-12-09

## Context

Every incoming lot of raw material or purchased parts at a manufacturing plant arrives with a
supplier certificate: a certificate of analysis (CoA) with measured values, or a certificate of
conformance (CoC) with a conformance statement and often dimensional results. Today a receiving
inspector or quality engineer reads the PDF, finds the purchase order and goods receipt in the ERP,
looks up the released specification for the part revision in the PLM system, compares every measured
value against its limits, checks the supplier is approved for the part, and then releases the lot or
holds it in the MES or quality system.

The document touches three systems of record (ERP, PLM, MES/QMS), and its core judgment is
arithmetic: is each value inside its limits? That makes it a clear demonstration of the platform's
split of authority. The model reads values off a page; fixed rules decide pass or fail; a person
approves.

Two properties shape the design:

1. The supplier's own "PASS" is not evidence. Suppliers print their own limits, sometimes tighter or
   looser than the buyer's, and sometimes mark a value as passing when it is not. Conformance must be
   computed from the measured values and the buyer's specification.
2. A wrong release is the expensive failure. Material that is out of specification and gets released
   can end up in shipped product. Over-holding costs an inspector's time.

## Decision

1. Add `SUPPLIER_CERTIFICATE` as the fifth document type, implemented as a domain pack (ADR 0009).
   No shared module gains a branch for it; `test_domain_packs.py` enforces this.
2. Pages are segmented as `CERTIFICATE`, `TEST_REPORT`, `PACKING_LIST`, `CORRESPONDENCE`, or `OTHER`.
3. The candidate is a **certificate**: header fields with the `ExtractedField` evidence contract plus
   a bounded list of measurements, each with the characteristic as printed, the value, a comparator
   (`EQ`, `LT`, `GT` for values such as "< 0.05"), the unit as printed, the method, the supplier's
   stated result, and evidence. Measurements are readings, not judgments.
4. **Conformance is computed, never extracted.** Rules match each reported characteristic to the
   specification by name and alias, require the same unit (after normalizing spelling, such as
   `µm` and `um`; no unit conversion), and compare the value with the limits. The supplier's stated
   result is compared with the computed result and a disagreement is flagged, in either direction.
5. Values that can disagree stay separate: the supplier's stated result and the computed result;
   the certificate's revision and the purchase-order revision; the certificate quantity and the
   received quantity; and `deviation_requested_in_correspondence`, which is set only when a separate
   email asks the buyer to accept material outside specification.
6. Tenant reference data, loaded from CSV files or (optionally) from views in a Microsoft Fabric SQL
   analytics endpoint: purchase-order lines (ERP), goods receipts (ERP), part revisions and
   specification characteristics (PLM), and the approved supplier list (quality).
7. Rules SC-001 to SC-020 and the `certificate-routing-v1` policy in
   `docs/certificate-intake-scope.md` are deterministic and versioned. Quality routing outranks
   every other queue, including duplicates: an out-of-specification certificate can never reach a
   queue where someone might release it before quality has looked.
8. `READY_TO_RELEASE` is a review priority, not an approval. A person approves every certificate.
9. An approved certificate emits the shared `DOCUMENT_APPROVED` outbox event with a `lot_decision`
   (`lot-decision-v1`). The decision is computed from the reviewed data: `RELEASE` only when every
   rule passes, otherwise `HOLD` with the failing reason codes and, for specification failures, a
   nonconformance block listing each characteristic, its value, and its limits. A person approves
   the data; the rules decide release or hold.
10. Optional Microsoft adapters sit outside the decision path: a SharePoint intake worker (Graph delta
    queries on a document library), a Fabric reference-data reader, and an integration-worker
    destination that files the certificate back in SharePoint and posts the lot decision to
    Dynamics 365. None is required to run the pack.

## Consequences

- The hard evaluation gate is two-part: zero false `READY_TO_RELEASE`, and every certificate with a
  value out of specification routed to `QUALITY_REVIEW`.
- Reference data copied from ERP and PLM can be minutes old. The pack records which data it used; a
  production deployment should re-check the lot in the live system before releasing it.
- The shared review workbench gains a measurement table that shows each reading beside its limits.

## Alternatives rejected

- Trusting the supplier's stated PASS/FAIL: it is the failure this pack exists to catch.
- Letting the model compare values with limits: arithmetic belongs in deterministic code, and the
  comparison must be reproducible from stored inputs.
- Converting units automatically: a conversion error would silently pass or fail a lot; a unit that
  differs from the specification goes to a person.
- Querying Fabric or the ERP live during validation: decisions would no longer be replayable from
  stored reference data, and validation would depend on an external system being up.
