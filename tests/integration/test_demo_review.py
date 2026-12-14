"""The demo set of the review screen: its guard (T020) and its body (T021).

quickstart А2. The guard is a privacy guard: it refuses before any connection. Written by
the main session; the implementer must not edit, weaken, skip or delete these tests.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
from psycopg.conninfo import conninfo_to_dict

from docreader import db as dbmod
from docreader.check_queue import queue_cards
from docreader.config import load_settings

REPO = Path(__file__).resolve().parents[2]
DEMO_URL = "postgresql:///docreader_demo"


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("demo_review", REPO / "scripts/demo_review.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_review"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def demo():  # type: ignore[no-untyped-def]
    module = _load()
    yield module
    sys.modules.pop("demo_review", None)


@pytest.fixture
def no_connect(monkeypatch):  # type: ignore[no-untyped-def]
    calls: list[object] = []

    def spy(*args: object, **kwargs: object) -> None:
        calls.append(args)
        raise AssertionError("connected before the guard")

    monkeypatch.setattr(dbmod, "connect", spy)
    import psycopg

    monkeypatch.setattr(psycopg, "connect", spy)
    return calls


@pytest.mark.parametrize(
    "url",
    [None, "", "postgresql:///docreader", "postgresql:///postgres",
     "postgresql://localhost/docreader_demo_x", "postgresql:///docreader_test_1", "не url"],
)
def test_refuses_another_database(demo, no_connect, tmp_path, capsys, url) -> None:  # type: ignore[no-untyped-def]
    env = {"DOCREADER_DATA_DIR": str(tmp_path / "demo")}
    if url is not None:
        env["DOCREADER_DATABASE_URL"] = url
    assert demo.main(env, home=tmp_path / "home") == 2
    assert "docreader_demo" in capsys.readouterr().err
    assert no_connect == []
    assert not (tmp_path / "demo").exists()


def test_refuses_without_a_data_dir(demo, no_connect, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    for env in ({"DOCREADER_DATABASE_URL": DEMO_URL},
                {"DOCREADER_DATABASE_URL": DEMO_URL, "DOCREADER_DATA_DIR": "  "}):
        assert demo.main(env, home=tmp_path) == 2
        assert "DOCREADER_DATA_DIR" in capsys.readouterr().err
    assert no_connect == []


@pytest.mark.parametrize(
    "where", ["docreader-data", "docreader-data/sub", "docreader-data/../docreader-data"]
)
def test_refuses_the_work_data_dir(demo, no_connect, tmp_path, capsys, where) -> None:  # type: ignore[no-untyped-def]
    home = tmp_path / "home"
    env = {"DOCREADER_DATABASE_URL": DEMO_URL, "DOCREADER_DATA_DIR": str(home / where)}
    assert demo.main(env, home=home) == 2
    assert "рабочая" in capsys.readouterr().err
    assert no_connect == []


def test_refuses_the_work_data_dir_given_with_tilde(  # type: ignore[no-untyped-def]
    demo, no_connect, monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    env = {"DOCREADER_DATABASE_URL": DEMO_URL, "DOCREADER_DATA_DIR": "~/docreader-data"}
    assert demo.main(env, home=tmp_path) == 2
    assert no_connect == []


@pytest.mark.parametrize("where", [".", "tests/samples", "build/demo"])
def test_refuses_a_folder_in_the_repository(demo, no_connect, tmp_path, capsys, where) -> None:  # type: ignore[no-untyped-def]
    env = {"DOCREADER_DATABASE_URL": DEMO_URL, "DOCREADER_DATA_DIR": str(REPO / where)}
    assert demo.main(env, home=tmp_path) == 2
    assert "репозитория" in capsys.readouterr().err
    assert no_connect == []


def test_guard_accepts_a_temp_folder(demo, tmp_path) -> None:  # type: ignore[no-untyped-def]
    env = {"DOCREADER_DATABASE_URL": DEMO_URL, "DOCREADER_DATA_DIR": str(tmp_path / "demo")}
    url, data_dir = demo.guard(env, home=tmp_path / "home")
    assert url == DEMO_URL and data_dir == (tmp_path / "demo").resolve()


# --- the body (T021) -------------------------------------------------------------------------


def test_body_fills_a_queue_and_prints_only_counts(  # type: ignore[no-untyped-def]
    demo, database_url, data_dir, cli_env, capsys, monkeypatch
) -> None:
    cli_env(database_url)
    # the test database stands in for docreader_demo (only the name check is relaxed)
    monkeypatch.setattr(demo, "DEMO_DATABASE", conninfo_to_dict(database_url)["dbname"])
    env = {"DOCREADER_DATABASE_URL": database_url, "DOCREADER_DATA_DIR": str(data_dir),
           "DOCREADER_FORBID_MODELS": "1"}
    assert demo.main(env, home=data_dir.parent / "home") == 0
    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert lines and all(re.fullmatch(r"[a-z_ ]+: \d+", ln) for ln in lines), lines
    settings = load_settings()
    conn = dbmod.connect(settings)
    try:
        cards = queue_cards(conn, settings)
    finally:
        conn.close()
    assert len(cards) >= 3
    assert any(c["system"]["result"] == "rejected" for c in cards)
    assert any(c["system"]["result"] == "not_found" for c in cards)
    # a found value waits for review too, so «Подтвердить» and key 1 can be tried by hand
    assert any(c["system"]["result"] == "found" for c in cards)
    # feature 16 (T031): the group «НДС и валюта» is in the demo set and in the queue
    assert {c["field"] for c in cards} & {"vat_rate", "vat_amount", "currency"}
    assert dict(ln.split(": ") for ln in lines)["values"] == str(9 * 16)  # feature 17, 18 (13 → 16)


def test_body_leaves_earlier_documents_alone(  # type: ignore[no-untyped-def]
    demo, cli, db, database_url, data_dir, capsys, monkeypatch, tmp_path
) -> None:
    # quickstart А2 on this server: the demo database keeps documents of earlier demos
    # whose data folders are gone; the script touches only the documents it added
    from tests.synthetic.make_pdfs import make_contract_ru

    earlier = make_contract_ru(tmp_path / "earlier.pdf")
    added = cli("add", earlier, "--json")
    assert added.exit_code == 0, added.stderr
    old = __import__("json").loads(added.stdout)["files"][0]["document_id"]
    stages_before = db.execute(
        "SELECT stage, state FROM stage_status WHERE document_id = %s ORDER BY stage", (old,)
    ).fetchall()
    monkeypatch.setattr(demo, "DEMO_DATABASE", conninfo_to_dict(database_url)["dbname"])
    env = {"DOCREADER_DATABASE_URL": database_url, "DOCREADER_DATA_DIR": str(data_dir),
           "DOCREADER_FORBID_MODELS": "1"}
    assert demo.main(env, home=data_dir.parent / "home") == 0
    counts = dict(ln.split(": ") for ln in capsys.readouterr().out.splitlines())
    assert counts["documents"] == "9"  # the nine contracts of feature 06, not the earlier one
    assert db.execute(
        "SELECT count(*) FROM field_value WHERE document_id = %s", (old,)
    ).fetchone()[0] == 0
    assert db.execute(
        "SELECT stage, state FROM stage_status WHERE document_id = %s ORDER BY stage", (old,)
    ).fetchall() == stages_before
