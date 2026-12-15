"""The section the first request of a field group reads (feature 17, T009; research R-1).

`group_section(heads, shown_end, pattern)` picks the first `kind='section'` record whose title
matches the group's pattern; its text runs to the next `section` or `tail` record (else to the
end of the shown part). A section shorter than `MIN_PRICE_SECTION_CHARS`, or none, gives None.
`price_section` stays the wrapper for the «НДС и валюта» group with the same behaviour.
"""

from __future__ import annotations

import re

import pytest

from docreader import extraction
from docreader.extraction import MIN_PRICE_SECTION_CHARS, SectionHead, group_section, price_section

PAYMENT_TITLE = re.compile(r"(?<![а-яё])(?:оплат|платеж|расч[её]т)", re.IGNORECASE)


def heads(*rows: tuple[str, int, str | None]) -> list[SectionHead]:
    return [SectionHead(kind, start, title) for kind, start, title in rows]


@pytest.mark.parametrize(
    "title", ["Порядок оплаты", "Порядок расчетов", "Порядок расчётов", "Платежи"]
)
def test_payment_section_is_picked(title: str) -> None:
    records = heads(
        ("section", 100, "Предмет договора"),
        ("section", 300, title),
        ("section", 700, "Срок действия"),
    )
    assert group_section(records, 1500, PAYMENT_TITLE) == (300, 700)


def test_first_matching_section_wins() -> None:
    records = heads(
        ("section", 100, "Оплата"),
        ("section", 400, "Платежи"),
        ("section", 800, "Прочее"),
    )
    assert group_section(records, 1500, PAYMENT_TITLE) == (100, 400)


def test_last_section_runs_to_tail_record() -> None:
    records = heads(("section", 100, "Оплата"), ("tail", 600, None))
    assert group_section(records, 1500, PAYMENT_TITLE) == (100, 600)


def test_last_section_is_cut_at_shown_end() -> None:
    records = heads(("section", 100, "Оплата"))
    assert group_section(records, 900, PAYMENT_TITLE) == (100, 900)


def test_short_section_is_none() -> None:
    start = 100
    records = heads(
        ("section", start, "Оплата"),
        ("section", start + MIN_PRICE_SECTION_CHARS - 1, "Прочее"),
    )
    assert group_section(records, 1500, PAYMENT_TITLE) is None


def test_section_of_exactly_the_minimum_is_kept() -> None:
    start = 100
    end = start + MIN_PRICE_SECTION_CHARS
    records = heads(("section", start, "Оплата"), ("section", end, "Прочее"))
    assert group_section(records, 1500, PAYMENT_TITLE) == (start, end)


def test_no_matching_section_is_none() -> None:
    records = heads(("section", 100, "Предмет договора"), ("section", 500, "Срок действия"))
    assert group_section(records, 1500, PAYMENT_TITLE) is None


def test_no_heads_is_none() -> None:
    assert group_section([], 1500, PAYMENT_TITLE) is None


def test_section_without_title_is_skipped() -> None:
    records = heads(("section", 100, None), ("section", 500, "Прочее"))
    assert group_section(records, 1500, PAYMENT_TITLE) is None


@pytest.mark.parametrize("kind", ["clause", "preamble", "tail", "subclause"])
def test_other_kinds_are_ignored(kind: str) -> None:
    records = heads((kind, 100, "Порядок оплаты"), ("section", 500, "Прочее"))
    assert group_section(records, 1500, PAYMENT_TITLE) is None


def test_other_kind_does_not_bound_the_section() -> None:
    records = heads(
        ("section", 100, "Оплата"),
        ("clause", 200, "Оплата"),
        ("section", 700, "Прочее"),
    )
    assert group_section(records, 1500, PAYMENT_TITLE) == (100, 700)


@pytest.mark.parametrize("title", ["Неоплатный остаток", "Предоплатные условия", "Доплата"])
def test_root_inside_a_word_is_not_matched(title: str) -> None:
    records = heads(("section", 100, title), ("section", 700, "Прочее"))
    assert group_section(records, 1500, PAYMENT_TITLE) is None


def test_unsorted_heads_are_ordered_by_start() -> None:
    records = heads(("section", 700, "Прочее"), ("section", 300, "Оплата"))
    assert group_section(records, 1500, PAYMENT_TITLE) == (300, 700)


def test_other_pattern_picks_other_section() -> None:
    records = heads(
        ("section", 100, "Оплата"), ("section", 400, "Срок действия"), ("section", 900, "Прочее")
    )
    assert group_section(records, 1500, re.compile("срок", re.IGNORECASE)) == (400, 900)


@pytest.mark.parametrize(
    "rows",
    [
        [("section", 300, "Цена Договора"), ("section", 700, "Срок действия")],
        [("section", 300, "Порядок расчётов"), ("section", 900, "Прочее")],
        [("section", 300, "Стоимость"), ("section", 320, "Прочее")],
        [("section", 100, "Оплата"), ("section", 700, "Прочее")],
        [("section", 100, "Цена"), ("tail", 600, None)],
    ],
)
def test_price_section_is_group_section_with_price_pattern(
    rows: list[tuple[str, int, str | None]],
) -> None:
    records = heads(*rows)
    pattern = extraction._PRICE_TITLE
    assert price_section(records, 1500) == group_section(records, 1500, pattern)


def test_short_first_match_does_not_fall_through_to_the_next_one() -> None:
    # feature 18 (T007, research R-2): the wrappers keep limit=1 behaviour byte for byte
    records = heads(
        ("section", 100, "Оплата"),
        ("section", 100 + MIN_PRICE_SECTION_CHARS - 1, "Платежи"),
        ("section", 900, "Прочее"),
    )
    assert group_section(records, 1500, PAYMENT_TITLE) is None


def test_group_section_equals_first_of_group_sections() -> None:
    records = heads(
        ("section", 100, "Оплата"), ("section", 400, "Платежи"), ("section", 800, "Прочее")
    )
    assert extraction.group_sections(records, 1500, PAYMENT_TITLE, 1) == [(100, 400)]
    assert group_section(records, 1500, PAYMENT_TITLE) == (100, 400)
