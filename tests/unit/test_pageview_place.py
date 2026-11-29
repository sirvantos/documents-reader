"""The rule that decides what to highlight and what to say (feature 12b, T004).

research R-3, R-4; FR-002, FR-004, FR-005. `place_quote` is pure: hand-built clean text,
`text_span` rows and `page_text` line numbers, no database.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from docreader.errors import UserError
from docreader.pageview import place_quote

Span = tuple[int, int, int, int]  # (start, end_, page, line_index), as text_span

NOT_FOUND = "Цитата не найдена в тексте документа; ничего не выделено."
PARTLY = "Часть цитаты не отмечена на странице: для неё не сохранено положение строк."
NO_LINES_UNREAD = "На странице нет строк текста (страница не прочитана); ничего не выделено."
NO_LINES_EMPTY = (
    "На странице нет строк текста (на странице нет распознанного текста); ничего не выделено."
)


def build(lines: Sequence[tuple[int, int, str]]) -> tuple[str, list[Span]]:
    """Clean text of `lines` joined by newlines and one span per line, as reading stores."""
    parts: list[str] = []
    spans: list[Span] = []
    pos = 0
    for page, index, line in lines:
        if parts:
            pos += 1  # the newline between lines belongs to no span
        spans.append((pos, pos + len(line), page, index))
        parts.append(line)
        pos += len(line)
    return "\n".join(parts), spans


def where(text: str, phrase: str, occurrence: int = 1) -> tuple[int, int]:
    """`[start, end)` of the n-th occurrence of `phrase` in `text`."""
    start = -1
    for _ in range(occurrence):
        start = text.index(phrase, start + 1)
    return start, start + len(phrase)


def codes(placement: object) -> tuple[str, ...]:
    return tuple(n.code for n in placement.notes)  # type: ignore[attr-defined]


ONE_PAGE = [
    (1, 0, "1. Предмет договора"),
    (1, 1, "1.1. Исполнитель выполняет работы,"),
    (1, 2, "указанные в задании."),
    (1, 3, "2. Сроки"),
]
TWO_PAGES = [
    (1, 0, "5. Ответственность сторон"),
    (1, 1, "5.1. Сторона, нарушившая срок,"),
    (2, 0, "уплачивает пени за каждый день."),
    (2, 1, "6. Прочие условия"),
]


def test_one_place_on_one_page() -> None:
    text, spans = build(ONE_PAGE)
    lines = {1: {0, 1, 2, 3}}
    quote = [where(text, "Исполнитель выполняет работы,\nуказанные")]
    placement = place_quote(quote, spans, lines, text)
    assert placement.page == 1
    assert placement.parts == (1,)
    assert dict(placement.lines) == {1: (1, 2)}
    assert placement.places == 1
    assert placement.notes == ()


def test_quote_across_two_pages() -> None:
    text, spans = build(TWO_PAGES)
    lines = {1: {0, 1}, 2: {0, 1}}
    quote = [where(text, "Сторона, нарушившая срок,\nуплачивает пени")]
    placement = place_quote(quote, spans, lines, text)
    assert placement.parts == (1, 2)
    assert dict(placement.lines) == {1: (1,), 2: (0,)}
    assert placement.page == 1
    assert place_quote(quote, spans, lines, text, part=2).page == 2


def test_part_beyond_the_parts_is_a_user_error() -> None:
    text, spans = build(TWO_PAGES)
    quote = [where(text, "Сторона, нарушившая срок,\nуплачивает пени")]
    with pytest.raises(UserError):
        place_quote(quote, spans, {1: {0, 1}, 2: {0, 1}}, text, part=3)


def test_interrupted_lines_highlight_only_the_quote() -> None:
    # line 1 is a running header that cleanup kept out of the clean text: it is a line
    # of page_text, but no span points to it
    text, spans = build([(1, 0, "3.1. Оплата производится"), (1, 2, "в течение десяти дней.")])
    placement = place_quote([(0, len(text))], spans, {1: {0, 1, 2}}, text)
    assert dict(placement.lines) == {1: (0, 2)}
    assert placement.notes == ()


def test_a_not_found_quote_keeps_the_open_page() -> None:  # rule (а)
    text, spans = build(TWO_PAGES)
    lines = {1: {0, 1}, 2: {0, 1}}
    placement = place_quote([], spans, lines, text, open_page=2)
    assert placement.places == 0
    assert placement.parts == ()
    assert dict(placement.lines) == {}
    assert placement.page == 2
    assert codes(placement) == ("not_found",)
    assert placement.notes[0].text == NOT_FOUND
    assert place_quote([], spans, lines, text).page == 1


def test_not_found_on_a_page_without_lines_says_both() -> None:  # (а) and (г)
    text, spans = build(TWO_PAGES)
    placement = place_quote([], spans, {1: {0, 1}, 2: {0, 1}}, text, open_page=3)
    assert codes(placement) == ("not_found", "no_lines")
    assert placement.notes[1].text == NO_LINES_UNREAD


def test_several_places_highlight_the_chosen_one() -> None:  # rule (б)
    text, spans = build(
        [(1, 0, "Срок оплаты — пять дней."), (1, 1, "Иное."), (2, 0, "Срок оплаты — пять дней."),
         (3, 0, "Срок оплаты — пять дней.")]
    )
    lines = {1: {0, 1}, 2: {0}, 3: {0}}
    found = [where(text, "Срок оплаты", n) for n in (1, 2, 3)]
    placement = place_quote(found, spans, lines, text, place=2)
    assert placement.places == 3
    assert placement.parts == (2,)
    assert dict(placement.lines) == {2: (0,)}
    assert placement.page == 2
    assert codes(placement) == ("several_places",)
    assert placement.notes[0].text == "Цитата найдена в 3 местах; показано место 2."
    with pytest.raises(UserError):
        place_quote(found, spans, lines, text, place=4)


def test_uncovered_characters_keep_the_rest_and_say_so() -> None:  # rule (в)
    text, spans = build(ONE_PAGE)
    del spans[2]  # «указанные в задании.» has no span
    placement = place_quote(
        [where(text, "Исполнитель выполняет работы,\nуказанные")], spans, {1: {0, 1, 2, 3}}, text
    )
    assert dict(placement.lines) == {1: (1,)}
    assert codes(placement) == ("partly_unmarked",)
    assert placement.notes[0].text == PARTLY


def test_a_span_to_a_missing_line_is_dropped() -> None:  # rule (в)
    text, spans = build(ONE_PAGE)
    placement = place_quote(
        [where(text, "Исполнитель выполняет работы,\nуказанные")], spans, {1: {0, 1, 3}}, text
    )
    assert dict(placement.lines) == {1: (1,)}
    assert codes(placement) == ("partly_unmarked",)


def test_whitespace_outside_spans_does_not_count() -> None:
    text, spans = build(ONE_PAGE)
    # the range starts and ends on the newlines around two lines
    start = text.index("\n1.1.")
    end = text.index("\n2. Сроки") + 1
    placement = place_quote([(start, end)], spans, {1: {0, 1, 2, 3}}, text)
    assert dict(placement.lines) == {1: (1, 2)}
    assert placement.notes == ()


def test_a_range_covering_no_span_guesses_no_page() -> None:  # rule (в)
    text, spans = build(ONE_PAGE)
    start, end = where(text, "указанные")
    spans = [s for s in spans if s[3] != 2]
    placement = place_quote([(start, end)], spans, {1: {0, 1, 2, 3}}, text, open_page=1)
    assert dict(placement.lines) == {}
    assert placement.parts == ()
    assert placement.page == 1
    assert codes(placement) == ("partly_unmarked",)


def test_paging_with_a_quote_onto_a_page_without_lines() -> None:  # rule (г)
    text, spans = build(ONE_PAGE)
    quote = [where(text, "Исполнитель")]
    empty = place_quote(quote, spans, {1: {0, 1, 2, 3}, 2: set()}, text, page=2)
    assert empty.page == 2
    assert codes(empty) == ("no_lines",)
    assert empty.notes[0].text == NO_LINES_EMPTY
    unread = place_quote(quote, spans, {1: {0, 1, 2, 3}}, text, page=2)
    assert codes(unread) == ("no_lines",)
    assert unread.notes[0].text == NO_LINES_UNREAD


def test_paging_with_a_quote_keeps_its_lines_where_they_are() -> None:
    text, spans = build(TWO_PAGES)
    quote = [where(text, "Сторона, нарушившая срок,\nуплачивает пени")]
    placement = place_quote(quote, spans, {1: {0, 1}, 2: {0, 1}}, text, page=2)
    assert placement.page == 2
    assert dict(placement.lines) == {1: (1,), 2: (0,)}
    assert placement.notes == ()


def test_no_quote() -> None:  # paging without a quote, rule (г) included (U1)
    text, spans = build(TWO_PAGES)
    lines = {1: {0, 1}, 2: set()}
    first = place_quote(None, spans, lines, text)
    assert (first.page, first.parts, dict(first.lines), first.places, first.notes) == (
        1, (), {}, 0, ()
    )
    empty = place_quote(None, spans, lines, text, page=2)
    assert empty.page == 2
    assert codes(empty) == ("no_lines",)
    assert empty.notes[0].text == NO_LINES_EMPTY


@pytest.mark.parametrize("bad", [(10, 10_000), (-1, 3), (5, 5)])
def test_a_range_outside_the_text_is_a_user_error(bad: tuple[int, int]) -> None:
    text, spans = build(ONE_PAGE)
    with pytest.raises(UserError):
        place_quote([bad], spans, {1: {0, 1, 2, 3}}, text)
