"""Output and run record of `extract` with the group «Сроки и гарантия» (feature 18, T011).

The synthetic contract of `test_extract_terms_group` goes through add, read, parse and extract
with a `ScriptedModel`: the prototype finds nothing, «НДС и валюта» and «Оплата» one field each,
«Сроки и гарантия» the answer written here. The counters and field names of the output count the
fields the run touched, the terms fields among them; no value or quote is printed.
"""

from __future__ import annotations

import json
from typing import Any

from docreader import (
    extraction_payment_prompt,
    extraction_prompt,
    extraction_terms_prompt,
    extraction_vat_prompt,
)
from docreader.fields import FIELD_NAMES
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import field
from tests.integration.test_extract_terms_group import (
    FOUND_ALL,
    PAY_FOUND,
    SECURITY_QUOTE,
    VAT_FOUND,
    WARRANTY_QUOTE,
    WORK_QUOTE,
    add_terms,
    terms,
)
from tests.integration.test_extract_vat_group import NOTHING

TERMS_LABELS = ("срок окончания работ", "гарантия на работы, месяцев", "обеспечение исполнения")


def run_extract(cli, use_model, doc: str, *group: str, as_json: bool = True) -> Any:
    use_model(ScriptedModel(
        NOTHING, vat=(VAT_FOUND,), strict_vat=True, payment=(PAY_FOUND,), strict_payment=True,
        terms=group, strict_terms=True,
    ))
    result = cli("extract", doc, *(["--json"] if as_json else []))
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout) if as_json else result.stdout


def last_settings(db) -> dict:
    (settings,) = db.execute(
        "SELECT settings FROM run WHERE stage = 'extraction' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return settings


def test_json_has_the_new_key_and_keeps_the_old_ones(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    report = run_extract(cli, use_model, doc, FOUND_ALL)
    assert report["prompt_version"] == "05.1"
    assert report["vat_prompt_version"] == "16.1"
    assert report["payment_prompt_version"] == "17.1"
    assert report["terms_prompt_version"] == "18.1"


def test_text_header_names_the_four_prompts(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    text = run_extract(cli, use_model, doc, FOUND_ALL, as_json=False)
    assert (
        "подсказка 05.1, подсказка НДС 16.1, подсказка оплаты 17.1, "
        "подсказка сроков и гарантии 18.1"
    ) in text


def test_run_settings_record_each_group_prompt(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    run_extract(cli, use_model, doc, FOUND_ALL)
    settings = last_settings(db)
    assert settings["prompt_sha256"] == extraction_prompt.prompt_sha256()
    assert settings["vat_prompt_version"] == "16.1"
    assert settings["vat_prompt_sha256"] == extraction_vat_prompt.prompt_sha256()
    assert settings["payment_prompt_version"] == "17.1"
    assert settings["payment_prompt_sha256"] == extraction_payment_prompt.prompt_sha256()
    assert settings["terms_prompt_version"] == "18.1"
    assert settings["terms_prompt_sha256"] == extraction_terms_prompt.prompt_sha256()


def test_counters_include_the_terms_fields(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    report = run_extract(cli, use_model, doc, FOUND_ALL)
    (item,) = report["documents"]
    # prototype: 6 not found; vat: 1 found, 2 not; payment: 1 found, 3 not; terms: 3 found
    assert (item["found"], item["not_found"], item["rejected"]) == (5, 11, 0)
    assert sorted(item["not_found_fields"]) == sorted([
        *FIELD_NAMES, "vat_amount", "currency",
        "payment_day_kind", "advance_share", "retention_share",
    ])
    assert report["totals"]["fields_found"] == 5
    assert report["totals"]["fields_not_found"] == 11


def test_not_found_terms_fields_are_counted_and_named(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    report = run_extract(cli, use_model, doc, terms(), terms())
    (item,) = report["documents"]
    assert (item["found"], item["not_found"], item["rejected"]) == (2, 14, 0)
    for name in ("work_end_date", "warranty_works_months", "performance_security_amount"):
        assert name in item["not_found_fields"]


def test_rejected_terms_field_is_counted_and_named(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    wrong = terms(warranty_works_months=field("36", WARRANTY_QUOTE, "5.2"))
    report = run_extract(cli, use_model, doc, wrong)
    (item,) = report["documents"]
    assert item["rejected"] == 1
    assert item["rejected_fields"] == ["warranty_works_months"]
    assert item["state"] == "needs_review"
    assert item["reason"].startswith("Сроки и гарантия: ")


def test_text_line_names_terms_fields_by_label_without_values(
    cli, db, tmp_path, use_model
) -> None:
    doc = add_terms(cli, tmp_path / "in")
    text = run_extract(cli, use_model, doc, terms(), terms(), as_json=False)
    first = text.splitlines()[0]
    assert "найдено 2, не найдено 14" in first
    for label in TERMS_LABELS:
        assert label in first
    assert "work_end_date" not in first


def test_output_holds_no_values_or_quotes(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    text = run_extract(cli, use_model, doc, FOUND_ALL, as_json=False)
    js = json.dumps(run_extract(cli, use_model, doc, FOUND_ALL), ensure_ascii=False)
    for out in (text, js):
        for secret in (WORK_QUOTE, WARRANTY_QUOTE, SECURITY_QUOTE, "31.12.2027", "120 000"):
            assert secret not in out
