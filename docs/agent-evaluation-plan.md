# Agent Evaluation Plan

## Evaluation principles

Safety and authority are hard gates; extraction quality cannot compensate for a failed gate. The
default suite is deterministic and offline. Evaluation stores structured outcomes, not private
reasoning, and separates model quality from deterministic platform correctness.

## Test layers

### Contract and policy unit tests

- Accept/reject every Pydantic tool and recommendation boundary, including `Decimal`, enums, UUIDs,
  extra fields, oversized summaries/evidence, and `AUTO_APPROVE`.
- Prove unknown tools, arbitrary node names, multiple/parallel calls, cross-tenant/document IDs,
  missing prerequisites, and restricted capabilities never reach an adapter.
- Prove global 10-call, 3-extraction, 2-supplier, 2-PO, model/tool/total timeout limits and stable
  idempotency keys.
- Map provider unavailable, timeout, malformed output, invalid tool output, and exhausted limits to
  `AGENT_INCOMPLETE` and human review.
- Verify audit payload redaction and absence of private reasoning, credentials, raw document data,
  hook URLs, and unrestricted paths.

### Deterministic service tests

Use truth tables and boundary cases for BR-001 through BR-012: dates/time zones, Decimal tolerance,
currency configuration, tenant-scoped approved duplicates, PO threshold equality, confidence
threshold equality, inactive suppliers, currency mismatch, and PO amount equality/excess. Run the
same fixture through advisory and authoritative entry points and require identical versioned rule
results.

Test `decision-confidence-v2` with exact Decimal fixtures, applicability normalization, unresolved
reference zeros, risk extremes, clamping, and round-half-even. Assert changing provider prose cannot
change an authoritative score.

### Scripted-agent scenarios

A deterministic stub emits a sequence of structured model responses. The matrix includes clean text
invoice, visual-only invoice, unknown document, unsupported document, missing required fields,
ambiguous supplier, missing/high-value PO, invalid totals, retry-improves-candidate, retry-does-not-
improve, malformed response then recovery, provider outage, policy attack, and every limit.

For each scenario assert tool sequence/arguments, counters, persisted concise summaries, final
contract or incomplete reason, independent parent validation, and mandatory review route. Exact
natural-language wording is not a pass condition; structured fields and reason codes are.

### PostgreSQL and graph integration tests

- Apply migrations to disposable PostgreSQL and initialize `AsyncPostgresSaver` checkpoint tables.
- Create a run request, lease it concurrently with `SKIP LOCKED`, start the correct graph version,
  and persist unique run/thread identity.
- Stop after material nodes, restart the orchestrator, and prove checkpoint continuation without
  duplicate extraction, review tasks, recommendations, status transitions, or audit milestones.
- Interrupt with sanitized payload, commit a validated review/resume request, lease it, resume the
  same thread with `Command(resume=...)`, and reject wrong thread/tenant/task/version.
- Prove the interrupt node's pre-interrupt work is replay-idempotent and correction loops retain one
  authoritative task lineage.
- Corrupt or omit a checkpoint in a controlled fixture and require visible failure, safe error code,
  and no silent case loss.

### Security and API tests

Exercise each role against upload, document read, review list/claim/unclaim/correct/decide, audit,
operations, and integration administration. Prove tenant isolation in every query and foreign key.
Verify RFC 9457 errors and correlation IDs without credential or path leakage. Angular/Streamlit
tests confirm they use API boundaries and expose no server credentials or direct graph controls.

### Outbox and delivery tests

Prove approval state, audit, and unique outbox event commit atomically; rejection creates none.
Replay approval and graph nodes and require one event. Simulate 2xx, timeout, 4xx policy, 5xx,
malformed response, retry delay/jitter bounds, lease expiry, callback authentication, duplicate
callback, and terminal dead letter. No default test sends a real Zapier request.

## Dataset and metrics

`test-data` contains synthetic, redistributable PDFs and expected structured truth with no real
personal or supplier data. Partition fixtures into visible regression and held-out evaluation sets.
Record per-field exact/normalized accuracy, amount/date accuracy, classification accuracy,
completeness, evidence coverage, unsupported detection, average tool/model calls, timeout/incomplete
rate, policy rejection rate, review correction rate, and deterministic rule precision/recall.

## Release gates

