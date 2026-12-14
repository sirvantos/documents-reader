"""The kind `number` and the payment fields in `values` (feature 023, T006; research R-3, R-4, R-5).

Number of days: figures or number words; a quote confirms it only with a word about days after
it. Choice marks: two currencies and two kinds of days in one table. Percent `0` of the advance
and of the retention is confirmed by its own phrases, not by the VAT ones.
"""

from __future__ import annotations

import pytest

from docreader import catalog, fields, values, verify
from docreader.fields import Kind


def f(name: str) -> catalog.CatalogField:
    return catalog.field(name)


# --- (а) normalize(Kind.NUMBER) -------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("7", "7"),
        (" 30 ", "30"),
        ("7 (семь) рабочих дней", "7"),
        ("30 дней", "30"),
        ("семи рабочих дней", "7"),
        ("пяти календарных дней", "5"),
        ("десяти рабочих дней", "10"),
        ("двадцати дней", "20"),
        ("тридцати календарных дней", "30"),
    ],
)
def test_number_kind_normalizes(value: str, expected: str) -> None:
    assert values.normalize(Kind.NUMBER, value) == expected
    assert values.normalize_field(f("payment_days"), value) == expected


@pytest.mark.parametrize("value", ["скоро", "", "7,5", "срок оплаты", "в течение месяца"])
def test_number_kind_errors_are_value_not_normalized(value: str) -> None:
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к целому числу"):
        values.normalize(Kind.NUMBER, value)


def test_value_not_normalized_for_number_has_a_message() -> None:
    exc = values.ValueNotNormalized(Kind.NUMBER)
    assert str(exc) == "значение не приводится к целому числу"
    assert exc.kind is Kind.NUMBER


def test_normalize_field_number_error_is_value_not_normalized() -> None:
    # the branch `number` of normalize_field goes through normalize: the typed error
    with pytest.raises(values.ValueNotNormalized, match="значение не приводится к целому числу"):
        values.normalize_field(f("payment_days"), "скоро")


# --- (б) find_in_quote(Kind.NUMBER) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("7", "оплата в течение 7 рабочих дней"),
        ("7", "оплата в течение 7 (семи) рабочих дней"),
        ("7", "оплата в течение семи (7) рабочих дней"),
        ("7", "оплата в течение семи рабочих дней"),
        ("7", "оплата в течение 7 (семь) календарных дней"),
        ("30", "срок оплаты 30 дней"),
        ("5", "оплата в течение 5 суток"),
        ("10", "оплата в течение десяти календарных дней"),
        ("10", "в течение 10 дней со дня подписания акта"),
    ],
)
def test_number_found_in_quote(value: str, quote: str) -> None:
    span = values.find_in_quote(Kind.NUMBER, value, quote)
    assert span is not None
    assert quote[span[0] : span[1]].strip()


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("25", "оплата производится до 25 числа месяца"),
        ("25", "оплата 25 числа каждого месяца"),
        ("7", "оплата в течение 17 рабочих дней"),
        ("7", "оплата в течение 5 рабочих дней"),
        ("7", "оплата в течение пяти рабочих дней"),
        ("7", "оплата 7 числа"),
        ("30", "аванс 30% от цены"),
        ("7", "оплата в течение срока"),
    ],
)
def test_number_not_confirmed_without_days_word(value: str, quote: str) -> None:
    assert values.find_in_quote(Kind.NUMBER, value, quote) is None


