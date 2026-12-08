"""The order «route → answer» shared by `ask --auto` and the screen (feature 12f, T005, T006).

Written by the main session: the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).

research R-1, R-2, R-6; data-model.md «`Routed`»; contracts/route-window.md §1;
FR-001, FR-005, FR-011, FR-013, SC-001. The table route runs on the checked contracts of
feature 10 with a `ScriptedModel`, the text route on the answer contracts of feature 09 with
the search fakes; the answers are compared with `ask --auto --json`, `ask-table --json` and
`ask --json` on the same model replies (times dropped).
"""

from __future__ import annotations

import ast
import inspect
import json
import textwrap
from pathlib import Path

import pytest

from docreader import asking, cli
from docreader.config import Settings, load_settings
from docreader.db import connect
from docreader.errors import UserError
from tests.fakes.llm import ScriptedModel
from tests.fakes.reranker import TableReranker
from tests.integration.answer_fixtures import QUOTE_PAYMENT, index_answer_contracts
from tests.integration.table_fixtures import add_checked_contracts, reply

COUNT_Q = "Сколько договоров дороже миллиона рублей с НДС?"
COUNT_REPLY = reply(action="count", field="amount_with_vat", op="gt", value="1000000")
TEXT_Q = "Какой срок оплаты?"
SCORES = {"оплат": 9.0, "неустойк": 8.0, "гарант": 7.0}
TABLES = ("document", "field_value", "field_status", "field_decision", "run")


def text_reply() -> str:
    claims = [{"text": "Оплата — в течение 30 дней.", "clause": "D-0001/2.2",
               "quote": QUOTE_PAYMENT}]
    return json.dumps({"kind": "answer", "claims": claims}, ensure_ascii=False)


def counts(db) -> dict[str, int]:  # type: ignore[no-untyped-def]
    return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}


def without_seconds(data: dict) -> dict:
    data = dict(data)
    data.pop("seconds", None)
    return data


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def checked(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return add_checked_contracts(cli, use_model, tmp_path / "in")


@pytest.fixture
def indexed(cli, tmp_path, use_embedder, use_reranker):  # type: ignore[no-untyped-def]
    ids, _ = index_answer_contracts(cli, tmp_path, use_embedder)
    use_reranker(TableReranker(SCORES))
    return ids


def routed_json(routed: asking.Routed) -> dict:
    body = routed.table.to_json() if routed.table is not None else routed.text.to_json()  # type: ignore[union-attr]
    return {"route": routed.decision.to_json(), "notes": routed.notes,
            "answer": without_seconds(body)}


def auto_json(cli, question: str, *extra: str) -> dict:  # type: ignore[no-untyped-def]
    result = cli("ask", "--auto", question, *extra, "--json")
    data = json.loads(result.stdout)
    data["answer"] = without_seconds(data["answer"])
    return data


# --- the routed answer equals `ask --auto` -------------------------------------------


def test_table_route_equals_ask_auto(cli, db, settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    expected = auto_json(cli, COUNT_Q)
    use_model(ScriptedModel(COUNT_REPLY))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, COUNT_Q, None)
    assert got.text is None and got.table is not None
    assert routed_json(got) == expected


def test_text_route_equals_ask_auto(cli, settings, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    expected = auto_json(cli, TEXT_Q)
    use_model(ScriptedModel(text_reply()))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, TEXT_Q, None)
    assert got.table is None and got.text is not None
    assert routed_json(got) == expected


def test_document_of_the_field_equals_ask_auto_document(cli, settings, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    q = "Сколько договоров дороже миллиона?"
    use_model(ScriptedModel(text_reply()))
    expected = auto_json(cli, q, "--document", "D-0001")
    use_model(ScriptedModel(text_reply()))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, q, "D-0001")
    assert got.notes == ["not_a_count"]
    assert routed_json(got) == expected


@pytest.mark.parametrize("kind", ["refuse", "clarify", "unsupported"])
def test_table_without_answer_has_the_note(cli, settings, use_model, checked, kind) -> None:  # type: ignore[no-untyped-def]
    q = "Сколько договоров подписал генеральный директор?"
    use_model(ScriptedModel(reply(kind=kind, reason="нет таких сведений")))
    expected = auto_json(cli, q)
    use_model(ScriptedModel(reply(kind=kind, reason="нет таких сведений")))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, q, None)
    assert got.notes == ["table_no_answer"]
    assert routed_json(got) == expected


