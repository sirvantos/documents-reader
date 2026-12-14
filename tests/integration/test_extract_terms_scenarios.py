"""Scenarios of the group «Сроки и гарантия» on synthetic contracts (feature 24, T015; quickstart Б)

The contracts of `tests/synthetic/make_terms.py` go through add, read, parse and extract with a
`ScriptedModel`; its answers are what a correct model would say (value as printed, quote copied
from the generated text, the clause number of the quoted line). The prototype, «НДС и валюта» and
«Оплата» requests get their default answers. The checks are those of the program: the quote is
located, the value is confirmed in it and reduced to a date, an integer or a sum; a flagged
contradiction is rejected with the first value proposed and no sum computed (FR-009).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import (
    NOTHING,
    TERMS_NAMES,
    add_files,
    field,
    field_rows,
    said,
    stage,
    terms,
)
from tests.integration.extraction_fixtures import terms_clause as clause_of
from tests.integration.extraction_fixtures import terms_expect as expect
from tests.integration.extraction_fixtures import terms_quote as quote_of
from tests.synthetic import make_terms as mt

CONFLICT = "противоречие: в тексте несколько разных значений"
NOT_INTEGER = "значение не приводится к целому числу"
CONFIRMED = "значение не подтверждено цитатой"

Run = Callable[..., dict[str, dict[str, Any]]]
Rows = dict[str, dict[str, Any]]


def flagged(value: str, quote: str, clause: str) -> dict[str, Any]:
    return {**field(value, quote, clause), "conflict": True}


def squeeze(text: str | None) -> str:
    return " ".join((text or "").split())


def line_with(variant: str, needle: str) -> tuple[str, str]:
    """(quote, clause) of the one line of the contract that holds `needle`."""
    (line,) = (ln for page in mt.terms_pages(variant) for ln in page if needle in ln)
    match = re.match(r"(\d+\.\d+)\.\s+(.*)", line)
    assert match is not None
    return match.group(2), match.group(1)


def add_terms(cli, folder: Path, variant: str) -> str:
    (doc,) = add_files(cli, folder, [partial(mt.make_terms_contract, variant=variant)])
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    return doc


@pytest.fixture
def run(cli, db, tmp_path, use_model) -> Run:
    """`run(variant, *answers)`: the contract through extract; the rows of the three fields.

    A first reply of «nothing found» is followed by a second request over the whole text, so
    the tests give a reply per request (strict model).
    """

    def go(variant: str, *answers: str) -> Rows:
        doc = add_terms(cli, tmp_path / "in", variant)
        use_model(ScriptedModel(NOTHING, terms=answers, strict_terms=True))
        result = cli("extract", doc, "--json")
        assert result.exit_code == 0, result.stderr
        return field_rows(db, doc, TERMS_NAMES)

    return go


def assert_matches_truth(variant: str, rows: Rows, names: tuple[str, ...] = TERMS_NAMES) -> None:
    """Result, normalized value and (for «rejected») reason of the rows are the truth's."""
    for name in names:
        want = expect(variant, name)
        row = rows[name]
        assert row["result"] == want["result"], name
        assert row["value_normalized"] == want["value_normalized"], name
        if want["result"] == "rejected":
            assert row["reason"] == want["reason"], name


def assert_quotes_from_text(variant: str, rows: Rows) -> None:
    """SC-001: every found value has the quote of its line of the text and the clause number."""
    for name, row in rows.items():
        if row["result"] != "found":
            continue
        assert squeeze(row["quote"]) == quote_of(variant, name), name
        assert row["clause_key"] == clause_of(variant, name), name


# --- 1.1 the three fields in the sections ------------------------------------------------


def test_1_1_three_fields_found_with_quote_and_clause(run) -> None:
    v = "date-words"
    rows = run(
        v,
        terms(
            work_end_date=said(v, "work_end_date", "31 декабря 2025 г."),
            warranty_works_months=said(v, "warranty_works_months", "60 месяцев"),
            performance_security_amount=said(
                v, "performance_security_amount", "4 146 474 рубля 12 копеек"
            ),
        ),
    )
    assert_matches_truth(v, rows)
    assert {n: r["value_normalized"] for n, r in rows.items()} == {
        "work_end_date": "2025-12-31",
        "warranty_works_months": "60",
        "performance_security_amount": "4146474.12",
    }
    assert_quotes_from_text(v, rows)
    assert {n: r["clause_key"] for n, r in rows.items()} == {
        "work_end_date": "3.1", "warranty_works_months": "4.1",
        "performance_security_amount": "5.1",
    }


