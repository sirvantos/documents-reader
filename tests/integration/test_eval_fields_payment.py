"""`eval fields` and the four payment fields (feature 17, T020).

They are compared with the gold set when the gold set holds them; without them they are
skipped without an error (the gold set of feature 02 may predate the group).
"""

from __future__ import annotations

import json
from pathlib import Path

from docreader import gold
from docreader.gold import CellValue, GoldPath, GoldState, LoadKind, ParsedGold
from tests.fakes.llm import ScriptedModel
from tests.integration.test_extract_payment_group import FOUND_DAYS, PAYMENT_NAMES
from tests.integration.test_extract_vat_group import BASE_GROUP, NOTHING, add_vat


def value(text: str, normalized: str) -> CellValue:
    return CellValue(GoldState.VALUE, (text,), (normalized,), GoldPath.AGREE)


def prepare(cli, db, use_model, tmp_path: Path, *marked: str) -> str:  # type: ignore[no-untyped-def]
    """One extracted contract (payment_days found), a gold set marking `marked` fields."""
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    use_model(ScriptedModel(
        NOTHING, vat=(BASE_GROUP,), strict_vat=True, payment=(FOUND_DAYS,), strict_payment=True,
    ))
    assert cli("extract", doc).exit_code == 0
    cells = {(doc, "contract_number"): value("Х-1", "Х-1")}
    for name in marked:
        cells[(doc, name)] = value("10", "10")
    gold.load(
        db, ParsedGold(LoadKind.REVIEW, frozenset(cells), cells, [], []),
        file_name="eval/g.json", file_bytes=b"g", yes=True,
    )
    return doc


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


def test_payment_fields_in_the_gold_set_are_compared(cli, db, use_model, tmp_path) -> None:  # type: ignore[no-untyped-def]
    doc = prepare(cli, db, use_model, tmp_path, "payment_days")
    got = cases(cli, db)
    assert got[f"{doc}/payment_days"][0] == "correct"
    assert f"{doc}/contract_number" in got


def test_payment_fields_not_in_the_gold_set_are_skipped_without_error(  # type: ignore[no-untyped-def]
    cli, db, use_model, tmp_path
) -> None:
    doc = prepare(cli, db, use_model, tmp_path)
    got = cases(cli, db)
    assert f"{doc}/contract_number" in got
    assert not [key for key in got if key.split("/")[-1] in PAYMENT_NAMES]
