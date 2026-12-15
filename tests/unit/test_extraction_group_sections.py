"""Several sections for the first request of a field group (feature 18, T007; research R-2).

`group_sections(heads, shown_end, pattern, limit)` returns `[start, end)` of the matching
sections in text order: the first `limit` matches by heading (None = all), then those shorter than
`MIN_PRICE_SECTION_CHARS` are dropped. `group_section` and `price_section` stay wrappers over
`limit=1`; `ExtractionGroup.max_sections` is 1 for VAT and PAYMENT.
"""

from __future__ import annotations

import dataclasses
import re

import pytest

from docreader import extraction, extraction_groups, llm, verify
from docreader.config import ExtractionSettings
from docreader.extraction import (
    MAX_GROUP_REQUESTS,
    MIN_PRICE_SECTION_CHARS,
    SectionHead,
    group_section,
    group_sections,
    price_section,
)
from tests.fakes.llm import ScriptedModel

TITLE = re.compile(r"(?<![а-яё])(?:срок|гарант)", re.IGNORECASE)


def heads(*rows: tuple[str, int, str | None]) -> list[SectionHead]:
    return [SectionHead(kind, start, title) for kind, start, title in rows]


def test_all_matching_sections_in_text_order() -> None:
    records = heads(
        ("section", 700, "Гарантии"),
        ("section", 100, "Предмет"),
        ("section", 300, "Сроки выполнения"),
        ("section", 1000, "Прочее"),
    )
    assert group_sections(records, 1500, TITLE, None) == [(300, 700), (700, 1000)]


def test_limit_takes_first_matches_by_heading() -> None:
    records = heads(
        ("section", 100, "Сроки"),
        ("section", 300, "Гарантии"),
        ("section", 600, "Срок действия"),
        ("section", 900, "Прочее"),
    )
    assert group_sections(records, 1500, TITLE, 2) == [(100, 300), (300, 600)]


def test_limit_counts_before_dropping_short_sections() -> None:
    short_end = 100 + MIN_PRICE_SECTION_CHARS - 1
    records = heads(
        ("section", 100, "Сроки"),
        ("section", short_end, "Гарантии"),
        ("section", 900, "Прочее"),
    )
    assert group_sections(records, 1500, TITLE, 1) == []
    assert group_sections(records, 1500, TITLE, 2) == [(short_end, 900)]


def test_short_sections_are_dropped_with_no_limit() -> None:
    short_end = 100 + MIN_PRICE_SECTION_CHARS - 1
    records = heads(
        ("section", 100, "Сроки"),
        ("section", short_end, "Гарантии"),
        ("section", 900, "Прочее"),
    )
    assert group_sections(records, 1500, TITLE, None) == [(short_end, 900)]


def test_section_of_exactly_the_minimum_is_kept() -> None:
    end = 100 + MIN_PRICE_SECTION_CHARS
    records = heads(("section", 100, "Сроки"), ("section", end, "Прочее"))
    assert group_sections(records, 1500, TITLE, None) == [(100, end)]


def test_no_match_gives_empty_list() -> None:
    records = heads(("section", 100, "Предмет"), ("section", 500, "Цена"))
    assert group_sections(records, 1500, TITLE, None) == []
    assert group_sections([], 1500, TITLE, None) == []


def test_last_section_is_cut_at_shown_end_or_tail() -> None:
    assert group_sections(heads(("section", 100, "Сроки")), 900, TITLE, None) == [(100, 900)]
    records = heads(("section", 100, "Сроки"), ("tail", 600, None))
    assert group_sections(records, 1500, TITLE, None) == [(100, 600)]


@pytest.mark.parametrize("kind", ["clause", "preamble", "subclause"])
def test_other_kinds_neither_match_nor_bound(kind: str) -> None:
    records = heads(("section", 100, "Сроки"), (kind, 200, "Гарантии"), ("section", 700, "Прочее"))
    assert group_sections(records, 1500, TITLE, None) == [(100, 700)]


def test_wrappers_are_limit_one() -> None:
    records = heads(
        ("section", 100, "Сроки"), ("section", 400, "Гарантии"), ("section", 800, "Прочее")
    )
    assert group_section(records, 1500, TITLE) == (100, 400)
    assert group_sections(records, 1500, TITLE, 1) == [(100, 400)]


def test_short_first_match_is_none_and_next_match_not_taken() -> None:
    records = heads(
        ("section", 100, "Сроки"),
        ("section", 100 + MIN_PRICE_SECTION_CHARS - 1, "Гарантии"),
        ("section", 900, "Прочее"),
    )
    assert group_section(records, 1500, TITLE) is None
    assert group_sections(records, 1500, TITLE, 1) == []


def test_price_section_is_wrapper_over_limit_one() -> None:
    records = heads(
        ("section", 100, "Цена"), ("section", 400, "Расчёты"), ("section", 800, "Прочее")
    )
    assert price_section(records, 1500) == (100, 400)


@pytest.mark.parametrize("group", [extraction_groups.VAT, extraction_groups.PAYMENT])
def test_vat_and_payment_have_max_sections_one(group: extraction_groups.ExtractionGroup) -> None:
    assert group.max_sections == 1


@pytest.mark.parametrize(
    ("group", "titles"),
    [
        (extraction_groups.VAT, ("Цена Договора", "Порядок расчётов")),
        (extraction_groups.PAYMENT, ("Оплата", "Платежи")),
    ],
)
def test_two_matching_sections_only_first_is_taken(
    group: extraction_groups.ExtractionGroup, titles: tuple[str, str]
) -> None:
    records = heads(
        ("section", 100, titles[0]), ("section", 400, titles[1]), ("section", 800, "Прочее")
    )
    assert group_sections(records, 1500, group.section_title, group.max_sections) == [(100, 400)]


def test_max_group_requests_is_unchanged() -> None:
    assert MAX_GROUP_REQUESTS == 2


def test_first_request_joins_two_sections_with_a_blank_line() -> None:
    # feature 18 (T007): a group allowing two sections sends both in one request, joined by "\n\n"
    first = "2. Цена Договора\n2.1. Цена составляет один миллион рублей, НДС 20 процентов."
    second = "3. Порядок расчётов\n3.1. Окончательный расчёт производится не позднее 25 числа."
    head = "ДОГОВОР ПОДРЯДА № П-02/2026\n"
    text = head + first + second + "\n"
    first_start = len(head)
    second_start = first_start + len(first)
    index = verify.TextIndex(text, len(text), [], [], "0" * 64)
    heads_ = [
        SectionHead("section", first_start, "2. Цена Договора"),
        SectionHead("section", second_start, "3. Порядок расчётов"),
    ]
    cfg = dataclasses.replace(ExtractionSettings(), max_retries=0)
    group = dataclasses.replace(extraction_groups.VAT, max_sections=2)
    model = ScriptedModel()  # every VAT request gets «nothing found»
    client = llm.load_client(cfg, model.transport)
    extraction._ask_group(group, client, cfg, index, heads_)
    request = model.vat_requests[0]
    assert first + "\n\n" + second in request["messages"][1]["content"]
    assert head not in request["messages"][1]["content"]
