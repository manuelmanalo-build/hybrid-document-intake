"""Load the supplier-certificate reference data into the bootstrap tenant (ADR 0011).

Usage:
    python -m intake_api.load_certificate_reference [directory]
        Load the five CSV files (default test-data/certificates).
    python -m intake_api.load_certificate_reference --source fabric [--export-dir DIR]
        Read the five views from the Fabric SQL analytics endpoint in
        INTAKE_FABRIC_SQL_CONNECTION_STRING (schema INTAKE_FABRIC_REFERENCE_SCHEMA) and load them,
        or with --export-dir write them as CSV files instead of loading.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

import structlog

from intake_api.application.certificates_reference import (
    REFERENCE_TABLES,
    CertificateReferenceSet,
    load_certificate_reference_data,
    parse_reference_csv,
)
from intake_api.application.claims_reference import MAX_REFERENCE_FILE_BYTES, ReferenceDataError
from intake_api.infrastructure.config import Settings, get_settings
from intake_api.infrastructure.logging import configure_logging
from intake_api.integrations.fabric import (
    FabricReferenceReader,
    mssql_connection_factory,
    rows_as_csv,
)

logger = structlog.get_logger(__name__)


def _read(path: Path) -> str:
    with path.open("rb") as stream:
        data = stream.read(MAX_REFERENCE_FILE_BYTES + 1)
    if len(data) > MAX_REFERENCE_FILE_BYTES:
        raise ReferenceDataError(f"{path.name} exceeds the bounded size")
    return data.decode()


def read_csv_directory(directory: Path) -> dict[str, str]:
    return {name: _read(directory / f"{name}.csv") for name in REFERENCE_TABLES}


def read_fabric(settings: Settings) -> dict[str, str]:
    secret = settings.fabric_sql_connection_string
    if secret is None or not secret.get_secret_value().strip():
        raise ReferenceDataError("Set INTAKE_FABRIC_SQL_CONNECTION_STRING to read from Fabric")
    reader = FabricReferenceReader(
        mssql_connection_factory(secret.get_secret_value()),
        schema=settings.fabric_reference_schema,
    )
    return rows_as_csv(reader.read_views())


def _digest(texts: dict[str, str]) -> str:
    return hashlib.sha256(b"\0".join(texts[name].encode() for name in REFERENCE_TABLES)).hexdigest()


def load(settings: Settings, texts: dict[str, str], *, source: str) -> None:
    from intake_api.infrastructure.database import SessionFactory

    reference: CertificateReferenceSet = parse_reference_csv(texts)
    digest = _digest(texts)
    with SessionFactory() as session, session.begin():
        summary = load_certificate_reference_data(
            session,
            tenant_id=settings.bootstrap_tenant_id,
            reference=reference,
            actor_id=f"certificate-reference-loader-{source}",
            correlation_id=f"certificate-reference-{digest[:16]}",
            source=source,
            source_sha256=digest,
        )
    logger.info(
        "certificate_reference_data_loaded",
        tenant_id=str(settings.bootstrap_tenant_id),
        source=source,
        source_sha256=digest,
        po_lines=summary.po_lines,
        receipts=summary.receipts,
        revisions=summary.revisions,
        spec_characteristics=summary.spec_characteristics,
        approved_suppliers=summary.approved_suppliers,
    )


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="load_certificate_reference")
    parser.add_argument("directory", nargs="?")
    parser.add_argument("--source", choices=("csv", "fabric"), default="csv")
    parser.add_argument("--export-dir", type=Path)
    arguments = parser.parse_args(argv[1:])
    settings = get_settings()
    configure_logging(settings.log_level)
    if arguments.source == "fabric":
        texts = read_fabric(settings)
        parse_reference_csv(texts)  # validate before writing anything anywhere
        if arguments.export_dir is not None:
            arguments.export_dir.mkdir(parents=True, exist_ok=True)
            for name, text in texts.items():
                (arguments.export_dir / f"{name}.csv").write_text(text)
            logger.info("certificate_reference_exported", directory=str(arguments.export_dir))
            return
        load(settings, texts, source="fabric")
        return
    directory = Path(
        arguments.directory
        or os.environ.get("INTAKE_CERTIFICATE_REFERENCE_DIR", "test-data/certificates")
    )
    load(settings, read_csv_directory(directory), source="csv")


if __name__ == "__main__":
    main(sys.argv)
