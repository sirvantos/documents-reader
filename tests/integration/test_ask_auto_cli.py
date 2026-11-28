"""`docreader ask --auto` — the route by cue words (feature 11, T005; T007, T008, T010 add
the default route, the warning without `--auto` and words in another sense).
Research R-1, R-4–R-6; contracts/cli.md.

Written by the main session: the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).

The table route runs on the checked contracts of feature 10 (`add_checked_contracts`,
`ScriptedModel` with a `TableReply`), the text route on the answer contracts of feature 09
(`index_answer_contracts`, `TopicEmbedder`, `TableReranker`, `ScriptedModel`). Below the
route line, the notes and one blank line, the output is that of `ask-table` or `ask` for
the same model answers (times masked).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.eval_guard import assert_no_values
from tests.fakes.embedding import DownEmbedder
from tests.fakes.llm import ScriptedModel
from tests.fakes.reranker import TableReranker
from tests.integration.answer_fixtures import QUOTE_PAYMENT, index_answer_contracts
from tests.integration.table_fixtures import add_checked_contracts, reply
from tests.table_guard import table_secrets

COUNT_Q = "Сколько договоров дороже миллиона рублей с НДС?"
COUNT_REPLY = reply(action="count", field="amount_with_vat", op="gt", value="1000000")
TEXT_Q = "Какой срок оплаты?"
SCORES = {"оплат": 9.0, "неустойк": 8.0, "гарант": 7.0}
TABLES = ("document", "field_value", "field_status", "field_decision", "run")


def text_reply(quote: str = QUOTE_PAYMENT, clause: str = "D-0001/2.2") -> str:
    claims = [{"text": "Оплата — в течение 30 дней.", "clause": clause, "quote": quote}]
    return json.dumps({"kind": "answer", "claims": claims}, ensure_ascii=False)


def masked(text: str) -> list[str]:
    """Lines with times masked («4,2 с» → «T с»; JSON `seconds`)."""
    text = re.sub(r"\d+,\d с\b", "T с", text)
    text = re.sub(r'"seconds": [0-9.]+', '"seconds": T', text)
    return text.splitlines()


def split(stdout: str) -> tuple[list[str], list[str]]:
    """(route line and notes, the route's output) — split at the first blank line."""
    lines = stdout.splitlines()
    cut = lines.index("")
    return lines[:cut], lines[cut + 1:]


def counts(db) -> dict[str, int]:  # type: ignore[no-untyped-def]
    return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}


