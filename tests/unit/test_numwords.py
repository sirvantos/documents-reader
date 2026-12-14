"""Russian cardinal numbers in words → integer, for the amount-in-words rule (feature 06, T004).

`numwords.words_to_int(text) -> int | None` reads units, tens, hundreds and the scales
«тысяча», «миллион», «миллиард» in any of their forms; reading stops at the rouble or the
kopeck word (what follows spells the kopecks); an unknown word gives None (research R-3).
`numwords.words_of_amount(value_text, after)` — the bracketed words that spell the amount:
inside the value text, or a bracket that opens right after it.
"""

from __future__ import annotations

import pytest

from docreader.numwords import words_of_amount, words_to_int


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("один миллион двести тысяч", 1_200_000),
        ("Четыре миллиона семьсот две тысячи четыреста", 4_702_400),
        ("Девятьсот тысяч", 900_000),
        ("Сто сорок тысяч", 140_000),
        ("тысяча", 1_000),
        ("одна тысяча", 1_000),
        ("две тысячи", 2_000),
        ("двадцать один миллион", 21_000_000),
        ("девятьсот девяносто девять тысяч девятьсот девяносто девять", 999_999),
        ("Два миллиарда триста миллионов одиннадцать", 2_300_000_011),
        ("ноль", 0),
        ("Триста тысяч рублей 00 копеек", 300_000),
        ("Семьсот тысяч рублей двадцать копеек", 700_000),
        ("пятьсот руб. сорок коп.", 500),
    ],
)
def test_words_to_int(words: str, number: int) -> None:
    assert words_to_int(words) == number


@pytest.mark.parametrize("words", ["без учёта НДС", "пять тысяч штук", "", "   "])
def test_not_a_number(words: str) -> None:
    assert words_to_int(words) is None


def test_words_inside_the_value_text() -> None:
    assert words_of_amount("1 200 000 (один миллион двести тысяч) рублей", "") == (
        "один миллион двести тысяч"
    )


def test_words_right_after_the_value() -> None:
    assert words_of_amount("1 200 000", " (один миллион двести тысяч) рублей") == (
        "один миллион двести тысяч"
    )
    assert words_of_amount("1 200 000", " — (один миллион)") == "один миллион"


def test_no_words() -> None:
    assert words_of_amount("1 200 000 рублей", " без НДС") is None
    assert words_of_amount("1 200 000", " рублей, НДС (20%) — 240 000") is None
    assert words_of_amount("1 200 000", " рублей (один миллион)") is None  # not right after


# Feature 023, T005: genitive-case number words («в течение семи (7) рабочих дней»).
@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("одного", 1),
        ("одной", 1),
        ("двух", 2),
        ("трёх", 3),
        ("трех", 3),
        ("четырёх", 4),
        ("пяти", 5),
        ("шести", 6),
        ("семи", 7),
        ("восьми", 8),
        ("девяти", 9),
        ("десяти", 10),
    ],
)
def test_genitive_units(words: str, number: int) -> None:
    assert words_to_int(words) == number


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("одиннадцати", 11),
        ("двенадцати", 12),
        ("тринадцати", 13),
        ("четырнадцати", 14),
        ("пятнадцати", 15),
        ("шестнадцати", 16),
        ("семнадцати", 17),
        ("восемнадцати", 18),
        ("девятнадцати", 19),
    ],
)
def test_genitive_teens(words: str, number: int) -> None:
    assert words_to_int(words) == number


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("двадцати", 20),
        ("тридцати", 30),
        ("сорока", 40),
        ("пятидесяти", 50),
        ("шестидесяти", 60),
        ("семидесяти", 70),
        ("восьмидесяти", 80),
        ("девяноста", 90),
        ("ста", 100),
    ],
)
def test_genitive_tens(words: str, number: int) -> None:
    assert words_to_int(words) == number


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("двухсот", 200),
        ("трёхсот", 300),
        ("четырёхсот", 400),
        ("пятисот", 500),
        ("шестисот", 600),
        ("семисот", 700),
        ("восьмисот", 800),
        ("девятисот", 900),
    ],
)
def test_genitive_hundreds(words: str, number: int) -> None:
    assert words_to_int(words) == number


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("тридцати пяти", 35),
        ("сорока пяти", 45),
        ("Шестидесяти", 60),
        ("двадцати одного", 21),
        ("девяноста девяти", 99),
        ("ста двадцати трёх", 123),
        ("двадцати пяти тысяч", 25_000),
        ("двух миллионов трёхсот тысяч", 2_300_000),
    ],
)
def test_genitive_compounds(words: str, number: int) -> None:
    assert words_to_int(words) == number


def test_genitive_stops_at_rouble_word() -> None:
    assert words_to_int("пяти тысяч рублей двадцати копеек") == 5_000


def test_nominative_forms_unchanged() -> None:
    assert words_to_int("семь") == 7
    assert words_to_int("двадцать пять") == 25
    assert words_to_int("сорок") == 40
    assert words_to_int("сто") == 100
    assert words_to_int("девяносто") == 90
    assert words_to_int("пятнадцать тысяч двести") == 15_200
    assert words_to_int("пять тысяч штук") is None


def test_amount_words_with_genitive_still_found() -> None:
    assert words_of_amount("100 000", " (сто тысяч) рублей") == "сто тысяч"
