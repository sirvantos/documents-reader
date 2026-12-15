"""The list of field groups extracted by separate requests (feature 17, T007; research R-1).

`ExtractionGroup(key, title, fields, prompt, section_title)` is data only: the request to the
model stays in `extraction`. `GROUPS = (VAT, PAYMENT)` in the order of the requests.
"""

from __future__ import annotations

import pytest

from docreader import (
    extraction_groups,
    extraction_payment_prompt,
    extraction_terms_prompt,
    extraction_vat_prompt,
)
from docreader.extraction import SectionHead, group_section, price_section
from docreader.extraction_groups import GROUPS, PAYMENT, VAT, ExtractionGroup
from docreader.extraction_payment_prompt import PaymentAnswer
from docreader.extraction_terms_prompt import TermsAnswer
from docreader.extraction_vat_prompt import VatAnswer
from docreader.fields import (
    EXTRACTED_NAMES,
    GROUP_NAMES,
    PAYMENT_FIELDS,
    TERMS_FIELDS,
    VAT_FIELDS,
)


def test_groups_order_is_vat_payment_then_terms() -> None:
    assert extraction_groups.GROUPS == (VAT, PAYMENT, extraction_groups.TERMS)
    assert [group.key for group in extraction_groups.GROUPS] == ["vat", "payment", "terms"]


def test_vat_group() -> None:
    assert VAT.key == "vat"
    assert VAT.title == "НДС и валюта"
    assert VAT.fields == VAT_FIELDS
    assert VAT.prompt is extraction_vat_prompt
    assert VAT.prompt.PROMPT_VERSION == "16.1"


def test_payment_group() -> None:
    assert PAYMENT.key == "payment"
    assert PAYMENT.title == "Оплата"
    assert PAYMENT.fields == PAYMENT_FIELDS
    assert PAYMENT.prompt is extraction_payment_prompt
    assert PAYMENT.prompt.PROMPT_VERSION == "17.1"


def test_answer_schema_of_each_group() -> None:
    assert VAT.answer is VatAnswer
    assert PAYMENT.answer is PaymentAnswer
    for group in GROUPS:
        assert tuple(group.answer.model_fields) == tuple(f.name for f in group.fields)


def test_group_is_frozen_data() -> None:
    with pytest.raises(AttributeError):
        VAT.key = "other"  # type: ignore[misc]  # frozen dataclass: assignment must fail
    assert not hasattr(ExtractionGroup, "ask")


def test_keys_and_titles_are_unique() -> None:
    assert len({group.key for group in GROUPS}) == len(GROUPS)
    assert len({group.title for group in GROUPS}) == len(GROUPS)


def test_group_field_names_do_not_overlap_and_are_extracted() -> None:
    names = [field.name for group in GROUPS for field in group.fields]
    assert len(names) == len(set(names))
    assert set(names) <= set(EXTRACTED_NAMES)
    assert tuple(names) == GROUP_NAMES


@pytest.mark.parametrize(
    "title",
    [
        "Цена договора",
        "Стоимость работ",
        "Порядок расчетов",
        "ПОРЯДОК РАСЧЁТОВ",
        "Цена договора и порядок расчётов",
    ],
)
def test_vat_section_title_matches_price_headings(title: str) -> None:
    assert VAT.section_title.search(title)


@pytest.mark.parametrize(
    "title",
    [
        "Порядок оплаты",
        "Платежи",
        "Платёжные условия",
        "Порядок расчетов",
        "ПОРЯДОК РАСЧЁТОВ",
        "Цена договора и порядок расчётов",
    ],
)
def test_payment_section_title_matches_payment_headings(title: str) -> None:
    assert PAYMENT.section_title.search(title)


@pytest.mark.parametrize("title", ["Предмет договора", "Сроки выполнения работ", "Неоплатный"])
def test_payment_section_title_skips_other_headings(title: str) -> None:
    assert not PAYMENT.section_title.search(title)


def test_vat_section_title_matches_price_section() -> None:
    """The VAT group picks the same section `price_section` (feature 16) picks."""
    heads = [
        SectionHead("section", 0, "Предмет договора"),
        SectionHead("section", 100, "Порядок оплаты"),
        SectionHead("section", 300, "Стоимость работ"),
        SectionHead("section", 600, "Ответственность сторон"),
    ]
    assert group_section(heads, 900, VAT.section_title) == price_section(heads, 900) == (300, 600)
    assert group_section(heads, 900, PAYMENT.section_title) == (100, 300)


def test_terms_group() -> None:
    terms = extraction_groups.TERMS
    assert terms.key == "terms"
    assert terms.title == "Сроки и гарантия"
    assert terms.prompt_label == "сроков и гарантии"
    assert terms.fields == TERMS_FIELDS
    assert terms.prompt is extraction_terms_prompt
    assert terms.answer is TermsAnswer
    assert terms.max_sections is None


@pytest.mark.parametrize(
    "title",
    [
        "Сроки выполнения Работ",
        "Срок действия Договора",
        "Гарантии",
        "Гарантийные обязательства",
        "Обеспечение исполнения Договора",
        "СРОКИ ВЫПОЛНЕНИЯ РАБОТ",
    ],
)
def test_terms_section_title_matches_terms_headings(title: str) -> None:
    assert extraction_groups.TERMS.section_title.search(title)


@pytest.mark.parametrize(
    "title", ["Предмет договора", "Цена Договора", "Просрочка исполнения", "Неустойка"]
)
def test_terms_section_title_skips_other_headings(title: str) -> None:
    assert not extraction_groups.TERMS.section_title.search(title)
