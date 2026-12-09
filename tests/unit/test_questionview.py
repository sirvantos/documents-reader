"""Data of the question window, built without Gradio and without the database (12c).

T004: `md_text` (research R-8, a privacy guard: contract text never becomes markup).
T005: `build_answer_view`, `mark_entry` (data-model.md «Типы `questionview`»).
Synthetic text only; answers are built by hand. Written by the main session.
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys

import pytest

from docreader import render
from docreader.answer_check import AnswerOutcome, ClaimStatus
from docreader.questionview import (
    AnswerView,
    Link,
    build_answer_view,
    mark_entry,
    md_text,
)
from tests.unit.test_render_answer import _answer, _claim, _shown


def test_module_uses_neither_gradio_nor_the_database() -> None:
    """No Gradio is loaded; the module itself neither imports nor opens the database
    (`render` may load psycopg transitively, which is not a database call)."""
    import ast
    from pathlib import Path

    import docreader.questionview as qv

    code = (
        "import sys, docreader.questionview\n"
        "print('gradio' in sys.modules)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert out == "False"
    tree = ast.parse(Path(qv.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)
    assert not {"psycopg", "docreader.db", "docreader.screen", "gradio"} & imported


def test_html_is_escaped() -> None:
    assert md_text("<script>alert(1)</script>") == (
        "&lt;script&gt;alert(1)&lt;/script&gt;"
    )
    assert md_text("A & B") == "A &amp; B"


@pytest.mark.parametrize("char", ["\\", "`", "*", "_", "[", "]", "#", "|", "~", "!"])
def test_markdown_characters_are_escaped(char: str) -> None:
    assert md_text(f"a{char}b") == f"a\\{char}b"


def test_a_link_does_not_become_a_link() -> None:
    assert md_text("[здесь](http://example.invalid)") == "\\[здесь\\](http://example.invalid)"  # noqa: DR101 — образец ссылки в ответе: проверка, что она не становится ссылкой


@pytest.mark.parametrize(
    ("line", "escaped"),
    [("- пункт", "\\- пункт"), ("+ пункт", "\\+ пункт"), ("1. Пункт", "1\\. Пункт"),
     ("12) Пункт", "12\\) Пункт"), ("> цитата", "&gt; цитата"), ("===", "\\==="),
     ("  - отступ", "  \\- отступ")],
)
def test_a_line_start_does_not_become_a_list_quote_or_heading(line: str, escaped: str) -> None:
    assert md_text(line) == escaped
    assert md_text(f"первая\n{line}") == f"первая\n{escaped}"


def test_line_breaks_are_kept() -> None:
    assert md_text("первая строка\nвторая строка") == "первая строка\nвторая строка"


def test_plain_russian_text_is_unchanged() -> None:
    text = "Срок оплаты — 30 (тридцать) дней, «с даты поставки»; неустойка 0,1%."
    assert md_text(text) == text


# --- T005: build_answer_view, mark_entry ---------------------------------------------


SHA1 = "a" * 64
SHA2 = "b" * 64


def _passage(clause_id: str, start: int, end: int, **kwargs):
    return dataclasses.replace(_shown(clause_id, **kwargs), start=start, end=end)


def _claim_at(text: str, clause_id: str | None, start: int | None, end: int | None,
              **kwargs):
    return dataclasses.replace(_claim(text, clause_id=clause_id, **kwargs), start=start,
                               end=end)


def _two_documents_answer(**kwargs):
    shown = [
        _passage("D-0001/2.2", 100, 180, first_page=2, last_page=2),
        _passage("D-0002/5.1", 40, 90, first_page=3, last_page=4, word_place=None,
                 vector_place=1),
        _passage("D-0001/преамбула", 0, 60, added_by_rule=True),
    ]
    claims = [
        _claim_at("Оплата — 30 дней.", "D-0001/2.2", 110, 150, pages=(2,)),
        _claim_at("Неустойка 0,1%.", "D-0002/5.1", 50, 80, pages=(3, 4),
                  status=ClaimStatus.CONFIRMED_ELSEWHERE, named_clause="D-0002/5.2"),
        _claim_at("Без цитаты.", None, None, None, status=ClaimStatus.NO_QUOTE,
                  quote_text=None),
        _claim_at("Не нашлась.", None, None, None, status=ClaimStatus.QUOTE_NOT_FOUND,
                  quote_text=None),
    ]
    return _answer(claims=claims, shown=shown, **kwargs)


def test_head_retry_and_provenance_come_from_render() -> None:
    answer = _two_documents_answer(retried=True, not_found_first=2, not_found_final=1)
    view = build_answer_view(answer, {"D-0001": SHA1, "D-0002": SHA2})
    assert isinstance(view, AnswerView)
    assert view.question == answer.question
    assert view.head == render.answer_head(answer)
    assert view.outcome == answer.outcome
    assert view.retry == render.retry_line(answer)
    assert view.provenance == render.provenance_line(answer)
    assert view.marks == []


def test_no_retry_line_without_a_retry() -> None:
    assert build_answer_view(_two_documents_answer(), {}).retry is None


def test_confirmed_claims_are_numbered_with_quote_reference_and_link() -> None:
    view = build_answer_view(_two_documents_answer(), {"D-0001": SHA1, "D-0002": SHA2})
    first, second = view.confirmed
    assert (first.number, first.text, first.quote) == (1, "Оплата — 30 дней.",
                                                      "Синтетическая цитата.")
    assert first.reference == "D-0001/2.2, стр. 2"
    assert first.link == Link("D-0001", 110, 150, SHA1, "D-0001/2.2, стр. 2")
    assert second.number == 2
    assert second.reference == (
        "D-0002/5.1, стр. 3–4 (ссылка исправлена: модель указала D-0002/5.2)"
    )
    assert second.link == Link("D-0002", 50, 80, SHA2, "D-0002/5.1, стр. 3–4")


def test_link_without_a_known_sum_has_none() -> None:
    view = build_answer_view(_two_documents_answer(), {"D-0001": SHA1})
    assert view.confirmed[1].link is not None
    assert view.confirmed[1].link.text_sha256 is None


def test_unconfirmed_claims_have_a_reason_and_no_link() -> None:
    view = build_answer_view(_two_documents_answer(), {})
    assert [(u.text, u.reason) for u in view.unconfirmed] == [
        ("Без цитаты.", "нет цитаты"),
        ("Не нашлась.", "цитата не найдена"),
    ]
    assert not any(hasattr(u, "link") for u in view.unconfirmed)


def test_shown_passages_as_in_ask_with_links_to_the_whole_clause() -> None:
    answer = _two_documents_answer()
    view = build_answer_view(answer, {"D-0001": SHA1, "D-0002": SHA2})
    assert [(p.marker, p.clause_id, p.pages, p.label, p.tail) for p in view.shown] == [
        ("1.", "D-0001/2.2", "стр. 2", "Пункт условный", "(слова 1, смысл 2)"),
        ("2.", "D-0002/5.1", "стр. 3–4", "Пункт условный", "(слова —, смысл 1)"),
        ("—", "D-0001/преамбула", "стр. 1", "Пункт условный", "(добавлена правилом)"),
    ]
    assert view.shown[1].link == Link("D-0002", 40, 90, SHA2, "D-0002/5.1, стр. 3–4")
    assert view.shown[2].link == Link("D-0001", 0, 60, SHA1, "D-0001/преамбула, стр. 1")


@pytest.mark.parametrize(
    ("outcome", "is_open"),
    [(AnswerOutcome.ANSWERED, False), (AnswerOutcome.UNCONFIRMED, False),
     (AnswerOutcome.NOT_FOUND, True), (AnswerOutcome.FAILED, False)],
)
def test_shown_block_is_open_only_when_not_found(outcome: AnswerOutcome,
                                                 is_open: bool) -> None:
    answer = _answer(outcome, claims=[], shown=[_shown()])
    assert build_answer_view(answer, {}).shown_open is is_open


def test_warnings_given_first_then_the_answers() -> None:
    answer = _answer(warnings=["поиск: предупреждение"])
    view = build_answer_view(answer, {}, warnings=[render.COUNTING_WARNING])
    assert view.warnings == [render.COUNTING_WARNING, "поиск: предупреждение"]


def test_nothing_of_the_answer_is_changed() -> None:
    answer = _two_documents_answer()
    before = repr(answer)
    view = build_answer_view(answer, {})
    assert repr(answer) == before
    assert [c.text for c in view.confirmed] + [u.text for u in view.unconfirmed] == [
        c.text for c in answer.claims
    ]


def test_link_range_must_be_ordered() -> None:
    with pytest.raises(ValueError):
        Link("D-0001", 5, 5, None, "x")
    with pytest.raises(ValueError):
        Link("D-0001", -1, 5, None, "x")


def test_mark_entry_with_equal_sums_changes_nothing() -> None:
    sums = {"D-0001": SHA1, "D-0002": SHA2}
    view = build_answer_view(_two_documents_answer(), sums)
    assert mark_entry(view, sums, dict(sums)) == view


def test_mark_entry_stale_document_keeps_links() -> None:
    sums = {"D-0001": SHA1, "D-0002": SHA2}
    view = build_answer_view(_two_documents_answer(), sums)
    marked = mark_entry(view, sums, {"D-0001": "c" * 64, "D-0002": SHA2})
    assert marked.marks == [
        "Ответ устарел: договор D-0001 прочитан заново после ответа;"
        " выделение может не совпадать."
    ]
    assert marked.confirmed[0].link == view.confirmed[0].link


def test_mark_entry_removed_document_drops_its_links() -> None:
    sums = {"D-0001": SHA1, "D-0002": SHA2}
    view = build_answer_view(_two_documents_answer(), sums)
    marked = mark_entry(view, sums, {"D-0001": SHA1})
    assert marked.marks == ["Договор D-0002 удалён из реестра; его ссылки недоступны."]
    assert marked.confirmed[0].link is not None
    assert marked.confirmed[1].link is None
    assert [p.link is None for p in marked.shown] == [False, True, False]
