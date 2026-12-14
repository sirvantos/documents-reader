# ruff: noqa: F811 - tests take the imported `doc` fixture as a parameter
"""`check summary`, the queue and analyst decisions with the four payment fields (feature 17,
T014; contracts «check summary», «check queue», «check load», «check undo»).

The synthetic contract `vat-base` of feature 16 goes through extraction (prototype and «НДС и
валюта»); the four payment rows are written as prepared values (R-10), as in
`test_check_payment.py`, which also provides the `doc` fixture. Written by the main session
with the task T014; the implementer must not edit, weaken, skip or delete these tests.
"""

from __future__ import annotations

import json

import pytest

from docreader import decisions
from docreader.config import load_settings
from docreader.fields import EXTRACTED_NAMES, PAYMENT_FIELDS
from tests.integration.test_check_decisions import _answers, _load, _queue
from tests.integration.test_check_payment import (  # noqa: F401  (fixtures)
    _add_payment,
    _check,
    _statuses,
    doc,
)

PAYMENT_NAMES = tuple(f.name for f in PAYMENT_FIELDS)


def _summary(cli) -> dict:
    result = cli("check", "summary", "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


# --- summary: thirteen fields -----------------------------------------------------------------


def test_summary_counts_thirteen_fields(cli, db, doc) -> None:
    _add_payment(db, doc)
    _check(cli)
    report = _summary(cli)
    assert report["documents"] == 1 and report["stale"] == 0
    assert set(report["fields"]) == set(EXTRACTED_NAMES)
    assert len(report["fields"]) == 16
    terms = ("work_end_date", "warranty_works_months", "performance_security_amount")
    for name in EXTRACTED_NAMES:
        assert report["fields"][name]["not_found" if name in terms else "accepted"] == 1, name
    assert report["total"]["accepted"] == 13
    assert sum(report["total"].values()) == 16


def test_summary_counts_payment_review_and_rejection(cli, db, doc) -> None:
    _add_payment(
        db, doc,
        advance_share=("found", "130"),
        retention_share=("rejected", None),
    )
    _check(cli)
    report = _summary(cli)
    assert report["fields"]["advance_share"] == {
        "accepted": 0, "needs_review": 1, "rejected": 0, "not_found": 0,
    }
    assert report["fields"]["retention_share"]["rejected"] == 1
    assert report["fields"]["payment_days"]["accepted"] == 1
    assert report["total"]["needs_review"] == 1
    assert report["total"]["rejected"] == 1


def test_summary_text_names_the_payment_fields(cli, db, doc) -> None:
    _add_payment(db, doc)
    _check(cli)
    result = cli("check", "summary")
    assert result.exit_code == 0, result.stderr
    for name in PAYMENT_NAMES:
        assert name in result.stdout


# --- queue --------------------------------------------------------------------------------------


def test_queue_card_of_a_payment_field(cli, db, data_dir, doc) -> None:
    _add_payment(db, doc, advance_share=("found", "130"))
    _check(cli)
    _queue(cli, data_dir)
    (folder,) = (data_dir / "checks").glob("queue-*")
    cards = json.loads((folder / "cards.json").read_text(encoding="utf-8"))["cards"]
    assert [(c["document_id"], c["field"]) for c in cards] == [(doc, "advance_share")]
    assert cards[0]["reasons"] == ["value_in_range:out_of_range"]


# --- decisions on the four payment fields -------------------------------------------------------

# field -> (rows that put it in the queue, its status there, typed correction in normal form)
QUEUED: dict[str, tuple[dict[str, tuple[str, str | None]], str, str]] = {
    "payment_days": ({"payment_days": ("found", "0")}, "needs_review", "12"),
    "payment_day_kind": ({"payment_day_kind": ("rejected", None)}, "rejected", "календарных"),
    "advance_share": ({"advance_share": ("found", "130")}, "needs_review", "25"),
    "retention_share": ({"retention_share": ("found", "130")}, "needs_review", "10"),
}


@pytest.mark.parametrize("name", PAYMENT_NAMES)
def test_a_decision_on_each_payment_field_is_taken(cli, db, doc, name: str) -> None:
    rows, queued_status, typed = QUEUED[name]
    _add_payment(db, doc, **rows)
    _check(cli)
    settings = load_settings()
    shown = decisions.current(db, settings, doc, name)
    assert shown.status == queued_status
    after = decisions.decide(
        db, settings, shown, decisions.normalize_correction(name, typed, "2.1")
    )
    assert after.decision_normalized == typed
    assert _statuses(db, doc)[name][0] == "accepted"


def test_undo_a_payment_decision(cli, db, doc) -> None:
    _add_payment(db, doc, payment_day_kind=("rejected", None))
    _check(cli)
    settings = load_settings()
    shown = decisions.current(db, settings, doc, "payment_day_kind")
    assert shown.status == "rejected"
    correction = decisions.normalize_correction("payment_day_kind", "календарных", "2.1")
    decisions.decide(db, settings, shown, correction)
    assert _statuses(db, doc)["payment_day_kind"][0] == "accepted"
    result = cli("check", "undo", doc, "payment_day_kind", "--json")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {
        "document_id": doc, "field": "payment_day_kind", "had_decision": True,
        "status": "rejected",
    }


def test_load_of_a_decision_on_a_payment_card(cli, db, data_dir, doc) -> None:
    _add_payment(db, doc, advance_share=("found", "130"))
    _check(cli)
    build, _ = _queue(cli, data_dir)
    path = _answers(
        data_dir / f"payment-review-{build}.json", build,
        {"key": f"{doc}/advance_share", "answer": "typed", "value": "25"},
    )
    report = _load(cli, path)
    assert report["accepted"]["correct"] == 1
    assert report["errors"] == []
    assert _statuses(db, doc)["advance_share"][0] == "accepted"
