"""Checks of the group «Сроки и гарантия» on synthetic contracts (feature 24, T016; quickstart Б).

The contracts of `tests/synthetic/make_terms.py` go through add, read, parse and extract with a
`ScriptedModel` (answers of a correct model, quotes copied from the generated text), then through
`check`. The rules are those of the program: `work_end_before_contract_end` for the work end date,
`amount_words` for the security sum; a «not found» field sends no contract to review.
"""

from __future__ import annotations

from functools import partial

import pytest

from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import (
    NOTHING,
    TERMS_NAMES,
    add_files,
    answer,
    said,
    terms,
)
from tests.synthetic import make_terms as mt

RULE = "work_end_before_contract_end"
SUM = "4 146 474 рубля 12 копеек"


def _checked(cli, db, tmp_path, use_model, variant: str, *, end: str | None, **found: str) -> str:
    """The contract through extract (the three fields as `found`: name -> value) and `check`.

    `end` is the printed contract end date the model finds in the preamble section.
    """
    (doc,) = add_files(cli, tmp_path / "in", [partial(mt.make_terms_contract, variant=variant)])
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    prototype = (
        NOTHING if end is None
        else answer(contract_end_date=said(variant, "contract_end_date", end))
    )
    first = terms(**{n: said(variant, n, v) for n, v in found.items()})
    # a second reply serves the request over the whole text, asked when a section gave nothing
    use_model(ScriptedModel(prototype, terms=(first, terms()), strict_terms=False))
    result = cli("extract", doc, "--json")
    assert result.exit_code == 0, result.stderr
    result = cli("check", "--json")
    assert result.exit_code == 0, result.stderr
    return doc


def _status(db, doc: str, name: str) -> tuple[str, tuple[str, ...]]:
    status, reasons = db.execute(
        "SELECT status, reasons FROM field_status WHERE document_id = %s AND field = %s",
        (doc, name),
    ).fetchone()
    return status, tuple(sorted(reasons))


def _rule(db, doc: str, name: str, rule: str) -> tuple[str, str | None] | None:
    return db.execute(
        "SELECT outcome, reason FROM field_check WHERE document_id = %s AND field = %s"
        " AND rule = %s", (doc, name, rule),
    ).fetchone()


def test_works_after_the_contract_end_go_to_review(cli, db, tmp_path, use_model) -> None:
    v = "works-after-contract-end"
    doc = _checked(cli, db, tmp_path, use_model, v, end="25.03.2026",
                   work_end_date="30 июня 2026 г.")
    assert _rule(db, doc, "work_end_date", RULE) == ("violated", "work_after_contract_end")
    assert _status(db, doc, "work_end_date") == (
        "needs_review", (f"{RULE}:work_after_contract_end",)
    )
    assert _status(db, doc, "contract_end_date") == ("accepted", ())
    shown = cli("fields", doc)
    assert shown.exit_code == 0, shown.stderr
    assert "срок работ позже окончания договора" in shown.stdout


def test_works_before_the_contract_end_pass(cli, db, tmp_path, use_model) -> None:
    v = "end-2026-works-2025"
    doc = _checked(cli, db, tmp_path, use_model, v, end="25.03.2026",
                   work_end_date="31 декабря 2025 г.")
    assert _rule(db, doc, "work_end_date", RULE) == ("passed", None)
    assert _status(db, doc, "work_end_date") == ("accepted", ())


def test_wrong_words_of_the_security_sum_violate_amount_words(
    cli, db, tmp_path, use_model
) -> None:
    v = "security-words-wrong"
    doc = _checked(cli, db, tmp_path, use_model, v, end=None, performance_security_amount=SUM)
    outcome, _reason = _rule(db, doc, "performance_security_amount", "amount_words")
    assert outcome == "violated"
    status, reasons = _status(db, doc, "performance_security_amount")
    assert status == "needs_review"
    assert any(r.startswith("amount_words:") for r in reasons)


def test_right_words_of_the_security_sum_pass(cli, db, tmp_path, use_model) -> None:
    v = "security-words-right"
    doc = _checked(cli, db, tmp_path, use_model, v, end=None, performance_security_amount=SUM)
    assert _rule(db, doc, "performance_security_amount", "amount_words") == ("passed", None)
    assert _status(db, doc, "performance_security_amount") == ("accepted", ())


@pytest.mark.parametrize(
    "variant", ["security-not-provided", "term-schedule", "warranty-from-event"]
)
def test_not_found_terms_do_not_go_to_review(cli, db, tmp_path, use_model, variant) -> None:
    doc = _checked(cli, db, tmp_path, use_model, variant, end=None)
    for name in TERMS_NAMES:
        assert _status(db, doc, name) == ("not_found", ()), name
