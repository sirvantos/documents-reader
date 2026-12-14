"""The warranty in months and the new date and amount fields in `values` (feature 024, T005;
research R-4, R-5; FR-002, FR-007).

`warranty_works_months` is a `number` whose unit is months: years count as twelve months, a
fractional or compound record counts only when the months come out whole, days and weeks do
not count. The unit is chosen by the field (`NUMBER_UNITS`); a field without an entry and a
call without a field keep the days of feature 023.
"""

from __future__ import annotations

import pytest

from docreader import catalog, values
from docreader.fields import Kind

WARRANTY = "warranty_works_months"


def f(name: str) -> catalog.CatalogField:
    return catalog.field(name)


# --- normalize: months ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("60 месяцев", "60"),
        ("60 (шестьдесят) месяцев", "60"),
        ("шестьдесят месяцев", "60"),
        ("шестьдесят (60) месяцев", "60"),
        ("шестидесяти месяцев", "60"),
        ("12 месяцев.", "12"),
        ("1 месяц", "1"),
        ("60", "60"),
        (" 60 ", "60"),
        ("5 лет", "60"),
        ("5 (пять) лет", "60"),
        ("пять лет", "60"),
        ("1 год", "12"),
        ("один год", "12"),
        ("2 года", "24"),
        ("2,5 года", "30"),
        ("1.5 года", "18"),
        ("2 года и 6 месяцев", "30"),
        ("два года и шесть месяцев", "30"),
        ("3 (три) года", "36"),
        ("Пять Лет", "60"),
        ("60 мес.", "60"),
        ("60 мес", "60"),
        ("60 (шестьдесят) мес.", "60"),
        ("2 года и 6 мес.", "30"),
        ("2 года, 6 месяцев", "30"),
    ],
)
def test_months_normalize(value: str, expected: str) -> None:
    assert values.normalize(Kind.NUMBER, value, field=WARRANTY) == expected
    assert values.normalize_field(f(WARRANTY), value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "2,3 года",
        "730 дней",
        "104 недели",
        "два с половиной года",
        "полтора года",
        "гарантийный срок",
        "в течение гарантийного срока",
        "с даты подписания акта",
        "2,5 месяца",
        "",
        # at most one years term followed by at most one months term (R-4)
        "1 год 1 год",
        "6 месяцев 2 года",
        "12 месяцев и 2 года",
        "1 месяц 2 месяца",
        "1 год и 2 года и 3 месяца",
        # a bracketed spelling must give the same number as the figures
        "5 (шесть) лет",
        "60 (пятьдесят) месяцев",
        "60 мест",
    ],
)
def test_months_not_normalized(value: str) -> None:
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к целому числу"):
        values.normalize(Kind.NUMBER, value, field=WARRANTY)
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к целому числу"):
        values.normalize_field(f(WARRANTY), value)


# --- the unit is chosen by the field --------------------------------------------------------


def test_number_units_has_the_warranty_and_not_the_days() -> None:
    assert WARRANTY in values.NUMBER_UNITS
    assert "payment_days" not in values.NUMBER_UNITS


@pytest.mark.parametrize(
    ("value", "expected"),
    [("5 (пять) лет", "5"), ("7 (семь) рабочих дней", "7"), ("семи рабочих дней", "7"), ("7", "7")],
)
def test_days_without_field_and_for_payment_days_unchanged(value: str, expected: str) -> None:
    assert values.normalize(Kind.NUMBER, value) == expected
    assert values.normalize(Kind.NUMBER, value, field=None) == expected
    assert values.normalize(Kind.NUMBER, value, field="payment_days") == expected
    assert values.normalize_field(f("payment_days"), value) == expected


def test_other_catalog_numbers_keep_days() -> None:
    # a catalog number field without an entry in NUMBER_UNITS: the days, as before
    assert values.normalize_field(f("warranty_equipment_months"), "5 лет") == "5"


def test_days_quote_without_field_does_not_confirm_months() -> None:
    assert values.find_in_quote(Kind.NUMBER, "60", "гарантия 60 месяцев") is None
    assert values.find_in_quote(Kind.NUMBER, "7", "оплата в течение 7 рабочих дней") is not None


