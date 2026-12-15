"""`docreader check` with the group «Оплата» on the database (feature 17, T013, R-8).

The synthetic contract `vat-base` of `tests/synthetic/make_vat.py` goes through add, read,
parse and `extract` with scripted answers (prototype and «НДС и валюта»); the four payment
rows are then written by the test with prepared values (R-10: the range checks run on
prepared values; the group request itself is tested elsewhere), in the same extraction run.
"""

from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest

from docreader.fields import EXTRACTED_NAMES, PAYMENT_FIELDS
from tests.integration.test_check_vat import ANSWERS
from tests.integration.test_extract_vat_group import add_vat, extract

PAYMENT_NAMES = tuple(f.name for f in PAYMENT_FIELDS)

# field -> (result, value_normalized); a found value of the payment group in range
IN_RANGE: dict[str, tuple[str, str | None]] = {
    "payment_days": ("found", "10"),
    "payment_day_kind": ("found", "рабочих"),
    "advance_share": ("found", "30"),
    "retention_share": ("found", "5"),
}


@pytest.fixture
def doc(cli, use_model, tmp_path: Path) -> str:
    (doc_id,) = add_vat(cli, tmp_path / "in", "vat-base")
    prototype, group = ANSWERS["vat-base"]
    extract(cli, use_model, doc_id, group, group, prototype=prototype)
    return str(doc_id)


def _add_payment(db: psycopg.Connection, doc: str, **rows: tuple[str, str | None]) -> None:
    """Write (replace) the four payment rows of `doc` in the run of its prototype rows.

    A found row borrows the quote and place of the found `contract_number` row: the table
    requires them for every found value (principle III); the range rules do not read them.
    """
    chosen = {**IN_RANGE, **rows}
    run_id, sha, quote, start, end, clause, page, pages = db.execute(
        "SELECT run_id, source_text_sha256, quote, quote_start, quote_end, clause_key,"
        " page, pages FROM field_value WHERE document_id = %s"
        " AND field = 'contract_number' AND result = 'found'", (doc,)
    ).fetchone()
    with db.transaction():
        # replaces the rows `extract` wrote for the group (scripted «не найдено»)
        db.execute(
            "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
            (doc, list(PAYMENT_NAMES)),
        )
        for name in PAYMENT_NAMES:
            result, value = chosen[name]
            reason = "тестовое отклонение" if result == "rejected" else None
            place = (
                (quote, start, end, clause, page, pages)
                if result == "found" else (None,) * 6
            )
            db.execute(
                "INSERT INTO field_value (document_id, field, result, value_text,"
                " value_normalized, quote, quote_start, quote_end, clause_key, page, pages,"
                " reason, source_text_sha256, run_id)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (doc, name, result, value, value, *place, reason, sha, run_id),
            )


def _check(cli) -> dict:
    result = cli("check", "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


def _statuses(db, doc: str) -> dict[str, tuple[str, tuple[str, ...]]]:
    rows = db.execute(
        "SELECT field, status, reasons FROM field_status WHERE document_id = %s", (doc,)
    ).fetchall()
    return {f: (s, tuple(sorted(r))) for f, s, r in rows}


def _checks(db, doc: str, field_name: str) -> dict[str, tuple[str, str | None]]:
    rows = db.execute(
        "SELECT rule, outcome, reason FROM field_check WHERE document_id = %s AND field = %s",
        (doc, field_name),
    ).fetchall()
    return {r: (o, why) for r, o, why in rows}


def _stage(db, doc: str) -> str:
    return db.execute(
        "SELECT state FROM stage_status WHERE document_id = %s AND stage = 'checks'", (doc,)
    ).fetchone()[0]


def test_thirteen_statuses_of_a_clean_contract(cli, db, doc) -> None:
    _add_payment(db, doc)
    _check(cli)
    got = _statuses(db, doc)
    assert {f: s for f, (s, _) in got.items()} == {
        **dict.fromkeys(EXTRACTED_NAMES, "accepted"),
        **dict.fromkeys(("work_end_date", "warranty_works_months", "performance_security_amount"),
                        "not_found"),
    }
    for name in ("payment_days", "advance_share", "retention_share"):
        assert _checks(db, doc, name)["value_in_range"] == ("passed", None), name
    for name in PAYMENT_NAMES:
        assert _checks(db, doc, name)["kind_valid"] == ("passed", None), name
    assert "value_in_range" not in _checks(db, doc, "payment_day_kind")
    assert _stage(db, doc) == "done"


@pytest.mark.parametrize(
    ("name", "value"),
    [("advance_share", "130"), ("retention_share", "101"), ("payment_days", "0")],
)
def test_out_of_range_goes_to_review(cli, db, doc, name: str, value: str) -> None:
    _add_payment(db, doc, **{name: ("found", value)})
    _check(cli)
    got = _statuses(db, doc)
    assert got[name] == ("needs_review", ("value_in_range:out_of_range",))
    assert _checks(db, doc, name)["value_in_range"] == ("violated", "out_of_range")
    assert _stage(db, doc) == "needs_review"


def test_fields_output_names_the_range_reason(cli, db, doc) -> None:
    _add_payment(db, doc, advance_share=("found", "130"))
    _check(cli)
    result = cli("fields", doc)
    assert result.exit_code == 0, result.stderr
    assert "value_in_range:out_of_range (вне допустимых пределов)" in result.stdout


def test_not_found_needs_no_review(cli, db, doc) -> None:
    _add_payment(db, doc, **dict.fromkeys(PAYMENT_NAMES, ("not_found", None)))
    _check(cli)
    got = _statuses(db, doc)
    for name in PAYMENT_NAMES:
        assert got[name] == ("not_found", ()), name
    assert _checks(db, doc, "advance_share")["value_in_range"] == ("not_applied", "no_value")
    assert _stage(db, doc) == "done"


def test_rejected_field_is_rejected(cli, db, doc) -> None:
    _add_payment(db, doc, retention_share=("rejected", None))
    _check(cli)
    assert _statuses(db, doc)["retention_share"] == ("rejected", ("extraction:rejected",))
    assert _checks(db, doc, "retention_share")["value_in_range"] == ("not_applied", "rejected")


def test_vat_rate_status_and_rules_unchanged(cli, db, doc) -> None:
    _add_payment(db, doc)
    _check(cli)
    assert _statuses(db, doc)["vat_rate"] == ("accepted", ())
    assert set(_checks(db, doc, "vat_rate")) == {"kind_valid", "vat_rate_listed"}


def test_statuses_of_the_previous_rules_version_are_recomputed(cli, db, doc) -> None:
    _add_payment(db, doc)
    _check(cli)
    db.execute("UPDATE field_status SET checks_version = '16.1' WHERE document_id = %s", (doc,))
    report = _check(cli)
    assert [d["document_id"] for d in report["documents"]] == [doc]
    assert report["checks_version"] == "18.1"
    assert {v for (v,) in db.execute(
        "SELECT DISTINCT checks_version FROM field_status WHERE document_id = %s", (doc,)
    )} == {"18.1"}
