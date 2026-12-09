"""Post approved lot decisions to a Dynamics 365 finance and operations OData entity (ADR 0011).

Which entity records a lot decision differs by installation: inventory blocking holds received
stock, quality orders track inspections, and many companies add their own entity. The entity's
public collection name and a field map are configuration, checked against the environment's
`/data/$metadata`. Delivery is at least once: map `event_key` to a field the entity keeps unique
so a retried delivery cannot create a second record.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast
from urllib.parse import quote

import httpx

from intake_api.integrations.microsoft import TokenCache

LOT_DECISION_FIELDS = (
    "event_key",
    "decision",
    "certificate_number",
    "supplier_name",
    "po_number",
    "part_number",
    "part_revision",
    "lot_number",
    "quantity",
    "quantity_unit",
    "receipt_number",
    "reason_codes",
    "nonconformance_summary",
)


class DynamicsError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


def lot_decision_record(
    lot_decision: Mapping[str, object], *, field_map: Mapping[str, str], company: str | None
) -> dict[str, object]:
    """The entity record: mapped fields only when a map is configured, never empty values."""
    nonconformance = lot_decision.get("nonconformance")
    codes = lot_decision.get("reason_codes")
    canonical: dict[str, object | None] = {
        name: lot_decision.get(name) for name in LOT_DECISION_FIELDS
    }
    canonical["reason_codes"] = (
        ";".join(str(code) for code in cast(list[object], codes))
        if isinstance(codes, list) and codes
        else None
    )
    canonical["nonconformance_summary"] = (
        cast(Mapping[str, object], nonconformance).get("summary")
        if isinstance(nonconformance, Mapping)
        else None
    )
    if field_map:
        record = {
            field_map[name]: value
            for name, value in canonical.items()
            if name in field_map and value is not None
        }
    else:
        record = {name: value for name, value in canonical.items() if value is not None}
    if company:
        record["dataAreaId"] = company
    return record


class DynamicsClient:
    def __init__(
        self, client: httpx.AsyncClient, tokens: TokenCache, *, base_url: str, entity: str
    ) -> None:
        self._client = client
        self._tokens = tokens
        self._base = base_url.rstrip("/")
        self._entity = quote(entity, safe="")

    async def create(self, record: Mapping[str, object]) -> int:
        token = await self._tokens.aget(self._client, f"{self._base}/.default")
        response = await self._client.post(
            f"{self._base}/data/{self._entity}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "OData-Version": "4.0",
                "OData-MaxVersion": "4.0",
            },
            json=dict(record),
        )
        if response.status_code not in {200, 201, 204}:
            raise DynamicsError(
                f"Dynamics 365 create failed with HTTP {response.status_code}",
                status=response.status_code,
                retryable=response.status_code in {408, 429} or response.status_code >= 500,
            )
        return response.status_code
