"""The rules of feature 06 on values built in the test, no database (T008, T010).

Interface (research R-2): `checks.DocFields(rows, text)` — the six `FieldRow`s of a
contract (`result`, `value_text`, `value_normalized`, `quote`, `after`: the text right
after the value) and its clean text; `checks.apply(code, doc, settings)` runs one rule of
`checks.RULES` and returns `{field: RuleCheck(outcome, reason)}` for each field of the rule;
`checks.RULES` holds every rule once, in order.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from docreader.checks import RULES, DocFields, FieldRow, RuleCheck, RuleOutcome, apply
from docreader.config import CheckSettings

PASSED, VIOLATED, NOT_APPLIED = RuleOutcome.PASSED, RuleOutcome.VIOLATED, RuleOutcome.NOT_APPLIED
SETTINGS = CheckSettings()


def found(value_text: str, normalized: str, quote: str = "", after: str = "") -> FieldRow:
    return FieldRow("found", value_text, normalized, quote or value_text, after)


NOT_FOUND = FieldRow("not_found", None, None, None, "")

CLEAN = {
    "contract_number": found("№ Р-1/2026", "Р-1/2026"),
    "customer_name_short": found("ООО «Альфа»", 'ООО "Альфа"'),
    "contractor_name_short": found("ООО «Бета»", 'ООО "Бета"'),
    "amount_without_vat": found(
        "1 000 000 (один миллион) рублей 00 копеек", "1000000.00",
        "Цена составляет 1 000 000 (один миллион) рублей 00 копеек без учёта НДС, НДС (20%)",
    ),
    "amount_with_vat": found(
        "1 200 000 (один миллион двести тысяч) рублей 00 копеек", "1200000.00",
        "всего с учётом НДС 1 200 000 (один миллион двести тысяч) рублей 00 копеек",
    ),
    "contract_end_date": found("«31» декабря 2027 г.", "2027-12-31"),
}


# The group «НДС и валюта» (feature 16) of the clean contract.
VAT = {
    "vat_rate": found("20%", "20", "НДС (20%) — 200 000 (двести тысяч) рублей 00 копеек"),
    "vat_amount": found(
        "200 000 (двести тысяч) рублей 00 копеек", "200000.00",
        "НДС (20%) — 200 000 (двести тысяч) рублей 00 копеек",
    ),
    "currency": found("рублей", "RUB", "1 000 000 (один миллион) рублей 00 копеек"),
}


def doc(text: str = "", **rows: FieldRow) -> DocFields:
    """A contract with the six prototype rows only (not yet given the group)."""
    return DocFields({**CLEAN, **rows}, text)


def full(text: str = "", **rows: FieldRow) -> DocFields:
    """A contract with the prototype rows and the three rows of the group."""
    return DocFields({**CLEAN, **VAT, **rows}, text)


def check(code: str, d: DocFields, settings: CheckSettings = SETTINGS) -> dict[str, RuleCheck]:
    return apply(code, d, settings)


def test_registry_has_each_rule_once() -> None:
    codes = [r.code for r in RULES]
    assert len(codes) == len(set(codes))
    assert {"amount_positive", "amount_words", "vat_consistent", "end_date_range",
            "parties_differ", "required", "kind_valid"} <= set(codes)


def test_clean_contract_violates_no_rule() -> None:
    # feature 16: a rule on the group fields is not applied without their rows, and the
    # fallback amount check names the source of its rate even when it passes
    for d in (doc(), full()):
        for rule in RULES:
            for field, result in apply(rule.code, d, SETTINGS).items():
                assert result.outcome is not VIOLATED, (rule.code, field, result)
                if result.outcome is PASSED and rule.code != "vat_consistent":
                    assert result.reason is None, (rule.code, field, result)


# --- amount_positive -----------------------------------------------------------------------


def test_amount_not_above_zero_is_violated() -> None:
    got = check("amount_positive", doc(amount_without_vat=found("0 рублей", "0.00")))
    assert got["amount_without_vat"] == RuleCheck(VIOLATED, "not_positive")
    assert got["amount_with_vat"].outcome is PASSED


def test_amount_positive_not_applied_without_a_value() -> None:
    got = check("amount_positive", doc(amount_with_vat=NOT_FOUND))
    assert got["amount_with_vat"] == RuleCheck(NOT_APPLIED, "no_value")


# --- parties_differ -----------------------------------------------------------------------


def test_same_parties_are_violated_on_both() -> None:
    got = check("parties_differ", doc(contractor_name_short=found("ООО «Альфа»", 'ООО "Альфа"')))
    assert got == {
        "customer_name_short": RuleCheck(VIOLATED, "same_parties"),
        "contractor_name_short": RuleCheck(VIOLATED, "same_parties"),
    }


def test_same_party_by_the_feature_02_name_rule() -> None:
    # a spelled-out legal form is the same party as its abbreviation (values.same_value)
    spelled = found("общество с ограниченной ответственностью «Альфа»",
                    'общество с ограниченной ответственностью "Альфа"')
    got = check("parties_differ", doc(contractor_name_short=spelled))
    assert got["contractor_name_short"].outcome is VIOLATED


def test_parties_differ_not_applied_with_one_party() -> None:
    got = check("parties_differ", doc(contractor_name_short=NOT_FOUND))
    assert got["customer_name_short"] == RuleCheck(NOT_APPLIED, "one_party")
    assert got["contractor_name_short"] == RuleCheck(NOT_APPLIED, "one_party")


# --- required --------------------------------------------------------------------------------


def test_required_fields_are_the_five_and_currency() -> None:
    got = check("required", doc())
    assert set(got) == {"contract_number", "customer_name_short", "contractor_name_short",
                        "amount_without_vat", "amount_with_vat", "currency"}


@pytest.mark.parametrize("field", ["contract_number", "customer_name_short", "amount_with_vat"])
def test_required_field_not_found_is_violated(field: str) -> None:
    got = check("required", doc(**{field: NOT_FOUND}))
    assert got[field] == RuleCheck(VIOLATED, "required_missing")


def test_required_ignores_rejected_and_failed() -> None:
    # their status comes from the extraction (research R-6), not from this rule
    rejected = replace(NOT_FOUND, result="rejected")
    got = check("required", doc(amount_with_vat=rejected))
    assert got["amount_with_vat"].outcome is PASSED


# --- kind_valid ------------------------------------------------------------------------------


def test_value_that_does_not_fit_its_kind_is_violated() -> None:
    got = check("kind_valid", doc(contract_end_date=found("тридцатое", "2027-13-45")))
    assert got["contract_end_date"] == RuleCheck(VIOLATED, "kind_invalid")
    assert got["amount_with_vat"].outcome is PASSED


def test_kind_valid_not_applied_without_a_value() -> None:
    got = check("kind_valid", doc(contract_end_date=NOT_FOUND))
    assert got["contract_end_date"] == RuleCheck(NOT_APPLIED, "no_value")
    assert len(got) == 16  # the six prototype fields and the groups (features 16, 17, 18)
    assert got["currency"] == RuleCheck(NOT_APPLIED, "no_value")  # no group rows yet


# --- end_date_range --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "outcome"),
    [
        ("2027-12-31", PASSED),
        ("2015-01-01", PASSED),  # bounds are inclusive
        ("2040-12-31", PASSED),
        ("2020-06-30", PASSED),  # in the past is not a violation
        ("2014-12-31", VIOLATED),
        ("2045-12-31", VIOLATED),
    ],
)
def test_end_date_range(value: str, outcome: RuleOutcome) -> None:
    got = check("end_date_range", doc(contract_end_date=found("дата", value)))
    assert got["contract_end_date"].outcome is outcome
    if outcome is VIOLATED:
        assert got["contract_end_date"].reason == "date_out_of_range"


def test_end_date_bounds_come_from_the_settings() -> None:
    narrow = CheckSettings(end_date_min="2028-01-01", end_date_max="2030-12-31")
    got = check("end_date_range", doc(), narrow)
    assert got["contract_end_date"] == RuleCheck(VIOLATED, "date_out_of_range")


def test_end_date_range_not_applied_without_a_date() -> None:
    got = check("end_date_range", doc(contract_end_date=NOT_FOUND))
    assert got["contract_end_date"] == RuleCheck(NOT_APPLIED, "no_value")


# --- amount_words (T010, research R-3) ------------------------------------------------------


def test_words_equal_to_the_roubles_pass() -> None:
    got = check("amount_words", doc())
    assert got == {"amount_without_vat": RuleCheck(PASSED, None),
                   "amount_with_vat": RuleCheck(PASSED, None),
                   "vat_amount": RuleCheck(NOT_APPLIED, "no_value"),
                   "performance_security_amount": RuleCheck(NOT_APPLIED, "no_value")}


def test_words_that_differ_are_violated() -> None:
    wrong = found("1 000 000 (один миллион сто тысяч) рублей 00 копеек", "1000000.00")
    got = check("amount_words", doc(amount_without_vat=wrong))
    assert got["amount_without_vat"] == RuleCheck(VIOLATED, "words_differ")
    assert got["amount_with_vat"].outcome is PASSED


def test_words_right_after_the_value_are_read() -> None:
    row = found("1 000 000", "1000000.00", after=" (один миллион сто тысяч) рублей")
    assert check("amount_words", doc(amount_without_vat=row))["amount_without_vat"] == (
        RuleCheck(VIOLATED, "words_differ")
    )


def test_words_with_kopecks_and_abbreviations_compare_the_roubles() -> None:
    kopecks = found("1 000 000,20 (один миллион рублей двадцать копеек)", "1000000.20")
    short = found("1 200 000 (один миллион двести тысяч руб. 00 коп.)", "1200000.00")
    got = check("amount_words", doc(amount_without_vat=kopecks, amount_with_vat=short))
    assert got["amount_without_vat"].outcome is PASSED
    assert got["amount_with_vat"].outcome is PASSED


def test_words_of_another_amount_are_not_taken() -> None:
    # the bracket after «НДС (20%) — 200 000» belongs to the VAT amount, not to this one
    after = " без учёта НДС, НДС (20%) — 200 000 (двести тысяч)"
    row = found("1 000 000 рублей", "1000000.00", after=after)
    assert check("amount_words", doc(amount_without_vat=row))["amount_without_vat"] == (
        RuleCheck(NOT_APPLIED, "no_words")
    )


def test_unreadable_words_are_violated() -> None:
    row = found("1 000 000 (один мильон) рублей", "1000000.00")
    assert check("amount_words", doc(amount_without_vat=row))["amount_without_vat"] == (
        RuleCheck(VIOLATED, "words_unreadable")
    )


def test_amount_words_not_applied_without_a_value() -> None:
    got = check("amount_words", doc(amount_with_vat=NOT_FOUND))
    assert got["amount_with_vat"] == RuleCheck(NOT_APPLIED, "no_value")


# --- vat_consistent (T010, research R-4) ----------------------------------------------------


def test_vat_consistent_to_the_kopeck() -> None:
    assert check("vat_consistent", doc()) == {
        "amount_without_vat": RuleCheck(PASSED, "rate_source:quote"),
        "amount_with_vat": RuleCheck(PASSED, "rate_source:quote"),
    }


def test_vat_mismatch_is_violated_on_both() -> None:
    got = check("vat_consistent", doc(amount_with_vat=found("1 250 000", "1250000.00")))
    assert got == {
        "amount_without_vat": RuleCheck(VIOLATED, "vat_mismatch;rate_source:quote"),
        "amount_with_vat": RuleCheck(VIOLATED, "vat_mismatch;rate_source:quote"),
    }


def test_one_kopeck_off_is_a_mismatch() -> None:
    got = check("vat_consistent", doc(amount_with_vat=found("1 200 000,01", "1200000.01")))
    assert got["amount_with_vat"] == RuleCheck(VIOLATED, "vat_mismatch;rate_source:quote")


def test_rounding_half_up_to_the_kopeck() -> None:
    # 100.03 × 1.2 = 120.036 → 120.04
    rows = {"amount_without_vat": found("100,03", "100.03", "100,03 без НДС, НДС (20%)"),
            "amount_with_vat": found("120,04", "120.04")}
    assert check("vat_consistent", doc(**rows))["amount_with_vat"].outcome is PASSED


def test_the_rate_written_in_the_quotes_is_used() -> None:
    rows = {
        "amount_without_vat": found("1 000 000", "1000000.00", "1 000 000 без НДС, НДС (10%)"),
        "amount_with_vat": found("1 100 000", "1100000.00", "всего с НДС 1 100 000"),
    }
    assert check("vat_consistent", doc(**rows))["amount_with_vat"].outcome is PASSED


def test_the_default_rate_comes_from_the_settings() -> None:
    rows = {
        "amount_without_vat": found("1 000 000", "1000000.00", "1 000 000 без НДС"),
        "amount_with_vat": found("1 180 000", "1180000.00", "всего 1 180 000"),
    }
    assert check("vat_consistent", doc(**rows))["amount_with_vat"].outcome is VIOLATED
    eighteen = CheckSettings(vat_rate=18.0)
    assert check("vat_consistent", doc(**rows), eighteen)["amount_with_vat"].outcome is PASSED


def test_one_amount_and_exempt_are_not_applied() -> None:
    got = check("vat_consistent", doc(amount_with_vat=NOT_FOUND))
    assert got["amount_without_vat"] == RuleCheck(NOT_APPLIED, "one_amount")
    exempt = doc("Цена составляет 900 000 рублей, НДС не облагается.", amount_with_vat=NOT_FOUND)
    got = check("vat_consistent", exempt)
    assert got == {"amount_without_vat": RuleCheck(NOT_APPLIED, "exempt"),
                   "amount_with_vat": RuleCheck(NOT_APPLIED, "exempt")}


# --- feature 16: the group «НДС и валюта» (T018; research R-6) -------------------------------

EXEMPT_RATE = found("не облагается", "0", "НДС не облагается")


def test_checks_version() -> None:
    from docreader.checks import CHECKS_VERSION

    assert CHECKS_VERSION == "18.1"


def test_registry_has_the_new_rules() -> None:
    codes = [r.code for r in RULES]
    assert {"vat_amount_matches", "with_vat_sum", "vat_rate_listed", "currency_rub"} <= set(codes)
    by_code = {r.code: r.fields for r in RULES}
    assert by_code["vat_amount_matches"] == ("vat_amount",)
    assert by_code["with_vat_sum"] == ("amount_with_vat",)
    assert by_code["vat_rate_listed"] == ("vat_rate",)
    assert by_code["vat_consistent"] == ("amount_without_vat", "amount_with_vat")
    assert set(by_code["kind_valid"]) >= {"vat_rate", "vat_amount", "currency"}
    assert "vat_amount" in by_code["amount_positive"]
    assert "vat_rate" not in by_code["amount_positive"]
    assert "vat_amount" in by_code["amount_words"]
    assert "vat_rate" not in by_code["amount_words"]


# vat_amount_matches: VAT = without × rate / 100, half up to the kopeck, exactly


def test_vat_amount_matches() -> None:
    assert check("vat_amount_matches", full()) == {"vat_amount": RuleCheck(PASSED, None)}


def test_vat_amount_one_kopeck_off_is_violated() -> None:
    got = check("vat_amount_matches", full(vat_amount=found("200 000,01", "200000.01")))
    assert got == {"vat_amount": RuleCheck(VIOLATED, "vat_mismatch_amount")}


def test_vat_amount_rounds_half_up() -> None:
    # 100.03 × 20 / 100 = 20.006 → 20.01; 0.25 × 50 / 100 = 0.125 → 0.13
    rows = {"amount_without_vat": found("100,03", "100.03"), "vat_amount": found("20,01", "20.01")}
    assert check("vat_amount_matches", full(**rows))["vat_amount"].outcome is PASSED
    rows = {"amount_without_vat": found("0,25", "0.25"), "vat_rate": found("50%", "50"),
            "vat_amount": found("0,13", "0.13")}
    assert check("vat_amount_matches", full(**rows))["vat_amount"].outcome is PASSED


def test_vat_amount_uses_the_extracted_rate_not_the_setting() -> None:
    rows = {"vat_rate": found("10%", "10"), "vat_amount": found("100 000", "100000.00")}
    assert check("vat_amount_matches", full(**rows))["vat_amount"].outcome is PASSED
    twenty = CheckSettings(vat_rate=20.0)
    assert check("vat_amount_matches", full(**rows), twenty)["vat_amount"].outcome is PASSED


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        ({"vat_amount": NOT_FOUND}, "no_value"),
        ({"amount_without_vat": NOT_FOUND}, "one_amount"),
        ({"vat_rate": NOT_FOUND}, "no_rate"),
        ({"vat_rate": EXEMPT_RATE}, "exempt"),
    ],
)
def test_vat_amount_not_applied(rows: dict[str, FieldRow], reason: str) -> None:
    assert check("vat_amount_matches", full(**rows)) == {
        "vat_amount": RuleCheck(NOT_APPLIED, reason)
    }


def test_vat_amount_not_applied_without_the_group() -> None:
    assert check("vat_amount_matches", doc()) == {"vat_amount": RuleCheck(NOT_APPLIED, "no_value")}


# with_vat_sum: with VAT = without + VAT, exactly


def test_with_vat_sum() -> None:
    assert check("with_vat_sum", full()) == {"amount_with_vat": RuleCheck(PASSED, None)}


def test_with_vat_sum_one_kopeck_off_is_violated() -> None:
    got = check("with_vat_sum", full(amount_with_vat=found("1 200 000,01", "1200000.01")))
    assert got == {"amount_with_vat": RuleCheck(VIOLATED, "sum_mismatch")}


def test_with_vat_sum_applies_without_a_rate() -> None:
    assert check("with_vat_sum", full(vat_rate=NOT_FOUND))["amount_with_vat"].outcome is PASSED


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        ({"vat_amount": NOT_FOUND}, "one_amount"),
        ({"amount_without_vat": NOT_FOUND}, "one_amount"),
        ({"amount_with_vat": NOT_FOUND}, "no_value"),
        ({"vat_rate": EXEMPT_RATE}, "exempt"),
    ],
)
def test_with_vat_sum_not_applied(rows: dict[str, FieldRow], reason: str) -> None:
    assert check("with_vat_sum", full(**rows)) == {
        "amount_with_vat": RuleCheck(NOT_APPLIED, reason)
    }


# vat_consistent: the fallback of feature 06, only without the VAT amount (FR-003a)


def test_fallback_not_applied_when_the_vat_amount_is_found() -> None:
    got = check("vat_consistent", full(amount_with_vat=found("1 250 000", "1250000.00")))
    assert got == dict.fromkeys(
        ("amount_without_vat", "amount_with_vat"), RuleCheck(NOT_APPLIED, "vat_amount_found")
    )


def test_fallback_uses_the_extracted_rate_first() -> None:
    rows = {
        "vat_amount": NOT_FOUND,
        "vat_rate": found("10%", "10", "НДС 10%"),
        "amount_with_vat": found("1 100 000", "1100000.00", "всего 1 100 000"),
    }
    got = check("vat_consistent", full(**rows))
    assert got["amount_with_vat"] == RuleCheck(PASSED, "rate_source:extracted")


def test_fallback_mismatch_names_the_extracted_rate() -> None:
    # the quote of the amount says 20%, the extracted rate 10%: the extracted one is used
    rows = {"vat_amount": NOT_FOUND, "vat_rate": found("10%", "10", "НДС 10%")}
    got = check("vat_consistent", full(**rows))
    assert got["amount_with_vat"] == RuleCheck(VIOLATED, "vat_mismatch;rate_source:extracted")


def test_fallback_rate_from_the_quotes_then_the_setting() -> None:
    rows = {"vat_amount": NOT_FOUND, "vat_rate": NOT_FOUND}
    assert check("vat_consistent", full(**rows))["amount_with_vat"] == RuleCheck(
        PASSED, "rate_source:quote"
    )
    plain = {
        **rows,
        "amount_without_vat": found("1 000 000", "1000000.00", "1 000 000 без НДС"),
        "amount_with_vat": found("1 200 000", "1200000.00", "всего 1 200 000"),
    }
    assert check("vat_consistent", full(**plain))["amount_with_vat"] == RuleCheck(
        PASSED, "rate_source:setting"
    )


def test_fallback_without_the_group_rows_is_feature_06() -> None:
    plain = {
        "amount_without_vat": found("1 000 000", "1000000.00", "1 000 000 без НДС"),
        "amount_with_vat": found("1 180 000", "1180000.00", "всего 1 180 000"),
    }
    got = check("vat_consistent", doc(**plain), CheckSettings(vat_rate=18.0))
    assert got["amount_with_vat"] == RuleCheck(PASSED, "rate_source:setting")


def test_zero_rate_turns_off_every_arithmetic_check() -> None:
    d = full(vat_rate=EXEMPT_RATE, vat_amount=NOT_FOUND)
    assert check("vat_consistent", d)["amount_without_vat"] == RuleCheck(NOT_APPLIED, "exempt")
    assert check("vat_consistent", d)["amount_with_vat"] == RuleCheck(NOT_APPLIED, "exempt")
    assert check("vat_amount_matches", d)["vat_amount"].outcome is NOT_APPLIED
    assert check("with_vat_sum", d)["amount_with_vat"].outcome is NOT_APPLIED
    found_amount = full(vat_rate=EXEMPT_RATE, vat_amount=found("0 рублей", "0.00"))
    assert check("vat_amount_matches", found_amount)["vat_amount"] == RuleCheck(
        NOT_APPLIED, "exempt"
    )
    assert check("with_vat_sum", found_amount)["amount_with_vat"] == RuleCheck(
        NOT_APPLIED, "exempt"
    )


def test_exempt_phrase_counts_only_without_a_rate() -> None:
    text = "Цена 1 000 000 рублей, НДС не облагается."
    rows = {"vat_amount": NOT_FOUND, "amount_with_vat": found("1 250 000", "1250000.00")}
    # a rate ≠ 0 was extracted: the phrase does not turn the check off
    got = check("vat_consistent", full(text, **rows))
    assert got["amount_with_vat"].outcome is VIOLATED
    # no rate: the phrase in the text still means «no VAT» (research R-5)
    got = check("vat_consistent", full(text, **{**rows, "vat_rate": NOT_FOUND}))
    assert got["amount_with_vat"] == RuleCheck(NOT_APPLIED, "exempt")


@pytest.mark.parametrize(
    "phrase",
    ["не является плательщиком НДС", "применяет упрощённую систему налогообложения"],
)
def test_exempt_phrases_are_the_values_constant(phrase: str) -> None:
    rows = {"vat_amount": NOT_FOUND, "vat_rate": NOT_FOUND,
            "amount_with_vat": found("1 250 000", "1250000.00")}
    got = check("vat_consistent", full(f"Подрядчик {phrase}.", **rows))
    assert got["amount_with_vat"] == RuleCheck(NOT_APPLIED, "exempt")


# vat_rate_listed


@pytest.mark.parametrize("rate", ["0", "10", "20", "22"])
def test_listed_rate_passes(rate: str) -> None:
    got = check("vat_rate_listed", full(vat_rate=found(f"{rate}%", rate)))
    assert got == {"vat_rate": RuleCheck(PASSED, None)}


@pytest.mark.parametrize("rate", ["18", "5.5", "12"])
def test_rate_not_in_the_list_is_violated(rate: str) -> None:
    got = check("vat_rate_listed", full(vat_rate=found(f"{rate}%", rate)))
    assert got == {"vat_rate": RuleCheck(VIOLATED, "rate_not_listed")}


def test_list_comes_from_the_settings() -> None:
    eighteen = full(vat_rate=found("18%", "18"))
    got = check("vat_rate_listed", eighteen, CheckSettings(vat_rates=(18.0,)))
    assert got["vat_rate"].outcome is PASSED
    half = full(vat_rate=found("5,5%", "5.5"))
    assert check("vat_rate_listed", half, CheckSettings(vat_rates=(5.5,)))["vat_rate"].outcome is (
        PASSED
    )


def test_rate_listed_not_applied_without_a_rate() -> None:
    assert check("vat_rate_listed", full(vat_rate=NOT_FOUND)) == {
        "vat_rate": RuleCheck(NOT_APPLIED, "no_value")
    }
    assert check("vat_rate_listed", doc()) == {"vat_rate": RuleCheck(NOT_APPLIED, "no_value")}


# required, kind_valid, amount rules on the group


def test_currency_not_found_is_required_missing() -> None:
    got = check("required", full(currency=NOT_FOUND))
    assert got["currency"] == RuleCheck(VIOLATED, "required_missing")


def test_rate_and_vat_amount_are_not_required() -> None:
    got = check("required", full(vat_rate=NOT_FOUND, vat_amount=NOT_FOUND))
    assert "vat_rate" not in got and "vat_amount" not in got
    assert all(c.outcome is PASSED for c in got.values())


def test_required_without_the_group_rows_is_not_applied() -> None:
    assert check("required", doc())["currency"] == RuleCheck(NOT_APPLIED, "no_value")


def test_kind_valid_on_the_group() -> None:
    got = check("kind_valid", full())
    assert all(got[n].outcome is PASSED for n in ("vat_rate", "vat_amount", "currency"))
    got = check("kind_valid", full(currency=found("доллары", "USD")))
    assert got["currency"] == RuleCheck(VIOLATED, "kind_invalid")


def test_amount_positive_and_words_on_the_vat_amount() -> None:
    got = check("amount_positive", full(vat_amount=found("0 рублей", "0.00")))
    assert got["vat_amount"] == RuleCheck(VIOLATED, "not_positive")
    words = found("200 000 (двести тысяч) рублей 00 копеек", "200000.00")
    assert check("amount_words", full(vat_amount=words))["vat_amount"].outcome is PASSED
    wrong = found("200 000 (триста тысяч) рублей 00 копеек", "200000.00")
    assert check("amount_words", full(vat_amount=wrong))["vat_amount"] == RuleCheck(
        VIOLATED, "words_differ"
    )


# currency_rub (US3, T022): a price not in roubles needs review (FR-004)


def test_currency_rub_passes() -> None:
    assert check("currency_rub", full()) == {"currency": RuleCheck(PASSED, None)}


def test_other_currency_is_violated() -> None:
    got = check("currency_rub", full(currency=found("долларов США", "иное")))
    assert got == {"currency": RuleCheck(VIOLATED, "currency_not_rub")}


def test_currency_rub_not_applied_without_a_value() -> None:
    assert check("currency_rub", full(currency=NOT_FOUND)) == {"currency": RuleCheck(
        NOT_APPLIED, "no_value"
    )}
    assert check("currency_rub", doc()) == {"currency": RuleCheck(NOT_APPLIED, "no_value")}


def test_other_currency_status_needs_review_with_the_reason() -> None:
    from docreader.checks import FieldStatus, evaluate_document

    got = evaluate_document(full(currency=found("евро", "иное")), SETTINGS)
    assert got["currency"].status.status is FieldStatus.NEEDS_REVIEW
    assert got["currency"].status.reasons == ("currency_rub:currency_not_rub",)


def test_reason_labels_in_russian() -> None:
    from docreader.checks import REASON_LABELS

    assert REASON_LABELS["currency_not_rub"] == "валюта не соответствует допущению"
    assert REASON_LABELS["rate_not_listed"] == "ставка не из списка"


def test_field_status_line_names_the_reason_in_words() -> None:
    from docreader.fieldview import FieldStatusView
    from docreader.render import field_status_line

    view = FieldStatusView("needs_review", ("currency_rub:currency_not_rub",), None, None, True)
    line = field_status_line(view)
    assert "currency_rub:currency_not_rub (валюта не соответствует допущению)" in line


def test_spelled_percent_is_not_compared_with_its_figures() -> None:
    # «20 (двадцать пять) процентов» — the spelling of a rate is not checked in this feature
    rate = found("20 (двадцать пять) процентов", "20")
    for rule in RULES:
        if "vat_rate" in rule.fields:
            assert check(rule.code, full(vat_rate=rate))["vat_rate"].outcome is not VIOLATED
