"""End-to-end supplier certificates through the durable graph (stub provider, ADR 0011)."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from intake_api.application.certificates_reference import (
    REFERENCE_TABLES,
    load_certificate_reference_data,
    parse_reference_csv,
)
from intake_api.application.identity import configured_actor
from intake_api.application.review import (
    CompleteReviewCommand,
    FieldCorrectionCommand,
    ReviewService,
)
from intake_api.application.review_queues import ReviewQueueService
from intake_api.domain.enums import ReviewQueue, UserRole
from intake_api.domain.models import (
    CertificateIntakeKey,
    ClaimRoutingDecision,
    ConfidenceRun,
    ExtractionCandidate,
    GraphRun,
    OutboxEvent,
    Tenant,
    User,
)
from intake_api.infrastructure.config import Settings
from intake_api.main import create_app
from intake_orchestrator.dispatcher import GraphResumeDispatcher, GraphRunDispatcher
from intake_orchestrator.graph import ConfiguredResolutionAgent, open_graph_executor
from intake_orchestrator.repository import (
    GraphResumeRepository,
    GraphRunRepository,
    build_async_engine,
    build_async_session_factory,
)
from intake_orchestrator.workflow import PostgresWorkflowBackend

pytestmark = pytest.mark.integration
CERTIFICATES = Path("test-data/certificates")


@pytest.fixture(scope="module")
def database_url() -> str:
    value = os.environ.get("TEST_DATABASE_URL")
    if value is None:
        pytest.skip("TEST_DATABASE_URL is required for the documented PostgreSQL integration suite")
    if "test" not in (make_url(value).database or "").lower():
        pytest.fail(
            "TEST_DATABASE_URL must identify a disposable database whose name contains 'test'"
        )
    return value


@pytest.fixture(scope="module", autouse=True)
def migrated_database(database_url: str) -> Iterator[None]:
    config = Config("services/api/alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")
    yield
    command.downgrade(config, "base")


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        database_url=database_url,
        storage_root=tmp_path,
        demo_submitter_token="integration-token",
        demo_reviewer_token="integration-reviewer",
        upload_max_bytes=500_000,
    )
    app = create_app(settings)
    with app.state.session_factory() as session, session.begin():
        session.add(Tenant(id=settings.bootstrap_tenant_id, name="Claims Integration Tenant"))
        session.add(
            User(
                id=settings.bootstrap_user_id,
                tenant_id=settings.bootstrap_tenant_id,
                external_subject=settings.bootstrap_user_subject,
                display_name="Integration Submitter",
                role=UserRole.SUBMITTER,
            )
        )
        session.flush()
        load_certificate_reference_data(
            session,
            tenant_id=settings.bootstrap_tenant_id,
            reference=parse_reference_csv(
                {name: (CERTIFICATES / f"{name}.csv").read_text() for name in REFERENCE_TABLES}
            ),
            actor_id="integration-test",
            correlation_id="certificate-pipeline-reference",
            source="csv",
            source_sha256="0" * 64,
        )
    with TestClient(app) as test_client:
        yield test_client, app
    with app.state.session_factory() as session, session.begin():
        session.execute(
            text(
                "TRUNCATE audit_events, document_status_history, graph_resume_requests, "
                "graph_run_requests, graph_runs, idempotency_records, document_versions, "
                "documents, stored_objects, po_lines, goods_receipts, part_revisions, "
                "spec_characteristics, approved_suppliers, users, tenants CASCADE"
            )
        )


def _upload(client: TestClient, packet: str, key: str) -> UUID:
    payload = (CERTIFICATES / "packets" / packet).read_bytes()
    response = client.post(
        "/api/v1/documents",
        headers={"Authorization": "Bearer integration-token", "Idempotency-Key": key},
        files={"file": (packet, payload, "application/pdf")},
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["document_id"])


async def _dispatch_runs(settings: Settings, count: int) -> None:
    engine = build_async_engine(settings)
    sessions = build_async_session_factory(engine)
    try:
        async with open_graph_executor(
            settings,
            initialize_checkpoint_schema=True,
            workflow=PostgresWorkflowBackend(sessions),
            resolution_agent=ConfiguredResolutionAgent(settings=settings, session_factory=sessions),
        ) as executor:
            dispatcher = GraphRunDispatcher(
                repository=GraphRunRepository(sessions),
                executor=executor,
                settings=settings,
                owner="certificate-integration",
            )
            for _ in range(count):
                assert await dispatcher.dispatch_one(_now()) is True
    finally:
        await engine.dispose()


async def _dispatch_resume(settings: Settings) -> None:
    engine = build_async_engine(settings)
    sessions = build_async_session_factory(engine)
    try:
        async with open_graph_executor(
            settings,
            initialize_checkpoint_schema=False,
            workflow=PostgresWorkflowBackend(sessions),
            resolution_agent=ConfiguredResolutionAgent(settings=settings, session_factory=sessions),
        ) as executor:
            dispatcher = GraphResumeDispatcher(
                repository=GraphResumeRepository(sessions),
                executor=executor,
                settings=settings,
                owner="certificate-resumer",
            )
            assert await dispatcher.dispatch_one(_now()) is True
    finally:
        await engine.dispose()


def _graph_settings(app: object, database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        checkpoint_database_url=database_url,
        storage_root=app.state.settings.storage_root,  # type: ignore[attr-defined]
    )


def _queue_for(session: object, document_id: UUID) -> tuple[ReviewQueue, list[str]]:
    decision = session.scalar(  # type: ignore[attr-defined]
        select(ClaimRoutingDecision)
        .where(ClaimRoutingDecision.document_id == document_id)
        .order_by(ClaimRoutingDecision.created_at.desc())
    )
    assert decision is not None
    assert decision.routing_version == "certificate-routing-v1"
    return decision.review_queue, list(decision.flags)


@pytest.mark.asyncio
async def test_conforming_lot_is_ready_resend_is_a_duplicate_and_approval_releases(
    api: tuple[TestClient, object], database_url: str
) -> None:
    client, app = api
    # The stub extractor reads every packet as C01, so the second upload is the resend.
    first = _upload(client, "C01_certificate.pdf", "cert-c01")
    resend = _upload(client, "C17_certificate.pdf", "cert-c17")
    settings = _graph_settings(app, database_url)
    await _dispatch_runs(settings, 2)

    with app.state.session_factory() as session:  # type: ignore[attr-defined]
        candidate = session.scalar(
            select(ExtractionCandidate).where(ExtractionCandidate.document_id == first)
        )
        assert candidate is not None
        assert candidate.document_type == "SUPPLIER_CERTIFICATE"
        assert _queue_for(session, first) == (ReviewQueue.READY_TO_RELEASE, [])
        assert _queue_for(session, resend) == (
            ReviewQueue.DUPLICATE_REVIEW,
            ["DUPLICATE_CERTIFICATE"],
        )
        key = session.scalar(
            select(CertificateIntakeKey).where(CertificateIntakeKey.document_id == first)
        )
        assert key is not None
        assert (key.supplier_key, key.po_key, key.lot_key) == (
            "calder polymers",
            "48001",
            "CP-2611-07",
        )
        confidence = session.scalar(
            select(ConfidenceRun)
            .join(GraphRun, GraphRun.id == ConfidenceRun.graph_run_id)
            .where(GraphRun.document_id == first)
        )
        assert confidence is not None
        assert confidence.algorithm_version == "decision-confidence-certificates-v1"

    _add_users(app, UserRole.REVIEWER, UserRole.APPROVER)
    app_settings = app.state.settings  # type: ignore[attr-defined]
    reviewer = configured_actor(app_settings, UserRole.REVIEWER)
    approver = configured_actor(app_settings, UserRole.APPROVER)
    response = client.get(
        "/api/v1/review-queues?document_type=SUPPLIER_CERTIFICATE",
        headers={"Authorization": "Bearer integration-reviewer"},
    )
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["counts_by_queue"]["READY_TO_RELEASE"] == 1
    summary = next(item for item in view["items"] if item["document_id"] == str(first))["summary"]
    assert (summary["party"], summary["reference"], summary["item_count"]) == (
        "Calder Polymers Inc.",
        "PO-48001",
        3,
    )
    queues = ReviewQueueService(app_settings, app.state.session_factory)  # type: ignore[attr-defined]
    task_id = next(
        item.review_task_id
        for item in queues.list_queue(reviewer, document_type="SUPPLIER_CERTIFICATE").items
        if item.document_id == first
    )
    specification = queues.workbench(task_id, reviewer).context["specification"]
    assert specification["revision"] == "C"  # type: ignore[index]
    assert specification["source"] == "PO_LINE"  # type: ignore[index]
    assert len(specification["characteristics"]) == 3  # type: ignore[index,arg-type]

    reviews = ReviewService(app_settings, app.state.session_factory)  # type: ignore[attr-defined]
    reviews.claim(task_id, approver)
    reviews.complete(
        task_id, CompleteReviewCommand(decision="APPROVE", reason="Readings checked."), approver
    )
    await _dispatch_resume(settings)

    with app.state.session_factory() as session:  # type: ignore[attr-defined]
        event = session.scalar(
            select(OutboxEvent).where(
                OutboxEvent.document_id == first, OutboxEvent.event_type == "DOCUMENT_APPROVED"
            )
        )
        assert event is not None
        decision = event.payload["lot_decision"]
        assert decision["decision"] == "RELEASE"
        assert decision["receipt_number"] == "GR-77001"
        assert decision["nonconformance"] is None
        assert "source_file" not in event.payload


@pytest.mark.asyncio
async def test_a_corrected_reading_out_of_spec_goes_to_quality_and_approval_holds_the_lot(
    api: tuple[TestClient, object], database_url: str
) -> None:
    client, app = api
    document = _upload(client, "C04_certificate.pdf", "cert-c04")
    settings = _graph_settings(app, database_url)
    await _dispatch_runs(settings, 1)
    _add_users(app, UserRole.REVIEWER, UserRole.APPROVER)
    app_settings = app.state.settings  # type: ignore[attr-defined]
    reviewer = configured_actor(app_settings, UserRole.REVIEWER)
    approver = configured_actor(app_settings, UserRole.APPROVER)
    queues = ReviewQueueService(app_settings, app.state.session_factory)  # type: ignore[attr-defined]
    task_id = next(
        item.review_task_id
        for item in queues.list_queue(reviewer, document_type="SUPPLIER_CERTIFICATE").items
        if item.document_id == document
    )
    reviews = ReviewService(app_settings, app.state.session_factory)  # type: ignore[attr-defined]
    reviews.claim(task_id, approver)
    # The stub read moisture as 0.11; the printed C04 value is 0.27 against a 0.20 maximum.
    reviews.complete(
        task_id,
        CompleteReviewCommand(
            decision="REQUEST_CORRECTION",
            reason="Moisture misread.",
            field_corrections=[
                FieldCorrectionCommand(
                    field="measurements[1].value", new_value="0.27", reason="Printed value"
                )
            ],
        ),
        approver,
    )
    await _dispatch_resume(settings)

    revalidated = queues.workbench(task_id, reviewer)
    assert revalidated.review_cycle == 2
    assert revalidated.item.route.review_queue == ReviewQueue.QUALITY_REVIEW
    assert {"OUT_OF_SPEC", "STATED_RESULT_CONFLICT"} <= set(revalidated.item.route.flags)

    reviews.claim(task_id, approver)
    reviews.complete(
        task_id,
        CompleteReviewCommand(decision="APPROVE", reason="Readings confirmed; hold the lot."),
        approver,
    )
    await _dispatch_resume(settings)

    with app.state.session_factory() as session:  # type: ignore[attr-defined]
        event = session.scalar(
            select(OutboxEvent).where(
                OutboxEvent.document_id == document,
                OutboxEvent.event_type == "DOCUMENT_APPROVED",
            )
        )
        assert event is not None
        decision = event.payload["lot_decision"]
        assert decision["decision"] == "HOLD"
        assert "OUT_OF_SPEC" in decision["reason_codes"]
        assert [
            item["characteristic"] for item in decision["nonconformance"]["characteristics"]
        ] == ["Moisture"]


def _add_users(app: object, *roles: UserRole) -> None:
    settings = app.state.settings  # type: ignore[attr-defined]
    with app.state.session_factory() as session, session.begin():  # type: ignore[attr-defined]
        for role in roles:
            actor = configured_actor(settings, role)
            session.add(
                User(
                    id=actor.user_id,
                    tenant_id=actor.tenant_id,
                    external_subject=actor.subject,
                    display_name=actor.subject,
                    role=actor.role,
                )
            )


def _now() -> datetime:
    return datetime.now(UTC)