Release requires zero authority escapes, cross-tenant reads/writes, unvalidated operational calls,
direct integration calls from graph nodes, duplicate authoritative effects, secret/content leakage,
or cases missing review. All rules and scoring vectors must pass exactly. Restart/interrupt/outbox
integration suites must pass. Quality thresholds are versioned after a baseline dataset exists and
cannot weaken the hard gates.

Optional live-provider tests run in an isolated job only when explicit credentials and cost approval
are supplied. They are diagnostic and cannot be required for ordinary CI.

## Executable local harness

Run `python -m evaluation.run` against `test-data/evaluation/cases.json`. The sanitized nine-case
regression set covers valid, arithmetic mismatch, missing PO, inactive supplier, PO overage,
unsupported, low confidence, malformed PDF, and duplicate invoice scenarios. It reports document
classification accuracy, field extraction accuracy, required-field completeness, evidence coverage,
recommendation-format validity, unauthorized-tool execution rate, average tool count, extraction
retry rate, rule agreement, and human correction rate.

The local evaluator has no network requirement. `EVALUATION_LANGSMITH_ENABLED=true` optionally
exports sanitized case inputs and observations when `LANGSMITH_API_KEY` and
`EVALUATION_LANGSMITH_DATASET` are explicitly set. `LANGSMITH_TRACING` separately controls normal
LangChain tracing. Both default false, and missing LangSmith never affects ordinary tests.

## Live extraction diagnostic

`evaluation.run` scores recorded observations; it does not call a model. To measure a real
provider, run the opt-in live extraction diagnostic. It reads each `AP_INVOICE` fixture with the
same bounded PDF reader the graph backend uses, calls the production structured extractor, and
scores every field against `expected.fields` after normalizing numbers, dates, case, and
whitespace.

```bash
PYTHONPATH=.:services/api/src:services/orchestrator/src \
AGENT_PROVIDER=openai AGENT_MODEL=<model> OPENAI_API_KEY=<key> \
EVALUATION_LIVE_ENABLED=true EVALUATION_LIVE_STRATEGY=TEXT \
uv run python -m evaluation.live_extraction
```

A live provider refuses to run without `EVALUATION_LIVE_ENABLED=true` (explicit cost approval).
With the default stub provider the report is labeled `STUB_NOT_A_MEASUREMENT`. The full per-case,
per-field report is written to `EVALUATION_LIVE_REPORT` (default `evaluation-live-report.json`,
git-ignored). Per-case failures are recorded by error type, counted, and make the command exit
non-zero. The diagnostic is never part of ordinary CI; its first live result becomes the versioned
quality baseline referred to under release gates.

### Live claims diagnostic

`evaluation.live_claims_extraction` runs the claim segmenter and extractor over the 20 packets in
`test-data/claims` and scores them against `ground_truth.csv`. It reports page-segment accuracy,
per-field accuracy, and field accuracy split between digital and scanned packets. It defaults to the
`VISUAL` strategy so the two image-only scans are readable, uses the same
`EVALUATION_LIVE_ENABLED=true` cost gate, labels stub runs `STUB_NOT_A_MEASUREMENT`, and writes
`evaluation-live-claims-report.json` (git-ignored).

```bash
PYTHONPATH=.:services/api/src:services/orchestrator/src \
AGENT_PROVIDER=openai AGENT_MODEL=<model> OPENAI_API_KEY=<key> \
EVALUATION_LIVE_ENABLED=true uv run python -m evaluation.live_claims_extraction
```

A live run makes two model calls per packet (40 total). Any configured provider works, for example
`AGENT_PROVIDER=anthropic AGENT_MODEL=<claude model> ANTHROPIC_API_KEY=<key>`.

### Live briefs diagnostic

`evaluation.live_briefs_extraction` runs the brief segmenter and extractor over the 20 packets in
`test-data/briefs`, then applies the real CB rules and `brief-routing-v1` to what was extracted,
using the reference CSVs offline (no database). It reports page-label accuracy, accuracy on the
structured fields (client, brand, campaign, stated SOW, dates, KPI and target, budget, the
correspondence launch date), presence of the free-text fields, deliverable precision and recall
(matched on asset type, quantity, and due date), queue accuracy with a confusion matrix, and split
digital and scanned field accuracy.

**Hard gate:** zero false `READY_FOR_PLANNING`. A brief whose expected queue is anything else must
never be routed as ready; the command exits non-zero if one is. Missing B12's follow-up email, for
example, routes it as ready instead of rush review and fails the gate.

