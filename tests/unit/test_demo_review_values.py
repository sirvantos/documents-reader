"""The demo set of the review screen gives the group «Оплата» values the rules can read (T023).

`_make_values_parseable` of scripts/demo_review.py writes normalized values for the found
fields of the demo contracts; without the payment group its found values have no number,
so the payment rule cannot be shown in the demo queue.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from docreader.fields import EXTRACTED_NAMES, FIELD_NAMES

REPO = Path(__file__).resolve().parents[2]


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("demo_review", REPO / "scripts/demo_review.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_review"] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop("demo_review", None)
    return module


class _FakeConn:
    def __init__(self) -> None:
        self.updated: dict[str, str] = {}

    def transaction(self) -> _FakeConn:
        return self

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[str, ...]) -> None:
        value, field = params[0], params[3]
        self.updated[field] = value


def test_demo_values_cover_the_payment_group() -> None:
    demo = _load()
    conn = _FakeConn()
    demo._make_values_parseable(conn, "D-0001", FIELD_NAMES)
    payment = {"payment_days", "payment_day_kind", "advance_share", "retention_share"}
    assert payment <= set(conn.updated)
    assert conn.updated["payment_days"].isdigit()
    assert conn.updated["payment_day_kind"] in {"рабочих", "календарных"}
    assert 0 <= float(conn.updated["advance_share"]) <= 100
    assert 0 <= float(conn.updated["retention_share"]) <= 100
    assert set(conn.updated) <= set(EXTRACTED_NAMES)


def test_demo_values_pass_the_terms_rules() -> None:
    # feature 18 (T020): the group «Сроки и гарантия» gets values the rules of feature 18 accept
    demo = _load()
    conn = _FakeConn()
    demo._make_values_parseable(conn, "D-0001", FIELD_NAMES)
    terms = {"work_end_date", "warranty_works_months", "performance_security_amount"}
    assert terms <= set(conn.updated)
    assert terms <= set(EXTRACTED_NAMES)
    # the demo set's contract end date (`names[5]`) is 2030-12-31
    contract_end = date.fromisoformat(conn.updated[FIELD_NAMES[5]])
    assert date.fromisoformat(conn.updated["work_end_date"]) <= contract_end
    assert int(conn.updated["warranty_works_months"]) > 0
    assert Decimal(conn.updated["performance_security_amount"]) > 0
