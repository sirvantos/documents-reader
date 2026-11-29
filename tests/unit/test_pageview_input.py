"""Input of the page view area: the quote field and the request (feature 12b, T002).

data-model.md `QuoteInput`, `PageRequest`; research R-2; FR-011, FR-012.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from docreader.errors import UserError
from docreader.pageview import PageRequest, QuoteInput, parse_quote_input


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_empty_field_is_no_quote(raw: str) -> None:
    assert parse_quote_input(raw) is None


@pytest.mark.parametrize("raw", ["#1234-1302", "# 1234 – 1302", "#1234—1302", "  #1234-1302  "])
def test_hash_range_is_a_range(raw: str) -> None:
    quote = parse_quote_input(raw)
    assert quote == QuoteInput(start=1234, end=1302)
    assert quote.text_sha256 is None
    assert quote.phrase is None


def test_numbers_without_hash_are_a_phrase() -> None:
    assert parse_quote_input("10-15") == QuoteInput(phrase="10-15")


def test_other_text_is_a_stripped_phrase() -> None:
    quote = parse_quote_input("  Срок действия договора  ")
    assert quote == QuoteInput(phrase="Срок действия договора")


@pytest.mark.parametrize("raw", ["#1302-1234", "#5-5"])
def test_reversed_or_empty_range_is_a_user_error(raw: str) -> None:
    with pytest.raises(UserError, match="диапазон: начало должно быть меньше конца"):
        parse_quote_input(raw)


def test_phrase_with_nothing_to_search_is_no_quote() -> None:
    # soft hyphens only: textnorm.is_empty_phrase says nothing is left to search for
    assert parse_quote_input("­­") is None


def test_quote_input_holds_exactly_one_kind() -> None:
    with pytest.raises(ValueError):
        QuoteInput(start=1, end=5, phrase="а")
    with pytest.raises(ValueError):
        QuoteInput(start=1)
    with pytest.raises(ValueError):
        QuoteInput(end=5)
    with pytest.raises(ValueError):
        QuoteInput(phrase="а", text_sha256="0" * 64)
    with pytest.raises(ValueError):
        QuoteInput()
    with pytest.raises(ValueError):
        QuoteInput(start=-1, end=5)


def test_range_may_carry_the_text_hash() -> None:
    quote = QuoteInput(start=0, end=5, text_sha256="a" * 64)
    assert (quote.start, quote.end, quote.text_sha256) == (0, 5, "a" * 64)


def test_request_defaults_and_stripping() -> None:
    request = PageRequest(document_id="  D-0001 ")
    assert request.document_id == "D-0001"
    assert request.page is None
    assert request.open_page is None
    assert request.quote is None
    assert request.place == 1
    assert request.part == 1


def test_request_without_document_is_a_user_error() -> None:
    with pytest.raises(UserError, match="номер документа"):
        PageRequest(document_id="  ")


@pytest.mark.parametrize(
    "kwargs", [{"page": 0}, {"open_page": 0}, {"place": 0}, {"part": 0}, {"page": -3}]
)
def test_request_numbers_start_at_one(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        PageRequest(document_id="D-0001", **kwargs)  # type: ignore[arg-type]


def test_module_does_not_import_gradio() -> None:
    code = "import sys, docreader.pageview; print('gradio' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "False"
