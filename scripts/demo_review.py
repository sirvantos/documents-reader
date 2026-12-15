"""A demo set for checking the review screen by hand on the dev server (feature 12e).

quickstart А2: synthetic contracts of feature 06, added, read and parsed, with synthetic
field values (no model) and checks, in a throwaway data folder and the `docreader_demo`
database. Prints only counts.

    DOCREADER_DATA_DIR=$(mktemp -d) DOCREADER_DATABASE_URL=postgresql:///docreader_demo \
      uv run python scripts/demo_review.py

The guard runs first, before any connection: the database must be `docreader_demo`, the
data folder set, not `~/docreader-data` or inside it, and not inside the repository
(CLAUDE.md «Machines», «Data privacy»).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from psycopg.conninfo import conninfo_to_dict

REPO = Path(__file__).resolve().parents[1]
DEMO_DATABASE = "docreader_demo"
DEFAULT_DATABASE_URL = "postgresql:///docreader"  # the CLI's default (config.py)
EXIT_REFUSED = 2


class Refused(Exception):
    """The demo must not run against this database or data folder."""


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def guard(env: Mapping[str, str], *, home: Path, repo: Path = REPO) -> tuple[str, Path]:
    """The database URL and data folder to use, or `Refused` with the reason (no I/O)."""
    url = env.get("DOCREADER_DATABASE_URL") or DEFAULT_DATABASE_URL
    try:
        name = conninfo_to_dict(url).get("dbname")
    except Exception:
        name = None
    if name != DEMO_DATABASE:
        raise Refused(
            f"База данных должна быть {DEMO_DATABASE}, а не «{name or '?'}»: "
            f"DOCREADER_DATABASE_URL=postgresql:///{DEMO_DATABASE}"
        )
    raw = env.get("DOCREADER_DATA_DIR", "").strip()
    if not raw:
        raise Refused("Не задана DOCREADER_DATA_DIR: укажите временную папку (mktemp -d)")
    data_dir = Path(raw).expanduser().resolve()
    work = (home / "docreader-data").resolve()
    if _inside(data_dir, work):
        raise Refused(f"Папка данных {work} — рабочая: укажите временную папку (mktemp -d)")
    if _inside(data_dir, repo.resolve()):
        raise Refused("Папка данных внутри репозитория: укажите временную папку (mktemp -d)")
    return url, data_dir


def _make_values_parseable(
    conn: Any, document_id: str, names: Sequence[str], *, vat_mismatch: bool = False
) -> None:
    """Give found amounts, the date and the group «НДС и валюта» a normalized value the
    rules can read (the span text of `insert_extraction` is not a number). With
    `vat_mismatch` the amount with VAT does not follow from the one without it and the
    VAT amount, so the found amount waits for review and can be confirmed on the screen."""
    with_vat = "1150000.00" if vat_mismatch else "1200000.00"
    normalized = {
        names[3]: "1000000.00", names[4]: with_vat, names[5]: "2030-12-31",
        "vat_rate": "20", "vat_amount": "200000.00", "currency": "RUB",
        # the group «Оплата» (feature 17): a term above zero days, shares within 0–100
        "payment_days": "30", "payment_day_kind": "календарных",
        "advance_share": "30", "retention_share": "5",
        # the group «Сроки и гарантия» (feature 18): the work ends before the contract's end
        # (2030-12-31), warranty 60 months, a performance security above zero
        "work_end_date": "2030-06-30", "warranty_works_months": "60",
        "performance_security_amount": "50000.00",
    }
    with conn.transaction():
        for field, value in normalized.items():
            conn.execute(
                "UPDATE field_value SET value_normalized = %s, value_text = %s"
                " WHERE document_id = %s AND field = %s AND result = 'found'",
                (value, value, document_id, field),
            )


def build(database_url: str, data_dir: Path) -> dict[str, int]:
    """Fill the demo set; returns the counts to print (T021). Call only after `guard`."""
    sys.path.insert(0, str(REPO))  # `tests.synthetic` and `tests.integration` live in the repo
    os.environ["DOCREADER_DATA_DIR"] = str(data_dir)
    os.environ["DOCREADER_DATABASE_URL"] = database_url

    from docreader import checks, db, parsing, reading, registry
    from docreader.check_queue import queue_cards
    from docreader.config import load_settings
    from docreader.fields import EXTRACTED_FIELDS, EXTRACTED_NAMES, FIELD_NAMES
    from docreader.ids import parse_document_id
    from docreader.intake import run_intake
    from tests.integration.field_rows import insert_extraction
    from tests.synthetic.make_pdfs import make_check_contracts

    settings = load_settings()
    paths = make_check_contracts(data_dir / "demo-input")
    conn = db.connect(settings)
    try:
        db.apply_migrations(conn)  # a no-op when the schema is current
        # only the documents of this demo: the demo database may keep earlier ones whose
        # data folders are gone (quickstart А2)
        intake = run_intake(conn, settings, paths)
        ids = sorted({f["document_id"] for f in intake.report["files"] if f.get("document_id")})
        seqs = [parse_document_id(i) for i in ids]
        reading.read_documents(conn, settings, seqs, all_documents=False, label=None)
        parsing.parse_documents(conn, settings, seqs, all_documents=False, label=None)
        documents = [d for d in registry.list_documents(conn) if d["id"] in ids]
        # Each document gets a different mix so the queue holds rejected and not_found values.
        mixes: list[dict[str, str]] = [
            {FIELD_NAMES[4]: "rejected"},
            {FIELD_NAMES[5]: "not_found"},
            {FIELD_NAMES[3]: "rejected", FIELD_NAMES[5]: "not_found"},
            {FIELD_NAMES[1]: "not_found", "currency": "not_found"},
        ]
        values = 0
        for index, document in enumerate(documents):
            mix = mixes[index % len(mixes)]
            insert_extraction(conn, document["id"], variants=mix, fields=EXTRACTED_FIELDS)
            # documents whose amounts are both found get a VAT mismatch in turn
            amounts_found = not ({FIELD_NAMES[3], FIELD_NAMES[4]} & set(mix))
            _make_values_parseable(conn, document["id"], FIELD_NAMES,
                                   vat_mismatch=amounts_found and index % 2 == 1)
            values += len(EXTRACTED_NAMES)
        checks.run_checks(conn, settings, ids, all_=False, again=True)
        queue = len(queue_cards(conn, settings, ids))
    finally:
        conn.close()
    return {"documents": len(documents), "values": values, "queue": queue}


def main(env: Mapping[str, str] | None = None, home: Path | None = None) -> int:
    try:
        url, data_dir = guard(os.environ if env is None else env,
                              home=Path.home() if home is None else home)
    except Refused as exc:
        print(f"demo_review: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    counts = build(url, data_dir)
    for name, value in counts.items():
        print(f"{name}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
