"""Public pieces of the `docreader ask` text, shared with the question window (12c, T002).

research R-2: the window builds its texts with the same functions as `render_answer_text`,
so each helper must give exactly the line of the `ask` text. Written by the main session.
"""

from __future__ import annotations

import pytest

from docreader import render
from docreader.answer_check import AnswerOutcome, ClaimStatus
from tests.unit.test_render_answer import _answer, _claim, _provenance, _shown


@pytest.mark.parametrize(
    "outcome",
    [AnswerOutcome.ANSWERED, AnswerOutcome.UNCONFIRMED, AnswerOutcome.NOT_FOUND,
     AnswerOutcome.FAILED],
)
def test_answer_head_is_the_first_line_of_ask(outcome: AnswerOutcome) -> None:
    claims = [] if outcome in (AnswerOutcome.NOT_FOUND, AnswerOutcome.FAILED) else None
    if outcome == AnswerOutcome.UNCONFIRMED:
        claims = [_claim(status=ClaimStatus.QUOTE_NOT_FOUND, clause_id=None, quote_text=None)]
    answer = _answer(outcome, claims=claims, failure="ответ не разобран")
    assert render.answer_head(answer) == render.render_answer_text(answer).splitlines()[0]


def test_answer_head_for_all_documents() -> None:
    answer = _answer(document_id=None)
    assert render.answer_head(answer).startswith("Вопрос по всем договорам — ")


@pytest.mark.parametrize(
    ("pages", "text"), [((2,), "2"), ((2, 3), "2–3"), ((1, 3), "1, 3"), ((4, 5, 6), "4–6")]
)
def test_page_list_text(pages: tuple[int, ...], text: str) -> None:
    assert render.page_list_text(pages) == text


def test_pages_text_and_place_text() -> None:
    assert render.pages_text(2, 2) == "стр. 2"
    assert render.pages_text(2, 3) == "стр. 2–3"
    assert render.place_text(None) == "—"
    assert render.place_text(4) == "4"


def test_passage_tail_for_search_and_rule() -> None:
    assert render.passage_tail(_shown(word_place=1, vector_place=3)) == "(слова 1, смысл 3)"
    assert render.passage_tail(_shown(word_place=None, vector_place=2)) == "(слова —, смысл 2)"
    assert render.passage_tail(_shown(added_by_rule=True)) == "(добавлена правилом)"


def test_passage_tail_is_the_tail_of_the_shown_line() -> None:
    answer = _answer(shown=[_shown(), _shown("D-0001/преамбула", added_by_rule=True)])
    lines = render.render_answer_text(answer).splitlines()
    for passage in answer.shown:
        line = next(ln for ln in lines if f" {passage.clause_id} " in ln)
        assert line.endswith(render.passage_tail(passage))


def test_retry_line_matches_ask_or_is_none() -> None:
    retried = _answer(retried=True, not_found_first=2, not_found_final=1)
    line = render.retry_line(retried)
    assert line == "Повтор запроса: цитат не найдено 2, после повтора 1"
    assert line in render.render_answer_text(retried).splitlines()
    assert render.retry_line(_answer(retried=False)) is None


@pytest.mark.parametrize("reranker", ["fake-reranker", None])
def test_provenance_line_matches_ask(reranker: str | None) -> None:
    answer = _answer(provenance=_provenance(reranker))
    line = render.provenance_line(answer)
    assert line.startswith("Получено: код abc1234; ")
    assert render.render_answer_text(answer).splitlines()[-1] == line
