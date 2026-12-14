"""The rule `value_in_range` and the statuses of the group «Оплата» (feature 17, T013, R-8).

`advance_share` and `retention_share` are shares of 0–100 inclusive, `payment_days` is above
zero; a missing value is `not_applied` (`no_value`). `kind_valid` covers the four fields by
`EXTRACTED_NAMES`; `vat_rate` keeps only `vat_rate_listed`; no payment field is required.
"""

from __future__ import annotations

import pytest

from docreader.checks import (
    CHECKS_VERSION,
    REASON_LABELS,
    RULES,
    DocFields,
    FieldRow,
    FieldStatus,
    RuleCheck,
    RuleOutcome,
    apply,
    evaluate_document,
    reason_text,
)
from docreader.fields import EXTRACTED_NAMES, PAYMENT_FIELDS
from tests.unit.test_checks_rules import (
    CLEAN,
    NOT_APPLIED,
    NOT_FOUND,
    PASSED,
    SETTINGS,
    VAT,
    VIOLATED,
    found,
)

RANGED = ("payment_days", "advance_share", "retention_share")
PAYMENT_NAMES = tuple(f.name for f in PAYMENT_FIELDS)

PAYMENT = {
    "payment_days": found("10 (десять) рабочих дней", "10", "в течение 10 (десяти) рабочих дней"),
    "payment_day_kind": found("рабочих", "рабочих", "в течение 10 (десяти) рабочих дней"),
    "advance_share": found("30%", "30", "аванс в размере 30% от цены Договора"),
    "retention_share": found("5%", "5", "гарантийное удержание 5% от стоимости работ"),
}


def paid(**rows: FieldRow) -> DocFields:
    """A contract with the prototype, the VAT group and the payment group rows."""
    return DocFields({**CLEAN, **VAT, **PAYMENT, **rows}, "")


def without_payment() -> DocFields:
    return DocFields({**CLEAN, **VAT}, "")


def range_of(d: DocFields) -> dict[str, RuleCheck]:
    return apply("value_in_range", d, SETTINGS)


# --- the rule ----------------------------------------------------------------------------------


def test_rule_is_registered_over_three_fields() -> None:
    by_code = {r.code: r.fields for r in RULES}
    assert set(by_code["value_in_range"]) == {*RANGED, "warranty_works_months"}
    assert "vat_rate" not in by_code["value_in_range"]
    assert "payment_day_kind" not in by_code["value_in_range"]


def test_values_in_range_pass() -> None:
    assert range_of(paid()) == {**dict.fromkeys(RANGED, RuleCheck(PASSED, None)),
                                "warranty_works_months": RuleCheck(NOT_APPLIED, "no_value")}


@pytest.mark.parametrize("share", ["0", "100", "12.5", "0.5", "99.99"])
@pytest.mark.parametrize("name", ["advance_share", "retention_share"])
def test_share_bounds_are_inclusive(name: str, share: str) -> None:
    got = range_of(paid(**{name: found(f"{share}%", share)}))
    assert got[name] == RuleCheck(PASSED, None)


@pytest.mark.parametrize("share", ["100.01", "150", "-1", "-0.5"])
@pytest.mark.parametrize("name", ["advance_share", "retention_share"])
def test_share_outside_bounds_is_violated(name: str, share: str) -> None:
    got = range_of(paid(**{name: found(f"{share}%", share)}))
    assert got[name] == RuleCheck(VIOLATED, "out_of_range")
    other = next(n for n in RANGED if n != name)
    assert got[other].outcome is PASSED  # the other fields keep their own outcome


@pytest.mark.parametrize(("days", "outcome"), [("1", PASSED), ("365", PASSED), ("0", VIOLATED),
                                               ("-5", VIOLATED)])
def test_payment_days_above_zero(days: str, outcome: RuleOutcome) -> None:
    got = range_of(paid(payment_days=found(f"{days} дней", days)))
    assert got["payment_days"].outcome is outcome
    if outcome is VIOLATED:
        assert got["payment_days"].reason == "out_of_range"


