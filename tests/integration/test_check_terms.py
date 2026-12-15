"""`docreader check` with the group «Сроки и гарантия» on the database (feature 18, T012, R-7).

The synthetic contract `vat-base` of `tests/synthetic/make_vat.py` (ends 2027-12-31) goes
through add, read, parse and `extract` with scripted answers (`terms_doc` of `conftest.py`);
the three terms rows are then written by `set_terms` with prepared values in the same
extraction run (the rules run on prepared values; the group request itself is tested in
`test_extract_terms_group.py`).
"""

from __future__ import annotations

import json

import pytest

from docreader.fields import EXTRACTED_NAMES, PAYMENT_FIELDS, TERMS_FIELDS

TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)
PAYMENT_NAMES = tuple(f.name for f in PAYMENT_FIELDS)
RULE = "work_end_before_contract_end"


def _check(cli) -> dict:
    result = cli("check", "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


def _statuses(db, doc: str) -> dict[str, tuple[str, tuple[str, ...]]]:
    rows = db.execute(
        "SELECT field, status, reasons FROM field_status WHERE document_id = %s", (doc,)
    ).fetchall()
    return {f: (s, tuple(sorted(r))) for f, s, r in rows}


def _rule(db, doc: str, field_name: str, rule: str) -> tuple[str, str | None]:
    return db.execute(
        "SELECT outcome, reason FROM field_check WHERE document_id = %s AND field = %s"
        " AND rule = %s", (doc, field_name, rule),
    ).fetchone()


def _stage(db, doc: str) -> str:
    return db.execute(
        "SELECT state FROM stage_status WHERE document_id = %s AND stage = 'checks'", (doc,)
    ).fetchone()[0]


def test_sixteen_statuses_of_a_clean_contract(cli, db, terms_doc, set_terms) -> None:
    doc = terms_doc
    set_terms(doc)
    report = _check(cli)
    assert report["checks_version"] == "18.1"
    got = _statuses(db, doc)
    # the fake model finds no payment terms (feature 17), so those four are `not_found`
    assert {f: s for f, (s, _) in got.items()} == {
        **dict.fromkeys(EXTRACTED_NAMES, "accepted"), **dict.fromkeys(PAYMENT_NAMES, "not_found"),
    }
    assert _rule(db, doc, "work_end_date", RULE) == ("passed", None)
    assert _rule(db, doc, "warranty_works_months", "value_in_range") == ("passed", None)
    assert _rule(db, doc, "performance_security_amount", "amount_positive") == ("passed", None)
    assert _rule(db, doc, "contract_end_date", RULE) is None  # only work_end_date gets it
    assert _stage(db, doc) == "done"


@pytest.mark.parametrize(("work_end", "outcome"), [("2027-12-31", "passed"),
                                                   ("2026-05-01", "passed")])
def test_work_end_on_or_before_contract_end_passes(
    cli, db, terms_doc, set_terms, work_end, outcome
) -> None:
    doc = terms_doc
    set_terms(doc, work_end_date=("found", work_end))
    _check(cli)
    assert _rule(db, doc, "work_end_date", RULE) == (outcome, None)
    assert _statuses(db, doc)["work_end_date"] == ("accepted", ())


def test_work_after_contract_end_goes_to_review(cli, db, terms_doc, set_terms) -> None:
    doc = terms_doc
    set_terms(doc, work_end_date=("found", "2028-01-15"))
    report = _check(cli)
    got = _statuses(db, doc)
    assert got["work_end_date"] == ("needs_review", (f"{RULE}:work_after_contract_end",))
    assert got["contract_end_date"] == ("accepted", ())
    assert _rule(db, doc, "work_end_date", RULE) == ("violated", "work_after_contract_end")
    assert RULE in report["documents"][0]["violated"]
    assert _stage(db, doc) == "needs_review"


def test_fields_output_names_the_date_reason(cli, terms_doc, set_terms) -> None:
    doc = terms_doc
    set_terms(doc, work_end_date=("found", "2028-01-15"))
    _check(cli)
    result = cli("fields", doc)
    assert result.exit_code == 0, result.stderr
    assert f"{RULE}:work_after_contract_end (срок работ позже окончания договора)" in (
        result.stdout
    )


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("warranty_works_months", "0", "value_in_range:out_of_range"),
        ("performance_security_amount", "0.00", "amount_positive:not_positive"),
    ],
)
def test_zero_warranty_or_security_goes_to_review(
    cli, db, terms_doc, set_terms, name, value, reason
) -> None:
    doc = terms_doc
    set_terms(doc, **{name: ("found", value)})
    _check(cli)
    assert _statuses(db, doc)[name] == ("needs_review", (reason,))
    assert _stage(db, doc) == "needs_review"


@pytest.mark.parametrize(
    ("name", "value"),
    [("warranty_works_months", "1200"), ("performance_security_amount", "999999999999.99")],
)
def test_large_warranty_or_security_passes(cli, db, terms_doc, set_terms, name, value) -> None:
    doc = terms_doc
    set_terms(doc, **{name: ("found", value)})
    _check(cli)
    assert _statuses(db, doc)[name] == ("accepted", ())


def test_not_found_needs_no_review(cli, db, terms_doc, set_terms) -> None:
    doc = terms_doc
    set_terms(doc, **dict.fromkeys(TERMS_NAMES, ("not_found", None)))
    _check(cli)
    got = _statuses(db, doc)
    for name in TERMS_NAMES:
        assert got[name] == ("not_found", ()), name
    assert _rule(db, doc, "work_end_date", RULE) == ("not_applied", "no_value")
    assert _stage(db, doc) == "done"


def test_rejected_field_is_rejected(cli, db, terms_doc, set_terms) -> None:
    doc = terms_doc
    set_terms(doc, work_end_date=("rejected", None))
    _check(cli)
    assert _statuses(db, doc)["work_end_date"] == ("rejected", ("extraction:rejected",))
    assert _rule(db, doc, "work_end_date", RULE) == ("not_applied", "rejected")
    assert _stage(db, doc) == "needs_review"


def test_statuses_of_the_previous_rules_version_are_recomputed(
    cli, db, terms_doc, set_terms
) -> None:
    doc = terms_doc
    set_terms(doc)
    _check(cli)
    db.execute("UPDATE field_status SET checks_version = '17.1' WHERE document_id = %s", (doc,))
    report = _check(cli)
    assert [d["document_id"] for d in report["documents"]] == [doc]
    assert {v for (v,) in db.execute(
        "SELECT DISTINCT checks_version FROM field_status WHERE document_id = %s", (doc,)
    )} == {"18.1"}
