# ruff: noqa: F811 - tests take the imported `docs` and `settings` fixtures as parameters
"""SC-003: a decision from the screen and the same decision from the queue page's answers
file give the same field state; undo on the screen and `check undo` too (12e, T005).

The same field of the same document goes through both paths in turn (undone in between),
so the data are identical: statuses (status, reasons, flags) and the decision row must be
equal except its provenance (`answers_sha256`, `decided_at`).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docreader import decisions
from docreader.checks import DecisionKind
from docreader.decisions import Decision
from tests.integration.decision_fixtures import (  # noqa: F401  (fixtures)
    docs,
    settings,
)

GROSS = "amount_with_vat"
END = "contract_end_date"


def _state(db, doc: str) -> tuple:  # type: ignore[no-untyped-def]
    statuses = db.execute(
        "SELECT field, status, reasons, flags FROM field_status WHERE document_id = %s"
        " ORDER BY field", (doc,),
    ).fetchall()
    decided = db.execute(
        "SELECT field, kind, value_text, value_normalized, clause_key, system_result,"
        " system_normalized FROM field_decision WHERE document_id = %s ORDER BY field", (doc,),
    ).fetchall()
    return statuses, decided


def _load(cli, data_dir: Path, item: dict) -> None:  # type: ignore[no-untyped-def]
    built = cli("check", "queue", "--json")
    assert built.exit_code == 0, built.stderr
    folder = (data_dir / json.loads(built.stdout)["path"]).parent
    build = json.loads((folder / "cards.json").read_text(encoding="utf-8"))["build"]
    path = data_dir / f"check-review-{build}.json"
    path.write_text(json.dumps({"format": "docreader-check-review/1", "build": build,
                                "cards": [item]}, ensure_ascii=False), encoding="utf-8")
    loaded = cli("check", "load", path, "--json")
    assert loaded.exit_code == 0, loaded.stderr
    assert json.loads(loaded.stdout)["errors"] == []


CASES = [
    ("check-vat", GROSS, {"answer": "agree"}, None),
    ("check-vat", GROSS, {"answer": "typed", "value": "1 200 000,00"}, ("1 200 000,00", None)),
    ("check-vat", GROSS, {"answer": "typed", "value": "1 200 000,00", "clause": "2.1"},
     ("1 200 000,00", "2.1")),
    ("check-date", END, {"answer": "absent"}, None),
]


@pytest.mark.parametrize(("name", "field", "answer", "typed"), CASES)
def test_screen_and_answers_file_give_the_same_state(  # type: ignore[no-untyped-def]
    cli, db, data_dir, settings, docs, name: str, field: str, answer: dict,
    typed: tuple[str, str | None] | None,
) -> None:
    doc = docs[name]
    if typed is not None:
        decision = decisions.typed_decision(db, doc, field, typed[0], typed[1])
    elif answer["answer"] == "agree":
        decision = Decision(DecisionKind.CONFIRM, None, None, None)
    else:
        decision = Decision(DecisionKind.ABSENT, None, None, None)
    decisions.decide(db, settings, decisions.current(db, settings, doc, field), decision)
    by_screen = _state(db, doc)

    decisions.undo(db, settings, doc, field, None)
    item = {"key": f"{doc}/{field}", **answer}
    if "clause" in item:
        item["clause"] = f"{doc}/{item['clause']}"
    _load(cli, data_dir, item)
    by_file = _state(db, doc)
    assert by_file == by_screen


def test_undo_on_screen_and_by_command(cli, db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    confirm = Decision(DecisionKind.CONFIRM, None, None, None)
    decided = decisions.decide(db, settings, decisions.current(db, settings, doc, GROSS), confirm)
    decisions.undo(db, settings, doc, GROSS, decided)
    by_screen = _state(db, doc)
    decisions.decide(db, settings, decisions.current(db, settings, doc, GROSS), confirm)
    result = cli("check", "undo", doc, GROSS)
    assert result.exit_code == 0, result.stderr
    assert _state(db, doc) == by_screen
