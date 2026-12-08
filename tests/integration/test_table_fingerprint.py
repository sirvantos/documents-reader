"""The digest of the table a table answer counts by (feature 12f, T005; research R-6, FR-009).

Written by the main session: the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).

`asking.table_fingerprint` is equal while nothing changes and different after anything that
could change the result of the same query: a decision, a recomputed status, a removed
document, a new extraction value.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docreader import asking
from docreader.checks import DecisionKind
from docreader.config import Settings, load_settings
from docreader.db import connect
from docreader.decisions import Action, Decision, allowed_actions, current, decide
from tests.fakes.llm import ScriptedModel
from tests.integration.check_fixtures import CHECK_ANSWERS
from tests.integration.table_fixtures import add_checked_contracts

CONFIRM = Decision(DecisionKind.CONFIRM, None, None, None)


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def checked(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return add_checked_contracts(cli, use_model, tmp_path / "in")


def fingerprint(settings: Settings) -> str:
    with connect(settings) as conn:
        return asking.table_fingerprint(conn, settings)


def test_stable_without_changes(settings, checked) -> None:  # type: ignore[no-untyped-def]
    first = fingerprint(settings)
    assert len(first) == 64 and int(first, 16) >= 0
    assert fingerprint(settings) == first


def test_changes_after_a_decision(db, settings, checked) -> None:  # type: ignore[no-untyped-def]
    before = fingerprint(settings)
    rows = db.execute(
        "SELECT document_id, field FROM field_status WHERE status = 'needs_review'"
        " ORDER BY document_id, field"
    ).fetchall()
    with connect(settings) as conn:
        for doc, field in rows:
            shown = current(conn, settings, doc, field)
            open_actions = allowed_actions(
                shown.status, shown.system_result, decision=None, stale=False)
            if Action.CONFIRM in open_actions:
                decide(conn, settings, shown, CONFIRM)
                break
        else:
            pytest.fail("no field to confirm among the checked contracts")
    assert fingerprint(settings) != before


def test_changes_after_a_status_changes(db, settings, checked) -> None:  # type: ignore[no-untyped-def]
    before = fingerprint(settings)
    doc, field = db.execute(
        "SELECT document_id, field FROM field_status WHERE status = 'accepted'"
        " ORDER BY document_id, field LIMIT 1"
    ).fetchone()
    db.execute(
        "UPDATE field_status SET status = 'needs_review' WHERE document_id = %s AND field = %s",
        (doc, field),
    )
    db.commit()
    assert fingerprint(settings) != before


def test_changes_after_remove(cli, settings, checked) -> None:  # type: ignore[no-untyped-def]
    before = fingerprint(settings)
    doc = sorted(checked.values())[0]
    assert cli("remove", doc, "--yes").exit_code == 0
    assert fingerprint(settings) != before


def test_changes_after_a_new_extraction(cli, use_model, settings, checked) -> None:  # type: ignore[no-untyped-def]
    before = fingerprint(settings)
    names = sorted(checked)
    use_model(ScriptedModel(CHECK_ANSWERS[names[1]]))  # another contract's values
    result = cli("extract", checked[names[0]])
    assert result.exit_code == 0, result.stderr
    assert fingerprint(settings) != before
