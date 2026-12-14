"""The shared answer class with the contradiction flag (feature 18, T006; research R-1).

`extraction_prompt.ConflictFieldAnswer(FieldAnswer)` carries `conflict: bool = False`; the
payment group's `PaymentFieldAnswer` inherits it, and `extraction._ask_group` passes the flag
of any answer of that class to `verify.check_conflict`, not only of the payment group. The
answer schemas, and so the hashes of the prompts 05.1, 16.1 and 17.1, do not change.
"""

from __future__ import annotations

import dataclasses

from pydantic import BaseModel, ConfigDict

from docreader import (
    extraction_payment_prompt,
    extraction_prompt,
    extraction_vat_prompt,
    verify,
)
from docreader.extraction_groups import PAYMENT, VAT
from docreader.fields import Result
from tests.fakes.llm import ScriptedModel
from tests.unit.test_extraction_group_ask import NO_ADVANCE, PAY_DAYS, ask, by_name, found, payment

# The hashes before the move (feature 17 state); the move must not change any of them.
PROTOTYPE_SHA256 = "fccff4c79e09e9e6a74ee8a4b2629f165dc676b71c0b84a70605813bbac4527e"
VAT_SHA256 = "7118342cff077ab84924f59343308e4ab51a0feac4f2e28f0ddcbaa2afa74b98"
PAYMENT_SHA256 = "38a2baaf7e4f140bc441d5e45e6b1fd4fe573aa3f386de2c75cd94919a16c505"


def _conflict_class() -> type[extraction_prompt.FieldAnswer]:
    cls = getattr(extraction_prompt, "ConflictFieldAnswer", None)
    assert cls is not None, "extraction_prompt.ConflictFieldAnswer is missing"
    return cls


# --- the class ------------------------------------------------------------------------------


def test_conflict_answer_is_a_field_answer_with_the_flag_off_by_default() -> None:
    cls = _conflict_class()
    assert issubclass(cls, extraction_prompt.FieldAnswer)
    answer = cls.model_validate({"found": True, "value": "1", "quote": "q", "clause": "1"})
    assert answer.conflict is False  # type: ignore[attr-defined]  # checked through getattr above
    flagged = cls.model_validate({"found": True, "conflict": True})
    assert flagged.conflict is True  # type: ignore[attr-defined]  # checked through getattr above


def test_conflict_answer_adds_only_the_flag() -> None:
    cls = _conflict_class()
    assert list(cls.model_fields) == [*extraction_prompt.FieldAnswer.model_fields, "conflict"]


def test_payment_answer_inherits_the_flag_and_keeps_its_docstring() -> None:
    cls = _conflict_class()
    payment_cls = extraction_payment_prompt.PaymentFieldAnswer
    assert issubclass(payment_cls, cls)
    assert "conflict" not in vars(payment_cls).get("__annotations__", {})
    assert list(payment_cls.model_fields) == list(cls.model_fields)
    assert payment_cls.__doc__ == (
        "The model's answer for one field of the group, with the conflict flag."
    )


def test_plain_field_answer_has_no_flag() -> None:
    assert "conflict" not in extraction_prompt.FieldAnswer.model_fields


# --- the prompts do not change ----------------------------------------------------------------


def test_prompt_hashes_do_not_change() -> None:
    assert extraction_prompt.prompt_sha256() == PROTOTYPE_SHA256
    assert extraction_vat_prompt.prompt_sha256() == VAT_SHA256
    assert extraction_payment_prompt.prompt_sha256() == PAYMENT_SHA256


def test_payment_answer_schema_names_its_own_class() -> None:
    defs = extraction_payment_prompt.PaymentAnswer.model_json_schema()["$defs"]
    assert list(defs) == ["PaymentFieldAnswer"]
    assert set(defs["PaymentFieldAnswer"]["properties"]) == {
        "found", "value", "quote", "clause", "conflict"
    }


# --- _ask_group passes the flag of any conflict answer ----------------------------------------


def _other_group():
    """The payment group with an answer class of another group derived from the shared one."""
    base = _conflict_class()
    other_field = type("OtherFieldAnswer", (base,), {"__doc__": "Another group's answer."})
    annotations = {name: other_field for name in PAYMENT.answer.model_fields}
    other = type(
        "OtherAnswer",
        (BaseModel,),
        {"__annotations__": annotations, "model_config": ConfigDict(extra="ignore")},
    )
    return dataclasses.replace(PAYMENT, answer=other)


def test_flag_of_another_group_answer_gives_a_contradiction() -> None:
    model = ScriptedModel(payment=(payment(
        advance_share={**found("0", NO_ADVANCE[5:], "3.3"), "conflict": True},
    ),), strict_payment=True)
    row = by_name(ask(_other_group(), model)[0])["advance_share"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.CONFLICT)
    assert row.proposed_value == "0"
    assert row.proposed_quote == NO_ADVANCE[5:]
    assert row.value_normalized is None


def test_another_group_answer_without_the_flag_stays_found() -> None:
    model = ScriptedModel(payment=(payment(
        payment_days={**found("10 (десяти)", PAY_DAYS[5:], "3.1"), "conflict": False},
    ),), strict_payment=True)
    row = by_name(ask(_other_group(), model)[0])["payment_days"]
    assert (row.result, row.value_normalized) == (Result.FOUND, "10")


def test_payment_flag_still_gives_a_contradiction() -> None:
    model = ScriptedModel(payment=(payment(
        advance_share={**found("0", NO_ADVANCE[5:], "3.3"), "conflict": True},
    ),), strict_payment=True)
    row = by_name(ask(PAYMENT, model)[0])["advance_share"]
    assert (row.result, row.reason) == (Result.REJECTED, verify.CONFLICT)


def test_answer_without_the_class_ignores_a_conflict_key() -> None:
    # VAT answers are plain FieldAnswer: an extra "conflict" key is dropped by the schema
    quote = "Цена Договора составляет 1 000 000 (один миллион) рублей"
    model = ScriptedModel(vat=(
        '{"vat_rate": {"found": false}, "vat_amount": {"found": false}, '
        '"currency": {"found": true, "value": "рублей", "quote": "' + quote + '", '
        '"clause": "2.1", "conflict": true}}',
    ), strict_vat=True)
    row = by_name(ask(VAT, model)[0])["currency"]
    assert row.reason != verify.CONFLICT