def test_1_1_the_first_request_has_the_three_sections_in_text_order(
    cli, db, tmp_path, use_model
) -> None:
    v = "date-words"
    doc = add_terms(cli, tmp_path / "in", v)
    model = use_model(ScriptedModel(
        NOTHING,
        terms=(terms(work_end_date=said(v, "work_end_date", "31 декабря 2025 г.")),),
        strict_terms=True,
    ))
    assert cli("extract", doc, "--json").exit_code == 0
    (request,) = model.terms_requests
    user = request["messages"][1]["content"]
    work = user.index("Работы выполняются и передаются")
    warranty = user.index("Подрядчик гарантирует качество")
    security = user.index("Обеспечение исполнения Договора предоставляется")
    assert work < warranty < security
    assert "ДОГОВОР ПОДРЯДА" not in user


# --- 1.2 the warranty term in months ----------------------------------------------------


@pytest.mark.parametrize(
    ("variant", "value", "months"),
    [
        ("warranty-60-months", "60 месяцев", "60"),
        ("warranty-60-paren", "60 (шестьдесят) месяцев", "60"),
        ("warranty-60-words", "шестьдесят месяцев", "60"),
        ("warranty-5-years", "5 (пять) лет", "60"),
        ("warranty-2-5-years", "2,5 года", "30"),
        ("warranty-2y-6m", "2 года и 6 месяцев", "30"),
    ],
)
def test_1_2_warranty_spellings_give_months(run, variant, value, months) -> None:
    rows = run(variant, terms(warranty_works_months=said(variant, "warranty_works_months", value)))
    assert (rows["warranty_works_months"]["result"],
            rows["warranty_works_months"]["value_normalized"]) == ("found", months)
    assert_matches_truth(variant, rows, ("warranty_works_months",))
    assert_quotes_from_text(variant, rows)


# --- 1.3 the work end date in three spellings --------------------------------------------


@pytest.mark.parametrize(
    ("variant", "value"),
    [
        ("date-words", "31 декабря 2025 г."),
        ("date-dots", "31.12.2025"),
        ("date-year-word", "31 декабря 2025 года"),
    ],
)
def test_1_3_date_spellings_give_the_same_date(run, variant, value) -> None:
    rows = run(variant, terms(work_end_date=said(variant, "work_end_date", value)))
    assert (rows["work_end_date"]["result"], rows["work_end_date"]["value_normalized"]) == (
        "found", "2025-12-31",
    )
    assert_quotes_from_text(variant, rows)


# --- 1.4 nothing found -------------------------------------------------------------------


def test_1_4_nothing_found_is_not_found_and_the_stage_is_done(
    cli, db, tmp_path, use_model
) -> None:
    doc = add_terms(cli, tmp_path / "in", "security-not-provided")
    # the sections gave nothing: one more request over the whole text, then no third
    model = use_model(ScriptedModel(NOTHING, terms=(terms(), terms()), strict_terms=True))
    assert cli("extract", doc, "--json").exit_code == 0
    rows = field_rows(db, doc, TERMS_NAMES)
    assert {r["result"] for r in rows.values()} == {"not_found"}
    assert all(r["value_normalized"] is None for r in rows.values())
    assert stage(db, doc, "extraction")[:2] == ("done", None)
    assert len(model.terms_requests) == 2


# --- 3.1 the warranty on works over the warranty on equipment ----------------------------


def test_3_1_the_warranty_on_works_is_sixty(run) -> None:
    v = "warranty-works-60-equipment-36"
    rows = run(v, terms(warranty_works_months=said(v, "warranty_works_months", "60 месяцев")))
    assert (rows["warranty_works_months"]["result"],
            rows["warranty_works_months"]["value_normalized"]) == ("found", "60")
    assert_matches_truth(v, rows, ("warranty_works_months",))
    assert "оборудование" not in rows["warranty_works_months"]["quote"]