# One adjective in «-ых»/«-их» may stand between the count and the word about days
# («5 (пяти) банковских дней»).


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("5", "в течение 5 (пяти) банковских дней"),
        ("5", "в течение пяти (5) банковских дней"),
        ("5", "в течение 5 банковских дней"),
        ("7", "в течение 7 (семи) рабочих дней"),
        ("7", "в течение семи (7) календарных дней"),
        ("10", "в течение 10 дней"),
    ],
)
def test_number_found_with_one_extra_adjective(value: str, quote: str) -> None:
    span = values.find_in_quote(Kind.NUMBER, value, quote)
    assert span is not None
    assert quote[span[0] : span[1]].strip()


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("5", "в течение 5 банковских счетов"),
        ("5", "в течение 5 очень банковских дней"),
        ("5", "в течение пяти (5) очень банковских дней"),
        ("10", "в течение 10 последних дней"),
        ("5", "в течение 5 следующих дней"),
        ("3", "в течение 3 первых дней"),
    ],
)
def test_number_not_confirmed_with_wrong_extra_words(value: str, quote: str) -> None:
    assert values.find_in_quote(Kind.NUMBER, value, quote) is None


def test_number_confirmed_with_operational_days() -> None:
    quote = "в течение 5 операционных дней"
    span = values.find_in_quote(Kind.NUMBER, "5", quote)
    assert span is not None


def test_number_span_for_plain_working_days_is_count_and_word() -> None:
    quote = "в течение 5 рабочих дней"
    span = values.find_in_quote(Kind.NUMBER, "5", quote)
    assert span is not None
    assert quote[span[0] : span[1]] == "5 рабочих"


# --- (в) CHOICE_MARKS -----------------------------------------------------------------------


def test_choice_marks_hold_currencies_and_day_kinds() -> None:
    assert set(values.CHOICE_MARKS) == {"RUB", "иное", "рабочих", "календарных"}
    assert not hasattr(values, "CURRENCY_MARKS")


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("рабочих", "в течение 7 рабочих дней"),
        ("рабочих", "в течение 7 (семи) Рабочих дней"),
        ("календарных", "в течение 7 календарных дней"),
        ("календарных", "в течение семи календарных дней"),
    ],
)
def test_day_kind_found_in_quote(value: str, quote: str) -> None:
    span = values.find_in_quote(Kind.CHOICE, value, quote)
    assert span is not None and quote[span[0] : span[1]]


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("рабочих", "в течение 7 календарных дней"),
        ("календарных", "в течение 7 рабочих дней"),
        ("рабочих", "в течение 7 дней"),
        ("календарных", "в течение 7 банковских дней"),
        ("банковских", "в течение 7 банковских дней"),  # not a variant: no mark
    ],
)
def test_day_kind_mark_missing(value: str, quote: str) -> None:
    assert values.find_in_quote(Kind.CHOICE, value, quote) is None


@pytest.mark.parametrize("value", ["банковских", "рабочие", ""])
def test_day_kind_outside_variants(value: str) -> None:
    variants = f("payment_day_kind").choices
    with pytest.raises(values.ValueNotNormalized, match="значение не из вариантов"):
        values.normalize(Kind.CHOICE, value, variants)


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
        clauses=[verify.ClauseRange("1", "clause", 0, len(text))],
        spans=[(0, len(text), 1, 1)],
        text_sha256="0" * 64,
    )


def _check(name: str, value: str, quote: str) -> verify.FieldResult:
    return verify.check_field(fields.spec(name), _Answer(value, quote), _index(quote))


def test_missing_day_kind_mark_reason_is_about_days() -> None:
    result = _check("payment_day_kind", "рабочих", "оплата в течение 7 дней")
    assert result.result.value == "rejected"
    assert result.reason == "в цитате нет слова о виде дней"


def test_missing_currency_mark_reason_is_unchanged() -> None:
    result = _check("currency", "RUB", "цена договора составляет 1 200 000,00")
    assert result.result.value == "rejected"
    assert result.reason == "в цитате нет признака валюты"


def test_day_kind_outside_variants_reason() -> None:
    result = _check("payment_day_kind", "банковских", "оплата в течение 7 банковских дней")
    assert result.result.value == "rejected"
    assert (result.reason or "").startswith("значение не из вариантов")


def test_day_kind_found_through_check_field() -> None:
    result = _check("payment_day_kind", "рабочих", "оплата в течение 7 рабочих дней")
    assert result.result.value == "found"
    assert result.value_normalized == "рабочих"


