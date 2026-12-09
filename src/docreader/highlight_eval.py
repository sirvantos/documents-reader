"""`eval highlight pick|load`: the SC-003 check of highlighting on the screen (feature 12b).

`pick` writes a marks file with a random sample of found field values (positions only, no
contract text); the analyst opens each one on the screen and marks it right or wrong; `load`
reads the marks and writes one `highlight` record of the results table.
Specs: specs/014-page-view-and-highlight/contracts/cli.md, data-model.md, research R-9.
"""

from __future__ import annotations

import csv
import hashlib
import random
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg

from docreader import evaluation, numwords
from docreader.config import Settings, relative_label
from docreader.errors import UserError
from docreader.outcomes import EvalStage
from docreader.runs import code_version

PICK_COUNT = 30
MIN_MARKED = 30  # SC-003: the least number of marked quotes
HEADER = ("n", "document", "field", "quote", "text_sha256", "mark")
_SHA_LEN = 16
_MARKS = {"верно": "correct", "неверно": "wrong", "": "unlabeled"}


@dataclass(frozen=True)
class PickResult:
    path: Path
    rows: int
    candidates: int
    documents: int
    seed: int


@dataclass(frozen=True)
class LoadResult:
    record: int
    correct: int
    wrong: int
    unlabeled: int


def pick(
    conn: psycopg.Connection,
    settings: Settings,
    *,
    count: int = PICK_COUNT,
    seed: int | None = None,
    now: datetime | None = None,
) -> PickResult:
    """Write the marks file of a random sample of found values with the current text."""
    found = conn.execute(
        "SELECT f.document_id, f.field, f.quote_start, f.quote_end, t.text_sha256"
        " FROM field_value f JOIN document_text t ON t.document_id = f.document_id"
        " WHERE f.result = 'found' AND f.source_text_sha256 = t.text_sha256"
        " AND f.quote_start IS NOT NULL AND f.quote_end IS NOT NULL"
        " ORDER BY f.document_id, f.field"
    ).fetchall()
    if not found:
        raise UserError("Нет найденных значений полей: сначала `docreader extract`")
    used_seed = secrets.randbelow(100000) if seed is None else seed
    chosen = sorted(
        random.Random(used_seed).sample(found, min(count, len(found))),
        key=lambda r: (r[0], r[1]),
    )
    moment = now or datetime.now()
    path = settings.data_dir / "eval" / f"highlight-{moment:%Y%m%d-%H%M%S}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(HEADER)
        for n, (doc, field, start, end, sha) in enumerate(chosen, start=1):
            writer.writerow([n, doc, field, f"#{start}-{end}", sha[:_SHA_LEN], ""])
    return PickResult(
        path=path, rows=len(chosen), candidates=len(found),
        documents=len({r[0] for r in chosen}), seed=used_seed,
    )


def pick_lines(result: PickResult, settings: Settings) -> list[str]:
    return [
        f"Выбрано цитат: {result.rows} из {result.candidates} найденных значений"
        f" (документов: {result.documents}, зерно {result.seed})",
        f"Файл: {result.path}",
        "Откройте каждую строку на экране (docreader ui): «Документ» и «Цитата» из файла;"
        " отметьте «верно» или «неверно» в столбце mark.",
    ]


def load(
    conn: psycopg.Connection, settings: Settings, path: Path, *, label: str
) -> LoadResult:
    """Read the marks file and write one `highlight` record; any error writes nothing."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise UserError(f"Не удалось прочитать файл отметок {path}: {exc.strerror}") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UserError(f"Файл отметок {path} не в кодировке UTF-8") from exc
    reader = csv.DictReader(text.splitlines(), delimiter=";")
    for column in HEADER:
        if column not in (reader.fieldnames or []):
            raise UserError(f"В файле отметок нет столбца {column}")
    current: dict[str, str] = {
        d: sha for d, sha in conn.execute(
            "SELECT document_id, text_sha256 FROM document_text"
        ).fetchall()
    }
    known = {d for (d,) in conn.execute("SELECT id FROM document").fetchall()}
    seen: set[tuple[str, str]] = set()
    cases: list[evaluation.CaseRow] = []
    for line_no, row in enumerate(reader, start=2):
        doc, field = row["document"].strip(), row["field"].strip()
        mark = row["mark"] or ""
        outcome = _MARKS.get(mark.strip().lower())
        if outcome is None:
            raise UserError(
                f"строка {line_no}: неизвестная отметка «{mark.strip()}»"
                " (нужно «верно», «неверно» или пусто)"
            )
        if (doc, field) in seen:
            raise UserError(f"повтор пары (документ, поле) в строке {line_no}: {doc} {field}")
        seen.add((doc, field))
        if doc not in known:
            raise UserError(f"строка {line_no}: документа {doc} нет в реестре")
        if current.get(doc, "")[:_SHA_LEN] != row["text_sha256"].strip():
            raise UserError(
                f"строка {line_no}: текст документа {doc} изменился после выборки;"
                " выберите цитаты заново (`docreader eval highlight pick`)"
            )
        content = ";".join([doc, field, row["quote"], row["text_sha256"], mark])
        cases.append(evaluation.CaseRow(
            case_key=f"{doc}/{field}", document_id=doc, outcome=outcome, field=field,
            gold_sha=hashlib.sha256(content.encode("utf-8")).hexdigest()[:_SHA_LEN],
        ))
    counts = {k: sum(c.outcome == k for c in cases) for k in ("correct", "wrong", "unlabeled")}
    scored = counts["correct"] + counts["wrong"]
    metrics = {"overall": {
        "counts": counts, "scored": scored,
        "share": counts["correct"] / scored if scored else None,
    }}
    record = evaluation.write_record(
        conn, stage=EvalStage.HIGHLIGHT, label=label,
        provenance={
            "code_version": code_version(), "marks_sha256": hashlib.sha256(raw).hexdigest(),
        },
        gold_sha256=None, questions_sha256=None, reviewed_share=None, blind_summary=None,
        metrics=metrics, cases=cases, review_file=None,
        from_file=relative_label(path, settings.data_dir),
    )
    return LoadResult(record, counts["correct"], counts["wrong"], counts["unlabeled"])


def load_lines(result: LoadResult) -> list[str]:
    scored = result.correct + result.wrong
    share = numwords.decimal_comma(result.correct / scored, 2) if scored else "—"
    lines = [
        f"Запись {result.record} (highlight): верно {result.correct}, неверно {result.wrong},"
        f" не отмечено {result.unlabeled} — доля верных {share} ({result.correct} из {scored})"
    ]
    if scored < MIN_MARKED:
        lines.append(
            f"Замечание: для SC-003 нужно не меньше {MIN_MARKED} отмеченных цитат"
            f" (сейчас {scored})."
        )
    return lines
