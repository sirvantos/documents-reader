# ruff: noqa: F811 - tests take the imported `docs` and `settings` fixtures as parameters
"""Decisions on the screen (feature 12e): the field table (US1, T010) and the queue (US2, T014).

contracts/review.md §2, §3; FR-001–FR-010, FR-014; spec Edge Cases; 12a FR-011, FR-012.
The handlers of `screen.py` are module functions, called here directly like those of
12b–12d. Synthetic contracts, extracted with a scripted model and checked by `check`.
Written by the main session; the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import logging

import psycopg
import pytest

from docreader import catalog, decisions, docview, screen
from docreader.checks import DecisionKind
from tests.integration.decision_fixtures import (  # noqa: F401  (fixtures)
    decision_of,
    docs,
    settings,
    status_of,
)
from tests.integration.screen_fixtures import table_counts

PORT = 8099
GROSS, END = "amount_with_vat", "contract_end_date"
WRITTEN = {"field_decision", "field_check", "field_status", "stage_status", "run"}


def _rows(table: docview.FieldsTable) -> dict[str, docview.FieldRow]:
    return {row.field: row for group in table.groups for row in group.rows}


def _shown(settings, doc: str, field: str) -> decisions.Shown:  # type: ignore[no-untyped-def]
    row = _rows(screen.document_open(settings, PORT, doc, None).fields)[field]
    assert row.shown is not None
    return row.shown


def _label(field: str) -> str:
    return catalog.field(field).label


# --- US1: the field table (T010) -------------------------------------------------------------


def test_confirm(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    got = screen.field_decide(settings, PORT, _shown(settings, doc, GROSS), "confirm", "", "")
    assert got.error == ""
    assert got.message == f"Сохранено: {_label(GROSS)} — подтверждено"
    assert decision_of(db, doc, GROSS)[0] == "confirm"
    assert got.table == screen.document_open(settings, PORT, doc, None).fields
    row = _rows(got.table)[GROSS]
    assert "решение аналитика: подтверждено" in row.decision
    assert "undo" in row.actions


def test_absent(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-date"]
    got = screen.field_decide(settings, PORT, _shown(settings, doc, END), "absent", "", "")
    assert got.message == f"Сохранено: {_label(END)} — в договоре нет"
    assert status_of(db, doc, END)[0] == "not_found"


def test_correct_with_a_clause(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    got = screen.field_decide(
        settings, PORT, _shown(settings, doc, GROSS), "correct", " 1 200 000,00 ", "2.1"
    )
    assert got.error == ""
    assert got.message == f"Сохранено: {_label(GROSS)} — исправлено на «1 200 000,00»"
    assert decision_of(db, doc, GROSS)[:4] == ("correct", "1 200 000,00", "1200000.00", "2.1")
    assert decision_of(db, doc, GROSS)[6] is None  # no answers file: a screen decision


def test_undo(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    rules = status_of(db, doc, GROSS)
    screen.field_decide(settings, PORT, _shown(settings, doc, GROSS), "confirm", "", "")
    got = screen.field_decide(settings, PORT, _shown(settings, doc, GROSS), "undo", "", "")
    assert got.message == f"Решение отменено: {_label(GROSS)}"
    assert decision_of(db, doc, GROSS) is None
    assert status_of(db, doc, GROSS) == rules


@pytest.mark.parametrize(
    ("field", "text", "clause", "words"),
    [
        (END, "32.13.2025", "", "дата"),
        (GROSS, "   ", "", "Пустое"),
        (GROSS, "1 200 000,00", "9.9", "9.9"),
    ],
)
def test_refused_correction(  # type: ignore[no-untyped-def]
    settings, docs, db, database_url, field: str, text: str, clause: str, words: str
) -> None:
    doc = docs["check-date"] if field == END else docs["check-vat"]
    shown = _shown(settings, doc, field)
    before_table = screen.document_open(settings, PORT, doc, None).fields
    before = table_counts(database_url)
    got = screen.field_decide(settings, PORT, shown, "correct", text, clause)
    assert words in got.error
    assert got.message == ""
    assert got.table == before_table
    assert table_counts(database_url) == before
    assert decision_of(db, doc, field) is None


def test_stale_shown_is_a_conflict(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = _shown(settings, doc, GROSS)
    decisions.decide(db, settings, shown, decisions.Decision(DecisionKind.CONFIRM, None, None,
                                                             None))
    got = screen.field_decide(settings, PORT, shown, "absent", "", "")
    assert got.message.startswith("Значение уже изменилось")
    assert decision_of(db, doc, GROSS)[0] == "confirm"
    assert got.table == screen.document_open(settings, PORT, doc, None).fields


def test_deleted_document(cli, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = _shown(settings, doc, GROSS)
    assert cli("remove", doc, "--yes").exit_code == 0
    got = screen.field_decide(settings, PORT, shown, "confirm", "", "")
    assert f"Документ {doc} не найден" in got.message + got.table.message


def test_database_error_is_said_in_russian(  # type: ignore[no-untyped-def]
    settings, docs, db, database_url, monkeypatch
) -> None:
    doc = docs["check-vat"]
    shown = _shown(settings, doc, GROSS)

    def broken(*args: object, **kwargs: object) -> None:
        raise psycopg.OperationalError("server closed the connection unexpectedly")

    monkeypatch.setattr(decisions, "decide", broken)
    before = table_counts(database_url)
    got = screen.field_decide(settings, PORT, shown, "confirm", "", "")
    said = got.message + got.error
    assert "Не удалось сохранить решение" in said
    for word in ("Traceback", "OperationalError", "server closed"):
        assert word not in said
    assert table_counts(database_url) == before


def test_writes_only_decisions_and_prints_nothing(  # type: ignore[no-untyped-def]
    settings, docs, database_url, capsys, caplog
) -> None:
    doc = docs["check-vat"]
    shown = _shown(settings, doc, GROSS)
    capsys.readouterr()
    before = table_counts(database_url)
    with caplog.at_level(logging.DEBUG):
        screen.field_decide(settings, PORT, shown, "correct", "1 200 000,00", "")
    after = table_counts(database_url)
    assert {n for n in after if after[n] != before[n]} <= WRITTEN
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""
    for record in caplog.records:
        if record.levelno > logging.DEBUG:
            assert "1 200 000" not in record.getMessage()


def test_decision_buttons() -> None:
    def row(actions: tuple[str, ...]) -> docview.FieldRow:
        return docview.FieldRow(
            field=GROSS, label=_label(GROSS), value="", status="", reasons="", attention=False,
            decision="", quote="", where="", link=None, actions=actions, shown=None,
        )

    assert screen.decision_buttons(row(("absent", "confirm", "correct", "undo"))) == (
        ("confirm", "Подтвердить"), ("correct", "Исправить"), ("absent", "В договоре нет"),
        ("undo", "Отменить решение"),
    )
    assert screen.decision_buttons(row(("absent", "correct"))) == (
        ("correct", "Исправить"), ("absent", "В договоре нет"),
    )
    assert screen.decision_buttons(row(())) == ()


# --- US2: the queue tab (T014) ----------------------------------------------------------------

from gradio.utils import deep_hash  # noqa: E402

from docreader.check_queue import queue_cards  # noqa: E402
from tests.integration.screen_fixtures import get, start_ui, wait_ready  # noqa: E402,F401


def _keys(db, settings) -> list[str]:  # type: ignore[no-untyped-def]
    return [c["key"] for c in queue_cards(db, settings)]


def test_first_card(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    cards = queue_cards(db, settings)
    view = screen.queue_view(settings, PORT, None)
    first = cards[0]
    assert view.remaining == len(cards)
    assert view.state.current == first["key"] and view.state.skipped == frozenset()
    assert view.head == f"{first['document_id']} · {_label(first['field'])}"
    assert view.status == "требует просмотра"
    assert view.reasons  # the reasons of the rules, in words
    assert view.error == "" and view.restart is False
    deep_hash(view.state)


def test_found_card_opens_its_quote(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    view = screen.queue_view(settings, PORT, None)
    while view.state.current != f"{doc}/{GROSS}":
        view = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    card = next(c for c in queue_cards(db, settings) if c["key"] == f"{doc}/{GROSS}")
    assert view.value.startswith("Значение системы: ")
    assert card["system"]["normalized"] in view.value
    assert card["system"]["quote"].split()[0] in view.quote
    assert view.actions == ("confirm", "correct", "absent", "skip")
    assert view.page is not None and view.page.state is not None
    quote = view.page.state.request.quote
    assert quote is not None and (quote.start, quote.end) == (
        card["quote_start"], card["quote_end"])
    assert quote.text_sha256 == card["text_sha256"]


def test_card_without_a_value(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-noamount"]
    view = screen.queue_view(settings, PORT, None)
    while view.state.current != f"{doc}/{GROSS}":
        view = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    assert "confirm" not in view.actions
    assert view.actions == ("correct", "absent", "skip")
    assert view.page is None


def test_rejected_card_shows_the_proposal_unconfirmed(cli, settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-clean"]
    db.execute(
        "UPDATE field_value SET result = 'rejected', value_text = NULL, value_normalized = NULL,"
        " quote = NULL, quote_start = NULL, quote_end = NULL, clause_key = NULL, page = NULL,"
        " pages = NULL,"
        " reason = 'цитата не найдена в тексте', proposed_value = 'К-99/2026'"
        " WHERE document_id = %s AND field = 'contract_number'", (doc,),
    )
    assert cli("check", doc, "--again").exit_code == 0
    key = f"{doc}/contract_number"
    assert key in _keys(db, settings)
    view = screen.queue_view(settings, PORT, None)
    while view.state.current != key:
        view = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    assert view.value == "Предложение модели (не подтверждено): К-99/2026"
    assert view.page is None
    assert "confirm" not in view.actions


def test_rejected_card_without_a_proposal_says_so(cli, settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    # found in the Mac check of feature 12f (2026-12-08): «Предложение модели (не
    # подтверждено): None» when the model proposed nothing
    doc = docs["check-clean"]
    db.execute(
        "UPDATE field_value SET result = 'rejected', value_text = NULL, value_normalized = NULL,"
        " quote = NULL, quote_start = NULL, quote_end = NULL, clause_key = NULL, page = NULL,"
        " pages = NULL, reason = 'нет ответа', proposed_value = NULL"
        " WHERE document_id = %s AND field = 'contract_number'", (doc,),
    )
    assert cli("check", doc, "--again").exit_code == 0
    key = f"{doc}/contract_number"
    view = screen.queue_view(settings, PORT, None)
    while view.state.current != key:
        view = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    assert view.value == "Значения нет ни у модели, ни у правил."
    assert "None" not in view.value


def test_decide_moves_on(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    view = screen.queue_view(settings, PORT, None)
    first, total = view.state.current, view.remaining
    doc, field = first.split("/", 1)[0], first.split("/", 1)[1]
    after = screen.queue_decide(settings, PORT, view.state, "absent", "", "")
    assert decision_of(db, doc, field)[0] == "absent"
    assert after.remaining == total - 1
    assert after.state.current != first and after.state.current == _keys(db, settings)[0]
    assert after.message == f"Сохранено: {_label(field)} — в договоре нет"


def test_correct_from_the_queue(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    view = screen.queue_view(settings, PORT, None)
    while view.state.current != f"{doc}/{GROSS}":
        view = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    bad = screen.queue_decide(settings, PORT, view.state, "correct", "много", "")
    assert bad.error and bad.state == view.state  # the same card, nothing written
    assert decision_of(db, doc, GROSS) is None
    good = screen.queue_decide(settings, PORT, view.state, "correct", "1 200 000,00", "2.1")
    assert decision_of(db, doc, GROSS)[:4] == ("correct", "1 200 000,00", "1200000.00", "2.1")
    assert good.state.current != f"{doc}/{GROSS}"


def test_skip_writes_nothing_and_restart_brings_back(  # type: ignore[no-untyped-def]
    settings, docs, db, database_url
) -> None:
    view = screen.queue_view(settings, PORT, None)
    first = view.state.current
    before = table_counts(database_url)
    skipped = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    assert table_counts(database_url) == before
    assert skipped.state.skipped == frozenset({first})
    assert skipped.remaining == view.remaining  # still in the queue
    assert skipped.skipped == 1
    again = screen.queue_restart(settings, PORT, skipped.state)
    assert again.state.skipped == frozenset() and again.state.current == first


def test_only_skipped_left_and_empty(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    view = screen.queue_view(settings, PORT, None)
    keys = _keys(db, settings)
    for _ in keys[:-1]:
        view = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    last = view.state.current
    assert last == keys[-1]
    done = screen.queue_decide(settings, PORT, view.state, "absent", "", "")
    assert done.state.current is None
    assert done.message.endswith(f"Остались только пропущенные: {len(keys) - 1}")
    assert done.restart is True
    view = screen.queue_restart(settings, PORT, done.state)
    while view.state.current is not None:
        view = screen.queue_decide(settings, PORT, view.state, "absent", "", "")
    assert view.remaining == 0
    assert "Значений для просмотра нет" in view.message
    assert view.restart is False


def test_conflict_shows_the_current_card(settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    view = screen.queue_view(settings, PORT, None)
    doc, field = view.state.current.split("/", 1)
    decisions.decide(db, settings, decisions.current(db, settings, doc, field),
                     decisions.Decision(DecisionKind.ABSENT, None, None, None))
    got = screen.queue_decide(settings, PORT, view.state, "confirm", "", "")
    assert got.message.startswith("Значение уже изменилось")
    assert decision_of(db, doc, field)[0] == "absent"
    assert got.state.current == _keys(db, settings)[0]


def test_removed_document_says_so_and_moves_on(cli, settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    view = screen.queue_view(settings, PORT, None)
    doc = view.state.current.split("/", 1)[0]
    assert cli("remove", doc, "--yes").exit_code == 0
    got = screen.queue_decide(settings, PORT, view.state, "absent", "", "")
    assert f"Документ {doc} не найден" in got.message
    assert got.state.current is not None and not got.state.current.startswith(doc + "/")


def test_system_changed_card(cli, settings, docs, db) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    decisions.decide(db, settings, decisions.current(db, settings, doc, GROSS),
                     decisions.typed_decision(db, doc, GROSS, "1 200 000,00", None))
    db.execute("UPDATE field_decision SET system_normalized = '1.00'"
               " WHERE document_id = %s AND field = %s", (doc, GROSS))
    assert cli("check", doc, "--again").exit_code == 0
    view = screen.queue_view(settings, PORT, None)
    while view.state.current != f"{doc}/{GROSS}":
        view = screen.queue_decide(settings, PORT, view.state, "skip", "", "")
    assert view.warning == (
        "⚠ Значение системы изменилось после решения"
        " (прежнее решение: исправлено — 1 200 000,00)"
    )


def test_screen_has_the_queue_tab(cli_env, database_url, docs, start_ui) -> None:  # type: ignore[no-untyped-def]
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, body = get(run.url + "/config")
        _, page = get(run.url + "/")
    finally:
        assert run.stop() == 0
    assert status == 200
    assert "Очередь" in body
    for elem, label in (("review-confirm", "1 · верно"), ("review-correct", "3 · другое значение"),
                        ("review-absent", "4 · в договоре нет"), ("review-skip", "0 · пропустить")):
        assert elem in body and label in body, elem
    assert "Начать заново" in body
    assert "review-confirm" in page and "Digit1" in page  # the key script is in the page head
