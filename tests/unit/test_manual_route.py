"""The route chosen by the analyst on the screen (feature 12f, T002).

research R-2; data-model.md «`RouteDecision` — дополнение»; FR-002, FR-004.
"""

from __future__ import annotations

import pytest

from docreader import render, routing
from docreader.errors import UserError
from docreader.routing import ROUTING_VERSION, RouteDecision, manual_route

COUNT = "Сколько договоров с ценой без НДС больше 500000?"
CONTENT = "Какие штрафы предусмотрены за просрочку?"


def test_table_route() -> None:
    got = manual_route("table", COUNT, None)
    assert got == RouteDecision(
        "table", "manual", None, None, None, False, routing.counting_cue(COUNT), False,
        ROUTING_VERSION,
    )
    assert got.counting_cue is not None


def test_text_route_takes_the_document_field_only() -> None:
    got = manual_route("text", CONTENT, "d-12")
    assert got.route == "text" and got.method == "manual"
    assert got.document_id == "D-0012" and got.document_source == "parameter"
    assert got.counting_cue is None and got.group is None
    # a contract named in the question does not restrict the manual text route (= `ask`)
    assert manual_route("text", "Что в D-0003 про штрафы?", None).document_id is None
    assert manual_route("text", CONTENT, "   ").document_id is None


def test_table_route_drops_the_document() -> None:
    # the refusal of the screen (asking.manual_refusal) stops this case before; the route
    # itself never carries a contract to the table answer
    got = manual_route("table", COUNT, "D-0001")
    assert got.document_id is None and got.document_source is None


def test_unknown_route_and_bad_document() -> None:
    with pytest.raises(ValueError):
        manual_route("auto", COUNT, None)
    with pytest.raises(UserError):
        manual_route("text", CONTENT, "договор")


QUESTIONS = (
    COUNT, CONTENT, "Перечисли договоры с подрядчиком ООО «Бета»", "Есть ли договоры без НДС?",
    "Что в D-0003 про штрафы?", "Сколько договоров? И какие штрафы?", "Привет",
    "Сравни D-0001 и D-0002",
)


@pytest.mark.parametrize("question", QUESTIONS)
def test_choose_route_never_manual(question: str) -> None:
    assert routing.choose_route(question).method != "manual"
    if "D-0" not in question:  # another contract in the question and the field: UserError
        assert routing.choose_route(question, "D-0001").method != "manual"


@pytest.mark.parametrize("route", ["table", "text"])
def test_notes_of_a_manual_route(route: str) -> None:
    decision = manual_route(route, COUNT, None)
    assert render.route_notes(
        decision, passages=None, include_unreviewed=False, table_outcome="answered"
    ) == []
    if route == "table":
        for outcome in ("refused", "clarify", "unsupported"):
            assert render.route_notes(
                decision, passages=None, include_unreviewed=False, table_outcome=outcome
            ) == ["table_no_answer"]


def test_json_names_the_method() -> None:
    assert manual_route("table", COUNT, None).to_json()["method"] == "manual"
