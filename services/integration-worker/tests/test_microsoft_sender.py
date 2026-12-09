import asyncio
import json
from uuid import uuid4

import httpx
from pydantic import SecretStr

from intake_api.infrastructure.config import Settings
from intake_integration_worker.microsoft import MicrosoftCertificateSender
from intake_integration_worker.worker import DeliveryOutcome, LeasedOutboxEvent


class FakeWebhook:
    def __init__(self, error_code: str | None = "ZAPIER_NOT_CONFIGURED") -> None:
        self.calls = 0
        self._error_code = error_code

    async def send(self, event: LeasedOutboxEvent) -> DeliveryOutcome:
        del event
        self.calls += 1
        return DeliveryOutcome(
            success=self._error_code is None,
            retryable=False,
            http_status=None if self._error_code else 200,
            duration_ms=1,
            error_code=self._error_code,
            response_summary={},
        )


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "microsoft_tenant_id": "tenant-1",
        "microsoft_client_id": "client-1",
        "microsoft_client_secret": SecretStr("not-a-real-secret"),
        "sharepoint_drive_id": "drive-1",
        "sharepoint_column_map": {"decision": "LotDecision", "lot_number": "LotNumber"},
        "dynamics_base_url": "https://ridgeway.operations.example",
        "dynamics_lot_decision_entity": "LotDecisions",
        "dynamics_company": "usmf",
        "dynamics_field_map": {"lot_number": "BatchNumber", "decision": "Decision"},
    }
    values.update(overrides)
    return Settings.model_validate(values)


def _event(payload: dict[str, object]) -> LeasedOutboxEvent:
    return LeasedOutboxEvent(
        id=uuid4(),
        tenant_id=uuid4(),
        document_id=uuid4(),
        graph_run_id=uuid4(),
        idempotency_key="event-1",
        payload=payload,
        attempt_number=1,
        max_attempts=5,
    )


APPROVED = {
    "event_type": "DOCUMENT_APPROVED",
    "document_type": "SUPPLIER_CERTIFICATE",
    "lot_decision": {
        "decision": "HOLD",
        "lot_number": "CP-2611-12",
        "reason_codes": ["OUT_OF_SPEC"],
        "nonconformance": {"summary": "Moisture 0.27 %"},
    },
    "source_file": {"system": "SHAREPOINT", "drive_id": "drive-1", "item_id": "item-9"},
}


def _transport(requests: list[httpx.Request], dynamics_status: int = 201) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if path.endswith("/oauth2/v2.0/token"):
            return httpx.Response(200, json={"access_token": "token", "expires_in": 3600})
        if path == "/v1.0/drives/drive-1/root:/On hold":
            return httpx.Response(404)
        if path == "/v1.0/drives/drive-1/root/children":
            return httpx.Response(201, json={"id": "folder-hold"})
        if path in {
            "/v1.0/drives/drive-1/items/item-9",
            "/v1.0/drives/drive-1/items/item-9/listItem/fields",
        }:
            return httpx.Response(200, json={})
        if path == "/data/LotDecisions":
            return httpx.Response(dynamics_status, json={})
        return httpx.Response(500)

    return httpx.MockTransport(handle)


def test_an_approved_hold_is_filed_in_sharepoint_and_posted_to_dynamics() -> None:
    requests: list[httpx.Request] = []
    webhook = FakeWebhook()
    sender = MicrosoftCertificateSender(
        _settings(), webhook, httpx.AsyncClient(transport=_transport(requests))
    )

    outcome = asyncio.run(sender.send(_event(APPROVED)))

    assert outcome.success is True
    assert webhook.calls == 1
    by_path = {request.url.path: request for request in requests}
    move = json.loads(by_path["/v1.0/drives/drive-1/items/item-9"].content)
    assert move == {"parentReference": {"id": "folder-hold"}}
    fields = json.loads(by_path["/v1.0/drives/drive-1/items/item-9/listItem/fields"].content)
    assert fields == {"LotDecision": "HOLD", "LotNumber": "CP-2611-12"}
    record = json.loads(by_path["/data/LotDecisions"].content)
    assert record == {"Decision": "HOLD", "BatchNumber": "CP-2611-12", "dataAreaId": "usmf"}
    scopes = [
        request.content.decode()
        for request in requests
        if request.url.path.endswith("/oauth2/v2.0/token")
    ]
    assert any("graph.microsoft.com" in scope for scope in scopes)
    assert any("ridgeway.operations.example" in scope for scope in scopes)
    assert outcome.response_summary["dynamics_status"] == 201


def test_a_dynamics_outage_fails_the_delivery_for_a_retry() -> None:
    requests: list[httpx.Request] = []
    sender = MicrosoftCertificateSender(
        _settings(),
        FakeWebhook(),
        httpx.AsyncClient(transport=_transport(requests, dynamics_status=503)),
    )

    outcome = asyncio.run(sender.send(_event(APPROVED)))

    assert outcome.success is False
    assert outcome.retryable is True
    assert outcome.error_code == "MICROSOFT_DYNAMICSERROR"


def test_other_events_and_failed_webhooks_skip_the_microsoft_steps() -> None:
    requests: list[httpx.Request] = []
    sender = MicrosoftCertificateSender(
        _settings(), FakeWebhook(None), httpx.AsyncClient(transport=_transport(requests))
    )
    routed = asyncio.run(sender.send(_event({**APPROVED, "event_type": "DOCUMENT_ROUTED"})))
    assert routed.success is True
    assert requests == []

    failing = MicrosoftCertificateSender(
        _settings(),
        FakeWebhook("HTTP_500"),
        httpx.AsyncClient(transport=_transport(requests)),
    )
    outcome = asyncio.run(failing.send(_event(APPROVED)))
    assert outcome.error_code == "HTTP_500"
    assert requests == []
