"""Normalizing values of every catalog kind (feature 02, T006, research R-4).

`values.normalize_field` is the one normalization for the gold set, the review page,
the blind control and the comparison; the four kinds of feature 05 keep exactly the
behaviour of `values.normalize` (FR-011).
"""

from __future__ import annotations

import pytest

from docreader import catalog, values
from docreader.fields import Kind


def f(name: str) -> catalog.CatalogField:
    return catalog.field(name)


# --- requisites ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("customer_inn", "7708 503 727", "7708503727"),
        ("customer_inn", " 7708503727 ", "7708503727"),
        ("contractor_inn", "ИНН 6163218533", "6163218533"),
    ],
)
def test_requisite_keeps_digits(name: str, value: str, expected: str) -> None:
    assert values.normalize_field(f(name), value) == expected


def test_requisite_wrong_length() -> None:
    with pytest.raises(ValueError, match=r"значение не приводится к ИНН \(10 цифр\)"):
        values.normalize_field(f("customer_inn"), "770850372")


def test_requisite_letters() -> None:
    with pytest.raises(ValueError, match="ИНН"):
        values.normalize_field(f("customer_inn"), "77085O3727")


def test_requisite_lengths_of_other_kinds() -> None:
    kpp = next(x for x in catalog.CATALOG if x.requisite_length == 9)
    assert values.normalize_field(kpp, "997 650 001") == "997650001"
    with pytest.raises(ValueError, match=r"\(9 цифр\)"):
        values.normalize_field(kpp, "99765000")


# --- percent and number -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0,1%", "0.1"), ("20 %", "20"), ("20", "20"), ("2,50", "2.5"), ("0.1 %", "0.1")],
)
def test_percent(value: str, expected: str) -> None:
    assert values.normalize_field(f("vat_rate"), value) == expected


@pytest.mark.parametrize("value", ["две", "", "20%%", "1,2,3"])
def test_percent_errors(value: str) -> None:
    with pytest.raises(ValueError, match="значение не приводится к проценту"):
        values.normalize_field(f("vat_rate"), value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("60 (шестьдесят) месяцев", "60"), ("7", "7"), (" 30 дней", "30")],
)
def test_number(value: str, expected: str) -> None:
    assert values.normalize_field(f("payment_days"), value) == expected


@pytest.mark.parametrize("value", ["7,5", "семь", ""])
def test_number_errors(value: str) -> None:
    with pytest.raises(ValueError, match="значение не приводится к целому числу"):
        values.normalize_field(f("payment_days"), value)


# --- choice ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("contract_type", "смр", "СМР"),
        ("contract_type", " ПИР ", "ПИР"),
        ("price_type", "твердая", "твёрдая"),
        ("price_type", "ТВЁРДАЯ", "твёрдая"),
        ("currency", "rub", "RUB"),
    ],
)
def test_choice_returns_the_catalog_variant(name: str, value: str, expected: str) -> None:
    assert values.normalize_field(f(name), value) == expected


def test_choice_unknown_lists_variants() -> None:
    with pytest.raises(ValueError, match="значение не из вариантов: СМР, ПИР, иное"):
        values.normalize_field(f("contract_type"), "ремонт")


# --- the group «НДС и валюта» (feature 16, T009; research R-4, R-5) -----------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("20%", "20"),
        ("20 %", "20"),
        ("(20%)", "20"),
        ("двадцать процентов", "20"),
        ("Двадцать процентов", "20"),
        ("20 (двадцать) процентов", "20"),
        ("20 процентов", "20"),
        ("5,5%", "5.5"),
        ("0", "0"),
        ("0%", "0"),
        ("десять процентов", "10"),
        ("двадцать два процента", "22"),
        ("НДС не облагается", "0"),
    ],
)
def test_percent_kind_normalizes(value: str, expected: str) -> None:
    assert values.normalize(Kind.PERCENT, value) == expected
    assert values.normalize_field(f("vat_rate"), value) == expected


@pytest.mark.parametrize("value", ["две", "", "двадцать", "ставка процентов", "много %"])
def test_percent_kind_errors(value: str) -> None:
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к проценту"):
        values.normalize(Kind.PERCENT, value)


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("20", "НДС 20% — 200 000,00 рублей"),
        ("20", "НДС 20 % — 200 000,00 рублей"),
        ("20", "цена с НДС (20%) составляет 1 200 000,00 рублей"),
        ("20", "НДС по ставке двадцать процентов"),
        ("20", "НДС по ставке 20 (двадцать) процентов"),
        ("5.5", "ставка 5,5% годовых"),
        ("0", "НДС 0%"),
        ("0", "Работы НДС не облагается на основании ст. 346.11 НК РФ"),
        ("0", "Подрядчик не облагается НДС"),
        ("0", "Подрядчик освобождён от НДС"),
        ("0", "Подрядчик освобожден от уплаты НДС"),
        ("0", "Подрядчик не является плательщиком НДС"),
        ("0", "Подрядчик применяет упрощённую систему налогообложения"),
    ],
)
def test_percent_found_in_quote(value: str, quote: str) -> None:
    span = values.find_in_quote(Kind.PERCENT, value, quote)
    assert span is not None
    assert quote[span[0] : span[1]].strip()


def test_percent_span_is_the_number_with_its_sign() -> None:
    quote = "цена с НДС (20%) составляет"
    span = values.find_in_quote(Kind.PERCENT, "20", quote)
    assert span is not None and quote[span[0] : span[1]] == "20%"


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("20", "НДС 10% — 100 000,00 рублей"),
        ("20", "цена 1 200 000,00 рублей"),  # a number without «%» is not a rate
        ("2", "НДС 20%"),
        ("20", "НДС 120%"),
        ("10", "НДС 20% от 10 рублей"),
        ("0", "НДС 20%"),  # no exemption phrase, no «0 %»
        ("20", "НДС не облагается"),
        ("0", "сумма включает НДС"),
    ],
)
def test_percent_not_in_quote(value: str, quote: str) -> None:
    assert values.find_in_quote(Kind.PERCENT, value, quote) is None


