"""F-036, F-039, F-040, F-041, F-043, F-044 (feature 15, T073): nothing is lost silently.

Each case used to look like «nothing there» or skip quietly; now it names the problem. The new
texts are output changes on purpose (listed in T073's line of tasks.md).
Written by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pypdfium2
import pypdfium2.raw as pdfium_c
import pytest

from docreader import check_queue, outcomes, questions, runs, screenjob
from docreader.errors import UserError
from docreader.evaluation import CompareReport
from docreader.outcomes import EvalStage, RecordView, StoredCase
from docreader.processview import build_job_view
from docreader.render_eval import render_eval_compare_json, render_eval_compare_text
from docreader.screenjob import JobSnapshot, JobState

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"nothing_lost_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # @dataclass looks its module up there
    spec.loader.exec_module(module)
    return module


diagnose_scans = _script("diagnose_scans")
review_extraction = _script("review_extraction")


# --- F-036: an unreadable intake report on the «Приём» tab -------------------------------


@pytest.mark.parametrize("content", [None, "{not json"])
def test_unreadable_intake_report_is_named(tmp_path: Path, content: str | None) -> None:
    report = tmp_path / "intake-20261210-101500.json"
    if content is not None:
        report.write_text(content, encoding="utf-8")
    rejected = screenjob.rejected_from_report(str(report))
    view = build_job_view(JobSnapshot(state=JobState.FINISHED, rejected_files=rejected))
    assert view.rejected == ("отчёт приёма не читается: intake-20261210-101500.json",)


def test_readable_intake_report_still_lists_rejected_files(tmp_path: Path) -> None:
    report = tmp_path / "intake.json"
    report.write_text(json.dumps({"files": [
        {"path": "/x/in/a.pdf", "status": "added"},
        {"path": "/x/in/b.pdf", "status": "rejected", "reason": "не PDF"},
    ]}), encoding="utf-8")
    view = build_job_view(JobSnapshot(rejected_files=screenjob.rejected_from_report(str(report))))
    assert view.rejected == ("b.pdf — не PDF",)


# --- F-039: a broken cards.json of the check queue ---------------------------------------


def test_broken_cards_file_is_named(tmp_path: Path) -> None:
    folder = tmp_path / "checks" / "queue-20261210-1015"
    folder.mkdir(parents=True)
    (folder / "cards.json").write_text("{broken", encoding="utf-8")
    settings: Any = SimpleNamespace(data_dir=tmp_path)
    with pytest.raises(UserError, match=r"queue-20261210-1015/cards\.json.*не читается"):
        check_queue._build_cards(settings, "build-1")


def test_good_cards_file_is_still_found(tmp_path: Path) -> None:
    folder = tmp_path / "checks" / "queue-20261210-1015"
    folder.mkdir(parents=True)
    (folder / "cards.json").write_text(json.dumps(
        {"format": check_queue.CARDS_FORMAT, "build": "build-1", "cards": [{"key": "k"}]}
    ), encoding="utf-8")
    settings: Any = SimpleNamespace(data_dir=tmp_path)
    assert check_queue._build_cards(settings, "build-1") == [{"key": "k"}]


# --- F-040: a gold field missing from the catalog ----------------------------------------


class _Rows:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows

    def execute(self, *_args: object) -> _Rows:
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows


def test_a_field_missing_from_the_catalog_is_a_program_error(tmp_path: Path) -> None:
    conn: Any = _Rows([("D-0001", "no_such_field", "found", ["x"], ["x"], "5.1")])
    with pytest.raises(KeyError):
        questions.generate_questions(conn, tmp_path, tmp_path / "q.toml")
    assert not (tmp_path / "q.toml").exists()


# --- F-041: an unknown outcome in a comparison -------------------------------------------


def _rec(cases: dict[str, str]) -> RecordView:
    return RecordView(
        EvalStage.FIELDS, {}, "g1",
        {k: StoredCase(k, o, None, "0" * 16) for k, o in cases.items()},
    )


def test_unknown_outcome_is_counted_as_not_compared() -> None:
    c = outcomes.compare(
        _rec({"k": "bogus", "j": "correct"}), _rec({"k": "correct", "j": "correct"})
    )
    assert c.unknown == 1


def test_known_outcomes_count_no_unknown() -> None:
    c = outcomes.compare(_rec({"k": "wrong"}), _rec({"k": "correct"}))
    assert c.unknown == 0


def _report(c: outcomes.Comparison) -> CompareReport:
    row: Any = SimpleNamespace(id=1, stage=EvalStage.FIELDS, gold_version="g1")
    other: Any = SimpleNamespace(id=2, stage=EvalStage.FIELDS, gold_version="g1")
    return CompareReport(row, other, c)


def test_not_compared_line_in_text_and_json() -> None:
    c = outcomes.compare(_rec({"k": "bogus"}), _rec({"k": "correct"}))
    text = render_eval_compare_text(_report(c)).split("\n")
    assert "  не сравнено: 1 (неизвестный исход)" in text
    assert json.loads(render_eval_compare_json(_report(c)))["unknown"] == 1


def test_no_not_compared_line_without_unknown_outcomes() -> None:
    c = outcomes.compare(_rec({"k": "wrong"}), _rec({"k": "correct"}))
    assert "не сравнено" not in render_eval_compare_text(_report(c))


# --- F-043: the run version without git --------------------------------------------------


@pytest.fixture
def fresh_version():  # type: ignore[no-untyped-def]
    runs.code_version.cache_clear()
    yield
    runs.code_version.cache_clear()


def test_version_without_git_is_marked(fresh_version, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def no_git(*_a: object, **_k: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", no_git)
    assert runs.code_version() == importlib.metadata.version("docreader") + "+nogit"


def test_version_when_git_fails_is_marked(fresh_version, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        subprocess, "run",
        lambda *_a, **_k: subprocess.CompletedProcess([], 128, stdout="", stderr="not a repo"),
    )
    assert runs.code_version().endswith("+nogit")


def test_version_with_git_is_unchanged(fresh_version, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        subprocess, "run",
        lambda *_a, **_k: subprocess.CompletedProcess([], 0, stdout="abc1234-dirty\n", stderr=""),
    )
    assert runs.code_version() == "abc1234-dirty"


# --- F-044: diagnostic scripts -----------------------------------------------------------


class _Image:
    type = pdfium_c.FPDF_PAGEOBJ_IMAGE

    def __init__(self, error: BaseException) -> None:
        self.error = error

    def get_metadata(self) -> Any:
        return SimpleNamespace(
            width=100, height=200, horizontal_dpi=300, vertical_dpi=300, bits_per_pixel=8
        )

    def get_filters(self) -> tuple[str, ...]:
        raise self.error


class _Page:
    def __init__(self, obj: _Image) -> None:
        self.obj = obj

    def get_objects(self, **_k: object) -> list[_Image]:
        return [self.obj]


def test_diagnose_scans_tolerates_only_pdfium_errors_in_filters() -> None:
    found = diagnose_scans._main_image(_Page(_Image(pypdfium2.PdfiumError("broken filter"))))
    assert found == ((100, 200), 300, 8, ())
    with pytest.raises(ZeroDivisionError):
        diagnose_scans._main_image(_Page(_Image(ZeroDivisionError())))


def test_review_extraction_names_an_amount_it_cannot_read() -> None:
    hint = review_extraction.vat_hint("12 тыс.", "120")
    assert hint is not None and "не разобрано" in hint
    assert review_extraction.vat_hint(None, "120") is None  # one amount missing: nothing to say
    assert review_extraction.vat_hint("100", "120") is None


def test_broken_older_cards_file_does_not_hide_a_newer_build(tmp_path: Path) -> None:
    old = tmp_path / "checks" / "queue-20261201-0900"
    new = tmp_path / "checks" / "queue-20261210-1015"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    (old / "cards.json").write_text("{broken", encoding="utf-8")
    (new / "cards.json").write_text(json.dumps(
        {"format": check_queue.CARDS_FORMAT, "build": "build-1", "cards": [{"key": "k"}]}
    ), encoding="utf-8")
    settings: Any = SimpleNamespace(data_dir=tmp_path)
    assert check_queue._build_cards(settings, "build-1") == [{"key": "k"}]


@pytest.mark.parametrize("content", ["[]", '{"files": [{"status": "rejected"}]}'])
def test_intake_report_of_the_wrong_shape_is_named(tmp_path: Path, content: str) -> None:
    report = tmp_path / "intake-1.json"
    report.write_text(content, encoding="utf-8")
    view = build_job_view(JobSnapshot(rejected_files=screenjob.rejected_from_report(str(report))))
    assert view.rejected == ("отчёт приёма не читается: intake-1.json",)
