"""Shared fixtures of the decision tests (feature 12e): the feature 06 check contracts,
extracted with scripted model answers and checked, so that their fields have the
statuses listed in `test_check_cli.py` (amount mismatches, a missing amount, a date out of
range, equal parties). Nothing here reads a real contract.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from docreader.config import Settings, load_settings
from tests.fakes.llm import ScriptedModel
from tests.integration.check_fixtures import CHECK_ANSWERS, add_check_contracts


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def docs(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """Document id of each check contract by name; extracted and checked."""
    ids = add_check_contracts(cli, tmp_path / "in")
    for name, doc in ids.items():
        use_model(ScriptedModel(CHECK_ANSWERS[name]))
        assert cli("extract", doc).exit_code == 0
    assert cli("check").exit_code == 0
    return ids


def status_of(db: psycopg.Connection, doc: str, field: str) -> tuple[str, list[str], list[str]]:
    row = db.execute(
        "SELECT status, reasons, flags FROM field_status WHERE document_id = %s AND field = %s",
        (doc, field),
    ).fetchone()
    assert row is not None
    return row[0], list(row[1]), list(row[2])


def decision_of(db: psycopg.Connection, doc: str, field: str) -> tuple | None:
    return db.execute(
        "SELECT kind, value_text, value_normalized, clause_key, system_result,"
        " system_normalized, answers_sha256 FROM field_decision"
        " WHERE document_id = %s AND field = %s",
        (doc, field),
    ).fetchone()


def counts(db: psycopg.Connection) -> dict[str, int]:
    tables = ("field_decision", "field_status", "field_check", "field_value", "run")
    return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables}
