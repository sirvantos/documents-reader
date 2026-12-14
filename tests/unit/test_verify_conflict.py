"""The contradiction flag of the model's answer (feature 17, T015; research R-6, FR-009).

`verify.check_conflict(result, answer_conflict)`: a found field whose answer carries
`conflict` becomes `rejected` with the reason «противоречие: в тексте несколько разных
значений»; the proposed value and the quote stay for the review; parts are never summed.
Without the flag the result is unchanged. `extraction._ask_group` only passes the flag of
the answer through; the VAT-rate contradiction check of feature 16 works as before.
"""

from __future__ import annotations

from typing import Any

from docreader import verify
from docreader.extraction_groups import PAYMENT, VAT
from docreader.fields import Result
from tests.fakes.llm import ScriptedModel
from tests.unit.test_extraction_group_ask import (
    NO_ADVANCE,
    PAY_DAYS,
    ask,
    by_name,
    found,
    payment,
    vat,
)

PARTS = "20% после подписания, ещё 10% после поставки материалов"


def _found(field: str = "advance_share", value: str = "20") -> verify.FieldResult:
    return verify.FieldResult(
        field,
        Result.FOUND,
        value_text="20%",
        value_normalized=value,
        quote=PARTS,
        quote_start=100,
        quote_end=100 + len(PARTS),
        clause_key="3.4",
        page=2,
        pages=(2,),
        proposed_value="20%",
        proposed_clause="п. 3.4",
    )


def conflicted(value: str, quote: str, clause: str) -> dict[str, Any]:
    return {**found(value, quote, clause), "conflict": True}


# --- check_conflict ---------------------------------------------------------------------------


def test_reason_text() -> None:
    assert verify.CONFLICT == "противоречие: в тексте несколько разных значений"


def test_found_field_with_the_flag_is_rejected_as_a_contradiction() -> None:
    row = verify.check_conflict(_found(), True)
    assert (row.field, row.result, row.reason) == (
        "advance_share", Result.REJECTED, verify.CONFLICT
    )


def test_contradiction_keeps_the_proposed_value_the_quote_and_the_clause() -> None:
    row = verify.check_conflict(_found(), True)
    assert row.proposed_value == "20%"
    assert row.proposed_quote == PARTS
    assert row.proposed_clause == "п. 3.4"


def test_contradiction_has_no_value_so_parts_are_not_summed() -> None:
    row = verify.check_conflict(_found(), True)
    assert row.value_normalized is None and row.value_text is None
    assert row.quote is None and row.clause_key is None and row.page is None
    assert "30" not in (row.proposed_value or "")


def test_without_the_flag_the_result_is_unchanged() -> None:
    result = _found()
    assert verify.check_conflict(result, False) is result


def test_flag_on_a_not_found_field_changes_nothing() -> None:
    result = verify.FieldResult("advance_share", Result.NOT_FOUND)
    assert verify.check_conflict(result, True) is result


def test_flag_on_an_already_rejected_field_keeps_its_own_reason() -> None:
    result = verify.FieldResult(
        "retention_share", Result.REJECTED, reason=verify.QUOTE_NOT_FOUND, proposed_value="5"
    )
    assert verify.check_conflict(result, True) is result


def test_flag_on_a_failed_field_changes_nothing() -> None:
    (result,) = verify.failed_results("сбой", list(PAYMENT.fields)[:1])
    assert verify.check_conflict(result, True) is result


def test_any_field_with_the_flag_is_a_contradiction() -> None:
    for field in ("payment_days", "payment_day_kind", "retention_share"):
        row = verify.check_conflict(_found(field), True)
        assert (row.field, row.result, row.reason) == (field, Result.REJECTED, verify.CONFLICT)


# --- _ask_group passes the flag of the answer -------------------------------------------------


def test_answer_with_the_flag_gives_a_contradiction_through_the_group_request() -> None:
    model = ScriptedModel(payment=(payment(
        advance_share=conflicted(value="0", quote=NO_ADVANCE[5:], clause="3.3"),
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["advance_share"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.CONFLICT)
    assert row.proposed_value == "0"
    assert row.proposed_quote == NO_ADVANCE[5:]
    assert row.value_normalized is None


def test_flag_on_a_field_the_quote_does_not_confirm_keeps_the_check_reason() -> None:
    model = ScriptedModel(payment=(payment(
        advance_share=conflicted(value="30%", quote="аванс 30% от цены", clause="3.3"),
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["advance_share"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.QUOTE_NOT_FOUND)


def test_answer_without_the_flag_stays_found() -> None:
    model = ScriptedModel(payment=(payment(
        payment_days={**found("10 (десяти)", PAY_DAYS[5:], "3.1"), "conflict": False},
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["payment_days"]
    assert (row.result, row.value_normalized) == (Result.FOUND, "10")


def test_vat_rate_contradiction_works_as_before() -> None:
    quote = "НДС 20% — 200 000 (двести тысяч) рублей"
    model = ScriptedModel(vat=(vat(vat_rate=found("20%", quote, "2.1")),), strict_vat=True)
    row = by_name(ask(VAT, model)[0])["vat_rate"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.RATE_CONFLICT)
    assert row.proposed_value == "20%" and row.proposed_quote == quote