# --- a route chosen by hand equals the plain commands (FR-005) ------------------------


def test_manual_table_equals_ask_table(cli, settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    q = "Какой срок оплаты в договорах дороже миллиона?"  # no table cue: auto would go to text
    use_model(ScriptedModel(COUNT_REPLY))
    expected = without_seconds(json.loads(cli("ask-table", q, "--json").stdout))
    use_model(ScriptedModel(COUNT_REPLY))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, q, None, route="table")
    assert got.decision.method == "manual" and got.decision.route == "table"
    assert got.table is not None and without_seconds(got.table.to_json()) == expected
    assert got.table.result is not None and got.table.result.include_unreviewed is False


def test_manual_text_equals_ask(cli, settings, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    expected = without_seconds(json.loads(cli("ask", COUNT_Q, "--json").stdout))
    use_model(ScriptedModel(text_reply()))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, COUNT_Q, None, route="text")
    assert got.decision.method == "manual" and got.notes == []
    assert got.text is not None and without_seconds(got.text.to_json()) == expected


def test_manual_text_with_the_field_equals_ask_document(cli, settings, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    expected = without_seconds(
        json.loads(cli("ask", TEXT_Q, "--document", "D-0001", "--json").stdout))
    use_model(ScriptedModel(text_reply()))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, TEXT_Q, "D-0001", route="text")
    assert got.decision.document_id == "D-0001"
    assert got.text is not None and without_seconds(got.text.to_json()) == expected


# --- refusals before any model call -------------------------------------------------


@pytest.mark.parametrize("question", ["", "   \n"])
def test_blank_question(settings, use_model, checked, question: str) -> None:  # type: ignore[no-untyped-def]
    model = use_model(ScriptedModel(COUNT_REPLY))
    with connect(settings) as conn, pytest.raises(UserError, match="Пустой вопрос"):
        asking.ask_routed(conn, settings, question, None)
    assert model.requests == []


@pytest.mark.parametrize("route", [None, "table", "text"])
def test_passages_out_of_range_on_any_route(settings, use_model, checked, route) -> None:  # type: ignore[no-untyped-def]
    model = use_model(ScriptedModel(COUNT_REPLY))
    with connect(settings) as conn, pytest.raises(UserError, match="--passages: целое от 1 до"):
        asking.ask_routed(conn, settings, COUNT_Q, None, route=route, passages=0)
    assert model.requests == []


def test_manual_refusal() -> None:
    text = ("По таблице ответ идёт по всему набору — очистите поле «Договор» или выберите "
            "маршрут «текст»")
    assert asking.manual_refusal("table", "D-0001") == text
    assert asking.manual_refusal("table", None) is None
    assert asking.manual_refusal("table", "  ") is None
    assert asking.manual_refusal("text", "D-0001") is None
    assert asking.manual_refusal(None, "D-0001") is None


def test_routed_holds_one_answer(settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    with connect(settings) as conn:
        got = asking.ask_routed(conn, settings, COUNT_Q, None)
    with pytest.raises(AttributeError):
        got.notes = []  # type: ignore[misc]


def test_nothing_is_written(cli, db, settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    before = counts(db)
    use_model(ScriptedModel(COUNT_REPLY))
    with connect(settings) as conn:
        asking.ask_routed(conn, settings, COUNT_Q, None)
        asking.ask_routed(conn, settings, COUNT_Q, None, route="table")
    assert counts(db) == before


# --- `ask --auto` goes through `ask_routed` (T006) ---------------------------------------


def _called_names(function) -> set[str]:  # type: ignore[no-untyped-def]
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
                names.add(f"{target.value.id}.{target.attr}")
            elif isinstance(target, ast.Name):
                names.add(target.id)
    return names


def test_ask_auto_uses_the_shared_order() -> None:
    called = _called_names(cli._cmd_ask_auto)
    assert "asking.ask_routed" in called
    assert not called & {"routing.choose_route", "choose_route", "table_answer.ask_table",
                         "answer.ask"}
    assert "table_answer.ask_table" in _called_names(cli._cmd_ask_table)
