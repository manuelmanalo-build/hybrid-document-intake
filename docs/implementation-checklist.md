# Implementation Checklist

Checked items have repository evidence; unchecked items are future increments, not placeholder
implementations.

## Constitution and migration

- [x] Establish governing LangChain/LangGraph constitution, scope, authority, state, tool, evaluation,
  and ADR documents.
- [x] Remove obsolete engine runtime, connector, SDK, process model, deployer/dispatcher, container,
  environment, contract, and test artifacts.
- [x] Replace the intake transaction's workflow-start record with tenant-scoped `graph_run_requests`
  identity/status and `GRAPH_RUN_REQUESTED` audit.
- [x] Preserve the secure deterministic upload, immutable storage, API, Angular, dashboard shell,
  PostgreSQL, CI, and integration-test foundation.
- [x] Add pinned LangGraph and PostgreSQL-checkpointer packages and regenerate lock data.
- [x] Add pinned LangChain provider integrations with the agent implementation.

## Deterministic intake boundary

- [x] Required idempotency key and optional/generated validated correlation ID.
- [x] Authenticated tenant-scoped submitter identity.
- [x] Streamed bounded upload, empty rejection, declared/detected MIME and PDF magic validation, and
  streamed SHA-256.
- [x] Non-guessable immutable local object key behind a storage port with compensation.
- [x] PostgreSQL document/version/status/storage/idempotency/audit records and duplicate-hash signal.
- [x] Graph-run request written in the same transaction; no graph invocation in upload.
- [x] RFC 9457 errors, structured logging, unit tests, and optional PostgreSQL integration tests.
- [ ] Add production object storage adapter and malware/content safety inspection.
- [ ] Replace local demo bearer identity with production OIDC/JWT validation.
- [x] Add loopback-only, production-rejected local role sessions so Angular and Streamlit do not
  require bearer-token copy/paste.

## Durable orchestration

- [x] Add separate async orchestrator package/container; a distinct least-privilege database role
  remains deployment hardening.
- [x] Implement graph-run request leasing, expiry recovery, bounded retry/backoff/jitter, idempotent
  initial invocation, and terminal visibility. Resume dispatch follows with human review.
- [x] Initialize `AsyncPostgresSaver`, compile the versioned initial parent graph, and persist unique
  thread configuration.
- [ ] Implement graph/state version registry and in-flight compatibility policy.
- [x] Replace the placeholder with the complete parent nodes, correction gateway, terminal routes,
  and mandatory review interrupt.
- [x] Add checkpoint restart/replay and concurrent-leasing PostgreSQL integration coverage.

## Agent subgraph

- [x] Implement provider-neutral model port, OpenAI, Gemini, and Anthropic adapters, and deterministic stub.
- [x] Implement recommendation/AP extraction Pydantic contracts using `Decimal`.
- [x] Implement immutable nine-tool registry and policy guard.
- [x] Enforce 10 total, 3 extraction, 2 supplier, 2 PO, serial execution, and configured timeouts.
- [x] Store agent runs/tool calls/extractions with bounded audit summaries and no private reasoning.
- [x] Implement controlled malformed/provider/timeout/limit outcomes as `AGENT_INCOMPLETE`.
- [ ] Add per-tool unit and PostgreSQL integration tests from the catalog.

## Deterministic validation and confidence

- [x] Implement versioned BR-001 through BR-012 and use the same service for advisory feedback and
  independent parent validation.
- [x] Implement independent schema/business validation stages and revalidation after corrections.
- [x] Implement `decision-confidence-v2` with exact Decimal test vectors and separate component
  persistence.
- [x] Ensure every initial outcome, including `AGENT_INCOMPLETE`, routes to human review.

## Human review

- [x] Add application review-task, correction, decision, and graph-resume-request tables/migrations.
- [x] Implement tenant/role-aware list, claim, unclaim, correct, request-correction, reject, and
  approve APIs with row locking and uniqueness-based concurrency control.
- [x] Implement idempotent task creation, sanitized `interrupt()`, and orchestrator-only
  `Command(resume=...)`.
- [x] Build Angular review queues/forms and Streamlit API-only operations pages.
- [x] Complete PostgreSQL-backed race, tenant-isolation, restart, and full audit-history tests.

