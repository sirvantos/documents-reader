"""Tests of the synthetic VAT contracts (feature 16, T012).

The generator writes only under pytest tmp_path. Each file is checked for its price lines in
the text layer; line breaks made by the generator's wrapping are normalised to spaces.
"""

from __future__ import annotations

import json
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from tests.synthetic.make_vat import (
    VAT_GENERATOR_VERSION,
    VAT_VARIANTS,
    make_vat_contract,
    make_vat_contracts,
    price_lines,
    vat_truth,
)


@pytest.fixture(scope="module")
def vat_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("vat")
    return {path.stem: path for path in make_vat_contracts(folder)}


def _text(path: Path) -> str:
    document = pdfium.PdfDocument(str(path))
    try:
        pages = [str(document[i].get_textpage().get_text_range()) for i in range(len(document))]
    finally:
        document.close()
    return " ".join(" ".join(pages).split())


def test_twelve_distinct_variants() -> None:
    assert len(VAT_VARIANTS) == 12
    assert len(set(VAT_VARIANTS)) == 12
    assert VAT_GENERATOR_VERSION == 1


def test_make_vat_contracts_returns_pdfs_and_truth_files_in_order(tmp_path: Path) -> None:
    paths = make_vat_contracts(tmp_path)
    assert [path.name for path in paths] == [f"{v}.pdf" for v in VAT_VARIANTS]
    for path in paths:
        assert path.is_file()
        assert path.with_name(f"{path.stem}.truth.json").is_file()


def test_single_contract_without_truth_writes_no_truth_file(tmp_path: Path) -> None:
    pdf = make_vat_contract(tmp_path / "vat-base.pdf", "vat-base")
    assert pdf.is_file()
    assert not (tmp_path / "vat-base.truth.json").exists()


@pytest.mark.parametrize("variant", VAT_VARIANTS)
def test_truth_file_loads_and_equals_vat_truth(vat_files: dict[str, Path], variant: str) -> None:
    truth_path = vat_files[variant].with_name(f"{variant}.truth.json")
    assert json.loads(truth_path.read_text(encoding="utf-8")) == vat_truth(variant)


@pytest.mark.parametrize("variant", VAT_VARIANTS)
def test_price_lines_are_in_text_layer(vat_files: dict[str, Path], variant: str) -> None:
    text = _text(vat_files[variant])
    for line in price_lines(variant):
        assert " ".join(line.split()) in text, (variant, line)


def test_base_truth() -> None:
    truth = vat_truth("vat-base")
    assert truth["price_section"] == "2"
    assert truth["fields"] == {
        "vat_rate": {"result": "found", "value_normalized": "20"},
        "vat_amount": {"result": "found", "value_normalized": "200000.00"},
        "currency": {"result": "found", "value_normalized": "RUB"},
    }


@pytest.mark.parametrize("variant", ["vat-spaced", "vat-bracket", "vat-words", "vat-rub-short"])
def test_spelling_variants_have_base_truth(variant: str) -> None:
    assert vat_truth(variant)["fields"] == vat_truth("vat-base")["fields"]


def test_exempt_truth() -> None:
    assert vat_truth("vat-exempt")["fields"] == {
        "vat_rate": {"result": "found", "value_normalized": "0"},
        "vat_amount": {"result": "not_found", "value_normalized": None},
        "currency": {"result": "found", "value_normalized": "RUB"},
    }


def test_usd_truth() -> None:
    assert vat_truth("vat-usd")["fields"] == {
        "vat_rate": {"result": "found", "value_normalized": "0"},
        "vat_amount": {"result": "not_found", "value_normalized": None},
        "currency": {"result": "found", "value_normalized": "иное"},
    }


def test_eur_truth() -> None:
    assert vat_truth("vat-eur")["fields"] == {
        "vat_rate": {"result": "found", "value_normalized": "20"},
        "vat_amount": {"result": "not_found", "value_normalized": None},
        "currency": {"result": "found", "value_normalized": "иное"},
    }


def test_none_truth_all_not_found() -> None:
    assert vat_truth("vat-none")["fields"] == {
        name: {"result": "not_found", "value_normalized": None}
        for name in ("vat_rate", "vat_amount", "currency")
    }


def test_conflict_truth() -> None:
    assert vat_truth("vat-conflict")["fields"] == {
        "vat_rate": {"result": "conflict", "value_normalized": None},
        "vat_amount": {"result": "found", "value_normalized": "200000.00"},
        "currency": {"result": "found", "value_normalized": "RUB"},
    }
    assert "6.1. Расчёт стоимости в приложении выполнен с НДС 10%." in price_lines("vat-conflict")


def test_order_truth_has_price_section_three() -> None:
    truth = vat_truth("vat-order")
    assert truth["price_section"] == "3"
    assert truth["fields"] == vat_truth("vat-base")["fields"]
    assert price_lines("vat-order")[0] == "3. Стоимость работ"


def test_years_truth_is_base_total() -> None:
    assert vat_truth("vat-years")["fields"] == vat_truth("vat-base")["fields"]
