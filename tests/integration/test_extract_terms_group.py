"""The request of the group «Сроки и гарантия» on a document (feature 18, T010; research R-2).

A synthetic contract with a work term section («5. Срок выполнения Работ»), a warranty section
(«6. Гарантии») and a security section («7. Обеспечение исполнения») goes through add, read,
parse and extract with a `ScriptedModel`. The prototype request gets «nothing found», the
groups «НДС и валюта» and «Оплата» their base answers, the group «Сроки и гарантия» the answers
written here. The rows of the group are written by `store_groups` (the tests at the end).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2

from docreader import extraction_terms_prompt
from docreader.extraction_groups import TERMS
from docreader.fields import FIELD_NAMES, GROUP_NAMES, VAT_NAMES
from tests.fakes.llm import PAYMENT_NOT_FOUND, TERMS_NOT_FOUND, VAT_NOT_FOUND, ScriptedModel
from tests.integration.extraction_fixtures import field, field_rows
from tests.integration.test_extract_vat_group import NOTHING
from tests.integration.test_read import add_files, stage
from tests.synthetic.make_pdfs import (
    _RULES_PARTIES_A,
    _RULES_PRICE_A,
    _extraction_pdf,
    _rules_pages,
    _write,
)

TERMS_NAMES = tuple(f.name for f in TERMS.fields)
OTHER_NAMES = tuple(n for n in GROUP_NAMES if n not in TERMS_NAMES)

WORK_LINE = "5.1. Работы выполняются до 31 декабря 2027 г."
WORK_QUOTE = WORK_LINE[5:]
WARRANTY_LINE = "5.2. Гарантийный срок на результат работ составляет 5 (пять) лет с даты приёмки."
WARRANTY_QUOTE = "составляет 5 (пять) лет с даты приёмки"
SECURITY_QUOTE = "Обеспечение исполнения Договора составляет 120 000 (сто двадцать тысяч) рублей"

_TERM = ("5. Срок выполнения Работ", WORK_LINE, WARRANTY_LINE)
_SECURITY = (
    "7. Обеспечение исполнения",
    "7.1. Обеспечение исполнения Договора составляет 120 000 (сто двадцать тысяч) рублей "
    "00 копеек.",
)


def make_terms_contract(path: Path) -> Path:
    """Sections 5 «Срок», 6 «Гарантии» and 7 «Обеспечение» match the group's titles."""
    pages = _rules_pages(
        ("ДОГОВОР ПОДРЯДА № Т-18/2026", "г. Энск"), _RULES_PARTIES_A, _RULES_PRICE_A, _TERM,
        _SECURITY,
    )
    return _write(path, _extraction_pdf(pages))


def add_terms(cli, folder: Path) -> str:
    (doc,) = add_files(cli, folder, [make_terms_contract])
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    return doc


def terms(**fields: dict[str, Any]) -> str:
    data = json.loads(TERMS_NOT_FOUND)
    data.update(fields)
    return json.dumps(data, ensure_ascii=False)


FOUND_ALL = terms(
    work_end_date=field("31.12.2027", WORK_QUOTE, "5.1"),
    warranty_works_months=field("5 (пять) лет", WARRANTY_QUOTE, "5.2"),
    performance_security_amount=field(
        "120 000 (сто двадцать тысяч) рублей 00 копеек", SECURITY_QUOTE, "7.1"
    ),
)


# the payment group finds its term, so it makes one request (an empty answer would be retried)
_PAY_QUOTE = "Оплата производится в течение 10 банковских дней"
PAY_FOUND = json.dumps(
    {**json.loads(PAYMENT_NOT_FOUND), "payment_days": field("10", _PAY_QUOTE, "3.1")},
    ensure_ascii=False,
)


# the VAT group finds its rate in the price of the contract (one request, no rejection)
VAT_FOUND = json.dumps(
    {**json.loads(VAT_NOT_FOUND), "vat_rate": field("20%", "НДС 20% — 480 000 рублей", "2.1")},
    ensure_ascii=False,
)