## Zapier boundary

- [x] Add approved-record, outbox, delivery-ledger, and dead-letter schema.
- [x] Create approval review state, audit, and unique outbox event atomically.
- [x] Implement separate integration worker, bounded payload, authentication, timeouts,
  exponential retry with jitter, lease expiry, and dead-letter status.
- [x] Implement optional authenticated/idempotent callback.
- [x] Prove graph replay/repeated approval cannot duplicate the outbox business effect.

## Operations and quality

- [x] Expand dashboard through FastAPI with run/review/agent/rule/confidence/outbox operations views.
- [x] Add local/test mock Zapier, deterministic readable evaluation PDFs with fixture-content
  regression coverage, the offline harness, and optional LangSmith export.
- [x] Add split GitHub Actions for Python, graph/checkpoint/E2E, Angular, containers, secrets, and dependencies.
- [ ] Add safe health/readiness, lease lag, failure, checkpoint, model usage, and delivery metrics.
- [x] Add CI static forbidden-reference checks for legacy runtime references, direct Streamlit
  persistence, direct graph webhook calls, unfinished markers, and unbounded production reads.
- [ ] Add serialized checkpoint-size and secret-bearing-state tests.
- [ ] Run Ruff, strict Pyright, Pytest unit/PostgreSQL integration, Angular format/lint/test/build,
  migrations, Docker builds, and Compose validation in CI.
- [x] Document local end-to-end demo, backup/restore, dead-letter replay, audit, threat, and retention runbooks.

## Claims slice (ADR 0008)

- [x] Record the claim-packet decision, claims scope, CR-001 through CR-014, and
  `claim-routing-v1` queue policy; amend the constitution and first-slice scope.
- [x] Add a live, opt-in extraction evaluation runner that measures real provider output against
  fixtures (diagnostic only; never required by ordinary CI).
- [x] Add the synthetic claims evaluation set with policy, vehicle, and ground-truth files and a
  fixture-integrity test.
- [x] Add policy, policy-vehicle, page-segment, duplicate-key, and routing-decision tables
  (migration 0005), an audited idempotent reference-data loader, and a local Compose load job.
- [x] Add segment, claim-candidate, and claim tool contracts (`claim-packet-v1`), separately
  versioned claim prompts, stub and LangChain claim extractors/segmenters, and an opt-in live
  claims diagnostic scored against ground truth.
- [x] Add `CLAIM_PACKET` to the classification set together with the claim tool registry, and replace
  the placeholder classification/inspection with a keyword classifier (stub) and a model classifier
  plus real inspection (live providers).
- [x] Register and guard the five claim tools with document-type scoping and limits.
- [x] Implement versioned CR-001 through CR-014 and claim decision confidence.
- [x] Implement `claim-routing-v1` queue decisions and duplicate keys in authoritative validation;
  a rejection releases the claim's duplicate key.
- [x] Expose claim queues, the workbench read model, service levels, typed claim corrections, and
  audited reviewer re-routes (migration 0006) through `/api/v1/claims`.
- [x] Add the Angular claims screens: batch intake with per-file pipeline progress, work queues
  with service levels and queue filters, and the claim workbench (packet viewer, rule
  explanations, typed field corrections, decisions, re-route).
- [ ] Score claims against ground truth with the zero-false-fast-track gate in CI.
- [ ] Port the claims fixture generator into `scripts/` under Ruff rules.

## Campaign brief slice (ADR 0009, agency)

- [x] Record the brief decision, domain packs, brief scope, CB-001 through CB-014, and
  `brief-routing-v1`.
- [x] Add the 20-packet synthetic brief evaluation set, its in-repo generator, and integrity tests.
- [x] Refactor claims into the first domain pack with no behavior change (agent spec, tool effects,
  authoritative validation, confidence, rejection hook, API correction registry), with architecture
  tests that keep pack-specific branches out of shared modules.
- [x] Add the brief pack: contracts with a deliverables list, extraction, SOW and lead-time reference
  tables (migration 0007, audited loader, Compose job), `lookup_client_sow`, rules, routing, and
  confidence; keyword classification of briefs in stub mode.
