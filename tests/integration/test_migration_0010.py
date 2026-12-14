"""Migration 0010_screen_decisions: decisions from the screen, stage `review_time` (12e, T001).

data-model.md «`field_decision`», «`eval_result.stage`»; research R-7. A decision taken on
the screen has no answers file: `answers_sha256` may be NULL; a non-null value is still a
SHA-256. The results table gets the stage of the SC-004 measurement.
"""

from __future__ import annotations

import psycopg
import pytest

from docreader import db as dbmod
from docreader.outcomes import EvalStage
from tests.integration.gold_fixtures import insert_documents
from tests.integration.test_migrate import _apply_up_to
from tests.integration.test_migration_0007 import _check_values

EARLIER_STAGES = {
    "fields", "rules", "search_plain", "search_rerank", "gold_blind", "checks", "highlight",
}
SHA = "a" * 64


def _document(conn: psycopg.Connection) -> None:
    insert_documents(conn, 1)


def _decision(
    conn: psycopg.Connection, sha: str | None, *, kind: str = "confirm",
    value: str | None = None, doc_id: str = "D-0001", field: str = "contract_number",
) -> None:
    conn.execute(
        "INSERT INTO field_decision (document_id, field, kind, value_text, value_normalized,"
        " system_result, system_normalized, answers_sha256)"
        " VALUES (%s, %s, %s, %s, %s, 'found', '1', %s)",
        (doc_id, field, kind, value, value, sha),
    )


def _record(conn: psycopg.Connection, stage: str) -> None:
    conn.execute(
        "INSERT INTO eval_result (stage, provenance, metrics) VALUES (%s, '{}', '{}')", (stage,)
    )


def test_eval_stage_has_review_time() -> None:
    assert EvalStage.REVIEW_TIME.value == "review_time"


def test_migration_is_listed_as_applied(db: psycopg.Connection) -> None:
    versions = {r[0] for r in db.execute("SELECT version FROM schema_migrations")}
    assert "0010_screen_decisions" in versions


def test_stage_check_equals_the_enum(db: psycopg.Connection) -> None:
    assert _check_values(db, "eval_result", "stage") == {e.value for e in EvalStage}
    assert _check_values(db, "eval_result", "stage") == EARLIER_STAGES | {"review_time"}


@pytest.mark.parametrize("stage", sorted(EARLIER_STAGES | {"review_time"}))
def test_every_stage_is_accepted(db: psycopg.Connection, stage: str) -> None:
    _record(db, stage)


def test_unknown_stage_is_rejected(db: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _record(db, "review")


def test_decision_without_answers_file_is_accepted(db: psycopg.Connection) -> None:
    _document(db)
    _decision(db, None)
    row = db.execute("SELECT answers_sha256 FROM field_decision").fetchone()
    assert row == (None,)


def test_decision_with_answers_file_keeps_its_hash(db: psycopg.Connection) -> None:
    _document(db)
    _decision(db, SHA)
    assert db.execute("SELECT answers_sha256 FROM field_decision").fetchone() == (SHA,)


def test_bad_hash_is_still_refused(db: psycopg.Connection) -> None:
    _document(db)
    with pytest.raises(psycopg.errors.CheckViolation):
        _decision(db, "not-a-hash")


def test_correction_without_value_is_still_refused(db: psycopg.Connection) -> None:
    _document(db)
    with pytest.raises(psycopg.errors.CheckViolation):
        _decision(db, None, kind="correct", value=None)


def test_decisions_written_before_survive(empty_database_url: str) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0009_highlight")
        _document(conn)
        _decision(conn, SHA)
        _decision(conn, SHA, kind="correct", value="12", field="amount_with_vat")
        _record(conn, "highlight")
        assert dbmod.apply_migrations(conn)[0] == "0010_screen_decisions"
        rows = conn.execute(
            "SELECT field, kind, answers_sha256 FROM field_decision ORDER BY field"
        ).fetchall()
        assert rows == [("amount_with_vat", "correct", SHA), ("contract_number", "confirm", SHA)]
        assert conn.execute("SELECT stage FROM eval_result").fetchall() == [("highlight",)]
        assert dbmod.apply_migrations(conn) == []
