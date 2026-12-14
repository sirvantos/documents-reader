"""`check summary`, the queue and analyst decisions with the three «Сроки и гарантия» fields
(feature 18, T013; contracts «check summary», «check queue», «check load», «check undo»).

Fields get into the queue through a real violation (works later than the contract, warranty
`0`), never through a decision. The contract and the prepared rows come from the fixtures
`terms_doc` and `set_terms` of `tests/integration/conftest.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docreader import decisions
from docreader.config import load_settings
from docreader.fields import EXTRACTED_NAMES, TERMS_FIELDS

TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)
RULE = "work_end_before_contract_end"
LATE = ("found", "2028-01-15")  # after the contract end, 2027-12-31


def _check(cli) -> dict:
    result = cli("check", "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


def _summary(cli) -> dict:
    result = cli("check", "summary", "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


def _status(db, doc: str, name: str) -> tuple[str, list[str]]:
    return db.execute(
        "SELECT status, reasons FROM field_status WHERE document_id = %s AND field = %s",
        (doc, name),
    ).fetchone()


def _queue(cli, data_dir: Path) -> tuple[str, list[dict]]:
    result = cli("check", "queue", "--json")
    assert result.exit_code == 0, result.stderr
    (folder,) = (data_dir / "checks").glob("queue-*")
    data = json.loads((folder / "cards.json").read_text(encoding="utf-8"))
    return data["build"], data["cards"]


# --- summary: sixteen fields ----------------------------------------------------------------


def test_summary_counts_sixteen_fields(cli, db, terms_doc, set_terms) -> None:
    set_terms(terms_doc)
    _check(cli)
    report = _summary(cli)
    assert report["documents"] == 1 and report["stale"] == 0
    assert set(report["fields"]) == set(EXTRACTED_NAMES)
    assert len(report["fields"]) == 16
    for name in TERMS_NAMES:
        assert report["fields"][name] == {
            "accepted": 1, "needs_review": 0, "rejected": 0, "not_found": 0,
        }, name
    assert sum(report["total"].values()) == 16


def test_summary_counts_review_rejection_and_not_found(cli, db, terms_doc, set_terms) -> None:
    set_terms(
        terms_doc,
        work_end_date=LATE,
        warranty_works_months=("rejected", None),
        performance_security_amount=("not_found", None),
    )
    _check(cli)
    fields = _summary(cli)["fields"]
    assert fields["work_end_date"]["needs_review"] == 1
    assert fields["work_end_date"]["accepted"] == 0
    assert fields["warranty_works_months"]["rejected"] == 1
    assert fields["performance_security_amount"]["not_found"] == 1


def test_summary_text_names_the_terms_fields(cli, db, terms_doc, set_terms) -> None:
    set_terms(terms_doc)
    _check(cli)
    result = cli("check", "summary")
    assert result.exit_code == 0, result.stderr
    for name in TERMS_NAMES:
        assert name in result.stdout


# --- queue ----------------------------------------------------------------------------------


def test_queue_card_of_works_later_than_the_contract(
    cli, db, data_dir, terms_doc, set_terms
) -> None:
    set_terms(terms_doc, work_end_date=LATE)
    _check(cli)
    _, cards = _queue(cli, data_dir)
    assert [(c["document_id"], c["field"]) for c in cards] == [(terms_doc, "work_end_date")]
    assert cards[0]["reasons"] == [f"{RULE}:work_after_contract_end"]


def test_queue_card_of_zero_warranty(cli, db, data_dir, terms_doc, set_terms) -> None:
    set_terms(terms_doc, warranty_works_months=("found", "0"))
    _check(cli)
    _, cards = _queue(cli, data_dir)
    assert [(c["document_id"], c["field"]) for c in cards] == [
        (terms_doc, "warranty_works_months")
    ]
    assert cards[0]["reasons"] == ["value_in_range:out_of_range"]


def test_clean_terms_are_not_queued(cli, db, data_dir, terms_doc, set_terms) -> None:
    set_terms(terms_doc)
    _check(cli)
    result = cli("check", "queue", "--json")
    assert result.exit_code == 0, result.stderr
    for cards_file in (data_dir / "checks").glob("queue-*/cards.json"):
        cards = json.loads(cards_file.read_text(encoding="utf-8"))["cards"]
        assert [c["field"] for c in cards if c["field"] in TERMS_NAMES] == []


# --- decisions on the three fields ----------------------------------------------------------

# field -> (rows that put it in the queue, its status there, typed correction, normal form)
QUEUED: dict[str, tuple[dict[str, tuple[str, str | None]], str, str, str]] = {
    "work_end_date": ({"work_end_date": LATE}, "needs_review", "31.12.2025", "2025-12-31"),
    "warranty_works_months": (
        {"warranty_works_months": ("found", "0")}, "needs_review", "60", "60"
    ),
    "performance_security_amount": (
        {"performance_security_amount": ("found", "0.00")}, "needs_review",
        "4 146 474,12", "4146474.12",
    ),
}


@pytest.mark.parametrize("name", TERMS_NAMES)
def test_a_decision_on_each_terms_field_is_taken(
    cli, db, terms_doc, set_terms, name: str
) -> None:
    rows, queued_status, typed, normal = QUEUED[name]
    set_terms(terms_doc, **rows)
    _check(cli)
    settings = load_settings()
    shown = decisions.current(db, settings, terms_doc, name)
    assert shown.status == queued_status
    after = decisions.decide(
        db, settings, shown, decisions.normalize_correction(name, typed, "2.1")
    )
    assert after.decision_normalized == normal
    assert _status(db, terms_doc, name)[0] == "accepted"


def test_rejected_terms_field_takes_a_correction(cli, db, terms_doc, set_terms) -> None:
    set_terms(terms_doc, warranty_works_months=("rejected", None))
    _check(cli)
    settings = load_settings()
    shown = decisions.current(db, settings, terms_doc, "warranty_works_months")
    assert shown.status == "rejected"
    correction = decisions.normalize_correction("warranty_works_months", "5 лет", "2.1")
    decisions.decide(db, settings, shown, correction)
    assert _status(db, terms_doc, "warranty_works_months")[0] == "accepted"


@pytest.mark.parametrize(
    ("name", "text", "normal"),
    [
        ("work_end_date", "2025-12-31", "2025-12-31"),
        ("work_end_date", "по 31 декабря 2025 г.", "2025-12-31"),
        ("warranty_works_months", "60", "60"),
        ("warranty_works_months", "5 лет", "60"),
        ("performance_security_amount", "4146474.12", "4146474.12"),
        ("performance_security_amount", "4 146 474 рубля 12 копеек", "4146474.12"),
    ],
)
def test_correction_is_normalised_by_the_field_kind(name: str, text: str, normal: str) -> None:
    assert decisions.normalize_correction(name, text, None).value_normalized == normal


@pytest.mark.parametrize(
    ("name", "text"),
    [("work_end_date", "до конца года"), ("warranty_works_months", "много")],
)
def test_a_correction_of_the_wrong_kind_is_rejected(name: str, text: str) -> None:
    with pytest.raises(decisions.DecisionRejected):
        decisions.normalize_correction(name, text, None)


def test_undo_a_terms_decision(cli, db, terms_doc, set_terms) -> None:
    set_terms(terms_doc, work_end_date=LATE)
    _check(cli)
    settings = load_settings()
    shown = decisions.current(db, settings, terms_doc, "work_end_date")
    correction = decisions.normalize_correction("work_end_date", "2025-12-31", "2.1")
    decisions.decide(db, settings, shown, correction)
    assert _status(db, terms_doc, "work_end_date")[0] == "accepted"
    result = cli("check", "undo", terms_doc, "work_end_date", "--json")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {
        "document_id": terms_doc, "field": "work_end_date", "had_decision": True,
        "status": "needs_review",
    }


def test_load_of_a_decision_on_a_terms_card(cli, db, data_dir, terms_doc, set_terms) -> None:
    set_terms(terms_doc, warranty_works_months=("found", "0"))
    _check(cli)
    build, _ = _queue(cli, data_dir)
    path = data_dir / f"terms-review-{build}.json"
    answers = {
        "format": "docreader-check-review/1", "build": build,
        "cards": [{"key": f"{terms_doc}/warranty_works_months", "answer": "typed",
                   "value": "60"}],
    }
    path.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
    result = cli("check", "load", path, "--json")
    assert result.exit_code == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["accepted"]["correct"] == 1
    assert report["errors"] == []
    assert _status(db, terms_doc, "warranty_works_months")[0] == "accepted"
