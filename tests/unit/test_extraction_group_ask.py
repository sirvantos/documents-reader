"""The request of a field group by the list of groups (feature 17, T010; research R-1, R-2).

`extraction._ask_group(group, …)` serves both groups: the first request reads the group's own
section, one more over the whole shown text when that found none of the group's fields (at
most `MAX_GROUP_REQUESTS`), and every found field goes through `verify.check_field`. The model
is a `ScriptedModel` behind the real client; the text is a synthetic contract built here.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import httpx2
import pytest

from docreader import extraction, extraction_payment_prompt, extraction_vat_prompt, llm, verify
from docreader.config import ExtractionSettings
from docreader.extraction import SectionHead
from docreader.extraction_groups import PAYMENT, VAT
from docreader.fields import PAYMENT_FIELDS, VAT_FIELDS, Result
from tests.fakes.llm import PAYMENT_NOT_FOUND, VAT_NOT_FOUND, ScriptedModel

HEAD = "ДОГОВОР ПОДРЯДА № П-01/2026"
PAY_DAYS = (
    "3.1. Заказчик оплачивает выполненные работы в течение 10 (десяти) рабочих дней "
    "с даты подписания акта."
)
PAY_MONTH = (
    "3.2. Окончательный расчёт производится не позднее 25 числа месяца, следующего за отчётным."
)
NO_ADVANCE = "3.3. Аванс не предусмотрен."
# (key, kind, title or None, line)
LINES: tuple[tuple[str, str, str | None, str], ...] = (
    ("преамбула", "preamble", None, HEAD),
    ("1", "section", "1. Предмет договора", "1. Предмет договора"),
    ("1.1", "clause", None, "1.1. Подрядчик выполняет работы по ремонту кровли."),
    ("2", "section", "2. Цена Договора", "2. Цена Договора"),
    ("2.1", "clause", None, "2.1. Цена Договора составляет 1 000 000 (один миллион) рублей, "
     "НДС 20% — 200 000 (двести тысяч) рублей."),
    ("3", "section", "3. Порядок оплаты", "3. Порядок оплаты"),
    ("3.1", "clause", None, PAY_DAYS),
    ("3.2", "clause", None, PAY_MONTH),
    ("3.3", "clause", None, NO_ADVANCE),
    ("4", "section", "4. Ответственность", "4. Ответственность"),
    ("4.1", "clause", None, "4.1. Стороны несут ответственность, НДС 10% не применяется."),
)


def _index(lines=LINES) -> tuple[verify.TextIndex, list[SectionHead]]:
    text = ""
    clauses: list[verify.ClauseRange] = []
    spans: list[tuple[int, int, int, int]] = []
    heads: list[SectionHead] = []
    for n, (key, kind, title, line) in enumerate(lines):
        start = len(text)
        text += line + "\n"
        clauses.append(verify.ClauseRange(key, kind, start, start + len(line)))
        spans.append((start, start + len(line), 1, n))
        if kind == "section":
            heads.append(SectionHead(kind, start, title))
    index = verify.TextIndex(text, len(text), clauses, spans, "0" * 64)
    return index, heads


def _no_payment_section() -> tuple[verify.TextIndex, list[SectionHead]]:
    return _index(tuple(
        (k, kind, "3. Обязанности сторон" if title == "3. Порядок оплаты" else title,
         "3. Обязанности сторон" if line == "3. Порядок оплаты" else line)
        for k, kind, title, line in LINES
    ))


def found(value: str, quote: str, clause: str | None = None) -> dict[str, Any]:
    return {"found": True, "value": value, "quote": quote, "clause": clause}


def payment(**fields: dict[str, Any]) -> str:
    data = json.loads(PAYMENT_NOT_FOUND)
    data.update(fields)
    return json.dumps(data, ensure_ascii=False)


def vat(**fields: dict[str, Any]) -> str:
    data = json.loads(VAT_NOT_FOUND)
    data.update(fields)
    return json.dumps(data, ensure_ascii=False)


CFG = dataclasses.replace(ExtractionSettings(), max_retries=0)


def ask(group, model: ScriptedModel, index_heads=None, cfg: ExtractionSettings = CFG):
    index, heads = index_heads or _index()
    client = llm.load_client(cfg, model.transport)
    return extraction._ask_group(group, client, cfg, index, heads)


def by_name(results: list[verify.FieldResult]) -> dict[str, verify.FieldResult]:
    return {r.field: r for r in results}


def user_text(request: dict[str, Any]) -> str:
    return request["messages"][1]["content"]


# --- requests -----------------------------------------------------------------------------


def test_at_most_two_group_requests() -> None:
    assert extraction.MAX_GROUP_REQUESTS == 2


def test_first_request_reads_the_payment_section_with_the_payment_prompt() -> None:
    model = ScriptedModel(payment=(payment(
        payment_days=found("10 (десяти)", PAY_DAYS[5:], "3.1"),
    ),), strict_payment=True)
    results, seconds = ask(PAYMENT, model)
    (request,) = model.payment_requests
    assert model.kinds == ["payment"]
    assert request["messages"][0]["content"].startswith(extraction_payment_prompt.SYSTEM_PROMPT)
    assert PAY_DAYS in user_text(request)
    assert HEAD not in user_text(request)
    assert "2.1. Цена Договора" not in user_text(request)
    assert "4.1." not in user_text(request)
    assert [r.field for r in results] == [f.name for f in PAYMENT_FIELDS]
    assert seconds is not None and seconds >= 0


def test_nothing_found_in_the_section_asks_once_more_over_the_whole_text() -> None:
    model = ScriptedModel(payment=(payment(), payment(
        advance_share=found("0", NO_ADVANCE[5:], "3.3"),
    )), strict_payment=True)
    results, _ = ask(PAYMENT, model)
    first, second = model.payment_requests
    assert HEAD not in user_text(first)
    assert HEAD in user_text(second)
    assert by_name(results)["advance_share"].result is Result.FOUND


def test_nothing_found_twice_stops_after_two_requests() -> None:
    model = ScriptedModel()  # every payment request gets «nothing found»
    results, _ = ask(PAYMENT, model)
    assert len(model.payment_requests) == 2
    assert {r.result for r in results} == {Result.NOT_FOUND}


def test_one_found_field_in_the_section_is_enough() -> None:
    model = ScriptedModel(payment=(payment(
        retention_share=found("5%", PAY_DAYS[5:], "3.1"),  # rejected, yet not «not found»
    ),), strict_payment=True)
    ask(PAYMENT, model)
    assert len(model.payment_requests) == 1


def test_no_payment_section_one_request_over_the_whole_text() -> None:
    model = ScriptedModel(payment=(payment(),), strict_payment=True)
    results, _ = ask(PAYMENT, model, _no_payment_section())
    (request,) = model.payment_requests
    assert HEAD in user_text(request)
    assert {r.result for r in results} == {Result.NOT_FOUND}


def test_each_group_reads_its_own_section() -> None:
    model = ScriptedModel(vat=(vat(),), payment=(payment(),))
    ask(VAT, model)
    ask(PAYMENT, model)
    vat_first = user_text(model.vat_requests[0])
    payment_first = user_text(model.payment_requests[0])
    assert "2.1. Цена Договора" in vat_first and PAY_DAYS not in vat_first
    assert PAY_DAYS in payment_first and "2.1. Цена Договора" not in payment_first


def test_too_long_text_without_a_section_fails_the_group_fields_without_a_request() -> None:
    model = ScriptedModel(strict_payment=True)
    cfg = dataclasses.replace(CFG, max_shown_chars=10)
    results, seconds = ask(PAYMENT, model, _no_payment_section(), cfg)
    assert model.payment_requests == [] and seconds is None
    assert [r.field for r in results] == [f.name for f in PAYMENT_FIELDS]
    assert {r.result for r in results} == {Result.FAILED}
    assert all(r.reason and r.reason.startswith("текст слишком длинный") for r in results)


def test_too_long_text_asks_only_the_section() -> None:
    model = ScriptedModel(payment=(payment(),), strict_payment=True)
    cfg = dataclasses.replace(CFG, max_shown_chars=10)
    ask(PAYMENT, model, cfg=cfg)
    assert len(model.payment_requests) == 1


# --- failures -----------------------------------------------------------------------------


def test_refused_request_fails_the_four_fields_and_does_not_repeat() -> None:
    model = ScriptedModel(payment=(httpx2.Response(400, json={"error": "bad"}),))
    results, seconds = ask(PAYMENT, model)
    assert len(model.payment_requests) == 1
    assert [r.field for r in results] == [f.name for f in PAYMENT_FIELDS]
    assert {r.result for r in results} == {Result.FAILED}
    assert all(r.reason for r in results)
    assert seconds is not None


def test_answer_out_of_form_fails_the_four_fields() -> None:
    model = ScriptedModel(payment=("not json",))
    results, _ = ask(PAYMENT, model)
    assert {r.result for r in results} == {Result.FAILED}
    assert all(r.reason and r.reason.startswith("ответ модели не по форме") for r in results)


def test_stopped_server_stops_the_group() -> None:
    model = ScriptedModel(payment=(httpx2.ConnectError("down"),))
    with pytest.raises(extraction._GroupStopped):
        ask(PAYMENT, model)


# --- every found field goes through check_field -------------------------------------------


def test_found_days_kind_and_zero_advance() -> None:
    model = ScriptedModel(payment=(payment(
        payment_days=found("10 (десяти)", PAY_DAYS[5:], "3.1"),
        payment_day_kind=found("рабочих", PAY_DAYS[5:], "3.1"),
        advance_share=found("0", NO_ADVANCE[5:], "3.3"),
    ),), strict_payment=True)
    got = by_name(ask(PAYMENT, model)[0])
    assert (got["payment_days"].result, got["payment_days"].value_normalized) == (
        Result.FOUND, "10"
    )
    assert got["payment_days"].clause_key == "3.1"
    assert (got["payment_day_kind"].result, got["payment_day_kind"].value_normalized) == (
        Result.FOUND, "рабочих"
    )
    assert (got["advance_share"].result, got["advance_share"].value_normalized) == (
        Result.FOUND, "0"
    )
    assert got["retention_share"].result is Result.NOT_FOUND


def test_day_kind_without_its_word_in_the_quote_is_rejected() -> None:
    quote = "Заказчик оплачивает выполненные работы в течение 10 (десяти)"
    model = ScriptedModel(payment=(payment(
        payment_day_kind=found("рабочих", quote, "3.1"),
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["payment_day_kind"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.NO_DAY_KIND_MARK)
    assert row.reason == "в цитате нет слова о виде дней"


def test_day_kind_outside_the_variants_is_rejected() -> None:
    model = ScriptedModel(payment=(payment(
        payment_day_kind=found("банковских", PAY_DAYS[5:], "3.1"),
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["payment_day_kind"]
    assert row.result is Result.REJECTED
    assert row.reason is not None and row.reason.startswith("значение не из вариантов")


def test_day_of_the_month_is_not_confirmed_by_the_quote() -> None:
    model = ScriptedModel(payment=(payment(
        payment_days=found("25", PAY_MONTH[5:], "3.2"),
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["payment_days"]
    assert (row.result, row.reason) == (Result.REJECTED, "значение не подтверждено цитатой")
    assert row.value_normalized is None and row.proposed_value == "25"


def test_quote_not_in_the_text_is_rejected() -> None:
    model = ScriptedModel(payment=(payment(
        advance_share=found("30%", "аванс 30% от цены", "3.3"),
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["advance_share"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.QUOTE_NOT_FOUND)


# --- the group «НДС и валюта» through the same function -----------------------------------


def test_vat_group_keeps_its_rate_conflict_check() -> None:
    quote = "НДС 20% — 200 000 (двести тысяч) рублей"
    model = ScriptedModel(vat=(vat(vat_rate=found("20%", quote, "2.1")),), strict_vat=True)
    results, _ = ask(VAT, model)
    assert [r.field for r in results] == [f.name for f in VAT_FIELDS]
    (request,) = model.vat_requests
    assert request["messages"][0]["content"].startswith(extraction_vat_prompt.SYSTEM_PROMPT)
    row = by_name(results)["vat_rate"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.RATE_CONFLICT)


def test_payment_group_has_no_rate_conflict_check() -> None:
    # the text states two VAT rates; the payment fields are not touched by that rule
    model = ScriptedModel(payment=(payment(
        payment_days=found("10 (десяти)", PAY_DAYS[5:], "3.1"),
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["payment_days"]
    assert row.result is Result.FOUND
