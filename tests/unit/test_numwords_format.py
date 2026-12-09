"""F-024 (feature 15, T065): one rule of Russian plural and one decimal comma in `numwords`.

`render.py` and `quality.py` had six copies of the plural rule and ~15 of
`f"{x:.Nf}".replace(".", ",")`. Written by the main session before the code (test-first):
the implementer must not change it.
"""

from __future__ import annotations

import pytest

from docreader import numwords

FORMS = ("договор", "договора", "договоров")


@pytest.mark.parametrize(
    ("n", "word"),
    [
        (0, "договоров"),
        (1, "договор"),
        (2, "договора"),
        (4, "договора"),
        (5, "договоров"),
        (11, "договоров"),
        (12, "договоров"),
        (14, "договоров"),
        (15, "договоров"),
        (21, "договор"),
        (22, "договора"),
        (101, "договор"),
        (111, "договоров"),
        (112, "договоров"),
        (1001, "договор"),
        (1012, "договоров"),
    ],
)
def test_plural(n: int, word: str) -> None:
    assert numwords.plural(n, *FORMS) == word


@pytest.mark.parametrize(
    ("value", "digits", "text"),
    [
        (0.0, 1, "0,0"),
        (1.25, 2, "1,25"),
        (12.345, 1, "12,3"),
        (3, 2, "3,00"),
        (99.95, 1, "100,0"),  # rounding as f-strings do
        (-0.5, 1, "-0,5"),
        (1234.5, 1, "1234,5"),  # no thousands separator
    ],
)
def test_decimal_comma(value: float, digits: int, text: str) -> None:
    assert numwords.decimal_comma(value, digits) == text
