"""`eval fields` and the three terms fields (feature 18, T019).

They are compared with the gold set when the gold set holds them (the gold «5 лет» is `60`
through `normalize_field`); without them they are skipped without an error.
"""

from __future__ import annotations

import json

from docreader import catalog, gold
from docreader.fields import TERMS_FIELDS
from docreader.gold import CellValue, GoldPath, GoldState, LoadKind, ParsedGold
from docreader.values import normalize_field

TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)


def value(text: str, normalized: str) -> CellValue:
    return CellValue(GoldState.VALUE, (text,), (normalized,), GoldPath.AGREE)


def load_gold(db, doc: str, **marked: tuple[str, str]) -> None:  # type: ignore[no-untyped-def]
    cells = {(doc, "contract_number"): value("Х-1", "Х-1")}
    for name, (text, normalized) in marked.items():
        cells[(doc, name)] = value(text, normalized)
    gold.load(
        db, ParsedGold(LoadKind.REVIEW, frozenset(cells), cells, [], []),
        file_name="eval/g.json", file_bytes=b"g", yes=True,
    )


def cases(cli, db) -> dict[str, tuple[str, list[str]]]:  # type: ignore[no-untyped-def]
    result = cli("eval", "fields", "--json")
    assert result.exit_code == 0, result.stderr
    record = json.loads(result.stdout)["record"]
    return {
        k: (o, f)
        for k, o, f in db.execute(
            "SELECT case_key, outcome, flags FROM eval_case WHERE result_id = %s", (record,)
        ).fetchall()
    }


def test_gold_five_years_normalizes_to_sixty_months() -> None:
    assert normalize_field(catalog.field("warranty_works_months"), "5 лет") == "60"


def test_terms_fields_in_the_gold_set_are_compared(cli, db, terms_doc, set_terms) -> None:  # type: ignore[no-untyped-def]
    set_terms(terms_doc, warranty_works_months=("found", "60"))
    load_gold(
        db, terms_doc,
        work_end_date=("31.10.2027", "2027-10-31"),
        warranty_works_months=(
            "5 лет", normalize_field(catalog.field("warranty_works_months"), "5 лет")
        ),
        performance_security_amount=("4146474,12", "4146474.12"),
    )
    got = cases(cli, db)
    for name in TERMS_NAMES:
        assert got[f"{terms_doc}/{name}"][0] == "correct", name


def test_a_different_gold_value_is_not_correct(cli, db, terms_doc, set_terms) -> None:  # type: ignore[no-untyped-def]
    set_terms(terms_doc, warranty_works_months=("found", "24"))
    load_gold(db, terms_doc, warranty_works_months=("5 лет", "60"))
    got = cases(cli, db)
    assert got[f"{terms_doc}/warranty_works_months"][0] != "correct"


def test_terms_fields_not_in_the_gold_set_are_skipped_without_error(  # type: ignore[no-untyped-def]
    cli, db, terms_doc
) -> None:
    load_gold(db, terms_doc)
    got = cases(cli, db)
    assert f"{terms_doc}/contract_number" in got
    assert not [key for key in got if key.split("/")[-1] in TERMS_NAMES]
