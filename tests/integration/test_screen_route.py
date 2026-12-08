"""Tests of feature 12f, route and table answer on the screen (T001: tab ids).

The left column tabs of the screen get ids («questions», «documents», «queue») so that the
event outputs of later tasks can point at them. Read from the Gradio /config of the running
screen, like the other screen tests (`test_screen_questions.py`, `test_screen_review.py`).
Written by the main session; the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).
"""

# ruff: noqa: F811 - tests take imported fixtures as parameters
from __future__ import annotations

import json
from collections.abc import Callable

from tests.integration.screen_fixtures import get, start_ui, wait_ready  # noqa: F401


def test_left_column_tabs_have_ids(
    cli_env: Callable[[str], None], database_url: str, start_ui: Callable[..., object]
) -> None:
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, body = get(run.url + "/config")
    finally:
        assert run.stop() == 0
    assert status == 200
    config = json.loads(body)
    tabs = [c for c in config["components"] if c["type"] == "tabitem"]
    # feature 12g added «Приём» (`id="intake"`) after them (test_screen_intake.py)
    assert [t["props"]["label"] for t in tabs][:3] == ["Вопросы", "Документы", "Очередь"]
    assert [t["props"]["id"] for t in tabs][:3] == ["questions", "documents", "queue"]


# --- T010 (US1): the routed answer in the window --------------------------------------
# contracts/route-window.md §2; FR-001–FR-003, FR-009, FR-011, FR-012, FR-014; SC-001.
# The handlers are module functions of `screen.py`, called directly as in
# `test_screen_questions.py`; the table route runs on the checked contracts of feature 10
# with `ScriptedModel`, the text route on the answer contracts of feature 09.

import ast  # noqa: E402
import dataclasses  # noqa: E402
import inspect  # noqa: E402
import logging  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from docreader import asking, questionview, routeview, screen  # noqa: E402
from docreader.checks import DecisionKind  # noqa: E402
from docreader.config import Settings, load_settings  # noqa: E402
from docreader.db import connect  # noqa: E402
from docreader.decisions import Action, Decision, allowed_actions, current, decide  # noqa: E402
from tests.fakes.embedding import DownEmbedder  # noqa: E402
from tests.fakes.llm import ScriptedModel  # noqa: E402
from tests.fakes.reranker import TableReranker  # noqa: E402
from tests.integration.answer_fixtures import (  # noqa: E402
    ANSWER_SCORES,
    ANSWER_VARIANTS,
    index_answer_contracts,
)
from tests.integration.screen_fixtures import table_counts  # noqa: E402
from tests.integration.table_fixtures import add_checked_contracts, reply  # noqa: E402
from tests.integration.test_ask_recorded import recorded  # noqa: E402

