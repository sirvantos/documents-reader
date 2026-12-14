"""Tests of the synthetic payment-term contracts (feature 023, T016).

The generator writes only under pytest tmp_path. Each file is checked for its payment lines in
the text layer; line breaks made by the generator's wrapping are normalised to spaces.
"""

from __future__ import annotations

import json
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from tests.synthetic.make_payment import (
    PAYMENT_GENERATOR_VERSION,
    PAYMENT_VARIANTS,
    make_payment_contract,
    make_payment_contracts,
    payment_lines,
    payment_truth,
)

_CONFLICT = "противоречие: в тексте несколько разных значений"

# variant -> (text fragment of the generated line, token of the truth value inside it)
_VALUE_FRAGMENTS: dict[str, tuple[str, str]] = {
    "pay-days-words": ("семи (7) рабочих дней", "7"),
    "pay-days-paren": ("7 (семи) рабочих дней", "7"),
    "pay-calendar": ("10 (десяти) календарных дней", "10"),
    "pay-percent-words": ("тридцать процентов", "тридцать"),
    "pay-percent-paren": ("30 (тридцать) процентов", "30"),
    "pay-percent-space": ("30 % от цены", "30"),
    "pay-advance-none": ("Аванс не предусмотрен", "не предусмотрен"),
    "pay-kind-other": ("5 (пяти) банковских дней", "5"),
}


@pytest.fixture(scope="module")
def payment_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("payment")
    return {path.stem: path for path in make_payment_contracts(folder)}


def _text(path: Path) -> str:
    document = pdfium.PdfDocument(str(path))
    try:
        pages = [str(document[i].get_textpage().get_text_range()) for i in range(len(document))]
    finally:
        document.close()
    return " ".join(" ".join(pages).split())


def _fields(variant: str) -> dict[str, dict[str, str | None]]:
    fields = payment_truth(variant)["fields"]
    assert isinstance(fields, dict)
    return fields


def _found(value: str) -> dict[str, str | None]:
    return {"result": "found", "value_normalized": value, "proposed_value": None, "reason": None}


def test_variants_are_distinct_and_cover_the_cases() -> None:
    assert len(PAYMENT_VARIANTS) == 20
    assert len(set(PAYMENT_VARIANTS)) == len(PAYMENT_VARIANTS)
    assert PAYMENT_GENERATOR_VERSION == 1


def test_make_payment_contracts_returns_pdfs_and_truth_files_in_order(tmp_path: Path) -> None:
    paths = make_payment_contracts(tmp_path)
    assert [path.name for path in paths] == [f"{v}.pdf" for v in PAYMENT_VARIANTS]
    for path in paths:
        assert path.is_file()
        assert path.with_name(f"{path.stem}.truth.json").is_file()


def test_single_contract_without_truth_writes_no_truth_file(tmp_path: Path) -> None:
    pdf = make_payment_contract(tmp_path / "pay-base.pdf", "pay-base")
    assert pdf.is_file()
    assert not (tmp_path / "pay-base.truth.json").exists()


@pytest.mark.parametrize("variant", PAYMENT_VARIANTS)
def test_truth_file_loads_and_equals_payment_truth(
    payment_files: dict[str, Path], variant: str
) -> None:
    truth_path = payment_files[variant].with_name(f"{variant}.truth.json")
    assert json.loads(truth_path.read_text(encoding="utf-8")) == payment_truth(variant)


@pytest.mark.parametrize("variant", PAYMENT_VARIANTS)
def test_payment_lines_are_in_text_layer(payment_files: dict[str, Path], variant: str) -> None:
    text = _text(payment_files[variant])
    for line in payment_lines(variant):
        assert " ".join(line.split()) in text, (variant, line)


@pytest.mark.parametrize("variant", list(_VALUE_FRAGMENTS))
def test_value_token_appears_in_generated_line(
    payment_files: dict[str, Path], variant: str
) -> None:
    fragment, token = _VALUE_FRAGMENTS[variant]
    assert fragment in " ".join(" ".join(payment_lines(variant)).split())
    assert token in fragment
    assert fragment in _text(payment_files[variant])


