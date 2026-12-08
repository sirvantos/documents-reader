# ruff: noqa: F811 - tests take the imported `docs` and `settings` fixtures as parameters
"""`docreader check undo ID FIELD [--json]` (feature 12e, T006; research R-3; contracts §4).

Undo is the command form of «Отменить решение» on the screen (principle VIII 4.4.0). Its
output names the document, the field and the status only: it holds no field value.
"""

from __future__ import annotations

import json
from pathlib import Path

from docreader import decisions
from tests.integration.decision_fixtures import (  # noqa: F401  (fixtures)
    decision_of,
    docs,
    settings,
    status_of,
)

GROSS = "amount_with_vat"


def _decide_correct(db, settings, doc: str) -> None:  # type: ignore[no-untyped-def]
    shown = decisions.current(db, settings, doc, GROSS)
    decision = decisions.typed_decision(db, doc, GROSS, "1 200 000,00", None)
    decisions.decide(db, settings, shown, decision)


def test_undo_a_decision_then_again(cli, db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    rules_status = status_of(db, doc, GROSS)
    _decide_correct(db, settings, doc)
    result = cli("check", "undo", doc, GROSS)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == f"{doc} {GROSS}: решение отменено; статус: требует просмотра"
    assert decision_of(db, doc, GROSS) is None
    assert status_of(db, doc, GROSS) == rules_status
    again = cli("check", "undo", doc, GROSS)
    assert again.exit_code == 0
    assert again.stdout.strip() == f"{doc} {GROSS}: решения не было, ничего не изменено"


def test_json(cli, db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    _decide_correct(db, settings, doc)
    result = cli("check", "undo", doc, GROSS, "--json")
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "document_id": doc, "field": GROSS, "had_decision": True, "status": "needs_review",
    }


def test_output_holds_no_value(cli, db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    _decide_correct(db, settings, doc)
    for args in ((doc, GROSS), (doc, GROSS, "--json")):
        result = cli("check", "undo", *args)
        for value in ("1 200 000", "1200000", "1 250 000", "1250000"):
            assert value not in result.stdout + result.stderr


def test_unknown_document_field_and_no_extraction(cli, docs, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    for args in (("D-9999", GROSS), (doc, "price"), (doc,), ()):
        result = cli("check", "undo", *args)
        assert result.exit_code == 1, args
        assert result.stderr.strip(), args
    # a document added and read, never extracted
    from tests.synthetic import make_pdfs as mk

    folder = tmp_path / "plain"
    folder.mkdir()
    mk.make_contract_ru(folder / "plain.pdf")
    added = cli("add", folder / "plain.pdf", "--json")
    plain = json.loads(added.stdout)["files"][0]["document_id"]
    result = cli("check", "undo", plain, GROSS)
    assert result.exit_code == 1
    assert plain in result.stderr


def test_stale_checks(cli, db, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    db.execute("UPDATE document_text SET text_sha256 = %s WHERE document_id = %s",
               ("0" * 64, doc))
    result = cli("check", "undo", doc, GROSS)
    assert result.exit_code == 1
    assert f"Проверки {doc} устарели — docreader check {doc}" in result.stderr


def test_help_mentions_undo(cli) -> None:  # type: ignore[no-untyped-def]
    result = cli("check", "--help")
    assert "undo" in result.stdout
