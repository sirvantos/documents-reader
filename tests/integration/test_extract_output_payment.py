"""Output and run record of `extract` with the group «Оплата» (feature 17, T012).

Synthetic contract `vat-base` goes through add, read, parse and extract with a `ScriptedModel`:
the prototype finds nothing, «НДС и валюта» finds its three fields, «Оплата» the answer written
here. The counters and field names of the output count the fields the run touched, the
payment fields among them.
"""

from __future__ import annotations

import json
from typing import Any

from docreader import extraction_payment_prompt, extraction_prompt, extraction_vat_prompt
from docreader.fields import FIELD_NAMES
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import field
from tests.integration.test_extract_payment_group import FOUND_DAYS, PAY_QUOTE, payment
from tests.integration.test_extract_vat_group import BASE_GROUP, NOTHING, add_vat

PAYMENT_LABELS = ("вид дней оплаты", "доля аванса", "гарантийное удержание")


def run_extract(cli, use_model, doc: str, *group: str, as_json: bool = True) -> Any:
    use_model(ScriptedModel(
        NOTHING, vat=(BASE_GROUP,), strict_vat=True, payment=group, strict_payment=True,
    ))
    result = cli("extract", doc, *(["--json"] if as_json else []))
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout) if as_json else result.stdout


def last_settings(db) -> dict:
    (settings,) = db.execute(
        "SELECT settings FROM run WHERE stage = 'extraction' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return settings


def test_json_has_the_three_prompt_versions(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    report = run_extract(cli, use_model, doc, FOUND_DAYS)
    assert report["prompt_version"] == "05.1"
    assert report["vat_prompt_version"] == "16.1"
    assert report["payment_prompt_version"] == "17.1"


def test_text_header_names_the_three_prompts(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    text = run_extract(cli, use_model, doc, FOUND_DAYS, as_json=False)
    assert "подсказка 05.1, подсказка НДС 16.1, подсказка оплаты 17.1" in text


def test_run_settings_record_each_group_prompt(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    run_extract(cli, use_model, doc, FOUND_DAYS)
    settings = last_settings(db)
    assert settings["prompt_sha256"] == extraction_prompt.prompt_sha256()
    assert settings["vat_prompt_version"] == "16.1"
    assert settings["vat_prompt_sha256"] == extraction_vat_prompt.prompt_sha256()
    assert settings["payment_prompt_version"] == "17.1"
    assert settings["payment_prompt_sha256"] == extraction_payment_prompt.prompt_sha256()


def test_counters_include_the_payment_fields(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    report = run_extract(cli, use_model, doc, FOUND_DAYS)
    (item,) = report["documents"]
    # prototype: 6 not found; vat: 3 found; payment: 1 found, 3 not found;
    # terms (feature 18): 3 not found
    assert (item["found"], item["not_found"], item["rejected"]) == (4, 12, 0)
    assert sorted(item["not_found_fields"]) == sorted(
        [
            *FIELD_NAMES, "payment_day_kind", "advance_share", "retention_share",
            "work_end_date", "warranty_works_months", "performance_security_amount",
        ]
    )
    assert report["totals"]["fields_found"] == 4
    assert report["totals"]["fields_not_found"] == 12


def test_rejected_payment_field_is_counted_and_named(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    wrong = payment(payment_days=field("10", "цитаты нет в тексте договора", "3.1"))
    report = run_extract(cli, use_model, doc, wrong, wrong)
    (item,) = report["documents"]
    assert item["rejected"] == 1
    assert item["rejected_fields"] == ["payment_days"]
    assert item["state"] == "needs_review"


def test_text_line_names_payment_fields_by_label(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    text = run_extract(cli, use_model, doc, FOUND_DAYS, as_json=False)
    first = text.splitlines()[0]
    assert "найдено 4, не найдено 12" in first
    for label in PAYMENT_LABELS:
        assert label in first
    assert "payment_day_kind" not in first
    assert PAY_QUOTE not in text  # no values or quotes in the output
