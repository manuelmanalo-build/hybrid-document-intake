"""Read certificate reference data from views in a Microsoft Fabric SQL analytics endpoint.

The views (`<schema>.po_lines`, `goods_receipts`, `part_revisions`, `spec_characteristics`,
`approved_suppliers`) expose the same columns as the CSV files, so the rows go through the same
validation and loader. Map them from Link to Fabric tables (Dynamics 365) and mirrored PLM data;
docs/microsoft-integration.md has starting-point view definitions.

Any DB-API 2.0 connection works. The default uses Microsoft's `mssql-python` driver, which is not a
project dependency: run the loader with `uv run --with mssql-python ...`.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, cast

from intake_api.application.certificates_reference import REFERENCE_TABLES

MAX_ROWS_PER_VIEW = 50_000
_SCHEMA = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class DbApiCursor(Protocol):
    def execute(self, operation: str, /) -> object: ...

    def fetchmany(self, size: int, /) -> Sequence[Sequence[object]]: ...

    def close(self) -> None: ...


class DbApiConnection(Protocol):
    def cursor(self) -> DbApiCursor: ...

    def close(self) -> None: ...


class FabricReferenceError(RuntimeError):
    pass


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip()


class FabricReferenceReader:
    """Reads every reference view in one connection; identifiers are constants, never input."""

    def __init__(self, connect: Callable[[], DbApiConnection], *, schema: str) -> None:
        if not _SCHEMA.match(schema):
            raise FabricReferenceError("The Fabric reference schema name is not a plain identifier")
        self._connect = connect
        self._schema = schema

    def read_views(self) -> dict[str, list[dict[str, str]]]:
        connection = self._connect()
        try:
            return {
                table: self._read_view(connection, table, columns)
                for table, columns in REFERENCE_TABLES.items()
            }
        finally:
            connection.close()

    def _read_view(
        self, connection: DbApiConnection, table: str, columns: Sequence[str]
    ) -> list[dict[str, str]]:
        selected = ", ".join(f"[{column}]" for column in columns)
        cursor = connection.cursor()
        try:
            cursor.execute(f"SELECT {selected} FROM [{self._schema}].[{table}]")  # noqa: S608
            rows: list[dict[str, str]] = []
            while batch := cursor.fetchmany(1000):
                rows.extend(
                    {column: _text(value) for column, value in zip(columns, row, strict=True)}
                    for row in batch
                )
                if len(rows) > MAX_ROWS_PER_VIEW:
                    raise FabricReferenceError(f"{table} exceeds {MAX_ROWS_PER_VIEW} rows")
            return rows
        finally:
            cursor.close()


def mssql_connection_factory(connection_string: str) -> Callable[[], DbApiConnection]:
    """Connect with `mssql-python`, imported only when used."""

    def connect() -> DbApiConnection:
        try:
            module = importlib.import_module("mssql_python")
        except ModuleNotFoundError as error:
            raise FabricReferenceError(
                "The mssql-python driver is not installed; run the loader with "
                "`uv run --with mssql-python python -m intake_api.load_certificate_reference ...`"
            ) from error
        connect_function = cast(Callable[[str], DbApiConnection], module.connect)
        return connect_function(connection_string)

    return connect


def rows_as_csv(rows: Mapping[str, list[dict[str, str]]]) -> dict[str, str]:
    """The same rows as CSV text, one file per view, for review or the Compose loader."""
    import csv
    import io

    texts: dict[str, str] = {}
    for table, records in rows.items():
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer, fieldnames=list(REFERENCE_TABLES[table]), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(records)
        texts[table] = buffer.getvalue()
    return texts
