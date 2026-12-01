"""Freshness of checks without reading the text, and values on an older text (12d; T006).

research R-11; clarification 2026-12-01 (H1): values extracted from a text that has
changed since are stale everywhere — in `split_fresh`, in the table of current values of
feature 10 (`load_rows`) and so in `ask-table`. Synthetic contracts of
`table_fixtures.add_checked_contracts`. Written by the main session; the implementer must
not edit, weaken, skip or delete these tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docreader import checks, table_answer
from docreader.checks import CellState
from docreader.config import load_settings
from tests.fakes.llm import ScriptedModel
from tests.integration.table_fixtures import add_checked_contracts, reply
from tests.table_guard import run_clean

SKIPPED = "check-date"


@pytest.fixture
def ids(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return add_checked_contracts(cli, use_model, tmp_path / "in", skip=(SKIPPED,))


def stored_runs(db) -> dict[str, int]:  # type: ignore[no-untyped-def]
    return {
        doc: run for doc, run in db.execute(
            "SELECT document_id, max(run_id) FROM field_value GROUP BY document_id"
        )
    }


def change_text(db, doc: str) -> None:  # type: ignore[no-untyped-def]
    """What a re-read with a changed text leaves: a new text sum, the old values."""
    db.execute(
        "UPDATE document_text SET text_sha256 = %s WHERE document_id = %s", ("c" * 64, doc)
    )


def test_extraction_runs_in_one_query(db, ids) -> None:  # type: ignore[no-untyped-def]
    docs = sorted(ids.values())
    got = checks.extraction_runs(db, docs)
    assert got == stored_runs(db)
    assert ids[SKIPPED] not in got


def test_split_fresh_reads_no_text(db, ids, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    settings = load_settings()
    docs = sorted(ids.values())

    def forbidden(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("split_fresh must not load the document text")

    monkeypatch.setattr(checks, "load_document", forbidden)
    fresh, stale = checks.split_fresh(db, settings, docs)
    assert sorted(fresh) == sorted(d for d in docs if d != ids[SKIPPED])
    assert stale == []


@pytest.mark.parametrize(
    "spoil",
    [
        "UPDATE field_status SET checks_version = 'old' WHERE document_id = %s",
        "UPDATE field_status SET settings_sha256 = repeat('0', 64) WHERE document_id = %s",
    ],
)
def test_split_fresh_still_finds_stale_checks(db, ids, spoil: str) -> None:  # type: ignore[no-untyped-def]
    doc = next(d for name, d in ids.items() if name != SKIPPED)
    db.execute(spoil, (doc,))
    fresh, stale = checks.split_fresh(db, load_settings(), sorted(ids.values()))
    assert stale == [doc] and doc not in fresh


def test_values_on_a_changed_text_are_stale(db, ids) -> None:  # type: ignore[no-untyped-def]
    doc = next(d for name, d in ids.items() if name != SKIPPED)
    fresh, stale = checks.split_fresh(db, load_settings(), sorted(ids.values()))
    assert doc in fresh
    change_text(db, doc)
    fresh, stale = checks.split_fresh(db, load_settings(), sorted(ids.values()))
    assert doc in stale and doc not in fresh


def test_load_rows_marks_only_that_document_stale(db, ids) -> None:  # type: ignore[no-untyped-def]
    settings = load_settings()
    doc = next(d for name, d in ids.items() if name != SKIPPED)
    before = {row.document_id: row.cells for row in table_answer.load_rows(db, settings)}
    change_text(db, doc)
    after = {row.document_id: row.cells for row in table_answer.load_rows(db, settings)}
    assert {cell.state for cell in after[doc].values()} == {CellState.CHECKS_STALE}
    assert {k: v for k, v in after.items() if k != doc} == {
        k: v for k, v in before.items() if k != doc
    }


def test_ask_table_does_not_count_values_on_a_changed_text(  # type: ignore[no-untyped-def]
    cli, db, use_model, ids
) -> None:
    doc = next(d for name, d in ids.items() if name != SKIPPED)
    change_text(db, doc)
    use_model(ScriptedModel(reply(action="list", field="amount_with_vat", op="gt",
                                  value="1")))
    result = run_clean(cli, db, "Какие договоры дороже рубля?", "--json")
    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    rows = {r["document_id"] for r in data["result"]["rows"]}
    assert doc not in rows
    assert doc in data["result"]["excluded"]["checks_stale"]
