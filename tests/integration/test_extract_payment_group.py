"""The request of the group «Оплата» on a document (feature 17, T010; research R-1, R-2).

Synthetic contracts of `tests/synthetic/make_vat.py` (their section «3. Порядок расчётов»
states the payment term) go through add, read, parse and extract with a `ScriptedModel`.
The prototype request gets «nothing found», the group «НДС и валюта» its base answer, the
group «Оплата» the answers written here. These tests check the requests of the group and that
its answer leaves the rows of the prototype and of the other group alone; the rows of the
group itself are written by `store_groups` (T011, the tests at the end).
"""

from __future__ import annotations

import json
from typing import Any

import httpx2

from docreader import extraction_payment_prompt
from docreader.extraction_groups import PAYMENT
from docreader.fields import FIELD_NAMES, VAT_NAMES
from tests.fakes.llm import PAYMENT_NOT_FOUND, ScriptedModel
from tests.integration.extraction_fixtures import field, field_rows
from tests.integration.test_extract import DOWN
from tests.integration.test_extract_vat_group import BASE_GROUP, NOTHING, add_vat
from tests.integration.test_read import stage

# the start of the first line of the section (the generated PDF wraps the rest)
PAY_LINE = "3.1. Оплата производится в течение 10 банковских дней"
PAY_QUOTE = PAY_LINE[5:]
PAYMENT_NAMES = tuple(f.name for f in PAYMENT.fields)


def payment(**fields: dict[str, Any]) -> str:
    data = json.loads(PAYMENT_NOT_FOUND)
    data.update(fields)
    return json.dumps(data, ensure_ascii=False)


FOUND_DAYS = payment(payment_days=field("10", PAY_QUOTE, "3.1"))


def extract(cli, use_model, doc: str, *group: Any) -> ScriptedModel:
    model = use_model(ScriptedModel(
        NOTHING, vat=(BASE_GROUP,), strict_vat=True, payment=group, strict_payment=True,
    ))
    result = cli("extract", doc, "--json")
    assert result.exit_code == 0, result.stderr
    return model


def other_rows(db, doc: str) -> dict[str, dict[str, Any]]:
    """The rows of the prototype and of «НДС и валюта», without the run that wrote them."""
    rows = field_rows(db, doc, [*FIELD_NAMES, *VAT_NAMES])
    return {n: {k: v for k, v in r.items() if k != "run_id"} for n, r in rows.items()}


def test_requests_go_prototype_then_vat_then_payment(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    model = extract(cli, use_model, doc, FOUND_DAYS)
    assert model.kinds == ["prototype", "vat", "payment", "terms", "terms"]


def test_first_payment_request_reads_the_payment_section(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    model = extract(cli, use_model, doc, FOUND_DAYS)
    (request,) = model.payment_requests
    assert request["messages"][0]["content"].startswith(extraction_payment_prompt.SYSTEM_PROMPT)
    user = request["messages"][1]["content"]
    assert PAY_LINE in user
    assert "ДОГОВОР ПОДРЯДА" not in user
    assert "2.1. Цена Договора" not in user


def test_nothing_found_in_the_section_asks_once_more_over_the_whole_text(
    cli, db, tmp_path, use_model
) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    model = extract(cli, use_model, doc, payment(), FOUND_DAYS)
    assert model.kinds == ["prototype", "vat", "payment", "payment", "terms", "terms"]
    first, second = model.payment_requests
    assert "ДОГОВОР ПОДРЯДА" not in first["messages"][1]["content"]
    assert "ДОГОВОР ПОДРЯДА" in second["messages"][1]["content"]


def test_nothing_found_twice_makes_no_third_request(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    model = extract(cli, use_model, doc, payment(), payment())
    assert len(model.payment_requests) == 2
    assert model.remaining_payment == 0


def test_payment_answer_leaves_prototype_and_vat_rows_alone(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, payment(), payment())
    before = other_rows(db, doc)
    assert len(before) == 9
    extract(cli, use_model, doc, FOUND_DAYS)
    assert other_rows(db, doc) == before
    extract(cli, use_model, doc, httpx2.Response(400, json={"error": "bad"}))
    assert other_rows(db, doc) == before


def test_refused_payment_request_is_not_repeated(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    model = extract(cli, use_model, doc, httpx2.Response(400, json={"error": "bad"}))
    assert model.kinds == ["prototype", "vat", "payment", "terms", "terms"]


def test_server_lost_on_the_payment_request_stops_the_run(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    use_model(ScriptedModel(
        NOTHING, vat=(BASE_GROUP,), payment=(httpx2.ConnectError("reset"),),
    ))
    result = cli("extract", doc, "--json")
    assert result.exit_code == 2
    report = json.loads(result.stdout)
    assert report["documents"] == []
    assert report["stopped"] == {"document_id": doc, "reason": DOWN}
    assert stage(db, doc, "extraction")[0] == "pending"
    assert field_rows(db, doc, [*FIELD_NAMES, *VAT_NAMES]) == {}


# --- the rows and the state part of the group (T011, `store_groups`) ------------------------


def test_payment_not_found_writes_four_rows_and_keeps_the_state_done(
    cli, db, tmp_path, use_model
) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, payment(), payment())
    rows = field_rows(db, doc, PAYMENT_NAMES)
    assert sorted(rows) == sorted(PAYMENT_NAMES)
    assert {r["result"] for r in rows.values()} == {"not_found"}
    assert stage(db, doc, "extraction")[:2] == ("done", None)


def test_a_rejected_payment_field_is_the_groups_part_of_the_reason(
    cli, db, tmp_path, use_model
) -> None:
    # «25» against the quote «… 10 банковских дней»: the number is not in it, not confirmed
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, payment(payment_days=field("25", PAY_QUOTE, "3.1")))
    assert field_rows(db, doc, PAYMENT_NAMES)["payment_days"]["result"] == "rejected"
    assert stage(db, doc, "extraction")[:2] == (
        "needs_review", "Оплата: отклонено: срок оплаты, дней — значение не подтверждено цитатой"
    )


def test_a_refused_payment_request_fails_the_four_rows_and_the_stage(
    cli, db, tmp_path, use_model
) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, httpx2.Response(400, json={"error": "bad"}))
    rows = field_rows(db, doc, PAYMENT_NAMES)
    assert sorted(rows) == sorted(PAYMENT_NAMES)
    assert {r["result"] for r in rows.values()} == {"failed"}
    state, reason = stage(db, doc, "extraction")[:2]
    assert state == "failed"
    assert reason is not None and reason.startswith("Оплата: ")
