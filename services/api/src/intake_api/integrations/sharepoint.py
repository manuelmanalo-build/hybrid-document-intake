"""SharePoint document-library access through Microsoft Graph (ADR 0011).

Intake reads changes with a drive delta query and downloads new or changed PDFs from one folder.
Filing moves an approved certificate into a Released or On hold folder and, when a column map is
configured, sets the library's metadata columns. Items are tracked by ID and content tag (`cTag`),
which changes only when the file's bytes change; delta responses do not carry folder paths.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast
from urllib.parse import quote

import httpx

from intake_api.integrations.microsoft import GRAPH_SCOPE, TokenCache

MAX_DELTA_PAGES = 200


class SharePointError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class DriveItemChange:
    item_id: str
    name: str
    content_tag: str | None
    size: int | None
    parent_id: str | None
    web_url: str | None
    is_file: bool
    deleted: bool

    @classmethod
    def from_graph(cls, item: Mapping[str, object]) -> DriveItemChange:
        parent = cast(Mapping[str, object], item.get("parentReference") or {})
        size = item.get("size")
        return cls(
            item_id=str(item["id"]),
            name=str(item.get("name") or ""),
            content_tag=str(item["cTag"]) if item.get("cTag") else None,
            size=size if isinstance(size, int) else None,
            parent_id=str(parent["id"]) if parent.get("id") else None,
            web_url=str(item["webUrl"]) if item.get("webUrl") else None,
            is_file="file" in item,
            deleted="deleted" in item,
        )


def _error(response: httpx.Response, action: str) -> SharePointError:
    retryable = response.status_code in {408, 429} or response.status_code >= 500
    return SharePointError(
        f"Graph {action} failed with HTTP {response.status_code}",
        status=response.status_code,
        retryable=retryable,
    )


def _folder_path(folder: str) -> str:
    return quote(folder.strip("/"), safe="/")


class GraphDriveClient:
    """Synchronous reads for the intake worker."""

    def __init__(self, client: httpx.Client, tokens: TokenCache, graph_base_url: str) -> None:
        self._client = client
        self._tokens = tokens
        self._base = graph_base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._tokens.get(self._client, GRAPH_SCOPE)}"}

    def folder_id(self, drive_id: str, folder: str) -> str:
        response = self._client.get(
            f"{self._base}/drives/{quote(drive_id, safe='')}/root:/{_folder_path(folder)}",
            headers=self._headers(),
        )
        if response.status_code != 200:
            raise _error(response, "folder lookup")
        return str(response.json()["id"])

    def delta(self, drive_id: str, link: str | None) -> tuple[list[DriveItemChange], str]:
        """Every change since `link` (or every item, on the first call) and the next delta link."""
        url = link or f"{self._base}/drives/{quote(drive_id, safe='')}/root/delta"
        changes: list[DriveItemChange] = []
        for _ in range(MAX_DELTA_PAGES):
            response = self._client.get(url, headers=self._headers())
            if response.status_code == 410:
                # The delta token expired: start over from a full enumeration.
                url = f"{self._base}/drives/{quote(drive_id, safe='')}/root/delta"
                changes.clear()
                continue
            if response.status_code != 200:
                raise _error(response, "delta query")
            body = cast(dict[str, object], response.json())
            items = cast(list[Mapping[str, object]], body.get("value") or [])
            changes.extend(DriveItemChange.from_graph(item) for item in items)
            if next_link := body.get("@odata.nextLink"):
                url = str(next_link)
                continue
            delta_link = body.get("@odata.deltaLink")
            if not delta_link:
                raise SharePointError("Graph delta response had neither a next nor a delta link")
            return changes, str(delta_link)
        raise SharePointError("Graph delta query exceeded the page limit")

    def download(self, drive_id: str, item_id: str, *, max_bytes: int) -> bytes:
        drive, item = quote(drive_id, safe=""), quote(item_id, safe="")
        url = f"{self._base}/drives/{drive}/items/{item}/content"
        # Graph answers with a redirect to a short-lived download URL; httpx drops the
        # Authorization header when a redirect leaves the original host.
        with self._client.stream(
            "GET", url, headers=self._headers(), follow_redirects=True
        ) as reply:
            if reply.status_code != 200:
                raise _error(reply, "download")
            data = bytearray()
            for chunk in reply.iter_bytes():
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise SharePointError("The file exceeds the upload size limit")
            return bytes(data)


class SharePointFiler:
    """Asynchronous filing for the integration worker."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        tokens: TokenCache,
        graph_base_url: str,
        *,
        drive_id: str,
        column_map: Mapping[str, str],
    ) -> None:
        self._client = client
        self._tokens = tokens
        self._base = graph_base_url.rstrip("/")
        self._drive = quote(drive_id, safe="")
        self._columns = dict(column_map)
        self._folders: dict[str, str] = {}

    async def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self._tokens.aget(self._client, GRAPH_SCOPE)}"}

    async def ensure_folder(self, folder: str) -> str:
        if folder in self._folders:
            return self._folders[folder]
        response = await self._client.get(
            f"{self._base}/drives/{self._drive}/root:/{_folder_path(folder)}",
            headers=await self._headers(),
        )
        if response.status_code == 404:
            response = await self._client.post(
                f"{self._base}/drives/{self._drive}/root/children",
                headers=await self._headers(),
                json={
                    "name": folder.strip("/"),
                    "folder": {},
                    "@microsoft.graph.conflictBehavior": "fail",
                },
            )
            if response.status_code not in {200, 201}:
                raise _error(response, "folder creation")
        elif response.status_code != 200:
            raise _error(response, "folder lookup")
        folder_id = str(response.json()["id"])
        self._folders[folder] = folder_id
        return folder_id

    async def file(
        self, item_id: str, *, folder: str, values: Mapping[str, object]
    ) -> dict[str, object]:
        """Move the item into `folder` and set mapped columns; safe to repeat."""
        folder_id = await self.ensure_folder(folder)
        item = quote(item_id, safe="")
        moved = await self._client.patch(
            f"{self._base}/drives/{self._drive}/items/{item}",
            headers=await self._headers(),
            json={"parentReference": {"id": folder_id}},
        )
        if moved.status_code != 200:
            raise _error(moved, "move")
        fields = {
            column: value
            for key, column in self._columns.items()
            if (value := values.get(key)) is not None
        }
        if fields:
            tagged = await self._client.patch(
                f"{self._base}/drives/{self._drive}/items/{item}/listItem/fields",
                headers=await self._headers(),
                json=fields,
            )
            if tagged.status_code != 200:
                raise _error(tagged, "metadata update")
        return {"folder": folder, "columns": sorted(fields)}
