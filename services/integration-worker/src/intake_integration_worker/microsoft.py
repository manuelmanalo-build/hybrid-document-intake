"""Microsoft destinations for approved supplier certificates (ADR 0011).

Wraps the regular webhook sender. For an approved certificate it first delivers to the configured
webhook (Zapier or a Power Automate HTTP trigger), then files the certificate back in SharePoint
when it came from there, then posts the lot decision to Dynamics 365. Every other event goes to the
webhook sender unchanged. A failure at any step fails the delivery, and the worker's retry and
dead-letter handling apply; the steps before it are safe to repeat.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import cast

import httpx

from intake_api.infrastructure.config import Settings
from intake_api.integrations.dynamics import DynamicsClient, DynamicsError, lot_decision_record
from intake_api.integrations.microsoft import ClientCredentials, MicrosoftAuthError, TokenCache
from intake_api.integrations.sharepoint import SharePointError, SharePointFiler
from intake_integration_worker.worker import DeliveryOutcome, LeasedOutboxEvent, WebhookSender

CERTIFICATE = "SUPPLIER_CERTIFICATE"


class MicrosoftCertificateSender:
    def __init__(
        self,
        settings: Settings,
        base: WebhookSender,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        credentials = ClientCredentials.from_settings(settings)
        if credentials is None:
            raise ValueError("Microsoft credentials are not configured")
        self._settings = settings
        self._base = base
        self._client = client or httpx.AsyncClient(timeout=settings.webhook_timeout_seconds)
        self._owns_client = client is None
        tokens = TokenCache(credentials)
        self._filer = (
            SharePointFiler(
                self._client,
                tokens,
                settings.microsoft_graph_base_url,
                drive_id=settings.sharepoint_drive_id,
                column_map=settings.sharepoint_column_map,
            )
            if settings.sharepoint_drive_id
            else None
        )
        self._dynamics = (
            DynamicsClient(
                self._client,
                tokens,
                base_url=settings.dynamics_base_url,
                entity=settings.dynamics_lot_decision_entity,
            )
            if settings.dynamics_base_url and settings.dynamics_lot_decision_entity
            else None
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def send(self, event: LeasedOutboxEvent) -> DeliveryOutcome:
        payload = event.payload
        decision = payload.get("lot_decision")
        if (
            payload.get("document_type") != CERTIFICATE
            or payload.get("event_type") != "DOCUMENT_APPROVED"
            or not isinstance(decision, Mapping)
        ):
            return await self._base.send(event)
        lot = cast(Mapping[str, object], decision)
        started = time.monotonic()
        webhook = await self._base.send(event)
        if not webhook.success and webhook.error_code != "ZAPIER_NOT_CONFIGURED":
            return webhook
        summary: dict[str, object] = {"webhook": webhook.error_code or "delivered"}
        try:
            source = payload.get("source_file")
            if self._filer is not None and isinstance(source, Mapping):
                file = cast(Mapping[str, object], source)
                if file.get("system") == "SHAREPOINT" and file.get("item_id"):
                    folder = (
                        self._settings.sharepoint_released_folder
                        if lot.get("decision") == "RELEASE"
                        else self._settings.sharepoint_hold_folder
                    )
                    summary["sharepoint"] = await self._filer.file(
                        str(file["item_id"]), folder=folder, values=_flat(lot)
                    )
            if self._dynamics is not None:
                status = await self._dynamics.create(
                    lot_decision_record(
                        lot,
                        field_map=self._settings.dynamics_field_map,
                        company=self._settings.dynamics_company,
                    )
                )
                summary["dynamics_status"] = status
        except (SharePointError, DynamicsError) as error:
            return _failure(
                f"MICROSOFT_{type(error).__name__.upper()}", error.retryable, error.status, started
            )
        except MicrosoftAuthError:
            return _failure("MICROSOFT_AUTH_FAILED", True, None, started)
        except httpx.TimeoutException:
            return _failure("MICROSOFT_TIMEOUT", True, None, started)
        except httpx.TransportError:
            return _failure("MICROSOFT_TRANSPORT_ERROR", True, None, started)
        return DeliveryOutcome(
            success=True,
            retryable=False,
            http_status=webhook.http_status,
            duration_ms=max(0, int((time.monotonic() - started) * 1000)),
            error_code=None,
            response_summary=summary,
        )


def _flat(lot: Mapping[str, object]) -> dict[str, object]:
    """Scalar lot-decision values for SharePoint columns."""
    values: dict[str, object] = {
        key: value for key, value in lot.items() if isinstance(value, str | int | float)
    }
    codes = lot.get("reason_codes")
    if isinstance(codes, list):
        values["reason_codes"] = ";".join(str(code) for code in cast(list[object], codes))
    return values


def _failure(code: str, retryable: bool, status: int | None, started: float) -> DeliveryOutcome:
    return DeliveryOutcome(
        success=False,
        retryable=retryable,
        http_status=status,
        duration_ms=max(0, int((time.monotonic() - started) * 1000)),
        error_code=code,
        response_summary={},
    )
