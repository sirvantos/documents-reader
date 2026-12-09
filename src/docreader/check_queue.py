"""The queue page of field checks and the parse of its answers (feature 06, research R-9).

Cards are the fields with status `needs_review` or `rejected` of documents whose checks are up
to date. The page is the one of feature 02 (`review_page.render_html`, check mode).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from docreader import catalog
from docreader.checks import (
    CHECKS_VERSION,
    FIELDS,
    SYSTEM_CHANGED,
    DecisionKind,
    FieldStatus,
    documents_with_extraction,
    recheck,
    split_fresh,
)
from docreader.config import Settings, relative_label
from docreader.decisions import (
    Decision,
    DecisionRejected,
    check_clause,
    normalize_correction,
    store_decision,
)
from docreader.errors import UserError
from docreader.ids import format_document_id, parse_document_id
from docreader.review_page import PageImages, Shown, new_build, render_html

ANSWERS_FORMAT = "docreader-check-review/1"
CARDS_FORMAT = "docreader-check-cards/1"

_CATALOG_ORDER = {f.name: i for i, f in enumerate(catalog.CATALOG)}


def sort_cards(cards: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Five required fields first, then the end date; inside a group `system_changed` cards
    first, then by document and catalog order of the field (research R-9)."""

    def key(card: dict[str, Any]) -> tuple[int, int, str, int]:
        return (
            card["field"] == "contract_end_date",
            SYSTEM_CHANGED not in card["flags"],
            card["document_id"],
            _CATALOG_ORDER.get(card["field"], len(_CATALOG_ORDER)),
        )

    return sorted(cards, key=key)


@dataclass(frozen=True)
class ParsedAnswers:
    decisions: dict[tuple[str, str], Decision]
    errors: list[tuple[str, str]]  # (card key, reason code)
    skipped: int


def parse_answers(data: bytes, cards: Sequence[dict[str, Any]]) -> ParsedAnswers:
    """The answers file of the queue page against the cards of its build (contracts/files.md)."""
    try:
        doc = json.loads(data)
    except ValueError:
        raise UserError("Файл ответов не разобрать: это не JSON") from None
    if not isinstance(doc, dict) or doc.get("format") != ANSWERS_FORMAT:
        raise UserError(f"Файл ответов не того формата: ожидается {ANSWERS_FORMAT}")
    items = doc.get("cards")
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise UserError("В файле ответов нет списка карточек")
    by_key = {c["key"]: c for c in cards}
    decisions: dict[tuple[str, str], Decision] = {}
    errors: list[tuple[str, str]] = []
    skipped = 0
    for item in items:
        key = str(item.get("key"))
        card = by_key.get(key)
        if card is None:
            errors.append((key, "unknown_card"))
            continue
        pair = (card["document_id"], card["field"])
        answer = item.get("answer")
        if answer == "skip":
            skipped += 1
        elif answer == "absent":
            decisions[pair] = Decision(DecisionKind.ABSENT, None, None, None)
        elif answer == "agree":
            if card["system"]["result"] == "found":
                decisions[pair] = Decision(DecisionKind.CONFIRM, None, None, None)
            else:
                errors.append((key, "agree_without_value"))
        elif answer == "typed":
            text = item.get("value")
            clause = item.get("clause")
            try:
                decisions[pair] = normalize_correction(
                    card["field"], text if isinstance(text, str) else "",
                    clause if isinstance(clause, str) else None,
                )
            except DecisionRejected:  # empty or not of the field's kind (feature 06 code)
                errors.append((key, "kind_invalid"))
        else:
            errors.append((key, "unknown_answer"))
    return ParsedAnswers(decisions, errors, skipped)


@dataclass(frozen=True)
class QueueBuilt:
    path: str  # index.html, relative to the data folder
    build: str
    cards: int
    by_status: dict[str, int]
    by_field: dict[str, int]
    system_changed: int
    stale: int

    def to_json(self) -> dict[str, object]:
        return {
            "path": self.path, "build": self.build, "cards": self.cards,
            "by_status": self.by_status, "by_field": self.by_field,
            "system_changed": self.system_changed, "stale": self.stale,
        }


def _documents(conn: psycopg.Connection, ids: Sequence[str] | None) -> list[str]:
    have = documents_with_extraction(conn)
    if not ids:
        return have
    wanted = sorted({format_document_id(parse_document_id(i)) for i in ids})
    for doc in wanted:
        if doc not in have:
            raise UserError(
                f"У документа {doc} нет результатов извлечения — выполните docreader extract {doc}"
            )
    return wanted