@pytest.fixture
def checked(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return add_checked_contracts(cli, use_model, tmp_path / "in")


@pytest.fixture
def indexed(cli, tmp_path, use_embedder, use_reranker):  # type: ignore[no-untyped-def]
    ids, _ = index_answer_contracts(cli, tmp_path, use_embedder)
    use_reranker(TableReranker(SCORES))
    return ids


# --- the table route ---------------------------------------------------------------


def test_table_route_is_the_ask_table_output(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    direct = cli("ask-table", COUNT_Q)
    use_model(ScriptedModel(COUNT_REPLY))
    routed = cli("ask", "--auto", COUNT_Q)
    assert routed.exit_code == direct.exit_code == 0, routed.stderr
    head, rest = split(routed.stdout)
    assert head == ["Маршрут: таблица — по признакам (подсчёт договоров); признаки 11.1"]
    assert masked("\n".join(rest)) == masked(direct.stdout)


def test_table_route_needs_no_search_model(cli, use_model, use_embedder, checked) -> None:  # type: ignore[no-untyped-def]
    use_embedder(DownEmbedder())
    use_model(ScriptedModel(COUNT_REPLY))
    result = cli("ask", "--auto", COUNT_Q)
    assert result.exit_code == 0, result.stderr


def test_table_route_json(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    direct = json.loads(cli("ask-table", COUNT_Q, "--json").stdout)
    use_model(ScriptedModel(COUNT_REPLY))
    data = json.loads(cli("ask", "--auto", COUNT_Q, "--json").stdout)
    assert set(data) == {"route", "notes", "answer"}
    assert data["route"]["route"] == "table" and data["route"]["method"] == "cues"
    assert data["route"]["group"] == "count_contracts" and data["notes"] == []
    direct.pop("seconds"), data["answer"].pop("seconds")
    assert data["answer"] == direct


def test_passages_ignored_on_the_table_route(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    head, _ = split(cli("ask", "--auto", COUNT_Q, "--passages", "4").stdout)
    assert head[1:] == ["! --passages не применён: маршрут «таблица»"]


def test_passages_out_of_range_is_refused_on_any_route(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    model = use_model(ScriptedModel(COUNT_REPLY))
    result = cli("ask", "--auto", COUNT_Q, "--passages", "0")
    assert result.exit_code == 1 and "--passages: целое от 1 до" in result.stderr
    assert model.requests == []


@pytest.mark.parametrize("kind", ["refuse", "clarify", "unsupported"])
def test_table_no_answer_hints_text(cli, use_model, use_embedder, checked, kind) -> None:  # type: ignore[no-untyped-def]
    use_embedder(DownEmbedder())  # the text route is never tried
    model = use_model(ScriptedModel(reply(kind=kind, reason="нет таких сведений")))
    result = cli("ask", "--auto", "Сколько договоров подписал генеральный директор?")
    assert result.exit_code == 0, result.stderr
    head, rest = split(result.stdout)
    assert head[1:] == ["! По тексту — docreader ask без --auto"]
    assert rest[0].startswith("По таблице — ")
    assert len(model.requests) == 1


def test_second_part_note_after_the_table_route(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    q = "Сколько договоров дороже миллиона и какой у них срок оплаты?"
    head, _ = split(cli("ask", "--auto", q).stdout)
    assert head[1:] == [
        "! Вторая часть вопроса не выполнена — задайте её отдельно: docreader ask"]


def test_table_route_writes_nothing_and_its_head_is_clean(cli, db, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    before = counts(db)
    use_model(ScriptedModel(COUNT_REPLY))
    q = "Сколько договоров с ООО «Бета» дороже 1 200 000 с НДС?"
    result = cli("ask", "--auto", q)
    assert counts(db) == before
    head, rest = split(result.stdout)
    secrets = table_secrets(db, [q])
    assert_no_values("\n".join([*head, rest[0], result.stderr]), secrets)


# --- the text route ----------------------------------------------------------------


def test_text_route_is_the_ask_output(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    direct = cli("ask", TEXT_Q)
    use_model(ScriptedModel(text_reply()))
    routed = cli("ask", "--auto", TEXT_Q)
    assert routed.exit_code == direct.exit_code == 0, routed.stderr
    head, rest = split(routed.stdout)
    assert head == ["Маршрут: текст — по признакам (содержание условий); признаки 11.1"]
    assert masked("\n".join(rest)) == masked(direct.stdout)


def test_document_from_the_question(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    q = "Какой срок оплаты в договоре D-0001?"
    use_model(ScriptedModel(text_reply()))
    direct = cli("ask", q, "--document", "D-0001")
    use_model(ScriptedModel(text_reply()))
    routed = cli("ask", "--auto", q)
    assert routed.exit_code == 0, routed.stderr
    head, rest = split(routed.stdout)
    assert head == ["Маршрут: текст — по договору D-0001 из вопроса; признаки 11.1"]
    assert masked("\n".join(rest)) == masked(direct.stdout)
    assert rest[0].startswith("Вопрос в D-0001 — ")


def test_document_from_the_parameter(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    head, rest = split(cli("ask", "--auto", TEXT_Q, "--document", "D-0001").stdout)
    assert head == ["Маршрут: текст — по договору D-0001 из параметра; признаки 11.1"]
    assert rest[0].startswith("Вопрос в D-0001 — ")


def test_count_question_with_a_document_goes_to_text_with_a_note(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    result = cli("ask", "--auto", "Сколько договоров дороже миллиона?", "--document", "D-0001")
    head, _ = split(result.stdout)
    assert head[0].startswith("Маршрут: текст — по договору D-0001")
    assert head[1:] == [("! Похоже на вопрос по таблице: ответ по тексту — не подсчёт по всем "
                         "договорам (docreader ask-table)")]


def test_different_documents_are_refused(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    model = use_model(ScriptedModel(text_reply()))
    result = cli("ask", "--auto", "Какой срок оплаты в D-0001?", "--document", "D-0002")
    assert result.exit_code == 1
    assert "D-0001" in result.stderr and "D-0002" in result.stderr
    assert model.requests == []


def test_several_documents_do_not_limit_the_search(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    q = "Чем отличаются сроки оплаты в D-0001 и D-0002?"
    head, rest = split(cli("ask", "--auto", q).stdout)
    assert head[1:] == ["! В вопросе несколько договоров — поиск не ограничен; укажите --document"]
    assert rest[0].startswith("Вопрос по всем договорам — ")


def test_unknown_document_is_the_ask_error(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    direct = cli("ask", TEXT_Q, "--document", "D-0099")
    use_model(ScriptedModel(text_reply()))
    routed = cli("ask", "--auto", "Какой срок оплаты в D-0099?")
    assert routed.exit_code == direct.exit_code == 1
    assert routed.stderr == direct.stderr


def test_include_unreviewed_ignored_on_the_text_route(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    head, _ = split(cli("ask", "--auto", TEXT_Q, "--include-unreviewed").stdout)
    assert head[1:] == ["! --include-unreviewed не применён: маршрут «текст»"]


def test_text_route_json(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    direct = json.loads(cli("ask", TEXT_Q, "--json").stdout)
    use_model(ScriptedModel(text_reply()))
    data = json.loads(cli("ask", "--auto", TEXT_Q, "--json").stdout)
    assert data["route"]["route"] == "text" and data["notes"] == []
    direct.pop("seconds"), data["answer"].pop("seconds")
    assert data["answer"] == direct


# --- errors before the route -------------------------------------------------------


@pytest.mark.parametrize("question", ["", "   "])
def test_empty_question(cli, use_model, checked, question: str) -> None:  # type: ignore[no-untyped-def]
    model = use_model(ScriptedModel(COUNT_REPLY))
    result = cli("ask", "--auto", question)
    assert result.exit_code == 1
    assert "Пустой вопрос — введите вопрос о договорах" in result.stderr
    assert model.requests == []


def test_include_unreviewed_without_auto(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    model = use_model(ScriptedModel(COUNT_REPLY))
    result = cli("ask", COUNT_Q, "--include-unreviewed")
    assert result.exit_code == 1
    assert "--include-unreviewed — только с --auto; по таблице — docreader ask-table" in (
        result.stderr)
    assert model.requests == []


# --- the default route (T007, US2) -------------------------------------------------


def test_question_without_cues_goes_to_text_by_default(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    head, rest = split(cli("ask", "--auto", "Расскажи про оплату товара").stdout)
    assert head == ["Маршрут: текст — по умолчанию; признаки 11.1",
                    "! Маршрут выбран по умолчанию; по таблице — docreader ask-table"]
    assert rest[0].startswith("Вопрос по всем договорам — ")


def test_question_not_about_contracts(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(json.dumps({"kind": "not_found", "claims": []})))
    result = cli("ask", "--auto", "Погода в Москве завтра")
    assert result.exit_code == 0, result.stderr
    head, rest = split(result.stdout)
    assert head[0] == "Маршрут: текст — по умолчанию; признаки 11.1"
    assert "в документах ответ не найден" in rest[0]


# --- the warning without --auto (T008, US3) ----------------------------------------

WARNING = ("Предупреждение: вопрос похож на подсчёт договоров — ответ по тексту не считает "
           "договоры по всему набору; по таблице: docreader ask --auto или docreader ask-table")


def test_warning_on_a_count_question_without_auto(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    result = cli("ask", "Сколько договоров со сроком оплаты 30 дней?")
    assert result.exit_code == 0
    assert result.stderr.splitlines() == [WARNING]
    assert result.stdout.startswith("Вопрос по всем договорам — ")
    assert "Маршрут:" not in result.stdout
    use_model(ScriptedModel(text_reply()))
    data = json.loads(cli("ask", "Сколько договоров со сроком оплаты 30 дней?", "--json").stdout)
    assert "route" not in data and data["outcome"] == "answered"


def test_no_warning_on_other_questions(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    result = cli("ask", TEXT_Q)
    assert result.exit_code == 0 and result.stderr == ""


def test_ask_table_has_no_route_line_and_no_warning(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(COUNT_REPLY))
    result = cli("ask-table", COUNT_Q)
    assert result.stdout.startswith("По таблице — ") and result.stderr == ""


# --- words in another sense (T010, US4) --------------------------------------------


@pytest.mark.parametrize("question", ["Сколько дней даётся на оплату?",
                                      "Какие штрафы предусмотрены за просрочку?",
                                      "Перечисли обязанности поставщика"])
def test_count_words_about_conditions_go_to_text(cli, use_model, indexed, question) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    result = cli("ask", "--auto", question)
    head, _ = split(result.stdout)
    assert head == ["Маршрут: текст — по признакам (содержание условий); признаки 11.1"]
    assert result.stderr == ""
