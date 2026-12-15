"""`verify.check_field` on the three fields of «Сроки и гарантия» (feature 024, T005; research R-4,
R-5; FR-002, FR-007).

The name of the field now reaches `normalize` too: «5 (пять) лет» of `warranty_works_months`
becomes `60`, while `payment_days` keeps its days.
"""

from __future__ import annotations

import pytest

from docreader import fields, verify
from docreader.fields import Result


class _Answer:
    def __init__(self, value: str, quote: str) -> None:
        self.found = True
        self.value = value
        self.quote = quote
        self.clause = None


def _index(text: str) -> verify.TextIndex:
    return verify.TextIndex(
        text=text,
        shown_end=len(text),
        clauses=[verify.ClauseRange("9.1", "clause", 0, len(text))],
        spans=[(0, len(text), 1, 1)],
        text_sha256="0" * 64,
    )


def _check(name: str, value: str, quote: str) -> verify.FieldResult:
    return verify.check_field(fields.spec(name), _Answer(value, quote), _index(quote))


# --- warranty in months --------------------------------------------------------------------


def test_years_of_warranty_become_months() -> None:
    quote = "Гарантийный срок на результат работ составляет 5 (пять) лет"
    result = _check("warranty_works_months", "5 (пять) лет", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "60"
    assert result.value_text == "5 (пять) лет"
    assert result.clause_key == "9.1"


def test_bare_number_of_warranty_confirmed_by_months_in_quote() -> None:
    quote = "Гарантийный срок на результат работ — 60 (шестьдесят) месяцев"
    result = _check("warranty_works_months", "60", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "60"
    assert result.value_text == "60 (шестьдесят) месяцев"


def test_compound_warranty() -> None:
    quote = "Гарантийный срок составляет 2 года и 6 месяцев"
    result = _check("warranty_works_months", "2 года и 6 месяцев", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "30"


def test_equipment_months_do_not_confirm_works_warranty() -> None:
    quote = "Гарантийный срок на оборудование составляет 36 месяцев"
    result = _check("warranty_works_months", "60", quote)
    assert result.result is Result.REJECTED
    assert result.reason == verify.VALUE_NOT_CONFIRMED
    assert result.proposed_value == "60"


def test_warranty_in_abbreviated_months() -> None:
    quote = "Гарантийный срок на результат работ — 60 мес."
    result = _check("warranty_works_months", "60 мес.", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "60"
    assert result.value_text == "60 мес."


def test_works_warranty_confirmed_next_to_equipment_after_comma() -> None:
    quote = "Гарантийный срок на работы 5 лет, 36 месяцев на оборудование"
    result = _check("warranty_works_months", "60", quote)
    assert result.result is Result.FOUND
    assert result.value_text == "5 лет"


@pytest.mark.parametrize(
    "quote",
    [
        "Гарантийный срок составляет 2 года, 6 месяцев",
        "Гарантийный срок составляет 2 года и 6 месяцев",
    ],
)
def test_compound_warranty_confirmed_by_its_own_quote(quote: str) -> None:
    result = _check("warranty_works_months", "2 года, 6 месяцев", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "30"


def test_mismatched_bracket_spelling_rejected() -> None:
    quote = "Гарантийный срок составляет 5 (шесть) лет"
    result = _check("warranty_works_months", "5 (шесть) лет", quote)
    assert result.result is Result.REJECTED
    assert result.reason == "значение не приводится к целому числу"


def test_days_of_warranty_rejected() -> None:
    quote = "Гарантийный срок составляет 730 дней"
    result = _check("warranty_works_months", "730 дней", quote)
    assert result.result is Result.REJECTED
    assert result.reason == "значение не приводится к целому числу"


def test_fractional_years_without_whole_months_rejected() -> None:
    quote = "Гарантийный срок составляет 2,3 года"
    result = _check("warranty_works_months", "2,3 года", quote)
    assert result.result is Result.REJECTED
    assert result.reason == "значение не приводится к целому числу"


def test_payment_days_unchanged() -> None:
    quote = "Оплата производится в течение 7 (семи) рабочих дней"
    result = _check("payment_days", "7 (семи) рабочих дней", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "7"
    years = _check("payment_days", "5 лет", "оплата в течение 5 лет")
    assert years.result is Result.REJECTED
    assert years.reason == verify.VALUE_NOT_CONFIRMED


# --- work end date and performance security -----------------------------------------------


def test_work_end_date_found() -> None:
    quote = "Подрядчик выполняет работы не позднее 31 декабря 2025 года."
    result = _check("work_end_date", "31 декабря 2025 года", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "2025-12-31"


def test_work_end_date_without_day_rejected() -> None:
    quote = "Срок окончания работ — IV квартал 2025 г."
    result = _check("work_end_date", "IV квартал 2025 г.", quote)
    assert result.result is Result.REJECTED
    assert result.reason == "значение не приводится к дате"


def test_work_end_date_blank_day_rejected() -> None:
    quote = "Срок окончания работ: «__» ______ 2025 г."
    result = _check("work_end_date", "«__» ______ 2025 г.", quote)
    assert result.result is Result.REJECTED
    assert result.reason == "значение не приводится к дате"


def test_work_end_date_not_in_quote_rejected() -> None:
    quote = "Срок окончания работ: декабрь 2025 г."
    result = _check("work_end_date", "2025-12-31", quote)
    assert result.result is Result.REJECTED
    assert result.reason == verify.VALUE_NOT_CONFIRMED


def test_security_amount_found() -> None:
    quote = "Размер обеспечения исполнения договора — 4 146 474 рубля 12 копеек."
    result = _check("performance_security_amount", "4 146 474 рубля 12 копеек", quote)
    assert result.result is Result.FOUND
    assert result.value_normalized == "4146474.12"
    assert result.value_text == "4 146 474 рубля 12 копеек"