_SCREEN_KEYS = ("quote_start", "quote_end", "text_sha256")


def _system(row: tuple) -> dict[str, Any]:
    """The `system` part of a card; `image` stays None (the page build adds it)."""
    result, value, normalized, quote, clause, pages, p_value, p_quote, p_clause = row
    system: dict[str, Any] = {
        "result": result, "value": value, "normalized": normalized, "quote": quote,
        "clause": clause, "pages": list(pages or ()), "image": None,
    }
    if result == "rejected":
        # the model's proposal, not accepted: its quote was not confirmed (analyze U1)
        system.update(value=p_value, quote=p_quote, clause=p_clause, unconfirmed=True)
    return system


def _cards(
    conn: psycopg.Connection, settings: Settings, ids: Sequence[str] | None
) -> tuple[list[dict[str, Any]], int]:
    """The sorted cards of fresh documents (with the screen keys) and the count of stale ones."""
    docs = _documents(conn, ids)
    fresh, stale = split_fresh(conn, settings, docs)
    rows = conn.execute(
        "SELECT s.document_id, s.field, s.status, s.reasons, s.flags, v.result, v.value_text,"
        " v.value_normalized, v.quote, v.clause_key, v.pages,"
        " v.proposed_value, v.proposed_quote, v.proposed_clause,"
        " v.quote_start, v.quote_end, t.text_sha256, d.kind, d.value_text, d.system_normalized"
        " FROM field_status s JOIN field_value v USING (document_id, field)"
        " LEFT JOIN document_text t USING (document_id)"
        " LEFT JOIN field_decision d USING (document_id, field)"
        " WHERE s.document_id = ANY(%s) AND s.status = ANY(%s)",
        (fresh, [FieldStatus.NEEDS_REVIEW.value, FieldStatus.REJECTED.value]),
    ).fetchall()
    cards: list[dict[str, Any]] = []
    for row in rows:
        doc, field, status, reasons, flags = row[:5]
        found = row[5] == "found"
        d_kind, d_value, d_normalized = row[17:20]
        cards.append({
            "key": f"{doc}/{field}", "document_id": doc, "field": field,
            "status": status, "reasons": list(reasons), "flags": list(flags),
            "system": _system(row[5:14]),
            "decision": None if d_kind is None else {
                "kind": d_kind, "value": d_value, "system_normalized": d_normalized,
            },
            "quote_start": row[14] if found else None,
            "quote_end": row[15] if found else None,
            "text_sha256": row[16],
        })
    return sort_cards(cards), len(stale)