@pytest.mark.parametrize("name", RANGED)
def test_no_value_is_not_applied(name: str) -> None:
    assert range_of(paid(**{name: NOT_FOUND}))[name] == RuleCheck(NOT_APPLIED, "no_value")


def test_contract_without_payment_rows_is_not_applied() -> None:
    assert range_of(without_payment()) == dict.fromkeys(
        (*RANGED, "warranty_works_months"), RuleCheck(NOT_APPLIED, "no_value")
    )


def test_reason_label_in_russian() -> None:
    assert REASON_LABELS["out_of_range"] == "вне допустимых пределов"
    assert reason_text("value_in_range:out_of_range") == (
        "value_in_range:out_of_range (вне допустимых пределов)"
    )


# --- the other rules ---------------------------------------------------------------------------


def test_kind_valid_covers_the_four_fields() -> None:
    got = apply("kind_valid", paid(), SETTINGS)
    assert set(got) == set(EXTRACTED_NAMES)
    for name in PAYMENT_NAMES:
        assert got[name] == RuleCheck(PASSED, None), name


def test_kind_valid_without_payment_rows() -> None:
    got = apply("kind_valid", without_payment(), SETTINGS)
    for name in PAYMENT_NAMES:
        assert got[name] == RuleCheck(NOT_APPLIED, "no_value"), name


def test_vat_rate_keeps_its_rule() -> None:
    by_code = {r.code: r.fields for r in RULES}
    assert by_code["vat_rate_listed"] == ("vat_rate",)
    assert [r.code for r in RULES if "vat_rate" in r.fields] == ["kind_valid", "vat_rate_listed"]
    rate = found("150%", "150")
    assert apply("vat_rate_listed", paid(vat_rate=rate), SETTINGS)["vat_rate"] == RuleCheck(
        VIOLATED, "rate_not_listed"
    )


def test_no_payment_field_is_required() -> None:
    required = next(r for r in RULES if r.code == "required")
    assert not set(PAYMENT_NAMES) & set(required.fields)


def test_rules_version() -> None:
    assert CHECKS_VERSION == "18.1"


# --- statuses ----------------------------------------------------------------------------------


def test_clean_payment_fields_are_accepted() -> None:
    got = evaluate_document(paid(), SETTINGS)
    for name in PAYMENT_NAMES:
        assert got[name].status.status is FieldStatus.ACCEPTED, name
        assert got[name].status.reasons == ()


def test_out_of_range_needs_review_with_the_reason() -> None:
    got = evaluate_document(paid(advance_share=found("130%", "130")), SETTINGS)
    assert got["advance_share"].status.status is FieldStatus.NEEDS_REVIEW
    assert got["advance_share"].status.reasons == ("value_in_range:out_of_range",)
    assert got["retention_share"].status.status is FieldStatus.ACCEPTED


@pytest.mark.parametrize("name", PAYMENT_NAMES)
def test_not_found_needs_no_review(name: str) -> None:
    got = evaluate_document(paid(**{name: NOT_FOUND}), SETTINGS)
    assert got[name].status.status is FieldStatus.NOT_FOUND
    assert got[name].status.reasons == ()


@pytest.mark.parametrize("name", PAYMENT_NAMES)
def test_rejected_keeps_its_status(name: str) -> None:
    rejected = FieldRow("rejected", None, None, None, "")
    got = evaluate_document(paid(**{name: rejected}), SETTINGS)
    assert got[name].status.status is FieldStatus.REJECTED
    assert got[name].status.reasons == ("extraction:rejected",)


def test_statuses_only_for_present_rows() -> None:
    got = evaluate_document(without_payment(), SETTINGS)
    assert not set(PAYMENT_NAMES) & set(got)
    assert set(evaluate_document(paid(), SETTINGS)) == set(EXTRACTED_NAMES) - {
        "work_end_date", "warranty_works_months", "performance_security_amount"
    }
