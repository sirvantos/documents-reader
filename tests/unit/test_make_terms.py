"""Tests of the synthetic term, warranty and security contracts (feature 024, T014).

The generator writes only under pytest tmp_path. Each file is checked against its truth: every
logical line is in the text layer, and each found or rejected value has its quote in the section
named by the truth. Line breaks made by the generator's wrapping are normalised to spaces.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from tests.synthetic.make_terms import (
    TERMS_GENERATOR_VERSION,
    TERMS_VARIANTS,
    make_terms_contract,
    make_terms_contracts,
    terms_pages,
    terms_truth,
)

_HEADING = re.compile(r"^\d+\. [^\d]")
_FIELD_NAMES = (
    "work_end_date",
    "warranty_works_months",
    "performance_security_amount",
    "contract_end_date",
)


@pytest.fixture(scope="module")
def terms_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("terms")
    return {path.stem: path for path in make_terms_contracts(folder)}


def _text(path: Path) -> str:
    document = pdfium.PdfDocument(str(path))
    try:
        pages = [str(document[i].get_textpage().get_text_range()) for i in range(len(document))]
    finally:
        document.close()
    return " ".join(" ".join(pages).split())


def _lines(variant: str) -> list[str]:
    return [line for page in terms_pages(variant) for line in page]


def _fields(variant: str) -> dict[str, dict[str, str | None]]:
    fields = terms_truth(variant)["fields"]
    assert isinstance(fields, dict)
    return fields


def _found(value: str, section: str, quote: str) -> dict[str, str | None]:
    return {
        "result": "found",
        "value_normalized": value,
        "proposed_value": None,
        "reason": None,
        "section": section,
        "quote": quote,
    }


def _not_found() -> dict[str, str | None]:
    return {
        "result": "not_found",
        "value_normalized": None,
        "proposed_value": None,
        "reason": None,
        "section": None,
        "quote": None,
    }


def _nearest_heading(lines: list[str], index: int) -> str:
    for line in reversed(lines[:index]):
        if _HEADING.match(line):
            return line
    return ""


def test_variants_are_distinct_and_cover_the_cases() -> None:
    assert len(TERMS_VARIANTS) == 31
    assert len(set(TERMS_VARIANTS)) == len(TERMS_VARIANTS)
    assert TERMS_GENERATOR_VERSION == 2


def test_make_terms_contracts_returns_pdfs_and_truth_files_in_order(tmp_path: Path) -> None:
    paths = make_terms_contracts(tmp_path)
    assert [path.name for path in paths] == [f"{v}.pdf" for v in TERMS_VARIANTS]
    for path in paths:
        assert path.is_file()
        assert path.with_name(f"{path.stem}.truth.json").is_file()


def test_single_contract_without_truth_writes_no_truth_file(tmp_path: Path) -> None:
    pdf = make_terms_contract(tmp_path / "date-words.pdf", "date-words")
    assert pdf.is_file()
    assert not (tmp_path / "date-words.truth.json").exists()


@pytest.mark.parametrize("variant", TERMS_VARIANTS)
def test_truth_file_loads_and_equals_terms_truth(
    terms_files: dict[str, Path], variant: str
) -> None:
    truth_path = terms_files[variant].with_name(f"{variant}.truth.json")
    assert json.loads(truth_path.read_text(encoding="utf-8")) == terms_truth(variant)


@pytest.mark.parametrize("variant", TERMS_VARIANTS)
def test_every_line_is_in_text_layer(terms_files: dict[str, Path], variant: str) -> None:
    text = _text(terms_files[variant])
    for line in _lines(variant):
        assert " ".join(line.split()) in text, (variant, line)


@pytest.mark.parametrize("variant", TERMS_VARIANTS)
def test_truth_fields_are_complete(variant: str) -> None:
    fields = _fields(variant)
    assert tuple(fields) == _FIELD_NAMES
    for field in fields.values():
        assert set(field) == {
            "result",
            "value_normalized",
            "proposed_value",
            "reason",
            "section",
            "quote",
        }


@pytest.mark.parametrize("variant", TERMS_VARIANTS)
def test_quote_is_a_line_under_its_section(terms_files: dict[str, Path], variant: str) -> None:
    lines = _lines(variant)
    text = _text(terms_files[variant])
    for name, field in _fields(variant).items():
        if field["result"] == "not_found":
            assert field["section"] is None and field["quote"] is None, (variant, name)
            continue
        quote, section = field["quote"], field["section"]
        assert quote is not None and section is not None, (variant, name)
        assert " ".join(quote.split()) in text, (variant, name)
        assert quote in lines, (variant, name)
        assert _nearest_heading(lines, lines.index(quote)) == section, (variant, name)


@pytest.mark.parametrize("variant", TERMS_VARIANTS)
def test_rejected_fields_have_proposal_and_reason(variant: str) -> None:
    for name, field in _fields(variant).items():
        if field["result"] == "rejected":
            assert field["value_normalized"] is None, (variant, name)
            assert field["proposed_value"] is not None, (variant, name)
            assert field["reason"] == "противоречие: в тексте несколько разных значений"


@pytest.mark.parametrize(
    "variant",
    [
        "date-words",
        "date-dots",
        "date-year-word",
    ],
)
def test_three_date_forms_give_the_same_work_end(variant: str) -> None:
    field = _fields(variant)["work_end_date"]
    assert field["result"] == "found"
    assert field["value_normalized"] == "2025-12-31"


@pytest.mark.parametrize(
    ("variant", "value"),
    [
        ("warranty-60-months", "60"),
        ("warranty-60-paren", "60"),
        ("warranty-60-words", "60"),
        ("warranty-5-years", "60"),
        ("warranty-2-5-years", "30"),
        ("warranty-2y-6m", "30"),
        ("warranty-works-60-equipment-36", "60"),
    ],
)
def test_warranty_forms_are_normalised_to_months(variant: str, value: str) -> None:
    assert _fields(variant)["warranty_works_months"]["value_normalized"] == value


def test_equipment_warranty_is_not_taken_for_works() -> None:
    field = _fields("warranty-works-60-equipment-36")["warranty_works_months"]
    assert field["quote"] is not None and "оборудование" not in field["quote"]
    assert "36 месяцев" in " ".join(_lines("warranty-works-60-equipment-36"))


@pytest.mark.parametrize(
    "variant",
    [
        "date-blank",
        "term-schedule",
        "term-from-event",
        "term-month",
        "term-quarter",
        "term-end-2025",
        "term-in-subject-only",
    ],
)
def test_work_end_without_full_date_is_not_found(variant: str) -> None:
    assert _fields(variant)["work_end_date"] == _not_found()


@pytest.mark.parametrize(
    "variant", ["warranty-2-3-years", "warranty-730-days", "warranty-from-event"]
)
def test_warranty_without_whole_months_is_not_found(variant: str) -> None:
    assert _fields(variant)["warranty_works_months"] == _not_found()


@pytest.mark.parametrize("variant", ["security-percent-only", "security-not-provided"])
def test_security_without_sum_is_not_found(variant: str) -> None:
    assert _fields(variant)["performance_security_amount"] == _not_found()


@pytest.mark.parametrize(
    "variant",
    [
        "security-percent-sum",
        "security-words-right",
        "security-words-wrong",
        "security-near-warranty-and-penalty",
    ],
)
def test_security_sum_is_taken_from_its_own_section(variant: str) -> None:
    field = _fields(variant)["performance_security_amount"]
    assert field["value_normalized"] == "4146474.12"
    assert field["section"] == "5. Обеспечение исполнения"


def test_several_security_sums_are_rejected_with_first_proposed() -> None:
    field = _fields("security-several-sums")["performance_security_amount"]
    assert field["result"] == "rejected"
    assert field["proposed_value"] == "4146474.12"


def test_several_warranty_terms_are_rejected_with_first_proposed() -> None:
    field = _fields("warranty-several-terms")["warranty_works_months"]
    assert field["result"] == "rejected"
    assert field["proposed_value"] == "60"


def test_stages_take_last_work_end_from_main_text() -> None:
    field = _fields("stages-last-main")["work_end_date"]
    assert field["value_normalized"] == "2025-12-31"
    assert field["quote"] == "3.2. Окончательная передача Работ Заказчику — по 31 декабря 2025 г."


def test_contract_end_and_works_after_it_truth() -> None:
    fields = _fields("works-after-contract-end")
    assert fields["contract_end_date"]["value_normalized"] == "2026-03-25"
    assert fields["work_end_date"]["value_normalized"] == "2026-06-30"


def test_contract_valid_until_2026_and_works_by_2025_truth() -> None:
    fields = _fields("end-2026-works-2025")
    assert fields["contract_end_date"]["value_normalized"] == "2026-03-25"
    assert fields["work_end_date"]["value_normalized"] == "2025-12-31"


def test_subject_only_work_term_is_outside_its_section() -> None:
    text = " ".join(_lines("term-in-subject-only"))
    assert "1.2. Работы выполняются и передаются Заказчику по 31 декабря 2025 г." in text
    assert "3. Приёмка Работ" in text
    assert "3. Сроки выполнения Работ" not in text


def test_base_truth_has_all_four_fields_found() -> None:
    fields = _fields("date-words")
    assert fields["work_end_date"]["value_normalized"] == "2025-12-31"
    assert fields["warranty_works_months"]["value_normalized"] == "60"
    assert fields["performance_security_amount"]["value_normalized"] == "4146474.12"
    assert fields["contract_end_date"]["value_normalized"] == "2027-03-25"
