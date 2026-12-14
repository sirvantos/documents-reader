"""Migration 0011_vat_currency_fields: the names of the group «НДС и валюта» (feature 16, T005).

research.md R-7: the CHECKs on `field` of `field_value`, `field_check`, `field_status` and
`field_decision` allow the six prototype names and `vat_rate`, `vat_amount`, `currency`;
an unknown name is refused; rows written before the migration stay.
"""

from __future__ import annotations

import psycopg
import pytest
from psycopg import sql

from docreader import db as dbmod
from docreader.fields import EXTRACTED_NAMES, VAT_NAMES
from tests.integration.gold_fixtures import insert_documents
from tests.integration.test_migrate import _apply_up_to

TABLES = ("field_value", "field_check", "field_status", "field_decision")
SHA = "a" * 64


def _run(conn: psycopg.Connection) -> int:
    row = conn.execute(
        "INSERT INTO run (stage, code_version, settings) VALUES ('extraction', 't', '{}')"
        " RETURNING id"
    ).fetchone()
    assert row is not None
    return int(row[0])


def _insert(conn: psycopg.Connection, table: str, field: str, run_id: int) -> None:
    if table == "field_value":
        conn.execute(
            "INSERT INTO field_value (document_id, field, result, source_text_sha256, run_id)"
            " VALUES ('D-0001', %s, 'not_found', %s, %s)",
            (field, SHA, run_id),
        )
    elif table == "field_check":
        conn.execute(
            "INSERT INTO field_check (document_id, field, rule, outcome, reason, run_id)"
            " VALUES ('D-0001', %s, 'required', 'passed', NULL, %s)",
            (field, run_id),
        )
    elif table == "field_status":
        conn.execute(
            "INSERT INTO field_status (document_id, field, status, reasons, flags,"
            " extraction_run_id, checks_version, settings_sha256, run_id)"
            " VALUES ('D-0001', %s, 'not_found', '{}', '{}', %s, '16.1', %s, %s)",
            (field, run_id, SHA, run_id),
        )
    else:
        conn.execute(
            "INSERT INTO field_decision (document_id, field, kind, system_result,"
            " answers_sha256) VALUES ('D-0001', %s, 'confirm', 'found', %s)",
            (field, SHA),
        )


def _constraint_names(conn: psycopg.Connection) -> set[str]:
    return {
        name for (name,) in conn.execute(
            "SELECT conname FROM pg_constraint WHERE conname = ANY(%s)",
            ([f"{t}_field_check" for t in TABLES],),
        )
    }


def test_migration_is_listed_as_applied(db: psycopg.Connection) -> None:
    versions = {r[0] for r in db.execute("SELECT version FROM schema_migrations")}
    assert "0011_vat_currency_fields" in versions


def test_constraints_keep_their_names(db: psycopg.Connection) -> None:
    assert _constraint_names(db) == {f"{t}_field_check" for t in TABLES}


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("field", EXTRACTED_NAMES)
def test_every_extracted_name_is_accepted(db: psycopg.Connection, table: str, field: str) -> None:
    insert_documents(db, 1)
    _insert(db, table, field, _run(db))


@pytest.mark.parametrize("table", TABLES)
def test_unknown_name_is_refused(db: psycopg.Connection, table: str) -> None:
    insert_documents(db, 1)
    run_id = _run(db)
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert(db, table, "vat_total", run_id)


@pytest.mark.parametrize("table", TABLES)
def test_group_names_were_refused_before(empty_database_url: str, table: str) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0010_screen_decisions")
        insert_documents(conn, 1)
        run_id = _run(conn)
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert(conn, table, VAT_NAMES[0], run_id)


def test_rows_written_before_survive(empty_database_url: str) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0010_screen_decisions")
        assert _constraint_names(conn) == {f"{t}_field_check" for t in TABLES}
        insert_documents(conn, 1)
        run_id = _run(conn)
        for table in TABLES:
            _insert(conn, table, "amount_with_vat", run_id)
        # later migrations (0012, feature 17) are applied after it
        assert dbmod.apply_migrations(conn)[0] == "0011_vat_currency_fields"
        for table in TABLES:
            query = sql.SQL("SELECT field FROM {}").format(sql.Identifier(table))
            rows = conn.execute(query).fetchall()
            assert rows == [("amount_with_vat",)], table
        assert dbmod.apply_migrations(conn) == []