# --- (г) find_in_quote(..., field=None): percents and the zero of the advance ----------------


@pytest.mark.parametrize(
    "quote",
    [
        "аванс 30%",
        "аванс 30 %",
        "аванс тридцать процентов",
        "аванс 30 (тридцать) процентов",
        "аванс в размере 30 процентов от цены",
    ],
)
def test_percent_thirty_with_and_without_field(quote: str) -> None:
    assert values.find_in_quote(Kind.PERCENT, "30", quote) is not None
    assert values.find_in_quote(Kind.PERCENT, "30", quote, field=None) is not None
    assert values.find_in_quote(Kind.PERCENT, "30", quote, field="advance_share") is not None
    assert values.normalize(Kind.PERCENT, "30 (тридцать) процентов") == "30"


@pytest.mark.parametrize(
    "quote",
    [
        "Аванс по договору не предусмотрен",
        "Аванс не выплачивается",
        "Аванс не производится",
        "Аванс по настоящему договору Заказчиком не выплачивается",
        "аванс отсутствует",
        "Оплата выполненных работ производится без аванса",
        "Расчёты производятся без авансирования",
    ],
)
def test_advance_zero_confirmed_by_its_phrases(quote: str) -> None:
    span = values.find_in_quote(Kind.PERCENT, "0", quote, field="advance_share")
    assert span is not None and quote[span[0] : span[1]].strip()


@pytest.mark.parametrize(
    "quote",
    [
        "Гарантийное удержание не предусмотрено",
        "Удержание не производится",
        "Гарантийное удержание отсутствует",
        "Оплата производится без удержания",
    ],
)
def test_retention_zero_confirmed_by_its_phrases(quote: str) -> None:
    span = values.find_in_quote(Kind.PERCENT, "0", quote, field="retention_share")
    assert span is not None and quote[span[0] : span[1]].strip()


@pytest.mark.parametrize(
    ("field", "quote"),
    [
        ("advance_share", "Работы НДС не облагается на основании ст. 346.11 НК РФ"),
        ("advance_share", "Подрядчик не является плательщиком НДС"),
        ("advance_share", "Гарантийное удержание не предусмотрено"),  # the other field's phrase
        ("retention_share", "Аванс не предусмотрен"),
        ("retention_share", "НДС не облагается"),
        ("advance_share", "Аванс выплачивается. Работы не предусмотрены."),  # two sentences
        ("advance_share", "Оплата производится в течение 7 рабочих дней"),
        ("retention_share", "Удержание производится"),
        ("advance_share", "Аванс 30% от цены"),
        ("retention_share", "Оплата в течение 7 дней"),
    ],
)
def test_zero_rejected_without_its_own_phrase(field: str, quote: str) -> None:
    assert values.find_in_quote(Kind.PERCENT, "0", quote, field=field) is None


def test_zero_without_field_keeps_the_no_vat_behaviour() -> None:
    quote = "Работы НДС не облагается на основании ст. 346.11 НК РФ"
    assert values.find_in_quote(Kind.PERCENT, "0", quote) is not None
    assert values.find_in_quote(Kind.PERCENT, "0", quote, field=None) is not None
    assert values.find_in_quote(Kind.PERCENT, "0", quote, field="vat_rate") is not None
    assert values.find_in_quote(Kind.PERCENT, "0", "Аванс не предусмотрен") is None


def test_zero_marks_cover_both_fields() -> None:
    assert set(values.ZERO_MARKS) >= {"advance_share", "retention_share"}
    assert values.ZERO_MARKS["advance_share"].search("аванс не предусмотрен")
    assert not values.ZERO_MARKS["advance_share"].search("удержание не предусмотрено")
    assert values.ZERO_MARKS["retention_share"].search("удержание не предусмотрено")
    assert not values.ZERO_MARKS["retention_share"].search("НДС не облагается")