- [x] Generalize the queue and workbench API across packs (`/api/v1/review-queues`, with
  `/api/v1/claims` kept as claims aliases), with per-type summaries, queues, service levels, typed
  brief corrections, and per-item deliverable evidence.
- [x] Make the Angular intake, queue, and workbench screens pack-driven (claims and briefs).
- [x] Emit a work-request outbox payload (`work-request-v1`) with one task per deliverable.
- [x] Draft clarifying questions for incomplete briefs for a reviewer to edit and send, and record
  what was sent (migration 0008, `CLIENT_QUESTIONS_SENT` audit).
- [x] Add the opt-in live briefs diagnostic: segmentation, fields, deliverables, queue agreement, and
  the zero-false-ready gate.

## CDP onboarding slice (ADR 0010)

- [x] Record the CDP onboarding decision, scope, personal-data scanning and redaction design,
  CD-001 through CD-015, and `cdp-routing-v1`.
- [x] Add the 20-packet synthetic onboarding set, its generator, and integrity tests.
- [x] Add the deterministic PII scanner and redactor (`pii-scanner-v1`) with per-page findings.
- [x] Add the CDP pack: contracts with a mappings list, extraction, agreement, attribute, and
  connector reference tables (migration 0009, audited loader, Compose job), `lookup_data_agreement`,
  rules, routing, confidence, the `onboarding-plan-v1` payload, and review queues with request-level
  corrections.
- [x] Extend the workbench with the mapping table, scanner findings, per-mapping corrections
  (retarget, mark personal, or exclude with `mappings[i].…` paths), and reviewer exclusions in the
  rules.
- [x] Add the live CDP diagnostic: mapping precision and recall, queue agreement, and three gates
  (no false ready, every identifier-bearing sample in privacy review, zero identifier leaks).

## Supplier certificate slice (ADR 0011)

- [x] Record the certificate decision, scope, computed conformance, SC-001 through SC-020, and
  `certificate-routing-v1` (quality outranks every other queue).
- [x] Add the 20-packet synthetic certificate set with ERP, PLM, and quality reference data, its
  generator, independent reference rules, and integrity tests.
- [x] Add the certificate pack: contracts with a measurements list, extraction, reference tables
  (migration 0011, audited loader, Compose job), `lookup_po_line`, rules, routing, confidence,
  duplicate keys, the `lot-decision-v1` payload, and review queues with reading corrections
  (`measurements[i].value`).
- [x] Extend the workbench with the measurement table: each reading beside its limits, the computed
  check, the supplier's stated result, and unreported characteristics.
- [x] Add the live certificate diagnostic with per-certificate progress lines and two gates (no
  false release, every out-of-spec certificate in quality review).
- [x] Add the optional Microsoft adapters: SharePoint intake (Graph delta), Fabric reference views,
  and SharePoint filing and Dynamics 365 lot decisions in the integration worker, tested against
  fakes ([guide](microsoft-integration.md)).
- [ ] Connect the adapters to a Microsoft test tenant, Fabric trial, and Dynamics 365 trial.

## Zapier destinations (Jira and QuickBooks)

- [x] Add destination-ready blocks: `quickbooks-bill-v1` for invoices, `jira-issues-v1` for claims,
  briefs, and CDP onboarding, and the claim summary with routing context.
- [x] Emit `DOCUMENT_ROUTED` queue alerts on routing and reviewer re-routes (migration 0010).
- [x] Route events to per-type Zapier hooks with a default fallback.
- [x] Publish sample payloads generated from the builders, with a drift test, and Zap recipes.
- [x] Build and verify the briefs → Jira Zap end to end (approval in the workbench → epic and one
  task per deliverable), with the shared, tested Code step in `docs/integrations/zapier`.
- [ ] Build the CDP → Jira, claims → Jira, invoices → QuickBooks, and alerts → Slack Zaps.

## Local, open-weight models

- [x] Add `AGENT_PROVIDER=local` for Ollama and other OpenAI-compatible servers: no cloud key,
  temperature 0, an 8k output budget, Compose access to the host, and evaluations without cost
  approval; tested against a stand-in server ([guide](local-llm.md)).
- [ ] Run the live evaluations with a local model and compare them with a cloud model.