def test_3_1_sixty_with_the_equipment_quote_is_not_confirmed(run) -> None:
    v = "warranty-works-60-equipment-36"
    equipment, _ = line_with(v, "оборудование")
    rows = run(v, terms(warranty_works_months=field("60 месяцев", equipment, "4.2")))
    row = rows["warranty_works_months"]
    assert row["result"] == "rejected"
    assert row["reason"] == CONFIRMED
    assert row["value_normalized"] is None


def test_3_1_thirty_six_with_the_quote_of_sixty_is_not_confirmed(run) -> None:
    v = "warranty-works-60-equipment-36"
    rows = run(v, terms(warranty_works_months=field(
        "36 месяцев", quote_of(v, "warranty_works_months"), "4.1"
    )))
    row = rows["warranty_works_months"]
    assert row["result"] == "rejected"
    assert row["value_normalized"] is None


# --- 3.2 the security next to the warranty security and the penalties --------------------


def test_3_2_the_performance_security_sum_is_taken(run) -> None:
    v = "security-near-warranty-and-penalty"
    rows = run(v, terms(
        performance_security_amount=said(
            v, "performance_security_amount", "4 146 474 рубля 12 копеек"
        ),
    ))
    row = rows["performance_security_amount"]
    assert (row["result"], row["value_normalized"]) == ("found", "4146474.12")
    assert row["clause_key"] == "5.1"
    assert "гарантийных" not in row["quote"] and "неустойк" not in row["quote"]


# --- 3.3 the work end date, not the contract end date ------------------------------------


def test_3_3_the_work_end_date_is_not_the_contract_end_date(run) -> None:
    v = "end-2026-works-2025"
    rows = run(v, terms(work_end_date=said(v, "work_end_date", "31 декабря 2025 г.")))
    row = rows["work_end_date"]
    assert (row["result"], row["value_normalized"]) == ("found", "2025-12-31")
    assert "Договор вступает в силу" not in row["quote"]
    assert_quotes_from_text(v, rows)


def test_3_3_works_after_the_contract_end_keep_their_own_date(run) -> None:
    v = "works-after-contract-end"
    rows = run(v, terms(work_end_date=said(v, "work_end_date", "30 июня 2026 г.")))
    assert rows["work_end_date"]["value_normalized"] == "2026-06-30"


# --- special cases: the work term that is not a date -------------------------------------

NOT_A_DATE = [
    ("term-schedule", "Приложение № 2 к Договору"),
    ("term-from-event", "120 дней"),
    ("term-month", "марта 2026 г."),
    ("term-quarter", "IV квартала 2025 года"),
    ("term-end-2025", "2025 года"),
    ("date-blank", "„__“ ______ 2025 г."),
]


@pytest.mark.parametrize("variant", [v for v, _ in NOT_A_DATE])
def test_a_term_that_is_not_a_date_is_not_found(run, variant) -> None:
    rows = run(variant, terms(
        warranty_works_months=said(variant, "warranty_works_months", "60 месяцев"),
    ))
    assert rows["work_end_date"]["result"] == "not_found"
    assert rows["work_end_date"]["value_normalized"] is None
    assert_matches_truth(variant, rows, ("work_end_date", "warranty_works_months"))


@pytest.mark.parametrize(("variant", "value"), NOT_A_DATE)
def test_a_model_date_that_is_not_a_date_is_rejected(run, variant, value) -> None:
    # the work section's clause 3.1 is the line that starts with its number, in every variant
    (line,) = (ln for page in mt.terms_pages(variant) for ln in page if ln.startswith("3.1. "))
    quote, clause = line.removeprefix("3.1. "), "3.1"
    rows = run(variant, terms(work_end_date=field(value, quote, clause)))
    row = rows["work_end_date"]
    assert row["result"] == "rejected"
    assert row["value_normalized"] is None