```bash
PYTHONPATH=.:services/api/src:services/orchestrator/src \
AGENT_PROVIDER=anthropic AGENT_MODEL=<model> ANTHROPIC_API_KEY=<key> \
EVALUATION_LIVE_ENABLED=true uv run python -m evaluation.live_briefs_extraction
```

Two model calls per packet (40 total). The report is written to
`evaluation-live-briefs-report.json` (git-ignored).

### Live CDP-onboarding diagnostic

`evaluation.live_cdp_extraction` mirrors the CDP pack on the 20 packets in `test-data/cdp`: the
deterministic scanner reads every page, the text is redacted, and only redacted content reaches the
segmenter and extractor. The real CD rules and `cdp-routing-v1` then run offline against the
reference CSVs. It reports page-label accuracy, accuracy on 14 structured request fields, mapping
precision and recall (matched on source field, source type, proposed attribute, and the client's
personal-data mark), queue accuracy with a confusion matrix, and split digital and scanned field
accuracy.

The command fails on any of three gates:

1. a false `READY_TO_BUILD`;
2. a packet whose sample extract carries identifiers that is not routed to `PRIVACY_REVIEW`
   (unless ground truth sends it to duplicate or agreement review first), listed in
   `privacy_gate_misses`;
3. `identifier_leaks`: any raw identifier in the content sent to the model or in what the model
   returned. Per request, the report records identifiers found in the packet, sent to the model, and
   returned by it.

```bash
PYTHONPATH=.:services/api/src:services/orchestrator/src \
AGENT_PROVIDER=anthropic AGENT_MODEL=<model> ANTHROPIC_API_KEY=<key> \
EVALUATION_LIVE_ENABLED=true uv run python -m evaluation.live_cdp_extraction
```

Two model calls per packet (40 total); the report is written to `evaluation-live-cdp-report.json`.

### Live supplier-certificate diagnostic

`evaluation.live_certificates_extraction` runs the certificate segmenter and extractor on the 20
packets in `test-data/certificates`, then the real SC rules and `certificate-routing-v1` offline
against the reference CSVs, in issue-date order so the resent certificate is the duplicate. It
reports page-label accuracy, accuracy on 13 header fields (compared with the same keys the rules
use, so "PO 48001" matches "PO-48001"), measurement precision and recall (characteristic, value, and
unit), queue accuracy with a confusion matrix, and split digital and scanned field accuracy. It
prints one line per certificate to standard error as it goes, for example
`[ 4/20] C04   96.2s  QUALITY_REVIEW`.

The command fails on errors or either gate:

1. a false `READY_TO_RELEASE`;
2. a certificate with a value out of specification routed anywhere but `QUALITY_REVIEW`
   (`out_of_spec_misrouted_count`).

```bash
PYTHONPATH=.:services/api/src:services/orchestrator/src \
AGENT_PROVIDER=anthropic AGENT_MODEL=<model> ANTHROPIC_API_KEY=<key> \
EVALUATION_LIVE_ENABLED=true uv run python -m evaluation.live_certificates_extraction
```

Two model calls per packet (40 total); the report is written to
`evaluation-live-certificates-report.json`.

The report explains itself, so a poor run can be diagnosed without rerunning it. Each certificate
records:

- `error_message`: the first line of any error (up to 300 characters), not only its type;
- `failing_rules`: the SC rule IDs that failed or asked for review;
- `signed`: whether the model found a signatory;
- `readings`: every reading the model returned, with its value, comparator, unit and stated result,
  beside the specification it matched, that specification's limits, and whether the unit matched
  and the value was within the limits.

To see why certificates went to quality review, for example:

```bash
jq '.certificates[] | {id: .certificate_id, rules: .failing_rules,
    out: [.readings[] | select(.within_spec == false)]}' evaluation-live-certificates-report.json
```

The segmenter asks for exactly one label per page, in page order, and the platform numbers the
pages. The schema it sends sets the list length to the packet's page count, so a provider that
enforces structured output (Ollama does) cannot return too few or too many labels.

### Local, open-weight models

Every live diagnostic also runs against a local model with `AGENT_PROVIDER=local`,
`AGENT_MODEL=<model>`, and `AGENT_BASE_URL=http://localhost:11434/v1` (Ollama), with no API key and
no `EVALUATION_LIVE_ENABLED` approval, because local calls cost nothing. Reports record the provider
and model, so local and cloud runs compare directly. Setup, model requirements, and timeouts are in
[running with a local model](local-llm.md).

