"""The rules and statuses of the group «Сроки и гарантия» (feature 18, T012, research R-7).

`work_end_before_contract_end` marks `work_end_date` later than `contract_end_date` (equal or
earlier passes; a missing date is `not_applied` / `no_value`); `warranty_works_months` is above
zero with no upper bound (`value_in_range`); `performance_security_amount` is a sum
(`amount_positive`, `amount_words`); none of the three is required (FR-008).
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
    apply,
    evaluate_document,
    reason_text,
)
from docreader.fields import EXTRACTED_NAMES, TERMS_FIELDS
from tests.unit.test_checks_range import PAYMENT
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

TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)
RULE = "work_end_before_contract_end"
SECURITY = "performance_security_amount"

SECURITY_TEXT = (
    "4 146 474 (четыре миллиона сто сорок шесть тысяч четыреста семьдесят четыре) рубля 12 копеек"
)
TERMS = {
    "work_end_date": found(
        "31 октября 2027 г.", "2027-10-31", "выполнить работы до 31 октября 2027 г."
    ),
    "warranty_works_months": found(
        "24 (двадцать четыре) месяца", "24",
        "гарантийный срок на работы 24 (двадцать четыре) месяца",
    ),
    SECURITY: found(
        SECURITY_TEXT, "4146474.12", f"обеспечение исполнения в размере {SECURITY_TEXT}"
    ),
}


def termed(**rows: FieldRow) -> DocFields:
    """A contract with every group: prototype (ends 2027-12-31), VAT, payment and terms."""
    return DocFields({**CLEAN, **VAT, **PAYMENT, **TERMS, **rows}, "")


def without_terms() -> DocFields:
    return DocFields({**CLEAN, **VAT, **PAYMENT}, "")


def date_rule(d: DocFields) -> dict[str, RuleCheck]:
    return apply(RULE, d, SETTINGS)


# --- the registry ------------------------------------------------------------------------------


def test_rule_is_registered_after_end_date_range_over_work_end_date_only() -> None:
    codes = [r.code for r in RULES]
    assert codes.index(RULE) == codes.index("end_date_range") + 1
    assert next(r.fields for r in RULES if r.code == RULE) == ("work_end_date",)


def test_rules_of_each_new_field() -> None:
    def rules_of(name: str) -> list[str]:
        return [r.code for r in RULES if name in r.fields]

    assert rules_of("work_end_date") == ["kind_valid", RULE]
    assert rules_of("warranty_works_months") == ["kind_valid", "value_in_range"]
    assert rules_of(SECURITY) == ["kind_valid", "amount_positive", "amount_words"]


def test_contract_end_date_keeps_its_rules() -> None:
    assert [r.code for r in RULES if "contract_end_date" in r.fields] == [
        "kind_valid", "end_date_range"
    ]


def test_no_terms_field_is_required() -> None:
    required = next(r for r in RULES if r.code == "required")
    assert not set(TERMS_NAMES) & set(required.fields)


def test_rules_version() -> None:
    assert CHECKS_VERSION == "18.1"


# --- work_end_before_contract_end (scenarios 2.1–2.3) ------------------------------------------


@pytest.mark.parametrize("work_end", ["2027-12-31", "2027-10-31", "2026-01-01"])
def test_work_end_on_or_before_contract_end_passes(work_end: str) -> None:
    got = date_rule(termed(work_end_date=found(work_end, work_end)))
    assert got == {"work_end_date": RuleCheck(PASSED, None)}


@pytest.mark.parametrize("work_end", ["2028-01-01", "2030-06-30"])
def test_work_end_after_contract_end_is_violated(work_end: str) -> None:
    got = date_rule(termed(work_end_date=found(work_end, work_end)))
    assert got == {"work_end_date": RuleCheck(VIOLATED, "work_after_contract_end")}


@pytest.mark.parametrize(
    "rows",
    [
        {"work_end_date": NOT_FOUND},
        {"contract_end_date": NOT_FOUND},
        {"work_end_date": NOT_FOUND, "contract_end_date": NOT_FOUND},
        {"contract_end_date": FieldRow("rejected", None, None, None, "")},
    ],
)
def test_a_missing_date_is_not_applied(rows: dict[str, FieldRow]) -> None:
    assert date_rule(termed(**rows)) == {"work_end_date": RuleCheck(NOT_APPLIED, "no_value")}


def test_contract_without_terms_rows_is_not_applied() -> None:
    assert date_rule(without_terms()) == {"work_end_date": RuleCheck(NOT_APPLIED, "no_value")}


def test_reason_label_in_russian() -> None:
    assert REASON_LABELS["work_after_contract_end"] == "срок работ позже окончания договора"
    assert reason_text(f"{RULE}:work_after_contract_end") == (
        f"{RULE}:work_after_contract_end (срок работ позже окончания договора)"
    )


# --- warranty: above zero, no upper bound (scenario 2.4) ---------------------------------------


@pytest.mark.parametrize("months", ["1", "24", "60", "1200", "999999"])
def test_warranty_above_zero_passes(months: str) -> None:
    got = apply("value_in_range", termed(warranty_works_months=found(months, months)), SETTINGS)
    assert got["warranty_works_months"] == RuleCheck(PASSED, None)


@pytest.mark.parametrize("months", ["0", "-1", "-24"])
def test_warranty_zero_or_less_is_out_of_range(months: str) -> None:
    got = apply("value_in_range", termed(warranty_works_months=found(months, months)), SETTINGS)
    assert got["warranty_works_months"] == RuleCheck(VIOLATED, "out_of_range")
    assert got["payment_days"].outcome is PASSED  # the payment bounds keep their outcome


def test_warranty_not_found_is_not_applied() -> None:
    got = apply("value_in_range", termed(warranty_works_months=NOT_FOUND), SETTINGS)
    assert got["warranty_works_months"] == RuleCheck(NOT_APPLIED, "no_value")


# --- performance security: amount_positive and amount_words (scenarios 2.4, 2.5) ---------------


@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_security_zero_or_less_is_not_positive(amount: str) -> None:
    got = apply("amount_positive", termed(**{SECURITY: found(amount, amount)}), SETTINGS)
    assert got[SECURITY] == RuleCheck(VIOLATED, "not_positive")


@pytest.mark.parametrize("amount", ["0.01", "4146474.12", "999999999999.99"])
def test_security_of_any_size_above_zero_passes(amount: str) -> None:
    got = apply("amount_positive", termed(**{SECURITY: found(amount, amount)}), SETTINGS)
    assert got[SECURITY] == RuleCheck(PASSED, None)


def test_security_words_match_the_digits() -> None:
    assert apply("amount_words", termed(), SETTINGS)[SECURITY] == RuleCheck(PASSED, None)


def test_security_words_differ_from_the_digits() -> None:
    wrong = "4 146 474 (четыре миллиона сто сорок тысяч) рубля 12 копеек"
    got = apply("amount_words", termed(**{SECURITY: found(wrong, "4146474.12")}), SETTINGS)
    assert got[SECURITY] == RuleCheck(VIOLATED, "words_differ")


def test_security_without_words_is_not_applied() -> None:
    plain = found("4 146 474,12 руб.", "4146474.12")
    got = apply("amount_words", termed(**{SECURITY: plain}), SETTINGS)
    assert got[SECURITY] == RuleCheck(NOT_APPLIED, "no_words")


@pytest.mark.parametrize("code", ["amount_positive", "amount_words"])
def test_security_not_found_is_not_applied(code: str) -> None:
    got = apply(code, termed(**{SECURITY: NOT_FOUND}), SETTINGS)
    assert got[SECURITY] == RuleCheck(NOT_APPLIED, "no_value")


# --- kind_valid --------------------------------------------------------------------------------


def test_kind_valid_covers_the_three_fields() -> None:
    got = apply("kind_valid", termed(), SETTINGS)
    assert set(got) == set(EXTRACTED_NAMES)
    for name in TERMS_NAMES:
        assert got[name] == RuleCheck(PASSED, None), name


def test_kind_valid_without_terms_rows() -> None:
    got = apply("kind_valid", without_terms(), SETTINGS)
    for name in TERMS_NAMES:
        assert got[name] == RuleCheck(NOT_APPLIED, "no_value"), name


# --- statuses (scenarios 2.1–2.6) --------------------------------------------------------------


def test_clean_terms_fields_are_accepted() -> None:
    got = evaluate_document(termed(), SETTINGS)
    for name in TERMS_NAMES:
        assert got[name].status.status is FieldStatus.ACCEPTED, name
        assert got[name].status.reasons == ()


def test_work_after_contract_needs_review_only_on_work_end_date() -> None:
    got = evaluate_document(termed(work_end_date=found("2028-03-01", "2028-03-01")), SETTINGS)
    assert got["work_end_date"].status.status is FieldStatus.NEEDS_REVIEW
    assert got["work_end_date"].status.reasons == (f"{RULE}:work_after_contract_end",)
    assert got["contract_end_date"].status.status is FieldStatus.ACCEPTED
    assert RULE not in got["contract_end_date"].checks


def test_zero_warranty_needs_review() -> None:
    got = evaluate_document(termed(warranty_works_months=found("0", "0")), SETTINGS)
    assert got["warranty_works_months"].status.status is FieldStatus.NEEDS_REVIEW
    assert got["warranty_works_months"].status.reasons == ("value_in_range:out_of_range",)


def test_zero_security_needs_review() -> None:
    got = evaluate_document(termed(**{SECURITY: found("0.00", "0.00")}), SETTINGS)
    assert got[SECURITY].status.status is FieldStatus.NEEDS_REVIEW
    assert got[SECURITY].status.reasons == ("amount_positive:not_positive",)


@pytest.mark.parametrize("name", TERMS_NAMES)
def test_not_found_needs_no_review(name: str) -> None:
    got = evaluate_document(termed(**{name: NOT_FOUND}), SETTINGS)
    assert got[name].status.status is FieldStatus.NOT_FOUND
    assert got[name].status.reasons == ()


def test_all_three_not_found_leave_every_status_unchanged() -> None:
    none = dict.fromkeys(TERMS_NAMES, NOT_FOUND)
    got = evaluate_document(termed(**none), SETTINGS)
    before = evaluate_document(without_terms(), SETTINGS)
    for name, ev in before.items():
        assert got[name].status == ev.status, name


@pytest.mark.parametrize("name", TERMS_NAMES)
def test_rejected_keeps_its_status(name: str) -> None:
    rejected = FieldRow("rejected", None, None, None, "")
    got = evaluate_document(termed(**{name: rejected}), SETTINGS)
    assert got[name].status.status is FieldStatus.REJECTED
    assert got[name].status.reasons == ("extraction:rejected",)
    assert all(c.outcome is NOT_APPLIED for c in got[name].checks.values())


def test_statuses_only_for_present_rows() -> None:
    assert not set(TERMS_NAMES) & set(evaluate_document(without_terms(), SETTINGS))
    assert set(evaluate_document(termed(), SETTINGS)) == set(EXTRACTED_NAMES)