# --- find_in_quote: months -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "quote", "written"),
    [
        ("60", "Гарантийный срок на результат работ составляет 60 месяцев.", "60 месяцев"),
        ("60", "гарантийный срок 60 (шестьдесят) месяцев с даты акта", "60 (шестьдесят) месяцев"),
        ("60", "гарантийный срок шестьдесят (60) месяцев", "шестьдесят (60) месяцев"),
        ("60", "гарантийный срок шестьдесят месяцев", "шестьдесят месяцев"),
        ("60", "Гарантия на результат работ — 5 (пять) лет", "5 (пять) лет"),
        ("60", "гарантия качества работ пять лет", "пять лет"),
        ("12", "гарантийный срок 1 год", "1 год"),
        ("24", "гарантийный срок — 2 года", "2 года"),
        ("30", "гарантийный срок 2,5 года", "2,5 года"),
        ("30", "гарантийный срок 2 года и 6 месяцев", "2 года и 6 месяцев"),
        ("30", "гарантийный срок два года и шесть месяцев", "два года и шесть месяцев"),
        (
            "60",
            "на оборудование 36 месяцев, на результат работ 60 месяцев",
            "60 месяцев",
        ),
        ("60", "гарантийный срок 60 мес. с даты акта", "60 мес."),
        ("60", "гарантийный срок шестьдесят мес.", "шестьдесят мес."),
        ("30", "гарантийный срок 2 года и 6 мес.", "2 года и 6 мес."),
        # after a comma each term is a record of its own too: works and equipment (FR-007)
        ("60", "гарантия на работы 5 лет, 36 месяцев на оборудование", "5 лет"),
        ("36", "гарантия на работы 5 лет, 36 месяцев на оборудование", "36 месяцев"),
        # ... and the pair is a record as a whole
        ("30", "гарантийный срок 2 года, 6 месяцев", "2 года, 6 месяцев"),
        ("30", "гарантийный срок два года, шесть месяцев", "два года, шесть месяцев"),
    ],
)
def test_months_found_in_quote(value: str, quote: str, written: str) -> None:
    span = values.find_in_quote(Kind.NUMBER, value, quote, field=WARRANTY)
    assert span is not None
    assert quote[span[0] : span[1]] == written


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("60", "гарантийный срок на оборудование 36 месяцев"),
        ("60", "гарантийный срок 60"),
        ("60", "гарантийный срок 60 дней"),
        ("60", "гарантия 60 (шестьдесят) календарных дней"),
        ("60", "гарантийный срок 160 месяцев"),
        ("60", "гарантийный срок 6 лет"),
        ("24", "гарантийный срок 2 года и 6 месяцев"),
        ("6", "гарантийный срок 2 года и 6 месяцев"),
        ("28", "гарантийный срок 2,3 года"),
        ("60", "гарантия действует до 31.12.2030"),
        ("12", "срок 1 (один) день"),
        ("60", "гарантийный срок 5 (шесть) лет"),
        ("60", "гарантийный срок 60 мест"),
    ],
)
def test_months_not_confirmed(value: str, quote: str) -> None:
    assert values.find_in_quote(Kind.NUMBER, value, quote, field=WARRANTY) is None


# --- dates of `work_end_date` (R-5, FR-002, FR-007) -----------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "по 31 декабря 2025 г.",
        "до 31.12.2025",
        "не позднее 31 декабря 2025 года",
        "31 декабря 2025 г.",
        "2025-12-31",
    ],
)
def test_work_end_date_normalizes(value: str) -> None:
    assert values.normalize(Kind.DATE, value) == "2025-12-31"
    assert values.normalize_field(f("work_end_date"), value) == "2025-12-31"


@pytest.mark.parametrize(
    "value",
    [
        "декабрь 2025 г.",
        "IV квартал 2025 г.",
        "до конца 2025 года",
        "«__» ______ 2025 г.",
        "\"__\" ______ 2025 г.",
    ],
)
def test_work_end_date_without_day_not_normalized(value: str) -> None:
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к дате"):
        values.normalize(Kind.DATE, value)
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к дате"):
        values.normalize_field(f("work_end_date"), value)


@pytest.mark.parametrize(
    "quote",
    [
        "Срок окончания работ: по 31 декабря 2025 г.",
        "Работы выполняются до 31.12.2025",
        "Подрядчик завершает работы не позднее 31 декабря 2025 года.",
    ],
)
def test_work_end_date_found_in_quote(quote: str) -> None:
    span = values.find_in_quote(Kind.DATE, "2025-12-31", quote, field="work_end_date")
    assert span is not None and "2025" in quote[span[0] : span[1]]


@pytest.mark.parametrize(
    "quote",
    ["Срок окончания работ: декабрь 2025 г.", "IV квартал 2025 г.", "«__» ______ 2025 г."],
)
def test_work_end_date_not_in_quote_without_day(quote: str) -> None:
    assert values.find_in_quote(Kind.DATE, "2025-12-31", quote, field="work_end_date") is None


# --- amount of `performance_security_amount` (R-5) ------------------------------------------


@pytest.mark.parametrize(
    "value",
    ["4 146 474 рубля 12 копеек", "4 146 474,12", "4 146 474,12 руб."],
)
def test_security_amount_normalizes(value: str) -> None:
    assert values.normalize(Kind.AMOUNT, value) == "4146474.12"
    assert values.normalize_field(f("performance_security_amount"), value) == "4146474.12"


def test_security_amount_found_in_quote() -> None:
    quote = "Размер обеспечения исполнения договора составляет 4 146 474 рубля 12 копеек."
    span = values.find_in_quote(
        Kind.AMOUNT, "4146474.12", quote, field="performance_security_amount"
    )
    assert span is not None
    assert quote[span[0] : span[1]] == "4 146 474 рубля 12 копеек"


def test_security_percent_alone_is_not_an_amount() -> None:
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к сумме"):
        values.normalize(Kind.AMOUNT, "5% от цены договора")
