import sqlite3
from pathlib import Path

import pytest

from intake_api.application.certificates_reference import (
    REFERENCE_TABLES,
    parse_reference_csv,
)
from intake_api.application.claims_reference import ReferenceDataError
from intake_api.integrations.fabric import (
    DbApiConnection,
    FabricReferenceError,
    FabricReferenceReader,
    rows_as_csv,
)

ROOT = Path("test-data/certificates")


def _texts() -> dict[str, str]:
    return {name: (ROOT / f"{name}.csv").read_text() for name in REFERENCE_TABLES}


def test_the_reference_csv_files_parse_and_cross_check() -> None:
    reference = parse_reference_csv(_texts())

    assert len(reference.po_lines) == 19
    assert {spec.part_number for spec in reference.specs} == {
        "RC-1042",
        "RC-2210",
        "RC-3307",
        "RC-4415",
        "RC-5120",
    }
    moisture = next(s for s in reference.specs if s.characteristic == "Moisture content")
    assert moisture.aliases == ("Moisture",)
    assert moisture.lower_limit is None


def test_a_bad_row_or_an_unknown_revision_rejects_the_whole_load() -> None:
    texts = _texts()
    broken = dict(
        texts, spec_characteristics=texts["spec_characteristics"] + "RC-9999,A,Mass,,g,1,\n"
    )
    with pytest.raises(ReferenceDataError, match="unknown part revision"):
        parse_reference_csv(broken)
    no_limit = dict(
        texts, spec_characteristics=texts["spec_characteristics"] + "RC-1042,C,Color,,-,,\n"
    )
    with pytest.raises(ReferenceDataError, match="spec_characteristics row"):
        parse_reference_csv(no_limit)


def _fabric_like(rows: dict[str, str]) -> sqlite3.Connection:
    """SQLite stands in for the SQL endpoint: an attached database plays the view schema."""
    connection = sqlite3.connect(":memory:")
    connection.execute("ATTACH DATABASE ':memory:' AS intake")
    for table, text in rows.items():
        columns = REFERENCE_TABLES[table]
        connection.execute(
            f"CREATE TABLE intake.{table} ({', '.join(f'{c} TEXT' for c in columns)})"
        )
        records = [line.split(",") for line in text.strip().splitlines()[1:]]
        connection.executemany(
            f"INSERT INTO intake.{table} VALUES ({', '.join('?' for _ in columns)})",  # noqa: S608
            records,
        )
    return connection


def test_the_fabric_reader_returns_rows_the_csv_loader_accepts() -> None:
    simple = {
        "po_lines": "po_number,line_number,supplier,part_number,revision,quantity,unit,status\n"
        "PO-48001,1,Calder Polymers Inc.,RC-1042,C,5000,KG,OPEN\n",
        "goods_receipts": "receipt_number,po_number,part_number,lot_number,quantity,unit,"
        "received_date,status\nGR-1,PO-48001,RC-1042,LOT-1,5000,KG,2026-11-10,QUARANTINE\n",
        "part_revisions": "part_number,revision,status,description,min_shelf_life_days\n"
        "RC-1042,C,RELEASED,Resin,180\n",
        "spec_characteristics": "part_number,revision,characteristic,aliases,unit,lower_limit,"
        "upper_limit\nRC-1042,C,Moisture content,Moisture,%,,0.20\n",
        "approved_suppliers": "supplier,part_number,status\n"
        "Calder Polymers Inc.,RC-1042,APPROVED\n",
    }
    connection = _fabric_like(simple)
    reader = FabricReferenceReader(lambda: _Unclosable(connection), schema="intake")

    rows = reader.read_views()
    reference = parse_reference_csv(rows_as_csv(rows))

    assert rows["po_lines"][0]["supplier"] == "Calder Polymers Inc."
    assert reference.receipts[0].lot_number == "LOT-1"
    assert str(reference.specs[0].upper_limit) == "0.20"


def test_the_schema_name_cannot_carry_sql() -> None:
    with pytest.raises(FabricReferenceError):
        FabricReferenceReader(lambda: _Unclosable(sqlite3.connect(":memory:")), schema="x; DROP")


class _Unclosable:
    """sqlite3 connections use cursor().execute(); adapt fetchmany and close to the protocol."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def cursor(self) -> sqlite3.Cursor:
        return self._connection.cursor()

    def close(self) -> None:
        return None


_: type[DbApiConnection] = _Unclosable  # the adapter satisfies the reader's protocol
