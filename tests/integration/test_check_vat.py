"""`docreader check` with the group «НДС и валюта» on the database (feature 16, T020, T022).

Synthetic contracts of `tests/synthetic/make_vat.py` (and `check-vat` of feature 06) go
through add, read, parse and `extract` with scripted answers for both requests, then
`check`. Written by the main session; the implementer must not edit, weaken, skip or delete
these tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from docreader import decisions
from docreader.config import load_settings
from docreader.fields import FIELD_NAMES, PAYMENT_FIELDS, VAT_NAMES
from tests.integration.check_fixtures import CONTRACTOR, CUSTOMER, END_2027, WITH_1_2M, WITHOUT_1M
from tests.integration.extraction_fixtures import NOT_FOUND, answer, field
from tests.integration.test_extract_vat_group import BASE_VAT, add_vat, extract, vat
from tests.integration.test_read import add_files
from tests.synthetic import make_pdfs as mk

RUB = field("RUB", "1 000 000 (один миллион) рублей 00 копеек без учёта НДС", "2.1")


def _prototype(number: str, **fields: dict[str, Any]) -> str:
    data: dict[str, Any] = {
        "contract_number": field(f"№ {number}", f"ДОГОВОР ПОДРЯДА № {number}", "преамбула"),
        "customer_name_short": CUSTOMER,
        "contractor_name_short": CONTRACTOR,
        "amount_without_vat": WITHOUT_1M,
        "amount_with_vat": WITH_1_2M,
        "contract_end_date": END_2027,
    }
    data.update(fields)
    return answer(**data)


# variant → (prototype answer, group answer)
ANSWERS: dict[str, tuple[str, str]] = {
    "vat-base": (
        _prototype("В-01/2026"),
        vat(
            vat_rate=field("20%", BASE_VAT, "2.1"),
            vat_amount=field("200 000 (двести тысяч) рублей 00 копеек", BASE_VAT, "2.1"),
            currency=RUB,
        ),
    ),
    "vat-exempt": (
        _prototype(
            "В-06/2026",
            amount_without_vat=field(
                "900 000 (девятьсот тысяч) рублей 00 копеек",
                "Цена Договора составляет 900 000 (девятьсот тысяч) рублей 00 копеек", "2.1",
            ),
            amount_with_vat=NOT_FOUND,
        ),
        vat(
            vat_rate=field("0", "НДС не облагается", "2.1"),
            currency=field("RUB", "900 000 (девятьсот тысяч) рублей 00 копеек", "2.1"),
        ),
    ),
    "vat-usd": (
        _prototype("В-07/2026", amount_without_vat=NOT_FOUND, amount_with_vat=NOT_FOUND),
        vat(
            vat_rate=field("0", "НДС не облагается", "2.1"),
            currency=field("иное", "100 000 (сто тысяч) долларов США", "2.1"),
        ),
    ),
    "vat-eur": (
        _prototype("В-08/2026", amount_without_vat=NOT_FOUND, amount_with_vat=NOT_FOUND),
        vat(
            vat_rate=field("20%", "в том числе НДС 20%", "2.1"),
            currency=field("иное", "50 000 (пятьдесят тысяч) евро", "2.1"),
        ),
    ),
    "vat-none": (
        _prototype("В-09/2026", amount_without_vat=NOT_FOUND, amount_with_vat=NOT_FOUND),
        vat(),
    ),
}
VARIANTS = tuple(ANSWERS)


def _extract(cli, use_model, doc: str, prototype: str, group: str) -> None:
    extract(cli, use_model, doc, group, group, prototype=prototype)


@pytest.fixture
def docs(cli, use_model, tmp_path: Path) -> dict[str, str]:
    by_name = dict(zip(VARIANTS, add_vat(cli, tmp_path / "in", *VARIANTS), strict=True))
    for name, doc in by_name.items():
        _extract(cli, use_model, doc, *ANSWERS[name])
    return by_name


def _check(cli, *args: str) -> dict:
    result = cli("check", *args, "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


def _checked(report: dict) -> list[str]:
    return [d["document_id"] for d in report["documents"]]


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


# --- statuses of nine fields ------------------------------------------------------------------


def test_nine_statuses_and_a_clean_contract(cli, db, docs) -> None:
    _check(cli)
    got = _statuses(db, docs["vat-base"])
    # feature 17: the fake model finds no payment terms, so those four are `not_found`
    payment = [spec.name for spec in PAYMENT_FIELDS]
    assert {f: s for f, (s, _) in got.items()} == {
        **dict.fromkeys(FIELD_NAMES + VAT_NAMES, "accepted"),
        **dict.fromkeys(payment, "not_found"),
        **dict.fromkeys(("work_end_date", "warranty_works_months", "performance_security_amount"),
                        "not_found"),
    }
    assert _checks(db, docs["vat-base"], "vat_amount")["vat_amount_matches"][0] == "passed"
    assert _checks(db, docs["vat-base"], "amount_with_vat")["with_vat_sum"][0] == "passed"
    assert _checks(db, docs["vat-base"], "amount_with_vat")["vat_consistent"] == (
        "not_applied", "vat_amount_found"
    )
    assert _stage(db, docs["vat-base"]) == "done"


def test_exempt_contract_needs_no_review_for_the_arithmetic(cli, db, docs) -> None:
    _check(cli)
    got = _statuses(db, docs["vat-exempt"])
    assert got["vat_rate"] == ("accepted", ())
    assert got["vat_amount"] == ("not_found", ())
    assert got["currency"] == ("accepted", ())
    assert got["amount_without_vat"] == ("accepted", ())
    assert _checks(db, docs["vat-exempt"], "amount_without_vat")["vat_consistent"] == (
        "not_applied", "exempt"
    )
    assert _checks(db, docs["vat-exempt"], "vat_amount")["vat_amount_matches"] == (
        "not_applied", "no_value"
    )


def test_currency_not_found_needs_review(cli, db, docs) -> None:
    _check(cli)
    got = _statuses(db, docs["vat-none"])
    assert got["currency"] == ("needs_review", ("required:required_missing",))
    assert got["vat_rate"] == ("not_found", ())
    assert got["vat_amount"] == ("not_found", ())
    assert _stage(db, docs["vat-none"]) == "needs_review"


@pytest.mark.parametrize("variant", ["vat-usd", "vat-eur"])
def test_other_currency_goes_to_review(cli, db, docs, variant: str) -> None:
    rows = db.execute(
        "SELECT result, value_normalized FROM field_value WHERE document_id = %s"
        " AND field = 'currency'", (docs[variant],)
    ).fetchall()
    assert rows == [("found", "иное")]
    _check(cli)
    got = _statuses(db, docs[variant])
    assert got["currency"] == ("needs_review", ("currency_rub:currency_not_rub",))
    assert _stage(db, docs[variant]) == "needs_review"


def test_fields_output_names_the_currency_reason(cli, db, docs) -> None:
    _check(cli)
    result = cli("fields", docs["vat-usd"])
    assert result.exit_code == 0, result.stderr
    assert "currency_rub:currency_not_rub (валюта не соответствует допущению)" in result.stdout


def test_vat_amount_mismatch_goes_to_review(cli, db, use_model, tmp_path) -> None:
    (doc,) = add_files(cli, tmp_path / "in", [
        lambda path: mk._write(path, mk._extraction_pdf(mk._CHECK_PAGES["check-vat"]))
    ])
    assert cli("read").exit_code == 0 and cli("parse").exit_code == 0
    quote = "НДС (20%) — 250 000 (двести пятьдесят тысяч) рублей 00 копеек"
    prototype = _prototype(
        "К-23/2026",
        amount_with_vat=field(
            "1 250 000 (один миллион двести пятьдесят тысяч) рублей 00 копеек",
            "всего с учётом НДС 1 250 000 (один миллион двести пятьдесят тысяч) рублей 00 копеек",
            "2.1",
        ),
    )
    group = vat(
        vat_rate=field("20%", quote, "2.1"),
        vat_amount=field("250 000 (двести пятьдесят тысяч) рублей 00 копеек", quote, "2.1"),
        currency=RUB,
    )
    _extract(cli, use_model, doc, prototype, group)
    _check(cli)
    got = _statuses(db, doc)
    assert got["vat_amount"] == ("needs_review", ("vat_amount_matches:vat_mismatch_amount",))
    # the sum holds (1 000 000 + 250 000); the fallback does not run twice (scenario 2.6)
    assert got["amount_with_vat"] == ("accepted", ())
    assert got["amount_without_vat"] == ("accepted", ())
    assert _stage(db, doc) == "needs_review"


# --- staleness ---------------------------------------------------------------------------------


def test_statuses_of_the_old_rules_version_are_recomputed(cli, db, docs) -> None:
    _check(cli)
    doc = docs["vat-base"]
    db.execute("UPDATE field_status SET checks_version = '06.1' WHERE document_id = %s", (doc,))
    assert _checked(_check(cli)) == [doc]
    assert {v for (v,) in db.execute(
        "SELECT DISTINCT checks_version FROM field_status WHERE document_id = %s", (doc,)
    )} == {"18.1"}


def test_new_group_rows_make_the_statuses_stale(cli, db, use_model, docs) -> None:
    _check(cli)
    doc = docs["vat-base"]
    assert _checked(_check(cli)) == []
    _extract(cli, use_model, doc, *ANSWERS["vat-base"])
    assert _checked(_check(cli)) == [doc]


def test_contract_without_group_rows_keeps_six_statuses(cli, db, docs) -> None:
    doc = docs["vat-base"]
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(VAT_NAMES)),
    )
    _check(cli)
    # the rows of the group «Оплата» (feature 17) stay, so their statuses stay too
    assert set(_statuses(db, doc)) == {
        *FIELD_NAMES, *(s.name for s in PAYMENT_FIELDS),
        "work_end_date", "warranty_works_months", "performance_security_amount",
    }
    assert doc not in _checked(_check(cli))  # six statuses for six rows are up to date


# --- summary, queue, decisions, report -------------------------------------------------------


def test_summary_counts_nine_fields(cli, db, docs) -> None:
    _check(cli)
    result = cli("check", "summary")
    assert result.exit_code == 0, result.stderr
    for name in VAT_NAMES:
        assert name in result.stdout


def test_queue_has_cards_of_the_new_fields(cli, db, docs, data_dir) -> None:
    _check(cli)
    result = cli("check", "queue")
    assert result.exit_code == 0, result.stderr
    (folder,) = (data_dir / "checks").glob("queue-*")
    text = (folder / "cards.json").read_text(encoding="utf-8")
    for doc in (docs["vat-none"], docs["vat-usd"], docs["vat-eur"]):
        assert doc in text
    assert '"currency"' in text


@pytest.mark.parametrize(
    ("field_name", "typed", "normalized"),
    [
        ("vat_rate", "двадцать процентов", "20"),
        ("vat_rate", "(20%)", "20"),
        ("currency", "RUB", "RUB"),
        ("currency", "иное", "иное"),
        ("vat_amount", "200 000 рублей 00 копеек", "200000.00"),
    ],
)
def test_corrections_of_the_new_kinds_are_normalized(
    field_name: str, typed: str, normalized: str
) -> None:
    decision = decisions.normalize_correction(field_name, typed, "2.1")
    assert decision.value_normalized == normalized


def test_correction_outside_the_variants_is_refused() -> None:
    with pytest.raises(decisions.DecisionRejected):
        decisions.normalize_correction("currency", "доллары", None)


def test_a_decision_on_a_new_field_is_taken(cli, db, docs) -> None:
    _check(cli)
    settings = load_settings()
    doc = docs["vat-usd"]
    shown = decisions.current(db, settings, doc, "currency")
    assert shown.status == "needs_review"
    after = decisions.decide(
        db, settings, shown, decisions.normalize_correction("currency", "RUB", "2.1")
    )
    assert after.decision_normalized == "RUB"
    assert _statuses(db, doc)["currency"][0] == "accepted"


def _load_gold(cli, data_dir: Path, rows: dict[str, dict[str, str]]) -> None:
    columns = sorted({c for r in rows.values() for c in r})
    lines = ["document_id;" + ";".join(columns)]
    lines += [doc + ";" + ";".join(r.get(c, "") for c in columns) for doc, r in rows.items()]
    path = data_dir / "gold.csv"
    path.write_bytes(("﻿" + "\r\n".join(lines) + "\r\n").encode("utf-8"))
    loaded = cli("eval", "load", path)
    assert loaded.exit_code == 0, loaded.stderr


def _report(cli) -> dict:
    result = cli("check", "report", "--label", "t020", "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


def test_report_without_the_new_fields_in_the_gold(cli, db, docs, data_dir) -> None:
    _check(cli)
    _load_gold(cli, data_dir, {docs["vat-base"]: {"contract_number": "№ В-01/2026"}})
    report = _report(cli)
    assert report["checks_version"] == "18.1"


def test_report_counts_the_new_fields_in_the_gold(cli, db, docs, data_dir) -> None:
    _check(cli)
    _load_gold(cli, data_dir, {
        docs["vat-usd"]: {"contract_number": "№ В-07/2026", "currency": "RUB"},
        docs["vat-base"]: {
            "contract_number": "№ В-01/2026", "currency": "RUB", "vat_rate": "20%",
        },
    })
    report = _report(cli)
    # vat-usd: the currency is wrong (иное ≠ RUB) and in the queue by currency_rub
    assert report["metrics"]["rules"]["currency_rub"] == {"fired": 1, "fired_on_wrong": 1}