def test_several_stages_take_the_date_of_the_last_one(run) -> None:
    v = "stages-last-main"
    rows = run(v, terms(work_end_date=said(v, "work_end_date", "31 декабря 2025 г.")))
    row = rows["work_end_date"]
    assert (row["result"], row["value_normalized"]) == ("found", "2025-12-31")
    assert row["clause_key"] == "3.2"
    assert_quotes_from_text(v, rows)


# --- special cases: the warranty term that is not whole months ---------------------------


@pytest.mark.parametrize(
    "variant", ["warranty-from-event", "warranty-2-3-years", "warranty-730-days"]
)
def test_a_warranty_that_is_not_whole_months_is_not_found(run, variant) -> None:
    rows = run(variant, terms(
        work_end_date=said(variant, "work_end_date", "31 декабря 2025 г."),
    ))
    assert rows["warranty_works_months"]["result"] == "not_found"
    assert rows["warranty_works_months"]["value_normalized"] is None
    assert_matches_truth(variant, rows, ("warranty_works_months",))


@pytest.mark.parametrize(
    ("variant", "value"),
    [("warranty-730-days", "730 дней"), ("warranty-2-3-years", "2,3 года")],
)
def test_a_model_warranty_that_is_not_whole_months_is_rejected(run, variant, value) -> None:
    quote, clause = line_with(variant, value)
    rows = run(variant, terms(warranty_works_months=field(value, quote, clause)))
    row = rows["warranty_works_months"]
    assert row["result"] == "rejected"
    assert row["reason"].startswith(NOT_INTEGER)
    assert row["value_normalized"] is None


# --- special cases: contradictions -------------------------------------------------------


def test_several_warranty_terms_are_a_contradiction_with_the_first_proposed(run) -> None:
    v = "warranty-several-terms"
    rows = run(v, terms(warranty_works_months=flagged(
        "60 месяцев", quote_of(v, "warranty_works_months"), "4.1"
    )))
    row = rows["warranty_works_months"]
    assert (row["result"], row["reason"]) == ("rejected", CONFLICT)
    assert row["value_normalized"] is None
    assert row["proposed_value"] == "60 месяцев"


def test_several_security_sums_are_a_contradiction_without_a_sum(run) -> None:
    v = "security-several-sums"
    first = "4 146 474 рубля 12 копеек"
    rows = run(v, terms(performance_security_amount=flagged(
        first, quote_of(v, "performance_security_amount"), "5.1"
    )))
    row = rows["performance_security_amount"]
    assert (row["result"], row["reason"]) == ("rejected", CONFLICT)
    assert row["value_normalized"] is None
    assert row["proposed_value"] == first


# --- special cases: the performance security ---------------------------------------------


@pytest.mark.parametrize(
    ("variant", "value"),
    [
        ("security-percent-sum", "4 146 474 рубля 12 копеек"),
        ("security-words-right", "4 146 474 рубля 12 копеек"),
        ("security-words-wrong", "4 146 474 рубля 12 копеек"),
    ],
)
def test_percent_with_a_sum_gives_the_sum(run, variant, value) -> None:
    rows = run(variant, terms(
        performance_security_amount=said(variant, "performance_security_amount", value),
    ))
    row = rows["performance_security_amount"]
    assert (row["result"], row["value_normalized"]) == ("found", "4146474.12")
    assert_quotes_from_text(variant, rows)


@pytest.mark.parametrize("variant", ["security-percent-only", "security-not-provided"])
def test_percent_only_and_not_provided_are_not_found(run, variant) -> None:
    rows = run(variant, terms(
        warranty_works_months=said(variant, "warranty_works_months", "60 месяцев"),
    ))
    row = rows["performance_security_amount"]
    assert (row["result"], row["value_normalized"]) == ("not_found", None)


def test_a_percent_given_as_the_sum_is_not_taken_as_a_sum(run) -> None:
    v = "security-percent-only"
    quote, clause = line_with(v, "10% от цены")
    rows = run(v, terms(performance_security_amount=field("10% от цены Договора", quote, clause)))
    row = rows["performance_security_amount"]
    assert row["result"] == "rejected"
    assert row["reason"] == "значение не приводится к сумме"
    assert row["value_normalized"] is None


# --- the boundary of the method: the term only in «Предмет договора» (research R-2) ------


