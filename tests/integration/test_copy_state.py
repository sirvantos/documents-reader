"""The state of a document's copy in the data folder (feature 12d; T008).

research R-8: one check with a hash cache for the page view (12b) and the details of 12d.
Synthetic contracts only. Written by the main session; the implementer must not edit,
weaken, skip or delete these tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from docreader import pageview, registry
from docreader.config import load_settings
from tests.integration.test_pageview import original
from tests.integration.test_recognize import add
from tests.integration.test_recognize_reading import read
from tests.synthetic.make_pdfs import make_contract_ru


@pytest.fixture
def doc(cli, db, tmp_path: Path) -> str:
    (doc_id,), _ = add(cli, tmp_path / "contract", lambda p: make_contract_ru(p, pages=1))
    read(cli, doc_id)
    return doc_id


def row(db, doc_id: str) -> dict:
    found = registry.find_document(db, int(doc_id.split("-")[1]))
    assert found is not None
    return found


def test_untouched_copy_is_ok(db, doc) -> None:
    assert pageview.copy_state(load_settings(), row(db, doc)) == "ok"


def test_missing_copy(db, doc) -> None:
    settings = load_settings()
    original(db, settings, doc).unlink()
    assert pageview.copy_state(settings, row(db, doc)) == "missing"


def test_changed_copy(db, doc) -> None:
    settings = load_settings()
    path = original(db, settings, doc)
    saved = path.read_bytes()
    path.unlink()  # the copy is read-only: replace it, as test_pageview.py does
    path.write_bytes(saved + b"\n")
    assert pageview.copy_state(settings, row(db, doc)) == "changed"


def test_hash_is_cached_until_the_file_changes(
    db, doc, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings()
    pageview._HASHES.clear()
    calls: list[Path] = []
    real = pageview._file_sha256

    def spy(path: Path) -> str:
        calls.append(path)
        return real(path)

    monkeypatch.setattr(pageview, "_file_sha256", spy)
    document = row(db, doc)
    pageview.copy_state(settings, document)
    pageview.copy_state(settings, document)
    assert len(calls) == 1
    path = original(db, settings, doc)
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))  # same bytes
    assert pageview.copy_state(settings, document) == "ok"
    assert len(calls) == 2
