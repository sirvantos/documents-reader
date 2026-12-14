"""The price section the group request reads (feature 16, T014; research R-2).

The section is chosen from the parse records (`clause`, feature 04): the first record of kind
`section` whose title has the root «цен», «стоимост» or «расчёт»; its text runs from its start
to the start of the next `section` or `tail` record (else to the end of the shown part).
No section, or one shorter than `MIN_PRICE_SECTION_CHARS`, means the whole shown text with
no second request. Written by the main session; fixed for the implementer.
"""

from __future__ import annotations

import pytest

from docreader import extraction
from docreader.extraction import MIN_PRICE_SECTION_CHARS, SectionHead, price_section


def heads(*rows: tuple[str, int, str | None]) -> list[SectionHead]:
    return [SectionHead(kind, start, title) for kind, start, title in rows]


def test_threshold_is_fixed() -> None:
    # research R-2: revisited after the analyst's measurement Б4
    assert MIN_PRICE_SECTION_CHARS == 50


def test_first_price_section_to_the_next_section() -> None:
    records = heads(
        ("preamble", 0, None),
        ("section", 100, "Предмет договора"),
        ("clause", 120, None),
        ("section", 300, "Цена Договора"),
        ("clause", 320, None),
        ("section", 700, "Порядок расчётов"),
        ("section", 900, "Срок действия"),
    )
    assert price_section(records, shown_end=1500) == (300, 700)


@pytest.mark.parametrize(
    "title",
    ["Цена договора", "ЦЕНА ДОГОВОРА", "Стоимость работ", "Порядок расчётов", "Расчеты сторон",
     "Ценообразование"],
)
def test_title_roots(title: str) -> None:
    records = heads(("section", 0, "Предмет"), ("section", 200, title), ("section", 600, "Сроки"))
    assert price_section(records, shown_end=1000) == (200, 600)


@pytest.mark.parametrize("title", ["Предмет договора", "Оценка качества", None, "Сроки"])
def test_other_titles_are_not_the_price(title: str | None) -> None:
    records = heads(("section", 0, "Предмет"), ("section", 200, title), ("section", 600, "Сроки"))
    assert price_section(records, shown_end=1000) is None


def test_a_clause_with_the_word_is_not_a_section() -> None:
    records = heads(("section", 0, "Предмет"), ("clause", 50, "Цена"), ("section", 600, "Сроки"))
    assert price_section(records, shown_end=1000) is None


def test_ends_at_the_tail() -> None:
    records = heads(("section", 0, "Предмет"), ("section", 200, "Цена"), ("tail", 600, None))
    assert price_section(records, shown_end=1000) == (200, 600)


def test_last_section_runs_to_the_end_of_the_shown_part() -> None:
    records = heads(("section", 0, "Предмет"), ("section", 200, "Цена"))
    assert price_section(records, shown_end=900) == (200, 900)


def test_section_is_cut_at_the_shown_part() -> None:
    records = heads(("section", 200, "Цена"), ("section", 2000, "Сроки"))
    assert price_section(records, shown_end=900) == (200, 900)


def test_short_section_gives_none() -> None:
    start = 200
    short = heads(("section", start, "Цена"), ("section", start + 49, "Сроки"))
    assert price_section(short, shown_end=1000) is None
    enough = heads(("section", start, "Цена"), ("section", start + 50, "Сроки"))
    assert price_section(enough, shown_end=1000) == (start, start + 50)


def test_no_records_gives_none() -> None:
    assert price_section([], shown_end=1000) is None


def test_records_need_not_be_sorted() -> None:
    records = heads(("section", 600, "Сроки"), ("section", 200, "Цена"), ("section", 0, "А"))
    assert price_section(records, shown_end=1000) == (200, 600)


def test_at_most_two_requests() -> None:
    assert extraction.MAX_GROUP_REQUESTS == 2


def test_backfill_query_names_the_current_fields() -> None:
    # feature 17: one query per group (`_GROUP_DUE`), the names passed as parameters
    from docreader.fields import PAYMENT_FIELDS, PROTOTYPE_FIELDS, TERMS_FIELDS, VAT_NAMES

    asked: list[tuple[str, tuple[object, ...]]] = []

    class Conn:
        def execute(self, query: str, params: tuple[object, ...]) -> list[tuple[str]]:
            asked.append((query, params))
            return []

    assert extraction.backfill_due(Conn()) == {}  # type: ignore[arg-type]
    assert {query for query, _ in asked} == {extraction._GROUP_DUE}
    assert "v.field = %s" in extraction._GROUP_DUE
    assert "g.field = ANY(%s)" in extraction._GROUP_DUE
    assert {params[1] for _, params in asked} == {PROTOTYPE_FIELDS[0].name}
    assert [params[4] for _, params in asked] == [
        list(VAT_NAMES), [spec.name for spec in PAYMENT_FIELDS],
        [spec.name for spec in TERMS_FIELDS],
    ]