def test_a_term_only_in_the_subject_is_not_found_and_not_asked_again(
    cli, db, tmp_path, use_model
) -> None:
    v = "term-in-subject-only"
    doc = add_terms(cli, tmp_path / "in", v)
    # the sections hold the warranty and the security, so no request over the whole text
    model = use_model(ScriptedModel(
        NOTHING,
        terms=(terms(
            warranty_works_months=said(v, "warranty_works_months", "60 месяцев"),
            performance_security_amount=said(
                v, "performance_security_amount", "4 146 474 рубля 12 копеек"
            ),
        ),),
        strict_terms=True,
    ))
    assert cli("extract", doc, "--json").exit_code == 0
    rows = field_rows(db, doc, TERMS_NAMES)
    assert rows["work_end_date"]["result"] == "not_found"
    assert len(model.terms_requests) == 1
    assert model.remaining_terms == 0
    assert "1.2. Работы выполняются" not in model.terms_requests[0]["messages"][1]["content"]
    assert stage(db, doc, "extraction")[:2] == ("done", None)


# --- «не найдено» does not send a contract to review -------------------------------------


@pytest.mark.parametrize(
    ("variant", "name", "value"),
    [
        ("term-schedule", "warranty_works_months", "60 месяцев"),
        ("date-blank", "warranty_works_months", "60 месяцев"),
        ("warranty-730-days", "work_end_date", "31 декабря 2025 г."),
        ("warranty-from-event", "work_end_date", "31 декабря 2025 г."),
        ("security-percent-only", "work_end_date", "31 декабря 2025 г."),
        ("security-not-provided", "work_end_date", "31 декабря 2025 г."),
    ],
)
def test_not_found_fields_do_not_send_the_contract_to_review(
    cli, db, tmp_path, use_model, variant, name, value
) -> None:
    doc = add_terms(cli, tmp_path / "in", variant)
    use_model(ScriptedModel(
        NOTHING, terms=(terms(**{name: said(variant, name, value)}),), strict_terms=True,
    ))
    assert cli("extract", doc, "--json").exit_code == 0
    results = {r["result"] for r in field_rows(db, doc, TERMS_NAMES).values()}
    assert results == {"found", "not_found"}
    assert stage(db, doc, "extraction")[:2] == ("done", None)


# --- SC-001: every found value has a quote from the text ---------------------------------


@pytest.mark.parametrize("variant", ["date-words", "stages-last-main", "warranty-5-years"])
def test_every_found_value_has_a_quote_of_the_text(run, variant) -> None:
    values = {
        "work_end_date": "31 декабря 2025 г.",
        "warranty_works_months": "5 (пять) лет" if variant == "warranty-5-years" else "60 месяцев",
        "performance_security_amount": "4 146 474 рубля 12 копеек",
    }
    rows = run(variant, terms(**{
        name: said(variant, name, value) for name, value in values.items()
    }))
    assert {r["result"] for r in rows.values()} == {"found"}
    assert all(squeeze(r["quote"]) for r in rows.values())
    assert_quotes_from_text(variant, rows)
    assert_matches_truth(variant, rows)


def test_the_scenario_variants_exist_in_the_generator() -> None:
    """A guard against a renamed variant: every variant used here has a truth of the fields."""
    used = {
        "date-words", "date-dots", "date-year-word", "stages-last-main", "term-in-subject-only",
        "warranty-60-months", "warranty-60-paren", "warranty-60-words", "warranty-5-years",
        "warranty-2-5-years", "warranty-2y-6m", "warranty-2-3-years", "warranty-730-days",
        "warranty-from-event", "warranty-works-60-equipment-36", "warranty-several-terms",
        "security-several-sums", "security-percent-sum", "security-percent-only",
        "security-not-provided", "security-words-right", "security-words-wrong",
        "security-near-warranty-and-penalty", "end-2026-works-2025", "works-after-contract-end",
        *(v for v, _ in NOT_A_DATE),
    }
    assert used <= set(mt.TERMS_VARIANTS)
    for variant in used:
        assert set(mt.terms_truth(variant)["fields"]) >= set(TERMS_NAMES)  # type: ignore[call-overload]  # plain dict