def queue_cards(
    conn: psycopg.Connection, settings: Settings, ids: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """The cards of the queue without files or images, for the screen (feature 12e, R-8).

    Each card is the one of `cards.json` plus `quote_start`, `quote_end` (found values only)
    and `text_sha256` of the document text."""
    return _cards(conn, settings, ids)[0]


def build_queue(
    conn: psycopg.Connection, settings: Settings, ids: Sequence[str] | None, out: Path | None
) -> QueueBuilt:
    """Write `checks/queue-<build>/` (cards.json, index.html, img/) and count the cards."""
    cards, stale = _cards(conn, settings, ids)
    build, folder = new_build(settings, out, parent="checks", prefix="queue")
    folder.mkdir(parents=True)
    (folder / "img").mkdir()
    images = PageImages(conn, settings, folder / "img")
    page_cards: list[dict[str, Any]] = []
    try:
        for doc in sorted({c["document_id"] for c in cards}):
            images.open(doc)
            for card in (c for c in cards if c["document_id"] == doc):
                system = card["system"]
                shown_images: list[str] = []
                if system["result"] == "found":
                    shown = Shown(
                        system["value"], system["normalized"], system["clause"], system["quote"],
                        card["quote_start"], card["quote_end"], tuple(system["pages"]),
                    )
                    shown_images = [f"img/{n}" for n in images.of_quote(shown)]
                    system["image"] = shown_images[0]
                source = None if system["value"] is None else {**system, "images": shown_images}
                spec = catalog.field(card["field"])
                page_cards.append({
                    **{k: v for k, v in card.items() if k not in _SCREEN_KEYS},
                    "label": spec.label, "kind": spec.kind.value, "mark": card["status"],
                    "model": source, "rules": [], "places": [],
                })
    finally:
        images.close()
    order = {c["key"]: i for i, c in enumerate(cards)}
    page_cards.sort(key=lambda c: order[c["key"]])
    cards = [{k: v for k, v in c.items() if k not in _SCREEN_KEYS} for c in cards]
    document = {
        "format": CARDS_FORMAT, "build": build, "checks_version": CHECKS_VERSION, "cards": cards,
    }
    (folder / "cards.json").write_text(
        json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (folder / "index.html").write_text(
        render_html(build, page_cards, answers_format=ANSWERS_FORMAT, check=True),
        encoding="utf-8",
    )
    fields = Counter(c["field"] for c in cards)
    by_field = dict(sorted(fields.items(), key=lambda kv: (-kv[1], FIELDS.index(kv[0]))))
    statuses = Counter(c["status"] for c in cards)
    return QueueBuilt(
        path=relative_label(folder / "index.html", settings.data_dir),
        build=build,
        cards=len(cards),
        by_status={s.value: statuses.get(s.value, 0) for s in FieldStatus},
        by_field=by_field,
        system_changed=sum(SYSTEM_CHANGED in c["flags"] for c in cards),
        stale=stale,
    )


# --- loading the answers (research R-9, T018) ----------------------------------------------


@dataclass
class CheckLoadReport:
    cards: int
    accepted: dict[str, int]
    skipped: int
    errors: list[tuple[str, str]]
    not_applied: int
    recomputed: int

    def to_json(self) -> dict[str, object]:
        return {
            "cards": self.cards, "accepted": self.accepted, "skipped": self.skipped,
            "errors": [{"key": k, "reason": r} for k, r in self.errors],
            "not_applied": self.not_applied, "recomputed": self.recomputed,
        }


def _build_cards(settings: Settings, build: object) -> list[dict[str, Any]]:
    """The cards of the build the answers name, from `checks/queue-…/cards.json`."""
    root = settings.data_dir / "checks"
    broken: Path | None = None  # a broken older queue must not hide the build in a newer one
    for path in sorted(root.glob("queue-*/cards.json")) if root.is_dir() else []:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            broken = broken or path
            continue
        if doc.get("format") == CARDS_FORMAT and doc.get("build") == build:
            return list(doc["cards"])
    if broken is not None:
        raise UserError(f"файл карточек {broken.parent.name}/{broken.name} не читается")
    raise UserError(
        f"Сборка очереди «{build}» не найдена в папке данных (checks/queue-…): "
        "соберите очередь заново — docreader check queue"
    )


def load_answers(conn: psycopg.Connection, settings: Settings, path: Path) -> CheckLoadReport:
    """Store the decisions of a queue page answers file and recompute those documents.

    The system value of a decision is the one shown on the card (cards.json of the build);
    if the extraction changed since, the next status marks it «system_changed» (R-6 row 2).
    A decision for a document or field no longer extracted is not applied (counted).
    """
    try:
        data = path.read_bytes()
    except OSError:
        raise UserError(f"Файл ответов не прочитать: {path}") from None
    parse_answers(data, [])  # a file that is not an answers file stops here, with its reason
    cards = _build_cards(settings, json.loads(data).get("build"))
    parsed = parse_answers(data, cards)
    by_key = {c["key"]: c for c in cards}
    sha = hashlib.sha256(data).hexdigest()
    accepted = {k.value: 0 for k in DecisionKind}
    not_applied = 0
    touched: set[str] = set()
    refused: list[tuple[str, str]] = []
    with conn.transaction():
        for (doc, field), decision in parsed.decisions.items():
            exists = conn.execute(
                "SELECT 1 FROM field_value WHERE document_id = %s AND field = %s", (doc, field)
            ).fetchone()
            if exists is None:
                not_applied += 1
                continue
            try:
                check_clause(conn, doc, decision.clause_key)
            except DecisionRejected as exc:
                refused.append((f"{doc}/{field}", exc.code))
                continue
            system = by_key[f"{doc}/{field}"]["system"]
            store_decision(
                conn, doc, field, decision, system["result"], system["normalized"], sha
            )
            accepted[decision.kind.value] += 1
            touched.add(doc)
    recomputed = recheck(conn, settings, sorted(touched))
    return CheckLoadReport(
        cards=len(parsed.decisions) + parsed.skipped + len(parsed.errors),
        accepted=accepted, skipped=parsed.skipped, errors=[*parsed.errors, *refused],
        not_applied=not_applied, recomputed=recomputed,
    )