def test_no_vat_phrases_are_one_constant() -> None:
    assert values.NO_VAT.search("НДС не облагается")
    assert values.NO_VAT.search("не является плательщиком НДС")
    assert not values.NO_VAT.search("цена без НДС составляет")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("НДС 20% — 200 000 рублей", ["20"]),
        ("всего с НДС (20%) 1 200 000 рублей", ["20"]),
        ("НДС по ставке 10 % и НДС 20%", ["10", "20"]),
        ("НДС 5,5%", ["5.5"]),
        ("неустойка 0,1% в день, оплата 30%", []),
        ("НДС не облагается", []),
    ],
)
def test_vat_rates_in_text(text: str, expected: list[str]) -> None:
    assert values.vat_rates_in(text) == expected


CURRENCY = ("RUB", "иное")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("RUB", "RUB"), ("rub", "RUB"), (" RUB ", "RUB"), ("иное", "иное"), ("Иное", "иное")],
)
def test_choice_kind_normalizes(value: str, expected: str) -> None:
    assert values.normalize(Kind.CHOICE, value, CURRENCY) == expected
    assert values.normalize_field(f("currency"), value) == expected


@pytest.mark.parametrize("value", ["USD", "рубли", "доллары", ""])
def test_choice_kind_outside_variants(value: str) -> None:
    with pytest.raises(values.ValueNotNormalized, match="значение не из вариантов"):
        values.normalize(Kind.CHOICE, value, CURRENCY)


@pytest.mark.parametrize(
    "quote",
    [
        "1 200 000,00 (один миллион двести тысяч) рублей 00 копеек",
        "цена 1 200 000 руб.",
        "цена 1 200 000 ₽",
        "цена 1 200 000 RUB",
        "цена 1 200 000 rub",
        "Цена в Рублях РФ",
    ],
)
def test_rub_found_in_quote(quote: str) -> None:
    span = values.find_in_quote(Kind.CHOICE, "RUB", quote)
    assert span is not None and quote[span[0] : span[1]]


@pytest.mark.parametrize(
    "quote",
    [
        "цена 10 000 долларов США",
        "цена 10 000 (десять тысяч) евро",
        "цена 10 000 юаней",
        "цена 10 000 USD",
        "цена 10 000 eur",
        "цена 10 000 CNY",
        "цена $10 000",
        "цена 10 000 €",
        "цена 10 000 ¥",
    ],
)
def test_other_currency_found_in_quote(quote: str) -> None:
    span = values.find_in_quote(Kind.CHOICE, "иное", quote)
    assert span is not None and quote[span[0] : span[1]]


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("RUB", "цена договора составляет 1 200 000,00"),
        ("иное", "цена договора составляет 1 200 000,00"),
        ("RUB", "цена 10 000 долларов США"),
        ("иное", "цена 1 200 000 рублей"),
        ("иное", "Европейский банк"),  # «евро» only as a word
        ("RUB", "трубопровод"),  # «руб» inside another word
    ],
)
def test_currency_mark_missing(value: str, quote: str) -> None:
    assert values.find_in_quote(Kind.CHOICE, value, quote) is None


# --- free text, list, records -------------------------------------------------------------


@pytest.mark.parametrize("name", ["payment_terms", "appendices", "price_by_year"])
def test_manual_kinds_are_kept(name: str) -> None:
    assert values.normalize_field(f(name), "  как есть  ") == "как есть"


# --- the four kinds of feature 05 are unchanged --------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind", "value"),
    [
        ("contract_number", Kind.IDENTIFIER, "№ ДП-17/2026"),
        ("customer_name_short", Kind.NAME, "ООО «Альфа»"),
        ("amount_without_vat", Kind.AMOUNT, "1 200 000 рублей 00 копеек"),
        ("amount_with_vat", Kind.AMOUNT, "1440000,00"),
        ("contract_end_date", Kind.DATE, "25 марта 2027 г."),
        ("contract_end_date", Kind.DATE, "25.03.2027"),
        ("signing_date", Kind.DATE, "2026-01-15"),
    ],
)
def test_extraction_kinds_equal_normalize(name: str, kind: Kind, value: str) -> None:
    assert values.normalize_field(f(name), value) == values.normalize(kind, value)


def test_extraction_kind_errors_keep_their_message() -> None:
    with pytest.raises(ValueError, match="значение не приводится к дате"):
        values.normalize_field(f("contract_end_date"), "скоро")
    with pytest.raises(ValueError, match="значение не приводится к сумме"):
        values.normalize_field(f("amount_with_vat"), "много")


def test_gold_amount_written_without_currency_word() -> None:
    # the analyst writes «1 000 000,00» or «1000000» in the template
    assert values.normalize_field(f("amount_with_vat"), "1 000 000,00") == "1000000.00"
    assert values.normalize_field(f("amount_with_vat"), "1000000") == "1000000.00"


# --- same_value ---------------------------------------------------------------------------


def test_same_value_names_ignore_case() -> None:
    assert values.same_value(f("customer_name_short"), 'ООО "Альфа"', 'ооо "альфа"')
    assert not values.same_value(f("customer_name_short"), 'ООО "Альфа"', 'ООО "Бета"')


def test_same_value_other_kinds_by_equality() -> None:
    assert values.same_value(f("amount_with_vat"), "1000.00", "1000.00")
    assert not values.same_value(f("amount_with_vat"), "1000.00", "1000.01")
    assert not values.same_value(f("contract_number"), "А-1", "а-1")