def squeeze(text: str | None) -> str:
    """The text with every whitespace run (the line breaks of the PDF too) made one space."""
    return " ".join((text or "").split())


def extract(cli, use_model, doc: str, *group: Any) -> ScriptedModel:
    model = use_model(ScriptedModel(
        NOTHING, vat=(VAT_FOUND,), strict_vat=True,
        payment=(PAY_FOUND,), strict_payment=True,
        terms=group, strict_terms=True,
    ))
    result = cli("extract", doc, "--json")
    assert result.exit_code == 0, result.stderr
    return model


def other_rows(db, doc: str) -> dict[str, dict[str, Any]]:
    """The rows of the prototype and of the groups 16 and 17, without the run that wrote them."""
    rows = field_rows(db, doc, [*FIELD_NAMES, *OTHER_NAMES])
    return {n: {k: v for k, v in r.items() if k != "run_id"} for n, r in rows.items()}


def test_requests_go_prototype_vat_payment_then_terms(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    model = extract(cli, use_model, doc, FOUND_ALL)
    assert model.kinds == ["prototype", "vat", "payment", "terms"]


def test_first_terms_request_reads_all_matching_sections_in_text_order(
    cli, db, tmp_path, use_model
) -> None:
    doc = add_terms(cli, tmp_path / "in")
    model = extract(cli, use_model, doc, FOUND_ALL)
    (request,) = model.terms_requests
    assert request["messages"][0]["content"].startswith(extraction_terms_prompt.SYSTEM_PROMPT)
    user = request["messages"][1]["content"]
    work = user.index("Работы выполняются до")
    warranty = user.index("Подрядчик гарантирует качество")
    security = user.index("Обеспечение исполнения Договора составляет")
    assert work < warranty < security
    assert "ДОГОВОР ПОДРЯДА" not in user
    assert "2.1. Цена Договора" not in user
    assert "4.1. Подрядчик выполняет" not in user
    # the sections are joined by a blank line
    assert "\n\n" in user[work:security]


def test_nothing_found_in_the_sections_asks_once_more_over_the_whole_text(
    cli, db, tmp_path, use_model
) -> None:
    doc = add_terms(cli, tmp_path / "in")
    model = extract(cli, use_model, doc, terms(), FOUND_ALL)
    assert model.kinds == ["prototype", "vat", "payment", "terms", "terms"]
    first, second = model.terms_requests
    assert "ДОГОВОР ПОДРЯДА" not in first["messages"][1]["content"]
    assert "ДОГОВОР ПОДРЯДА" in second["messages"][1]["content"]
    assert field_rows(db, doc, TERMS_NAMES)["work_end_date"]["result"] == "found"


def test_nothing_found_twice_makes_no_third_request(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    model = extract(cli, use_model, doc, terms(), terms())
    assert len(model.terms_requests) == 2
    assert model.remaining_terms == 0


def test_found_fields_carry_value_quote_and_clause(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    extract(cli, use_model, doc, FOUND_ALL)
    rows = field_rows(db, doc, TERMS_NAMES)
    assert {n: (r["result"], r["value_normalized"]) for n, r in rows.items()} == {
        "work_end_date": ("found", "2027-12-31"),
        "warranty_works_months": ("found", "60"),  # «5 (пять) лет»
        "performance_security_amount": ("found", "120000.00"),
    }
    assert squeeze(rows["work_end_date"]["quote"]) == WORK_QUOTE
    assert squeeze(rows["warranty_works_months"]["quote"]) == WARRANTY_QUOTE
    assert squeeze(rows["performance_security_amount"]["quote"]) == SECURITY_QUOTE
    assert {n: r["clause_key"] for n, r in rows.items()} == {
        "work_end_date": "5.1", "warranty_works_months": "5.2",
        "performance_security_amount": "7.1",
    }
    assert stage(db, doc, "extraction")[:2] == ("done", None)


def test_not_found_writes_three_rows_and_keeps_the_state_done(
    cli, db, tmp_path, use_model
) -> None:
    doc = add_terms(cli, tmp_path / "in")
    extract(cli, use_model, doc, terms(), terms())
    rows = field_rows(db, doc, TERMS_NAMES)
    assert sorted(rows) == sorted(TERMS_NAMES)
    assert {r["result"] for r in rows.values()} == {"not_found"}
    assert stage(db, doc, "extraction")[:2] == ("done", None)


def test_a_number_not_in_the_quote_is_rejected_and_is_the_groups_part_of_the_reason(
    cli, db, tmp_path, use_model
) -> None:
    # «36» against the quote «… 5 (пять) лет …»: the number is not in it
    doc = add_terms(cli, tmp_path / "in")
    extract(cli, use_model, doc, terms(
        warranty_works_months=field("36", WARRANTY_QUOTE, "5.2"),
    ))
    row = field_rows(db, doc, TERMS_NAMES)["warranty_works_months"]
    assert row["result"] == "rejected"
    assert row["reason"] == "значение не подтверждено цитатой"
    state, reason = stage(db, doc, "extraction")[:2]
    assert state == "needs_review"
    assert reason is not None
    assert reason.startswith("Сроки и гарантия: отклонено: ")
    assert reason.endswith("значение не подтверждено цитатой")


def test_a_date_not_in_the_quote_is_rejected(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    extract(cli, use_model, doc, terms(work_end_date=field("30.06.2027", WORK_QUOTE, "5.1")))
    row = field_rows(db, doc, TERMS_NAMES)["work_end_date"]
    assert row["result"] == "rejected"
    assert row["reason"] == "значение не подтверждено цитатой"


def test_terms_answer_leaves_prototype_and_other_group_rows_alone(
    cli, db, tmp_path, use_model
) -> None:
    doc = add_terms(cli, tmp_path / "in")
    extract(cli, use_model, doc, terms(), terms())
    before = other_rows(db, doc)
    assert len(before) == 13
    extract(cli, use_model, doc, FOUND_ALL)
    assert other_rows(db, doc) == before
    extract(cli, use_model, doc, httpx2.Response(400, json={"error": "bad"}))
    assert other_rows(db, doc) == before


def test_the_rows_of_the_group_are_replaced_whole(cli, db, tmp_path, use_model) -> None:
    doc = add_terms(cli, tmp_path / "in")
    extract(cli, use_model, doc, FOUND_ALL)
    first = field_rows(db, doc, TERMS_NAMES)
    extract(cli, use_model, doc, terms(
        warranty_works_months=field("5 (пять) лет", WARRANTY_QUOTE, "5.2"),
    ))
    rows = field_rows(db, doc, TERMS_NAMES)
    assert sorted(rows) == sorted(TERMS_NAMES)
    assert {n: r["result"] for n, r in rows.items()} == {
        "work_end_date": "not_found",
        "warranty_works_months": "found",
        "performance_security_amount": "not_found",
    }
    assert {r["run_id"] for r in rows.values()} != {r["run_id"] for r in first.values()}
    count = db.execute(
        "SELECT count(*) FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(TERMS_NAMES)),
    ).fetchone()[0]
    assert count == len(TERMS_NAMES)


def test_a_refused_terms_request_fails_the_three_rows_and_the_stage(
    cli, db, tmp_path, use_model
) -> None:
    doc = add_terms(cli, tmp_path / "in")
    model = extract(cli, use_model, doc, httpx2.Response(400, json={"error": "bad"}))
    assert model.kinds == ["prototype", "vat", "payment", "terms"]
    rows = field_rows(db, doc, TERMS_NAMES)
    assert sorted(rows) == sorted(TERMS_NAMES)
    assert {r["result"] for r in rows.values()} == {"failed"}
    state, reason = stage(db, doc, "extraction")[:2]
    assert state == "failed"
    assert reason is not None and reason.startswith("Сроки и гарантия: ")
    assert field_rows(db, doc, [*FIELD_NAMES, *VAT_NAMES])  # the earlier groups are kept
