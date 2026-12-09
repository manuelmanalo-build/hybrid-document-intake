import io
from collections.abc import Iterator
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from intake_api.application.schemas import CreateDocumentResult, DocumentCreated
from intake_api.domain.models import Base, ExternalDocumentSource, IntegrationCursor
from intake_api.infrastructure.config import Settings
from intake_api.integrations.dynamics import lot_decision_record
from intake_api.integrations.microsoft import ClientCredentials, MicrosoftAuthError, TokenCache
from intake_api.integrations.sharepoint import GraphDriveClient
from intake_api.sharepoint_intake import SharePointIntake, idempotency_key

GRAPH = "https://graph.example/v1.0"


def _settings() -> Settings:
    return Settings(
        microsoft_tenant_id="tenant-1",
        microsoft_client_id="client-1",
        microsoft_client_secret=SecretStr("not-a-real-secret"),
        microsoft_login_base_url="https://login.example",
        microsoft_graph_base_url=GRAPH,
        sharepoint_drive_id="drive-1",
        upload_max_bytes=100_000,
    )


def _tokens(clock: list[float] | None = None) -> TokenCache:
    credentials = ClientCredentials.from_settings(_settings())
    assert credentials is not None
    if clock is None:
        return TokenCache(credentials)
    return TokenCache(credentials, clock=lambda: clock[0])


def test_tokens_are_cached_per_scope_until_shortly_before_expiry() -> None:
    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.content.decode())
        return httpx.Response(200, json={"access_token": f"t{len(calls)}", "expires_in": 600})

    clock = [0.0]
    tokens = _tokens(clock)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert tokens.get(client) == "t1"
        assert tokens.get(client) == "t1"
        clock[0] = 479.0
        assert tokens.get(client) == "t1"
        clock[0] = 481.0
        assert tokens.get(client) == "t2"
    assert "client_secret=not-a-real-secret" in calls[0]
    assert "grant_type=client_credentials" in calls[0]


def test_a_refused_token_request_reports_only_its_status() -> None:
    with (
        httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(401, text="bad secret abc"))
        ) as client,
        pytest.raises(MicrosoftAuthError) as raised,
    ):
        _tokens().get(client)
    assert "401" in str(raised.value)
    assert "abc" not in str(raised.value)


class FakeGraph:
    def __init__(self) -> None:
        self.downloads: list[str] = []

    def folder_id(self, drive_id: str, folder: str) -> str:
        assert (drive_id, folder) == ("drive-1", "Incoming")
        return "folder-in"

    def delta(self, drive_id: str, link: str | None):  # noqa: ANN201
        from intake_api.integrations.sharepoint import DriveItemChange

        items = [
            {
                "id": "a",
                "name": "C01.pdf",
                "cTag": "c1",
                "size": 10,
                "file": {},
                "parentReference": {"id": "folder-in"},
            },
            {
                "id": "b",
                "name": "notes.docx",
                "cTag": "c2",
                "file": {},
                "parentReference": {"id": "folder-in"},
            },
            {
                "id": "c",
                "name": "C02.pdf",
                "cTag": "c3",
                "file": {},
                "parentReference": {"id": "elsewhere"},
            },
            {"id": "d", "name": "gone.pdf", "deleted": {}, "parentReference": {"id": "folder-in"}},
        ]
        return [DriveItemChange.from_graph(item) for item in items], f"delta-after-{link}"

    def download(self, drive_id: str, item_id: str, *, max_bytes: int) -> bytes:
        self.downloads.append(item_id)
        return b"%PDF-1.7 certificate"


class FakeIntake:
    def __init__(self) -> None:
        self.keys: list[str] = []

    def create_document(self, *, upload, idempotency_key: str, correlation_id: str, identity):  # noqa: ANN001,ANN201
        self.keys.append(idempotency_key)
        assert upload.filename == "C01.pdf"
        assert io.BytesIO(upload.file.read()).getvalue().startswith(b"%PDF")
        return CreateDocumentResult(
            response=DocumentCreated(
                document_id=uuid4(),
                document_version_id=uuid4(),
                status="RECEIVED",
                duplicate_hash_detected=False,
                correlation_id=correlation_id,
                graph_run_id=uuid4(),
                graph_run_status="REQUESTED",
            ),
            response_status=201,
            replayed=False,
        )


@pytest.fixture
def sessions() -> Iterator[sessionmaker[Session]]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[
            Base.metadata.tables["external_document_sources"],
            Base.metadata.tables["integration_cursors"],
        ],
    )
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def test_only_new_pdfs_in_the_intake_folder_become_documents_once(
    sessions: sessionmaker[Session],
) -> None:
    graph, intake = FakeGraph(), FakeIntake()
    worker = SharePointIntake(_settings(), sessions, intake, graph)  # type: ignore[arg-type]

    first = worker.run_once()
    second = worker.run_once()

    assert (first.submitted, first.skipped) == (1, 0)
    assert (second.submitted, second.skipped) == (0, 1)
    assert graph.downloads == ["a"]
    assert intake.keys[0].startswith("sharepoint:a:")
    with sessions() as session:
        source = session.scalar(select(ExternalDocumentSource))
        assert source is not None
        assert (source.item_id, source.content_tag, source.item_name) == ("a", "c1", "C01.pdf")
        cursor = session.scalar(select(IntegrationCursor.cursor))
        assert cursor == "delta-after-delta-after-None"


def test_delta_follows_pages_restarts_on_an_expired_token_and_downloads_without_leaking_auth() -> (
    None
):
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        url = str(request.url)
        if url.endswith("/oauth2/v2.0/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if url == "https://graph.example/v1.0/drives/drive-1/root/delta?token=old":
            return httpx.Response(410)
        if url == "https://graph.example/v1.0/drives/drive-1/root/delta":
            return httpx.Response(
                200,
                json={"value": [{"id": "1", "name": "a.pdf"}], "@odata.nextLink": f"{GRAPH}/page2"},
            )
        if url == f"{GRAPH}/page2":
            return httpx.Response(
                200, json={"value": [{"id": "2", "name": "b.pdf"}], "@odata.deltaLink": "next"}
            )
        if url.endswith("/items/2/content"):
            return httpx.Response(302, headers={"Location": "https://files.example/b.pdf"})
        if url == "https://files.example/b.pdf":
            return httpx.Response(200, content=b"%PDF-1.7")
        return httpx.Response(500)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        graph = GraphDriveClient(client, _tokens(), GRAPH)
        changes, link = graph.delta("drive-1", f"{GRAPH}/drives/drive-1/root/delta?token=old")
        data = graph.download("drive-1", "2", max_bytes=100)

    assert [change.item_id for change in changes] == ["1", "2"]
    assert link == "next"
    assert data == b"%PDF-1.7"
    file_request = next(r for r in seen if r.url.host == "files.example")
    assert "Authorization" not in file_request.headers


def test_the_dynamics_record_sends_only_mapped_fields() -> None:
    decision = {
        "decision": "RELEASE",
        "lot_number": "LOT-1",
        "reason_codes": [],
        "nonconformance": None,
        "event_key": "k",
    }

    assert lot_decision_record(decision, field_map={}, company=None) == {
        "event_key": "k",
        "decision": "RELEASE",
        "lot_number": "LOT-1",
    }
    assert lot_decision_record(
        decision, field_map={"lot_number": "BatchNumber"}, company="usmf"
    ) == {"BatchNumber": "LOT-1", "dataAreaId": "usmf"}
    assert idempotency_key  # imported for the worker contract
