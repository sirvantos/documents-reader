"""The route line, the notes and the JSON of `ask --auto` (feature 11, T003; research R-5).

Written by the main session: the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).

Interface of `docreader.render`:
- `route_notes(decision, *, passages, include_unreviewed, table_outcome) -> list[str]` —
  note codes in this order: `second_part`, `default_route`, `not_a_count` (text route by
  document with a counting cue, FR-007), `several_documents`, `passages_ignored` (table
  route and `passages` given), `include_unreviewed_ignored` (text route and the flag
  given), `table_no_answer` (table outcome `refused`, `clarify` or `unsupported`);
  `table_outcome` is the `TableOutcome` value or None;
- `render_route_lines(decision, notes) -> list[str]` — the route line, then one «! …» line
  per note;
- `render_routed_json(decision, notes, answer) -> str` — JSON `{"route", "notes", "answer"}`
  with `answer` (a dict) unchanged.
"""

from __future__ import annotations

import json

import pytest

from docreader import render, routing

LINE = {
    "Сколько договоров дороже миллиона?":
        "Маршрут: таблица — по признакам (подсчёт договоров); признаки 11.1",
    "Какие договоры с подрядчиком ООО «Речной берег»?":
        "Маршрут: таблица — по признакам (перечень договоров); признаки 11.1",
    "Что сказано о неустойке?":
        "Маршрут: текст — по признакам (содержание условий); признаки 11.1",
    "Предусмотрен ли аванс?":
        "Маршрут: текст — по признакам (есть ли условие); признаки 11.1",
    "Какой срок оплаты в договоре D-0015?":
        "Маршрут: текст — по договору D-0015 из вопроса; признаки 11.1",
    "Погода завтра": "Маршрут: текст — по умолчанию; признаки 11.1",
}
NOTE = {
    "default_route": "! Маршрут выбран по умолчанию; по таблице — docreader ask-table",
    "not_a_count": ("! Похоже на вопрос по таблице: ответ по тексту — не подсчёт по всем "
                    "договорам (docreader ask-table)"),
    "several_documents": "! В вопросе несколько договоров — поиск не ограничен; укажите "
                         "--document",
    "passages_ignored": "! --passages не применён: маршрут «таблица»",
    "include_unreviewed_ignored": "! --include-unreviewed не применён: маршрут «текст»",
    "table_no_answer": "! По тексту — docreader ask без --auto",
}
SECOND_TABLE = "! Вторая часть вопроса не выполнена — задайте её отдельно: docreader ask"
SECOND_TEXT = "! Вторая часть вопроса не выполнена — задайте её отдельно: docreader ask-table"


def notes(question: str, document: str | None = None, *, passages: int | None = None,
          include_unreviewed: bool = False, table_outcome: str | None = None) -> list[str]:
    decision = routing.choose_route(question, document)
    return routing.route_notes(decision, passages=passages,
                              include_unreviewed=include_unreviewed,
                              table_outcome=table_outcome)


@pytest.mark.parametrize(("question", "line"), list(LINE.items()))
def test_route_line(question: str, line: str) -> None:
    decision = routing.choose_route(question)
    assert render.render_route_lines(decision, []) == [line]


def test_route_line_with_the_document_parameter() -> None:
    decision = routing.choose_route("Какой срок оплаты?", "D-0007")
    assert render.render_route_lines(decision, []) == [
        "Маршрут: текст — по договору D-0007 из параметра; признаки 11.1"]


def test_no_notes_on_a_plain_question() -> None:
    assert notes("Сколько договоров дороже миллиона?") == []
    assert notes("Что сказано о неустойке?") == []


def test_second_part_note_names_the_other_command() -> None:
    q = "Сколько договоров с ООО «Речной берег» и какой у них срок оплаты?"
    assert notes(q) == ["second_part"]
    lines = render.render_route_lines(routing.choose_route(q), ["second_part"])
    assert lines[1] == SECOND_TABLE
    q = "Какой срок оплаты? Сколько договоров с таким сроком?"
    assert notes(q) == ["second_part"]
    lines = render.render_route_lines(routing.choose_route(q), ["second_part"])
    assert lines[1] == SECOND_TEXT


def test_default_route_note() -> None:
    assert notes("Погода завтра") == ["default_route"]


def test_not_a_count_on_the_text_route_by_document() -> None:
    assert notes("Сколько договоров, как D-0015, дороже миллиона?") == ["not_a_count"]
    assert notes("Сколько договоров дороже миллиона?", "D-0015") == ["not_a_count"]


def test_several_documents_note() -> None:
    assert notes("Чем отличаются сроки оплаты в D-0001 и D-0002?") == ["several_documents"]


def test_ignored_parameters() -> None:
    assert notes("Сколько договоров дороже миллиона?", passages=4) == ["passages_ignored"]
    assert notes("Что сказано о неустойке?", include_unreviewed=True) == [
        "include_unreviewed_ignored"]
    assert notes("Что сказано о неустойке?", passages=4) == []
    assert notes("Сколько договоров дороже миллиона?", include_unreviewed=True) == []


@pytest.mark.parametrize("outcome", ["refused", "clarify", "unsupported"])
def test_table_no_answer(outcome: str) -> None:
    assert notes("Сколько договоров подписал Иванов?", table_outcome=outcome) == [
        "table_no_answer"]


@pytest.mark.parametrize("outcome", [None, "answered", "rejected", "failed"])
def test_table_answer_or_error_has_no_text_hint(outcome: str | None) -> None:
    assert notes("Сколько договоров подписал Иванов?", table_outcome=outcome) == []


def test_order_of_several_notes() -> None:
    got = notes("Какой срок оплаты? Сколько договоров с таким сроком?",
                include_unreviewed=True)
    assert got == ["second_part", "include_unreviewed_ignored"]


@pytest.mark.parametrize("code", list(NOTE))
def test_note_texts(code: str) -> None:
    decision = routing.choose_route("Погода завтра")
    assert render.render_route_lines(decision, [code])[1] == NOTE[code]


def test_lines_hold_no_question_text() -> None:
    q = "Сколько договоров с ООО «Секрет Вымысел» и какой у них срок оплаты?"
    d = routing.choose_route(q)
    text = "\n".join(render.render_route_lines(d, [*NOTE, "second_part"]))
    assert "Секрет" not in text and "Вымысел" not in text and "срок оплаты" not in text


def test_routed_json() -> None:
    d = routing.choose_route("Сколько договоров дороже миллиона?")
    answer = {"outcome": "answered", "result": {"count": 2}}
    data = json.loads(render.render_routed_json(d, ["passages_ignored"], answer))
    assert data == {"route": d.to_json(), "notes": ["passages_ignored"], "answer": answer}
