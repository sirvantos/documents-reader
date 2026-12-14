"""Scenarios of the group «Оплата» on synthetic contracts (feature 17, T017; quickstart Б).

The contracts of `tests/synthetic/make_payment.py` go through add, read, parse and extract
with a `ScriptedModel`; its answers are what a correct model would say (value as printed,
quote copied from the generated text). The prototype and «НДС и валюта» requests get
«nothing found». The checks are those of the program: the quote is located, the value is
confirmed in it, a flagged contradiction and a day count that is not a count are rejected.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from docreader.fields import FIELD_NAMES
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import NOT_FOUND, answer, field, field_rows
from tests.integration.test_extract_payment_group import PAYMENT_NAMES, payment
from tests.integration.test_read import add_files, stage
from tests.synthetic import make_payment as mp

NOTHING = answer(**dict.fromkeys(FIELD_NAMES, NOT_FOUND))
CONFLICT = "противоречие: в тексте несколько разных значений"

ADVANCE_30 = (
    "Авансовый платеж в размере 30% от цены Договора перечисляется после подписания Договора."
)
PAY_7 = "Оплата выполненных работ производится в течение 7 рабочих дней с даты подписания акта."
RETAIN_5 = "Гарантийное удержание в размере 5% от цены Договора возвращается после приёмки работ."
SPECIAL = (
    "Особая схема, в случае исключения из реестра МСП: оплата производится в течение "
    "15 (пятнадцати) календарных дней с даты подписания акта."
)

Run = Callable[..., dict[str, dict[str, Any]]]


def flagged(value: str, quote: str, clause: str) -> dict[str, Any]:
    return {**field(value, quote, clause), "conflict": True}


def add_payment(cli, folder: Path, variant: str) -> str:
    (doc,) = add_files(cli, folder, [partial(mp.make_payment_contract, variant=variant)])
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    return doc


@pytest.fixture
def run(cli, db, tmp_path, use_model) -> Run:
    """`run(variant, *answers)`: the contract through extract; the rows of the four fields.

    The answers are the group's scripted replies; a first reply of «nothing found» is followed
    by the second request over the whole text, so the tests give a reply per request.
    """

    def go(variant: str, *answers: str) -> dict[str, dict[str, Any]]:
        doc = add_payment(cli, tmp_path / "in", variant)
        use_model(ScriptedModel(NOTHING, payment=answers, strict_payment=True))
        result = cli("extract", doc, "--json")
        assert result.exit_code == 0, result.stderr
        return field_rows(db, doc, PAYMENT_NAMES)

    return go


# --- 1.1 the four fields in the section --------------------------------------------------


def test_1_1_four_fields_found_with_quote_and_clause(run) -> None:
    rows = run(
        "pay-base",
        payment(
            payment_days=field("7", PAY_7, "3.2"),
            payment_day_kind=field("рабочих", PAY_7, "3.2"),
            advance_share=field("30%", ADVANCE_30, "3.1"),
            retention_share=field("5%", RETAIN_5, "3.3"),
        ),
    )
    assert {n: (r["result"], r["value_normalized"]) for n, r in rows.items()} == {
        "payment_days": ("found", "7"),
        "payment_day_kind": ("found", "рабочих"),
        "advance_share": ("found", "30"),
        "retention_share": ("found", "5"),
    }
    clauses = {n: r["clause_key"] for n, r in rows.items()}
    assert clauses == {
        "payment_days": "3.2",
        "payment_day_kind": "3.2",
        "advance_share": "3.1",
        "retention_share": "3.3",
    }
    assert rows["payment_days"]["quote"].startswith("Оплата выполненных работ")
    assert all(r["page"] == 1 for r in rows.values())


# --- 1.2 the day count and the kind of days ----------------------------------------------


@pytest.mark.parametrize(
    ("variant", "value", "quote"),
    [
        ("pay-days-words", "7", "в течение семи (7) рабочих дней"),
        ("pay-days-paren", "7 (семи)", "в течение 7 (семи) рабочих дней"),
    ],
)
def test_1_2_days_in_words_and_brackets(run, variant, value, quote) -> None:
    rows = run(
        variant,
        payment(
            payment_days=field(value, quote, "3.2"),
            payment_day_kind=field("рабочих", quote, "3.2"),
        ),
    )
    assert (rows["payment_days"]["result"], rows["payment_days"]["value_normalized"]) == (
        "found",
        "7",
    )
    assert (rows["payment_day_kind"]["result"], rows["payment_day_kind"]["value_normalized"]) == (
        "found",
        "рабочих",
    )


def test_1_2_calendar_days(run) -> None:
    quote = "в течение 10 (десяти) календарных дней"
    rows = run(
        "pay-calendar",
        payment(
            payment_days=field("10 (десяти)", quote, "3.2"),
            payment_day_kind=field("календарных", quote, "3.2"),
        ),
    )
    assert rows["payment_days"]["value_normalized"] == "10"
    assert rows["payment_day_kind"]["value_normalized"] == "календарных"


# --- 1.3 the share in four spellings -----------------------------------------------------


@pytest.mark.parametrize(
    ("variant", "value", "quote"),
    [
        ("pay-base", "30%", "Авансовый платеж в размере 30% от цены Договора"),
        ("pay-percent-space", "30 %", "Авансовый платеж в размере 30 % от цены Договора"),
        (
            "pay-percent-words",
            "тридцать процентов",
            "Авансовый платеж в размере тридцать процентов от цены Договора",
        ),
        (
            "pay-percent-paren",
            "30 (тридцать) процентов",
            "Авансовый платеж в размере 30 (тридцать) процентов от цены Договора",
        ),
    ],
)
def test_1_3_share_spellings_give_thirty(run, variant, value, quote) -> None:
    rows = run(variant, payment(advance_share=field(value, quote, "3.1")))
    assert (rows["advance_share"]["result"], rows["advance_share"]["value_normalized"]) == (
        "found",
        "30",
    )


# --- 1.4 no field ------------------------------------------------------------------------


def test_1_4_no_field_is_not_found_and_stage_is_done(cli, db, tmp_path, use_model) -> None:
    doc = add_payment(cli, tmp_path / "in", "pay-none")
    # no section «Порядок оплаты» in this contract: one request over the whole text
    model = use_model(ScriptedModel(NOTHING, payment=(payment(),), strict_payment=True))
    assert cli("extract", doc, "--json").exit_code == 0
    rows = field_rows(db, doc, PAYMENT_NAMES)
    assert {r["result"] for r in rows.values()} == {"not_found"}
    assert all(r["value_normalized"] is None for r in rows.values())
    assert stage(db, doc, "extraction")[:2] == ("done", None)
    assert len(model.payment_requests) <= 1


# --- 3.1 the main scheme over the special one --------------------------------------------


def test_3_1_term_and_kind_come_from_the_main_scheme(run) -> None:
    quote = "в течение 7 рабочих дней"
    rows = run(
        "pay-two-schemes",
        payment(
            payment_days=field("7", quote, "3.2"),
            payment_day_kind=field("рабочих", quote, "3.2"),
        ),
    )
    assert rows["payment_days"]["value_normalized"] == "7"
    assert rows["payment_day_kind"]["value_normalized"] == "рабочих"
    assert rows["payment_days"]["clause_key"] == "3.2"
    assert "в случае" not in rows["payment_days"]["quote"]


# --- 3.2 «с учётом выплаченного аванса» is not an advance --------------------------------


def test_3_2_advance_carried_is_not_found(run) -> None:
    rows = run(
        "pay-advance-carried",
        payment(payment_days=field("7", "в течение 7 рабочих дней", "3.1")),
    )
    assert rows["advance_share"]["result"] == "not_found"
    assert rows["advance_share"]["value_normalized"] is None


# --- 3.3 «аванс не предусмотрен» is 0 ----------------------------------------------------


def test_3_3_advance_not_provided_is_zero_with_the_phrase(run) -> None:
    rows = run(
        "pay-advance-none",
        payment(advance_share=field("0", "Аванс не предусмотрен.", "3.1")),
    )
    row = rows["advance_share"]
    assert (row["result"], row["value_normalized"]) == ("found", "0")
    assert "не предусмотрен" in row["quote"]
    assert row["clause_key"] == "3.1"


# --- 3.4 the retention only in the special scheme ----------------------------------------


def test_3_4_retention_from_the_special_scheme_keeps_the_condition(run) -> None:
    quote = (
        "Особая схема, в случае исключения из реестра МСП: гарантийное удержание в размере "
        "2% от цены Договора"
    )
    rows = run("pay-retention-special", payment(retention_share=field("2%", quote, "3.3")))
    row = rows["retention_share"]
    assert (row["result"], row["value_normalized"]) == ("found", "2")
    assert "в случае" in row["quote"]


# --- 3.5 the parts of the advance --------------------------------------------------------


def test_3_5_advance_in_parts_is_rejected_as_contradiction_without_a_sum(run) -> None:
    quote = "Аванс 20% после подписания Договора, ещё 10% после поставки материалов."
    rows = run("pay-advance-parts", payment(advance_share=flagged("20%", quote, "3.1")))
    row = rows["advance_share"]
    assert row["result"] == "rejected"
    assert row["reason"] == CONFLICT
    assert row["value_normalized"] is None
    assert row["proposed_value"] == "20%"
    assert row["proposed_value"] != "30"


# --- 3.6 the term as a date --------------------------------------------------------------


def test_3_6_term_by_date_is_not_found_for_term_and_kind(run) -> None:
    rows = run("pay-term-date", payment(advance_share=field("30%", ADVANCE_30, "3.1")))
    assert rows["payment_days"]["result"] == "not_found"
    assert rows["payment_day_kind"]["result"] == "not_found"
    assert rows["advance_share"]["result"] == "found"


def test_3_6_the_day_of_the_month_given_as_a_term_is_rejected(run) -> None:
    quote = "Оплата производится не позднее 25 числа месяца, следующего за отчётным."
    rows = run(
        "pay-term-date",
        payment(
            payment_days=field("25", quote, "3.2"),
            payment_day_kind=field("рабочих", quote, "3.2"),
        ),
    )
    assert rows["payment_days"]["result"] == "rejected"
    assert rows["payment_days"]["value_normalized"] is None


# --- special cases -----------------------------------------------------------------------


def test_no_kind_of_days_keeps_the_term_and_leaves_the_kind_not_found(run) -> None:
    rows = run(
        "pay-no-kind",
        payment(
            payment_days=field("10", "в течение 10 дней с даты подписания акта", "3.2"),
        ),
    )
    assert (rows["payment_days"]["result"], rows["payment_days"]["value_normalized"]) == (
        "found",
        "10",
    )
    assert rows["payment_day_kind"]["result"] == "not_found"


def test_kind_without_the_word_in_the_quote_is_rejected(run) -> None:
    quote = "в течение 10 дней с даты подписания акта"
    rows = run(
        "pay-no-kind",
        payment(
            payment_days=field("10", quote, "3.2"),
            payment_day_kind=field("рабочих", quote, "3.2"),
        ),
    )
    assert rows["payment_day_kind"]["result"] == "rejected"
    assert rows["payment_day_kind"]["value_normalized"] is None


def test_advance_given_as_a_sum_is_not_found(run) -> None:
    rows = run(
        "pay-advance-sum",
        payment(payment_days=field("7", "в течение 7 рабочих дней", "3.2")),
    )
    assert rows["advance_share"]["result"] == "not_found"


def test_kind_not_from_the_list_is_rejected_as_not_from_the_choices(run) -> None:
    quote = "в течение 5 (пяти) банковских дней"
    rows = run(
        "pay-kind-other",
        payment(
            payment_days=field("5 (пяти)", quote, "3.2"),
            payment_day_kind=field("банковских", quote, "3.2"),
        ),
    )
    row = rows["payment_day_kind"]
    assert row["result"] == "rejected"
    assert row["reason"].startswith("значение не из вариантов")
    assert row["proposed_value"] == "банковских"
    assert row["value_normalized"] is None
    assert rows["payment_days"]["value_normalized"] == "5"


def test_stages_take_the_term_of_the_main_payment_not_of_the_advance(run) -> None:
    quote = (
        "Окончательная оплата выполненных работ производится в течение 14 (четырнадцати) "
        "календарных дней с даты подписания итогового акта."
    )
    rows = run(
        "pay-stages",
        payment(
            payment_days=field("14 (четырнадцати)", quote, "3.3"),
            payment_day_kind=field("календарных", quote, "3.3"),
        ),
    )
    assert rows["payment_days"]["value_normalized"] == "14"
    assert rows["payment_day_kind"]["value_normalized"] == "календарных"
    assert rows["payment_days"]["clause_key"] == "3.3"


def test_term_from_the_invoice_is_the_same_term_with_the_event_in_the_quote(run) -> None:
    quote = (
        "Оплата производится в течение 10 (десяти) рабочих дней с даты получения Заказчиком счёта."
    )
    rows = run(
        "pay-from-invoice",
        payment(
            payment_days=field("10 (десяти)", quote, "3.2"),
            payment_day_kind=field("рабочих", quote, "3.2"),
        ),
    )
    assert rows["payment_days"]["value_normalized"] == "10"
    assert rows["payment_day_kind"]["value_normalized"] == "рабочих"
    assert "счёта" in rows["payment_days"]["quote"]


def test_retention_written_twice_with_different_values_is_a_contradiction(run) -> None:
    rows = run("pay-retention-twice", payment(retention_share=flagged("5%", RETAIN_5, "3.3")))
    row = rows["retention_share"]
    assert row["result"] == "rejected"
    assert row["reason"] == CONFLICT
    assert row["proposed_value"] == "5%"
    assert row["value_normalized"] is None


# --- «не найдено» does not send a contract to review -------------------------------------


@pytest.mark.parametrize(
    ("variant", "found"),
    [
        ("pay-advance-carried", field("7", "в течение 7 рабочих дней", "3.1")),
        ("pay-advance-sum", field("7", "в течение 7 рабочих дней", "3.2")),
        ("pay-no-kind", field("10", "в течение 10 дней", "3.2")),
    ],
)
def test_not_found_fields_do_not_send_the_contract_to_review(
    cli, db, tmp_path, use_model, variant, found
) -> None:
    doc = add_payment(cli, tmp_path / "in", variant)
    reply = payment(payment_days=found)
    use_model(ScriptedModel(NOTHING, payment=(reply,), strict_payment=True))
    assert cli("extract", doc, "--json").exit_code == 0
    results = {r["result"] for r in field_rows(db, doc, PAYMENT_NAMES).values()}
    assert results == {"found", "not_found"}
    assert stage(db, doc, "extraction")[:2] == ("done", None)


def test_the_scenario_files_are_the_truth_files(tmp_path) -> None:
    """The variants used here exist and have a truth file (a guard against a renamed variant)."""
    names = {p.stem for p in mp.make_payment_contracts(tmp_path)}
    assert {"pay-base", "pay-none", "pay-term-date", "pay-retention-twice"} <= names
    truth = json.loads((tmp_path / "pay-base.truth.json").read_text(encoding="utf-8"))
    assert set(truth["fields"]) == set(PAYMENT_NAMES)
