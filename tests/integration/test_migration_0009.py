"""Migration 0009_highlight: the results-table stage `highlight` (feature 12b, T015).

data-model.md «Миграция `0009_highlight.sql`»; research R-9. Only the CHECK of
`eval_result.stage` changes; the case outcomes stay as they are.
"""

from __future__ import annotations

import psycopg
import pytest

from docreader import db as dbmod
from docreader.outcomes import EvalStage
from tests.integration.test_migrate import _apply_up_to
from tests.integration.test_migration_0007 import _check_values

OLD_STAGES = {"fields", "rules", "search_plain", "search_rerank", "gold_blind", "checks"}


def _record(conn: psycopg.Connection, stage: str) -> int:
    row = conn.execute(
        "INSERT INTO eval_result (stage, provenance, metrics) VALUES (%s, '{}', '{}')"
        " RETURNING id",
        (stage,),
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_eval_stage_has_highlight() -> None:
    assert EvalStage.HIGHLIGHT.value == "highlight"


def test_migration_is_listed_as_applied(db) -> None:
    versions = {r[0] for r in db.execute("SELECT version FROM schema_migrations")}
    assert "0009_highlight" in versions


def test_stage_check_equals_the_enum(db) -> None:
    assert _check_values(db, "eval_result", "stage") == {e.value for e in EvalStage}


def test_stage_check_right_after_0009(empty_database_url: str) -> None:
    # later migrations add stages (0010: review_time); this one added only `highlight`
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0009_highlight")
        assert _check_values(conn, "eval_result", "stage") == OLD_STAGES | {"highlight"}


@pytest.mark.parametrize("stage", sorted(OLD_STAGES | {"highlight"}))
def test_every_stage_is_accepted(db, stage: str) -> None:
    _record(db, stage)


def test_unknown_stage_is_rejected(db) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _record(db, "highlighting")


def test_case_outcomes_are_unchanged(empty_database_url: str) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0008_checks")
        before = _check_values(conn, "eval_case", "outcome")
        assert dbmod.apply_migrations(conn)[0] == "0009_highlight"
        assert _check_values(conn, "eval_case", "outcome") == before
        assert {"correct", "wrong", "unlabeled"} <= before


def test_records_written_before_survive(empty_database_url: str) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        _apply_up_to(conn, "0008_checks")
        ids = {stage: _record(conn, stage) for stage in sorted(OLD_STAGES)}
        dbmod.apply_migrations(conn)
        rows = dict(conn.execute("SELECT id, stage FROM eval_result").fetchall())
        assert rows == {i: s for s, i in ids.items()}
        assert dbmod.apply_migrations(conn) == []  # a second run applies nothing
