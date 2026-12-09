"""SharePoint intake worker: new certificates in a document-library folder become documents.

Usage: python -m intake_api.sharepoint_intake [--once]

Every INTAKE_SHAREPOINT_POLL_SECONDS the worker asks Graph for changes to the drive since its last
delta link, keeps new or changed PDFs whose parent is the intake folder, downloads each one, and
submits it through the same intake service as the upload API. The idempotency key is the item and
its content tag, so a retried run never creates a second document for the same file version. The
delta link is saved only after every file in the batch was handled, so a crash replays the batch.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

import httpx
import structlog
from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import Headers

from intake_api.application.identity import configured_submitter
from intake_api.application.intake import IntakeService
from intake_api.application.problems import InvalidUpload, UploadTooLarge
from intake_api.domain.models import ExternalDocumentSource, IntegrationCursor
from intake_api.infrastructure.config import Settings
from intake_api.integrations.microsoft import ClientCredentials, TokenCache
from intake_api.integrations.sharepoint import DriveItemChange, GraphDriveClient, SharePointError

logger = structlog.get_logger(__name__)
CURSOR_SOURCE = "SHAREPOINT_DELTA"


@dataclass(frozen=True, slots=True)
class SyncSummary:
    seen: int
    submitted: int
    skipped: int


def idempotency_key(change: DriveItemChange) -> str:
    tag = hashlib.sha256((change.content_tag or "").encode()).hexdigest()[:16]
    return f"sharepoint:{change.item_id}:{tag}"[:128]


class SharePointIntake:
    def __init__(
        self,
        settings: Settings,
        sessions: sessionmaker[Session],
        intake: IntakeService,
        graph: GraphDriveClient,
    ) -> None:
        if not settings.sharepoint_drive_id:
            raise ValueError("INTAKE_SHAREPOINT_DRIVE_ID is required for SharePoint intake")
        self._settings = settings
        self._sessions = sessions
        self._intake = intake
        self._graph = graph
        self._drive = settings.sharepoint_drive_id
        self._folder_id: str | None = None

    def run_once(self) -> SyncSummary:
        tenant_id = self._settings.bootstrap_tenant_id
        if self._folder_id is None:
            self._folder_id = self._graph.folder_id(
                self._drive, self._settings.sharepoint_intake_folder
            )
        with self._sessions() as session:
            cursor = session.scalar(
                select(IntegrationCursor.cursor).where(
                    IntegrationCursor.tenant_id == tenant_id,
                    IntegrationCursor.source == CURSOR_SOURCE,
                    IntegrationCursor.scope == self._drive,
                )
            )
        changes, delta_link = self._graph.delta(self._drive, cursor)
        candidates = [
            change
            for change in changes
            if change.is_file
            and not change.deleted
            and change.parent_id == self._folder_id
            and change.name.casefold().endswith(".pdf")
        ]
        submitted = skipped = 0
        for change in candidates:
            if self._submit(change, tenant_id):
                submitted += 1
            else:
                skipped += 1
        self._save_cursor(tenant_id, delta_link)
        summary = SyncSummary(seen=len(changes), submitted=submitted, skipped=skipped)
        logger.info(
            "sharepoint_intake_synced",
            changes=summary.seen,
            submitted=summary.submitted,
            skipped=summary.skipped,
        )
        return summary

    def _submit(self, change: DriveItemChange, tenant_id: UUID) -> bool:
        tag = change.content_tag or ""
        with self._sessions() as session:
            known = session.scalar(
                select(ExternalDocumentSource.id).where(
                    ExternalDocumentSource.tenant_id == tenant_id,
                    ExternalDocumentSource.source_system == "SHAREPOINT",
                    ExternalDocumentSource.item_id == change.item_id,
                    ExternalDocumentSource.content_tag == tag,
                )
            )
        if known is not None:
            return False
        if change.size is not None and change.size > self._settings.upload_max_bytes:
            logger.warning("sharepoint_file_too_large", item_id=change.item_id, size=change.size)
            return False
        try:
            data = self._graph.download(
                self._drive, change.item_id, max_bytes=self._settings.upload_max_bytes
            )
            result = self._intake.create_document(
                upload=UploadFile(
                    file=io.BytesIO(data),
                    filename=change.name,
                    headers=Headers({"content-type": "application/pdf"}),
                ),
                idempotency_key=idempotency_key(change),
                correlation_id=f"sharepoint-{change.item_id}"[:128],
                identity=configured_submitter(self._settings),
            )
        except (InvalidUpload, UploadTooLarge) as error:
            # A file the intake boundary rejects stays rejected; log it and move on.
            logger.warning(
                "sharepoint_file_rejected", item_id=change.item_id, reason=type(error).__name__
            )
            return False
        with self._sessions() as session, session.begin():
            document_id = result.response.document_id
            if (
                session.scalar(
                    select(ExternalDocumentSource.id).where(
                        ExternalDocumentSource.tenant_id == tenant_id,
                        ExternalDocumentSource.document_id == document_id,
                    )
                )
                is None
            ):
                session.add(
                    ExternalDocumentSource(
                        tenant_id=tenant_id,
                        document_id=document_id,
                        source_system="SHAREPOINT",
                        drive_id=self._drive,
                        item_id=change.item_id,
                        content_tag=tag,
                        item_name=change.name[:255],
                        web_url=change.web_url,
                    )
                )
        logger.info(
            "sharepoint_file_submitted",
            item_id=change.item_id,
            document_id=str(document_id),
            replayed=result.replayed,
        )
        return True

    def _save_cursor(self, tenant_id: UUID, delta_link: str) -> None:
        with self._sessions() as session, session.begin():
            row = session.scalar(
                select(IntegrationCursor)
                .where(
                    IntegrationCursor.tenant_id == tenant_id,
                    IntegrationCursor.source == CURSOR_SOURCE,
                    IntegrationCursor.scope == self._drive,
                )
                .with_for_update()
            )
            if row is None:
                session.add(
                    IntegrationCursor(
                        tenant_id=tenant_id,
                        source=CURSOR_SOURCE,
                        scope=self._drive,
                        cursor=delta_link,
                    )
                )
            else:
                row.cursor = delta_link


def run_forever(
    intake: SharePointIntake, poll_seconds: float, sleep: Callable[[float], None] = time.sleep
) -> None:
    while True:
        try:
            intake.run_once()
        except SharePointError as error:
            logger.warning("sharepoint_sync_failed", status=error.status, retryable=error.retryable)
        sleep(poll_seconds)


def main(argv: list[str]) -> None:
    from intake_api.application.intake import build_intake_service
    from intake_api.infrastructure.config import get_settings
    from intake_api.infrastructure.database import SessionFactory
    from intake_api.infrastructure.logging import configure_logging

    parser = argparse.ArgumentParser(prog="sharepoint_intake")
    parser.add_argument("--once", action="store_true", help="sync once and exit")
    arguments = parser.parse_args(argv[1:])
    settings = get_settings()
    configure_logging(settings.log_level)
    credentials = ClientCredentials.from_settings(settings)
    if credentials is None:
        raise SystemExit("Set the INTAKE_MICROSOFT_* credentials to run SharePoint intake")
    with httpx.Client(timeout=30) as client:
        graph = GraphDriveClient(client, TokenCache(credentials), settings.microsoft_graph_base_url)
        intake = SharePointIntake(
            settings, SessionFactory, build_intake_service(settings, SessionFactory), graph
        )
        if arguments.once:
            intake.run_once()
            return
        run_forever(intake, settings.sharepoint_poll_seconds)


if __name__ == "__main__":
    main(sys.argv)