COUNT_Q = "Сколько договоров дороже миллиона рублей с НДС?"
COUNT_REPLY = reply(action="count", field="amount_with_vat", op="gt", value="1000000")
STALE = ("Ответ получен по прежним данным (значения, решения или проверки изменились) — "
         "выполните вопрос заново")


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def checked(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return add_checked_contracts(cli, use_model, tmp_path / "in")


@pytest.fixture
def indexed(cli, tmp_path, use_embedder, use_reranker) -> None:  # type: ignore[no-untyped-def]
    index_answer_contracts(cli, tmp_path, use_embedder)
    use_reranker(TableReranker(ANSWER_SCORES))


def table_json(table) -> dict:  # type: ignore[no-untyped-def]
    data = table.to_json()
    data.pop("seconds", None)
    return data


def ask_count(settings: Settings, use_model, history=None, route: str = "auto"):  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    return screen.question_ask(settings, COUNT_Q, "", route, history)


def test_table_question_goes_first_as_ask_auto(settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    area = ask_count(settings, use_model)
    assert area.ok is True and len(area.history) == 1
    entry = area.history[0]
    assert entry.question == COUNT_Q and entry.document_id is None
    assert entry.answer is None and entry.table is not None and entry.shas == {}
    use_model(ScriptedModel(COUNT_REPLY))
    with connect(settings) as conn:
        expected = asking.ask_routed(conn, settings, COUNT_Q, None)
        assert entry.fingerprint == asking.table_fingerprint(conn, settings)
    assert entry.route == expected.decision and entry.notes == expected.notes
    assert table_json(entry.table) == table_json(expected.table)
    assert entry.table.result is not None and entry.table.result.include_unreviewed is False
    assert area.status == routeview.build_table_view(entry.table, 20).head


def test_views_pair_the_route_with_the_body(  # type: ignore[no-untyped-def]
    cli, tmp_path, settings, use_model, indexed
) -> None:
    # the answer contracts first (D-0001… as in the recordings), the table ones after
    add_checked_contracts(cli, use_model, tmp_path / "table")
    table_area = ask_count(settings, use_model)
    use_model(recorded("payment"))
    v = ANSWER_VARIANTS["payment"]
    both = screen.question_ask(settings, v.question, v.document, "auto", table_area.history)
    assert both.ok is True
    (text_route, text_body), (table_route, table_body) = screen.question_views(
        settings, both.history)
    assert isinstance(text_body, questionview.AnswerView)
    assert isinstance(table_body, routeview.TableView)
    assert text_route.line == "Маршрут: текст — по договору D-0001 из параметра; признаки 11.1"
    assert text_route.other_route == "table"
    assert table_route.line == "Маршрут: таблица — по признакам (подсчёт договоров); признаки 11.1"
    assert table_route.other_route == "text"
    assert table_body.stale is None and text_body.marks == []
    settings_rows = settings.table.list_rows
    assert table_body.shown == settings_rows


def test_decision_marks_the_table_answer_stale(db, settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    history = ask_count(settings, use_model).history
    rows = db.execute(
        "SELECT document_id, field FROM field_status WHERE status = 'needs_review'"
        " ORDER BY document_id, field"
    ).fetchall()
    with connect(settings) as conn:
        for doc, field in rows:
            shown = current(conn, settings, doc, field)
            if Action.CONFIRM in allowed_actions(
                    shown.status, shown.system_result, decision=None, stale=False):
                decide(conn, settings, shown, Decision(DecisionKind.CONFIRM, None, None, None))
                break
        else:
            pytest.fail("no field to confirm")
    _, body = screen.question_views(settings, history)[0]
    assert isinstance(body, routeview.TableView) and body.stale == STALE


def test_removed_contract_stays_marked_in_the_answer(cli, settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    entry = ask_count(settings, use_model).history[0]
    assert entry.table is not None and entry.table.result is not None
    doc = entry.table.result.rows[0].row.document_id
    assert cli("remove", doc, "--yes").exit_code == 0
    _, body = screen.question_views(settings, [entry])[0]
    assert isinstance(body, routeview.TableView)
    by_id = {r.document_id: r for r in body.rows}
    assert by_id[doc].removed is True
    assert all(not r.removed for r in body.rows if r.document_id != doc)
    assert body.stale == STALE  # the registry changed too


def test_service_error_of_the_text_route_keeps_the_history(  # type: ignore[no-untyped-def]
    settings, use_model, use_embedder, checked
) -> None:
    history = ask_count(settings, use_model).history
    use_embedder(DownEmbedder())
    use_model(ScriptedModel())
    area = screen.question_ask(settings, "Какой срок оплаты?", "", "auto", history)
    assert area.ok is False and area.history == history
    assert area.status and "Traceback" not in area.status


def test_window_writes_prints_and_logs_nothing(  # type: ignore[no-untyped-def]
    database_url, settings, use_model, checked,
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture,
) -> None:
    before = table_counts(database_url)
    caplog.set_level(logging.DEBUG)
    capsys.readouterr()
    area = ask_count(settings, use_model)
    screen.question_views(settings, area.history)
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""
    assert [r for r in caplog.records
            if r.levelno > logging.DEBUG and r.name.startswith("docreader")] == []
    assert table_counts(database_url) == before


def test_entries_hash_by_identity(settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    from gradio import utils

    first = ask_count(settings, use_model)
    before = utils.deep_hash(first.history)
    assert dataclasses.fields(first.history[0])  # still a dataclass with eq=False
    second = ask_count(settings, use_model, first.history)
    assert utils.deep_hash(second.history) != before
    assert second.history[1] is first.history[0]


def _called_names(function) -> set[str]:  # type: ignore[no-untyped-def]
    names: set[str] = set()
    for node in ast.walk(ast.parse(inspect.getsource(function))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name):
                names.add(f"{node.func.value.id}.{node.func.attr}")
    return names


def test_screen_routes_only_through_asking() -> None:
    called = _called_names(screen)
    assert "asking.ask_routed" in called
    assert not called & {"routing.choose_route", "table_answer.ask_table", "answer.ask"}


# --- T012 (US2): the route chosen by hand and the other route under an answer ------------
# research R-2, R-3, R-9; FR-004, FR-005, FR-013; SC-002.

TEXT_Q = ANSWER_VARIANTS["payment"].question


def without_seconds(data: dict) -> dict:
    data = dict(data)
    data.pop("seconds", None)
    return data


def test_table_with_the_document_field_is_refused(settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    history = ask_count(settings, use_model).history
    model = use_model(ScriptedModel(COUNT_REPLY))
    area = screen.question_ask(settings, COUNT_Q, "D-0001", "table", history)
    assert area.ok is False and area.history == history
    assert area.status == asking.manual_refusal("table", "D-0001")
    assert model.requests == []


def test_manual_table_is_ask_table(cli, settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    q = "Какой срок оплаты в договорах дороже миллиона?"  # auto would take the text route
    use_model(ScriptedModel(COUNT_REPLY))
    expected = without_seconds(json.loads(cli("ask-table", q, "--json").stdout))
    use_model(ScriptedModel(COUNT_REPLY))
    entry = screen.question_ask(settings, q, "", "table", None).history[0]
    assert entry.route.method == "manual" and entry.route.route == "table"
    assert entry.table is not None and without_seconds(entry.table.to_json()) == expected
    route, _ = screen.question_views(settings, [entry])[0]
    assert route.line == "Маршрут: таблица — выбран вручную; признаки 11.1"


def test_manual_text_is_ask_with_the_counting_warning(  # type: ignore[no-untyped-def]
    cli, settings, use_model, indexed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from docreader import answer

    use_model(recorded("payment"))
    expected = without_seconds(json.loads(
        cli("ask", TEXT_Q, "--document", "D-0001", "--json").stdout))
    # the cue is checked on the typed question, the model gets the recorded one
    real_ask = answer.ask
    monkeypatch.setattr(answer, "ask",
                        lambda conn, s, question, **kw: real_ask(conn, s, TEXT_Q, **kw))
    use_model(recorded("payment"))
    area = screen.question_ask(settings, "Сколько договоров с оплатой?", "D-0001", "text", None)
    entry = area.history[0]
    assert entry.route.method == "manual" and entry.answer is not None
    assert without_seconds(entry.answer.to_json()) == expected
    route, _ = screen.question_views(settings, [entry])[0]
    assert route.warnings == (routeview.SCREEN_COUNTING,) and route.notes == ()


def text_reply() -> str:
    from tests.integration.answer_fixtures import QUOTE_PAYMENT

    claims = [{"text": "Оплата — в течение 30 дней.", "clause": "D-0001/2.2",
               "quote": QUOTE_PAYMENT}]
    return json.dumps({"kind": "answer", "claims": claims}, ensure_ascii=False)


def test_rerun_by_the_other_route_keeps_the_first_answer(  # type: ignore[no-untyped-def]
    cli, tmp_path, settings, use_model, indexed
) -> None:
    add_checked_contracts(cli, use_model, tmp_path / "table")
    first = ask_count(settings, use_model).history
    old = first[0]
    use_model(ScriptedModel(text_reply()))
    area = screen.question_rerun(settings, old, first)
    assert area.ok is True, area.status
    assert len(area.history) == 2 and area.history[1] is old
    new = area.history[0]
    assert new.question == old.question and new.document_id is None
    assert new.route.method == "manual" and new.route.route == "text"
    assert new.answer is not None and new.table is None
    assert new.warnings == [routeview.SCREEN_COUNTING]  # a counting question by hand on text


def test_rerun_of_a_text_answer_by_table(cli, tmp_path, settings, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    add_checked_contracts(cli, use_model, tmp_path / "table")
    use_model(recorded("payment"))
    asked = screen.question_ask(settings, TEXT_Q, "D-0001", "auto", None).history[0]
    # as if the contract had been named in the question text: the «Договор» field empty
    entry = dataclasses.replace(asked, document_id=None)
    model = use_model(ScriptedModel(COUNT_REPLY))
    area = screen.question_rerun(settings, entry, [entry])
    assert area.ok is True, area.status
    assert len(model.requests) == 1
    new = area.history[0]
    assert new.route.route == "table" and new.route.method == "manual"
    assert new.table is not None and area.history[1] is entry


def test_rerun_by_table_with_the_document_field_is_refused(settings, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(recorded("payment"))
    history = screen.question_ask(settings, TEXT_Q, "D-0001", "auto", None).history
    model = use_model(ScriptedModel(COUNT_REPLY))
    area = screen.question_rerun(settings, history[0], history)
    assert area.ok is False and area.history == history
    assert area.status == asking.manual_refusal("table", "D-0001")
    assert model.requests == []


# --- T014 (US3): from a table answer to the contract and the value ----------------------
# research R-5, R-7; FR-006, FR-007; SC-003. `screen.answer_cell_open(settings, port,
# row_value, column, state) -> screen.CellOpen(kind, document_id, area, page, note)`:
# kind "document" (the 12d document selection: `area` is `document_open`), "page" (the
# page of the value's quote, `page_open_link`), "removed" (only `note`), "none".

PORT = 8097


def field_rows(settings: Settings, doc: str) -> dict[str, object]:
    area = screen.document_open(settings, PORT, doc, None)
    return {r.field: r for g in area.fields.groups for r in g.rows}


def answer_row(settings: Settings, use_model) -> list[str]:  # type: ignore[no-untyped-def]
    entry = ask_count(settings, use_model).history[0]
    _, body = screen.question_views(settings, [entry])[0]
    assert isinstance(body, routeview.TableView) and body.rows
    return list(body.rows[0].cells())


def test_field_link_is_the_link_of_the_field_table(settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    doc = answer_row(settings, use_model)[0]
    rows = field_rows(settings, doc)
    for field, row in rows.items():
        assert screen.field_link(settings, doc, field) == row.link, field  # type: ignore[attr-defined]
    assert any(row.link is not None for row in rows.values())  # type: ignore[attr-defined]


@pytest.mark.parametrize("column", ["ID", "Пункт"])
def test_id_and_clause_open_the_contract(settings, use_model, checked, column: str) -> None:  # type: ignore[no-untyped-def]
    value = answer_row(settings, use_model)
    got = screen.answer_cell_open(settings, PORT, value, column, None)
    assert got.kind == "document" and got.document_id == value[0] and got.note == ""
    expected = screen.document_open(settings, PORT, value[0], None)
    assert got.area is not None and got.area.fields == expected.fields
    assert got.area.page.page == 1


def test_value_with_a_quote_opens_its_page(settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    value = answer_row(settings, use_model)
    doc = value[0]
    link = screen.field_link(settings, doc, "amount_with_vat")
    assert link is not None
    got = screen.answer_cell_open(settings, PORT, value, "С НДС", None)
    assert got.kind == "page" and got.document_id == doc and got.area is None
    expected = screen.page_open_link(settings, PORT, link, None)
    assert got.page is not None and got.page.page == expected.page
    assert got.page.state is not None and got.page.state.request.quote is not None
    assert (got.page.state.request.quote.start, got.page.state.request.quote.end) == (
        link.start, link.end)


def test_value_without_a_quote_opens_the_contract(settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    # by the net amount: the contracts without a gross amount (no value, no quote) count too
    use_model(ScriptedModel(
        reply(action="count", field="amount_without_vat", op="gt", value="1")))
    entry = screen.question_ask(settings, "Сколько договоров с ценой без НДС больше 1?", "",
                                "auto", None).history[0]
    _, body = screen.question_views(settings, [entry])[0]
    assert isinstance(body, routeview.TableView)
    for row in body.rows:
        rows = field_rows(settings, row.document_id)
        for column, field in routeview.COLUMN_FIELDS.items():
            if field is not None and rows[field].link is None:  # type: ignore[attr-defined]
                got = screen.answer_cell_open(settings, PORT, list(row.cells()), column, None)
                assert got.kind == "document" and got.document_id == row.document_id
                assert got.area is not None and got.page is None
                return
    pytest.fail("no value without a quote among the answer rows")


def test_removed_contract_opens_nothing(cli, settings, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    value = answer_row(settings, use_model)
    doc = value[0]
    assert cli("remove", doc, "--yes").exit_code == 0
    for column in ("ID", "С НДС"):
        got = screen.answer_cell_open(settings, PORT, [f"{doc}, удалён из реестра",
                                                       *value[1:]], column, None)
        assert got.kind == "removed" and got.area is None and got.page is None
        assert got.note == f"Договор {doc} удалён из реестра"


def test_no_row_opens_nothing(settings) -> None:  # type: ignore[no-untyped-def]
    got = screen.answer_cell_open(settings, PORT, None, "ID", None)
    assert got.kind == "none" and got.area is None and got.page is None
