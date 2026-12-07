# ruff: noqa: F811 - tests take the imported `docs` and `settings` fixtures as parameters
"""A decision taken on the screen is seen everywhere (feature 12e, T016; FR-011, SC-002).

`fields`, `list`, the table of feature 10 (`table_answer.load_rows`, `ask-table`), the
queue (`queue_cards`, `check queue`) read the stored decision; after `undo` all are back.
Expected to pass with no new code (shared functions); a failure is a finding.
"""

from __future__ import annotations

import json

from docreader import decisions, docview, screen, table_answer
from docreader.check_queue import queue_cards
from tests.fakes.llm import ScriptedModel
from tests.integration.decision_fixtures import (  # noqa: F401  (fixtures)
    docs,
    settings,
)
from tests.integration.table_fixtures import reply

GROSS, CUSTOMER = "amount_with_vat", "customer_name_short"
VALUE = "1 234 567,00"


def _fields(cli, doc: str) -> dict:  # type: ignore[no-untyped-def]
    result = cli("fields", doc, "--json")
    assert result.exit_code == 0, result.stderr
    return {f["field"]: f for f in json.loads(result.stdout)["fields"]}


def _cell(db, settings, doc: str, field: str):  # type: ignore[no-untyped-def]
    rows = {r.document_id: r for r in table_answer.load_rows(db, settings)}
    return rows[doc].cells[field]


def _count(cli, use_model) -> int:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(reply(action="count", field=GROSS, op="eq", value="1234567")))
    result = cli("ask-table", "Сколько договоров на 1 234 567 с НДС?", "--json")
    assert result.exit_code == 0, result.stderr
    return int(json.loads(result.stdout)["result"]["count"])


def _queue_keys(cli, db, settings, data_dir) -> tuple[list[str], list[str]]:  # type: ignore[no-untyped-def]
    built = cli("check", "queue", "--json")
    assert built.exit_code == 0, built.stderr
    folder = (data_dir / json.loads(built.stdout)["path"]).parent
    page = json.loads((folder / "cards.json").read_text(encoding="utf-8"))["cards"]
    return [c["key"] for c in queue_cards(db, settings)], [c["key"] for c in page]


def test_a_correction_is_seen_everywhere_and_undo_restores(  # type: ignore[no-untyped-def]
    cli, db, settings, docs, use_model, data_dir
) -> None:
    doc = docs["check-vat"]
    key = f"{doc}/{GROSS}"
    fields_before = _fields(cli, doc)[GROSS]
    cell_before = _cell(db, settings, doc, GROSS)
    assert _count(cli, use_model) == 0
    assert all(key in keys for keys in _queue_keys(cli, db, settings, data_dir))

    decision = decisions.typed_decision(db, doc, GROSS, VALUE, None)
    decisions.decide(db, settings, decisions.current(db, settings, doc, GROSS), decision)

    got = _fields(cli, doc)[GROSS]["status"]
    assert got["status"] == "accepted"
    assert (got["decision"], got["decision_value"]) == ("correct", VALUE)
    cell = _cell(db, settings, doc, GROSS)
    assert (cell.state, cell.value) == ("effective", "1234567.00")
    assert _count(cli, use_model) == 1
    assert all(key not in keys for keys in _queue_keys(cli, db, settings, data_dir))

    decisions.undo(db, settings, doc, GROSS, None)
    assert _fields(cli, doc)[GROSS] == fields_before
    assert _cell(db, settings, doc, GROSS) == cell_before
    assert _count(cli, use_model) == 0
    assert all(key in keys for keys in _queue_keys(cli, db, settings, data_dir))


def test_a_party_correction_is_seen_in_the_list(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    # the rules accepted the customer; put it under review as another rule would
    db.execute("UPDATE field_status SET status = 'needs_review', reasons = '{вручную}'"
               " WHERE document_id = %s AND field = %s", (doc, CUSTOMER))
    decision = decisions.typed_decision(db, doc, CUSTOMER, "Гамма-Тест", None)
    decisions.decide(db, settings, decisions.current(db, settings, doc, CUSTOMER), decision)
    # the parties are listed on the screen (12d list), not by `docreader list`
    rows = {r.document_id: r for r in screen.documents_load(settings)}
    assert rows[doc].customer == docview.PartyCell("Гамма-Тест", "")