def test_pay_none_has_no_payment_section(payment_files: dict[str, Path]) -> None:
    assert payment_lines("pay-none") == ()
    assert "Порядок оплаты" not in _text(payment_files["pay-none"])


def test_base_truth_is_found_with_days_kind_advance_and_retention() -> None:
    assert _fields("pay-base") == {
        "payment_days": _found("7"),
        "payment_day_kind": _found("рабочих"),
        "advance_share": _found("30"),
        "retention_share": _found("5"),
    }


@pytest.mark.parametrize(
    "variant",
    [
        "pay-days-words",
        "pay-days-paren",
        "pay-percent-words",
        "pay-percent-paren",
        "pay-percent-space",
    ],
)
def test_spellings_have_base_truth(variant: str) -> None:
    assert _fields(variant) == _fields("pay-base")


def test_calendar_days_truth() -> None:
    fields = _fields("pay-calendar")
    assert fields["payment_days"] == _found("10")
    assert fields["payment_day_kind"] == _found("календарных")


def test_kind_outside_variants_is_rejected_with_given_word() -> None:
    fields = _fields("pay-kind-other")
    assert fields["payment_days"] == _found("5")
    assert fields["payment_day_kind"] == {
        "result": "rejected",
        "value_normalized": None,
        "proposed_value": "банковских",
        "reason": "значение не из вариантов",
    }


def test_two_schemes_take_days_from_main_scheme() -> None:
    fields = _fields("pay-two-schemes")
    assert fields["payment_days"] == _found("7")
    assert fields["payment_day_kind"] == _found("рабочих")
    assert "в случае исключения из реестра МСП" in " ".join(payment_lines("pay-two-schemes"))


def test_retention_only_in_special_scheme_truth() -> None:
    assert _fields("pay-retention-special")["retention_share"] == _found("2")


def test_advance_mentioned_without_clause_is_not_found() -> None:
    assert _fields("pay-advance-carried")["advance_share"]["result"] == "not_found"
    assert "с учётом выплаченного авансового платежа" in " ".join(
        payment_lines("pay-advance-carried")
    )


def test_advance_not_provided_truth_is_zero() -> None:
    assert _fields("pay-advance-none")["advance_share"] == _found("0")


def test_advance_sum_is_not_found() -> None:
    assert _fields("pay-advance-sum")["advance_share"]["result"] == "not_found"


def test_advance_parts_are_rejected_with_first_value_proposed() -> None:
    assert _fields("pay-advance-parts")["advance_share"] == {
        "result": "rejected",
        "value_normalized": None,
        "proposed_value": "20",
        "reason": _CONFLICT,
    }


def test_term_by_date_is_not_found_for_days_and_kind() -> None:
    fields = _fields("pay-term-date")
    assert fields["payment_days"]["result"] == "not_found"
    assert fields["payment_day_kind"]["result"] == "not_found"


def test_term_without_kind_has_days_but_no_kind() -> None:
    fields = _fields("pay-no-kind")
    assert fields["payment_days"] == _found("10")
    assert fields["payment_day_kind"]["result"] == "not_found"


def test_stages_take_final_payment_term() -> None:
    fields = _fields("pay-stages")
    assert fields["payment_days"] == _found("14")
    assert fields["payment_day_kind"] == _found("календарных")


def test_term_from_invoice_truth() -> None:
    fields = _fields("pay-from-invoice")
    assert fields["payment_days"] == _found("10")
    assert fields["payment_day_kind"] == _found("рабочих")


def test_retention_written_twice_is_rejected_with_first_value_proposed() -> None:
    assert _fields("pay-retention-twice")["retention_share"] == {
        "result": "rejected",
        "value_normalized": None,
        "proposed_value": "5",
        "reason": _CONFLICT,
    }


def test_retention_twice_contract_has_both_values_in_text(payment_files: dict[str, Path]) -> None:
    text = _text(payment_files["pay-retention-twice"])
    assert "5% от цены Договора" in text
    assert "составляет 3% от цены Договора" in text
