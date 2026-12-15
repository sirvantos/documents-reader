"""Migration 0013_work_term_warranty_fields: the names of «Сроки и гарантия» (feature 18, T004).

research.md R-6: the CHECKs on `field` of `field_value`, `field_check`, `field_status` and
`field_decision` allow the sixteen extracted names (six prototype, three of «НДС и валюта»,
four of «Оплата» and `work_end_date`, `warranty_works_months`, `performance_security_amount`);
an unknown name is refused; rows written before the migration stay.
"""

from __future__ import annotations

import psycopg
import pytest
from psycopg import sql

from docreader import db as dbmod
from docreader.fields import EXTRACTED_NAMES, TERMS_FIELDS
from tests.integration.gold_fixtures import insert_documents
from tests.integration.test_migrate import _apply_up_to
from tests.integration.test_migration_0007 import _check_values
from tests.integration.test_migration_0011 import TABLES, _constraint_names, _insert, _run

TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)
MIGRATION = "0013_work_term_warranty_fields"


def test_migration_is_listed_as_applied(db: psycopg.Connection) -> None:
    versions = {r[0] for r in db.execute("SELECT version FROM schema_migrations")}
    assert MIGRATION in versions


def test_constraints_keep_their_names(db: psycopg.Connection) -> None:
    assert _constraint_names(db) == {f"{t}_field_check" for t in TABLES}


@pytest.mark.parametrize("table", TABLES)
def test_check_lists_the_extracted_names(db: psycopg.Connection, table: str) -> None:
    assert len(EXTRACTED_NAMES) == 16
    assert _check_values(db, table, "field") == set(EXTRACTED_NAMES)


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("field", TERMS_NAMES)
def test_terms_names_are_accepted(db: psycopg.Connection, table: str, field: str) -> None:
    insert_documents(db, 1)
    _insert(db, table, field, _run(db))


@pytest.mark.parametrize("table", TABLES)
def test_unknown_name_is_refused(db: psycopg.Connection, table: str) -> None:
    insert_documents(db, 1)
    run_id = _run(db)
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert(db, table, "warranty_months", run_id)


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("field", TERMS_NAMES)
def test_terms_names_were_refused_before(
    empty_database_url: str, table: str, field: str
) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0012_payment_terms_fields")
        insert_documents(conn, 1)
        run_id = _run(conn)
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert(conn, table, field, run_id)


def test_rows_written_before_survive(empty_database_url: str) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0012_payment_terms_fields")
        insert_documents(conn, 1)
        run_id = _run(conn)
        for table in TABLES:
            _insert(conn, table, "payment_days", run_id)
        assert dbmod.apply_migrations(conn) == [MIGRATION]
        for table in TABLES:
            query = sql.SQL("SELECT field FROM {}").format(sql.Identifier(table))
            rows = conn.execute(query).fetchall()
            assert rows == [("payment_days",)], table
        assert dbmod.apply_migrations(conn) == []
