"""`pipeline.process`: intake and every stage in order (feature 14).

Part US1 (task T007): order, admission, events, nothing to do. research.md R-2–R-7, R-10;
FR-001–FR-003, FR-007, FR-009, FR-011. Synthetic contracts and fakes only.
"""

from __future__ import annotations

from typing import Any

import pytest

from docreader import checks, extraction, indexing, parsing, pipeline, reading, recognition
from docreader.config import load_settings
from docreader.pipeline import (
    DocumentStarted,
    IntakeDone,
    Outcome,
    ProcessRequest,
    ServicesChecked,
    StageFinished,
    StageStarted,
)
from docreader.stages import STAGES, Stage
from tests.integration.process_fixtures import install_fakes, make_folder

DOCS = ["D-0001", "D-0002", "D-0003"]
STAGE_FUNCTIONS = [
    (Stage.RECOGNITION, recognition, "recognize_documents"),
    (Stage.READING, reading, "read_documents"),
    (Stage.STRUCTURE, parsing, "parse_documents"),
    (Stage.EXTRACTION, extraction, "extract_documents"),
    (Stage.CHECKS, checks, "run_checks"),
    (Stage.INDEXING, indexing, "index_documents"),
]


@pytest.fixture
def folder(cli, tmp_path, use_engine, use_model, use_embedder):
    """A new folder of two digital contracts and one scan, the fakes installed.

    `cli` points the environment (data folder, database) at the test database.
    """
    made = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    return made


@pytest.fixture
def spy(monkeypatch):
    """Record every call of the six stage functions: (stage, args, kwargs)."""
    calls: list[tuple[Stage, tuple, dict[str, Any]]] = []
    for stage, module, name in STAGE_FUNCTIONS:
        real = getattr(module, name)

        def wrapper(*args, _stage=stage, _real=real, **kwargs):
            calls.append((_stage, args, kwargs))
            return _real(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapper)
    return calls


def run_counts(db) -> dict[str, int]:
    return dict(db.execute("SELECT stage, count(*) FROM run GROUP BY stage").fetchall())


def stage_states(db) -> dict[tuple[str, str], str]:
    return {
        (doc, stage): state
        for doc, stage, state in db.execute(
            "SELECT document_id, stage, state FROM stage_status"
        )
    }


def test_new_folder_goes_through_every_stage_in_order(folder, db, spy) -> None:
    events: list = []
    result = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)), events.append)

    assert result.outcome is Outcome.DONE
    assert [call[0] for call in spy] == list(STAGES)
    for stage, args, kwargs in spy:
        assert args[2] is None, stage  # never `seqs`/`ids`
        assert kwargs["only"] == set(DOCS), stage
        assert not kwargs.get("all_documents") and not kwargs.get("all_"), stage
        assert not kwargs.get("again") and not kwargs.get("force"), stage
    assert set(stage_states(db).values()) <= {"done", "needs_review"}
    assert len(stage_states(db)) == len(DOCS) * len(STAGES)
    counts = run_counts(db)
    assert counts == {"intake": 1, **{stage.value: 1 for stage in STAGES}}
    assert set(result.stage_runs) == set(STAGES)
    assert [d.document_id for d in result.documents] == DOCS
    for summary in result.documents:
        assert all(cell.ran for cell in summary.stages.values()), summary.document_id


def test_events_come_in_order(folder, db) -> None:
    events: list = []
    result = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)), events.append)

    assert list(result.events) == events
    assert isinstance(events[0], IntakeDone)
    assert events[0].added == 3
    assert isinstance(events[1], ServicesChecked)
    rest = events[2:]
    expected_kinds: list[type] = []
    for _ in STAGES:
        expected_kinds += [StageStarted, DocumentStarted, DocumentStarted, DocumentStarted,
                           StageFinished]
    assert [type(e) for e in rest] == expected_kinds
    started = [e for e in rest if isinstance(e, StageStarted)]
    assert [(e.stage, e.number, e.total, e.documents) for e in started] == [
        (stage, i, 6, 3) for i, stage in enumerate(STAGES, start=1)
    ]
    first_stage_docs = [e for e in rest[1:4]]
    assert [(e.document_id, e.number, e.total) for e in first_stage_docs] == [
        ("D-0001", 1, 3), ("D-0002", 2, 3), ("D-0003", 3, 3),
    ]
    finished = [e for e in rest if isinstance(e, StageFinished)]
    assert [e.run_id for e in finished] == [result.stage_runs[stage] for stage in STAGES]
    assert all(sum(e.counts.values()) == 3 for e in finished)


def test_second_run_has_nothing_to_do(folder, db) -> None:
    first = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
    assert first.outcome is Outcome.DONE
    before = run_counts(db)

    again = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert again.outcome is Outcome.NOTHING_TO_DO
    assert again.stage_runs == {}
    assert again.intake is not None and again.intake.existing == 3 and again.intake.added == 0
    after = run_counts(db)
    assert after == {**before, "intake": before["intake"] + 1}  # only the intake run (FR-011)
    assert pipeline.exit_code(again) == 0


def test_no_arguments_on_an_empty_registry_is_nothing_to_do(cli, db) -> None:
    result = pipeline.process(db, load_settings(), ProcessRequest())
    assert result.outcome is Outcome.NOTHING_TO_DO
    assert result.documents == ()
    assert run_counts(db) == {}


def test_no_arguments_takes_every_document_of_the_registry(folder, cli, db, spy) -> None:
    assert cli("add", folder).exit_code == 0
    result = pipeline.process(db, load_settings(), ProcessRequest())
    assert result.outcome is Outcome.DONE
    assert result.intake is None
    assert [d.document_id for d in result.documents] == DOCS
    assert set(stage_states(db).values()) <= {"done", "needs_review"}


def test_label_lands_on_every_run(folder, db) -> None:
    pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,), label="б1"))
    labels = db.execute("SELECT stage, label FROM run").fetchall()
    assert len(labels) == 1 + len(STAGES)
    assert {label for _, label in labels} == {"б1"}


# --- US2: resume after a stop, one document's failure (task T012) --------------------------


def runs_of(db, stage: str) -> list[int]:
    return [r for (r,) in db.execute("SELECT id FROM run WHERE stage = %s ORDER BY id", (stage,))]


def cell(db, doc_id: str, stage: str) -> tuple:
    return db.execute(
        "SELECT state, reason, run_id FROM stage_status WHERE document_id = %s AND stage = %s",
        (doc_id, stage),
    ).fetchone()


def interrupt_on_call(monkeypatch, module, name: str, call: int) -> dict[str, bool]:
    """`module.name` raises KeyboardInterrupt on its `call`-th call while `armed["on"]`."""
    real = getattr(module, name)
    counter = {"calls": 0}
    armed = {"on": True}

    def wrapper(*args, **kwargs):
        counter["calls"] += 1
        if armed["on"] and counter["calls"] == call:
            raise KeyboardInterrupt
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapper)
    return armed


def test_interrupt_in_extraction_then_resume(folder, cli, db, monkeypatch) -> None:
    armed = interrupt_on_call(monkeypatch, extraction, "_extract_document", 2)

    stopped = cli("process", folder)

    assert stopped.exit_code == 130, (stopped.stdout, stopped.stderr)
    assert "Прервано" in stopped.stderr
    (extraction_run,) = runs_of(db, "extraction")
    finished = db.execute("SELECT finished_at FROM run WHERE id = %s", (extraction_run,))
    assert finished.fetchone()[0] is not None
    assert cell(db, "D-0001", "extraction")[2] == extraction_run
    assert cell(db, "D-0002", "extraction")[0] == "pending"
    assert runs_of(db, "checks") == [] and runs_of(db, "indexing") == []
    early = {stage: runs_of(db, stage) for stage in ("recognition", "reading", "structure")}

    armed["on"] = False
    resumed = cli("process", folder)

    assert resumed.exit_code == 0, (resumed.stdout, resumed.stderr)
    assert {stage: runs_of(db, stage) for stage in early} == early  # SC-003
    assert len(runs_of(db, "extraction")) == 2
    assert cell(db, "D-0001", "extraction")[2] == extraction_run  # not extracted again
    for doc in DOCS:
        for stage in STAGES:
            assert cell(db, doc, stage)[0] in ("done", "needs_review"), (doc, stage)


def test_interrupt_in_checks_then_resume(folder, db, monkeypatch) -> None:
    armed = interrupt_on_call(monkeypatch, checks, "evaluate_document", 2)

    stopped = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert stopped.outcome is Outcome.INTERRUPTED
    assert pipeline.exit_code(stopped) == 130
    (checks_run,) = runs_of(db, "checks")
    assert stopped.stage_runs[Stage.CHECKS] == checks_run
    finished = db.execute("SELECT finished_at FROM run WHERE id = %s", (checks_run,))
    assert finished.fetchone()[0] is not None
    assert cell(db, "D-0001", "checks")[2] == checks_run
    assert cell(db, "D-0002", "checks")[0] == "pending"

    armed["on"] = False
    resumed = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert resumed.outcome is Outcome.DONE
    assert cell(db, "D-0001", "checks")[2] == checks_run
    assert all(cell(db, doc, "indexing")[0] == "done" for doc in DOCS)


def test_failed_structure_stops_only_that_document(folder, db, monkeypatch) -> None:
    real_load = parsing._load
    broken = {"on": True}

    def load(conn, doc_id):
        if broken["on"] and doc_id == "D-0002":
            raise ValueError("synthetic parse failure")
        return real_load(conn, doc_id)

    monkeypatch.setattr(parsing, "_load", load)

    result = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert result.outcome is Outcome.DONE
    assert pipeline.exit_code(result) == 0
    assert cell(db, "D-0002", "structure")[0] == "failed"
    for stage in ("extraction", "checks", "indexing"):
        assert cell(db, "D-0002", stage)[0] == "pending", stage
        assert cell(db, "D-0001", stage)[0] in ("done", "needs_review"), stage
        assert cell(db, "D-0003", stage)[0] in ("done", "needs_review"), stage
    summary = {d.document_id: d for d in result.documents}["D-0002"]
    for stage in (Stage.EXTRACTION, Stage.CHECKS, Stage.INDEXING):
        assert summary.stages[stage].blocked_by is Stage.STRUCTURE
        assert not summary.stages[stage].ran

    broken["on"] = False
    retried = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert retried.outcome is Outcome.DONE
    assert cell(db, "D-0002", "structure")[0] in ("done", "needs_review")
    assert cell(db, "D-0002", "indexing")[0] == "done"


def test_later_stages_reset_by_an_earlier_stage_are_redone(
    folder, db, use_model
) -> None:
    from docreader import stages
    from tests.fakes.llm import ScriptedModel
    from tests.integration.process_fixtures import DIGITAL_ANSWERS

    first = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
    assert first.outcome is Outcome.DONE
    reading_run = first.stage_runs[Stage.READING]
    kept = {doc: cell(db, doc, "indexing") for doc in ("D-0002", "D-0003")}
    # what `docreader read --all` does when the text of D-0001 has changed
    with db.transaction():
        stages.reset_later(db, "D-0001", Stage.READING, "текст изменён", reading_run)
    use_model(ScriptedModel(DIGITAL_ANSWERS["base"]))

    again = pipeline.process(db, load_settings(), ProcessRequest())

    assert again.outcome is Outcome.DONE
    assert set(again.stage_runs) == {Stage.STRUCTURE, Stage.EXTRACTION, Stage.CHECKS,
                                     Stage.INDEXING}
    for stage in ("structure", "extraction", "checks", "indexing"):
        state, _, run_id = cell(db, "D-0001", stage)
        assert state in ("done", "needs_review") and run_id == again.stage_runs[Stage(stage)]
    assert {doc: cell(db, doc, "indexing") for doc in kept} == kept


def test_interrupt_during_intake_then_resume(folder, cli, db, monkeypatch) -> None:
    from docreader import intake

    armed = interrupt_on_call(monkeypatch, intake, "_process_or_reject", 2)

    stopped = cli("process", folder)

    assert stopped.exit_code == 130, (stopped.stdout, stopped.stderr)
    assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM run WHERE stage <> 'intake'").fetchone()[0] == 0

    armed["on"] = False
    resumed = cli("process", folder)

    assert resumed.exit_code == 0, (resumed.stdout, resumed.stderr)
    assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 3
    for doc in DOCS:
        assert cell(db, doc, "indexing")[0] == "done", doc


def test_failed_scan_page_is_retried_like_recognize(
    folder, db, use_engine, use_model, use_embedder
) -> None:
    from tests.fakes.ocr import FailingEngine

    fakes = install_fakes(use_engine, use_model, use_embedder, documents=3)
    failing = FailingEngine(fail_calls={1}, inner=fakes.engine)
    use_engine(*[failing] * 8)

    first = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert first.outcome is Outcome.DONE
    state, _, _ = cell(db, "D-0003", "recognition")
    assert state == "needs_review"
    assert cell(db, "D-0003", "reading")[0] in ("done", "needs_review")  # later stages go on

    again = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert again.outcome is not Outcome.NOTHING_TO_DO
    assert Stage.RECOGNITION in again.stage_runs
    assert len(runs_of(db, "recognition")) == 2


# --- US3: services (task T014) -------------------------------------------------------------


def test_unavailable_services_are_listed_before_any_stage(
    cli, db, tmp_path, use_engine, use_model, use_embedder
) -> None:
    import httpx2

    from tests.fakes.embedding import DownEmbedder
    from tests.fakes.llm import ScriptedModel

    folder = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    use_model(ScriptedModel(models_error=httpx2.ConnectError("connection refused")))
    use_embedder(DownEmbedder())

    result = cli("process", folder)

    assert result.exit_code == 2, (result.stdout, result.stderr)
    lines = result.stdout.splitlines()
    assert lines[0] == "Нельзя начать: недоступны службы"
    assert any(line.startswith("  языковая модель: ") for line in lines)
    assert any(line.startswith("  модель поиска: ") for line in lines)
    assert not any(line.startswith("  движок распознавания") for line in lines)
    assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 3  # intake done
    assert db.execute("SELECT count(*) FROM run WHERE stage <> 'intake'").fetchone()[0] == 0


def test_only_services_of_stages_with_work_are_checked(folder, db, use_model) -> None:
    import httpx2

    from docreader import stages
    from tests.fakes.llm import ScriptedModel

    first = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
    assert first.outcome is Outcome.DONE
    with db.transaction():
        stages.set_state(db, "D-0002", Stage.INDEXING, stages.State.PENDING, None, None)
    use_model(ScriptedModel(models_error=httpx2.ConnectError("connection refused")))

    again = pipeline.process(db, load_settings(), ProcessRequest())

    assert again.outcome is Outcome.DONE
    assert again.services.needed == ("модель поиска",)
    assert again.services.problems == ()
    assert set(again.stage_runs) == {Stage.INDEXING}


def test_engine_is_not_checked_without_scans(
    cli, db, tmp_path, use_engine, use_model, use_embedder, monkeypatch
) -> None:
    from docreader import ocr_engines

    folder = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)

    def no_engine(*args, **kwargs):
        raise AssertionError("the engine must not be loaded")

    monkeypatch.setattr(ocr_engines, "load_engine", no_engine)

    result = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))

    assert result.outcome is Outcome.DONE
    assert "движок распознавания" not in result.services.needed


def test_forbidden_models_without_scans_stop_at_extraction(cli, db, tmp_path) -> None:
    folder = make_folder(tmp_path, scans=0, digital=2)  # no fakes: the real loaders

    result = cli("process", folder)

    assert result.exit_code == 2, (result.stdout, result.stderr)
    assert "Остановлено на этапе «Извлечение»: На этой машине языковая модель не запускается" in (
        result.stdout
    )
    for doc in ("D-0001", "D-0002"):
        for stage in ("recognition", "reading", "structure"):
            assert cell(db, doc, stage)[0] in ("done", "needs_review"), (doc, stage)
    assert runs_of(db, "checks") == [] and runs_of(db, "indexing") == []
    assert "Службы: языковая модель, модель поиска — не запускаются на этой машине" in (
        result.stderr
    )


def test_forbidden_models_with_a_scan_stop_at_recognition(cli, db, tmp_path) -> None:
    folder = make_folder(tmp_path, scans=1, digital=2)

    result = cli("process", folder)

    assert result.exit_code == 2, (result.stdout, result.stderr)
    assert "Остановлено на этапе «Распознавание»" in result.stdout
    assert runs_of(db, "reading") == []


def test_no_engine_chosen_is_an_unavailable_service(cli, db, tmp_path, data_dir) -> None:
    (data_dir / "settings.toml").write_text('[recognition]\nengine = ""\n', encoding="utf-8")
    folder = make_folder(tmp_path, scans=1, digital=2)

    result = cli("process", folder)

    assert result.exit_code == 2, (result.stdout, result.stderr)
    lines = result.stdout.splitlines()
    assert lines[0] == "Нельзя начать: недоступны службы"
    assert any(line.startswith("  движок распознавания: Не выбран движок") for line in lines)
    assert db.execute("SELECT count(*) FROM run WHERE stage <> 'intake'").fetchone()[0] == 0


def test_search_model_gone_mid_run_stops_and_resumes(
    cli, db, tmp_path, use_engine, use_model, use_embedder
) -> None:
    from tests.fakes.embedding import FailingEmbedder, HashEmbedder

    folder = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    use_embedder(FailingEmbedder(fail_on="D-0002", kind="connect"))

    stopped = cli("process", folder)

    assert stopped.exit_code == 2, (stopped.stdout, stopped.stderr)
    assert any(
        line.startswith("Остановлено на этапе «Индексация», D-0002: ")
        for line in stopped.stdout.splitlines()
    )
    assert cell(db, "D-0001", "indexing")[0] == "done"
    assert cell(db, "D-0002", "indexing")[0] == "pending"
    before = {stage: runs_of(db, stage) for stage in ("recognition", "reading", "structure",
                                                     "extraction", "checks")}

    use_embedder(HashEmbedder())
    resumed = cli("process", folder)

    assert resumed.exit_code == 0, (resumed.stdout, resumed.stderr)
    assert {stage: runs_of(db, stage) for stage in before} == before
    assert len(runs_of(db, "indexing")) == 2
    assert all(cell(db, doc, "indexing")[0] == "done" for doc in DOCS)


# --- US4: chosen documents (task T015) -----------------------------------------------------


def test_ids_process_only_those_documents(folder, cli, db) -> None:
    assert cli("add", folder).exit_code == 0
    assert cli("recognize").exit_code == 0
    assert cli("read").exit_code == 0

    result = cli("process", "D-0002")

    assert result.exit_code == 0, (result.stdout, result.stderr)
    for stage in ("structure", "extraction", "checks", "indexing"):
        assert cell(db, "D-0002", stage)[0] in ("done", "needs_review"), stage
        assert cell(db, "D-0001", stage)[0] == "pending", stage
        assert cell(db, "D-0003", stage)[0] == "pending", stage
    others = db.execute("SELECT count(*) FROM passage WHERE document_id <> 'D-0002'")
    assert others.fetchone()[0] == 0


def test_folder_with_an_already_added_file(cli, db, tmp_path, use_engine, use_model,
                                          use_embedder) -> None:
    folder = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    assert cli("add", folder / "contract-1.pdf").exit_code == 0

    result = cli("process", folder)

    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert "Приём: добавлено 1, уже было 1, отклонено 0" in result.stderr
    assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 2
    for doc in ("D-0001", "D-0002"):
        assert cell(db, doc, "indexing")[0] == "done", doc


def test_unknown_id_is_reported_and_the_rest_processed(folder, cli, db) -> None:
    assert cli("add", folder).exit_code == 0

    result = cli("process", "D-0002", "D-0042")

    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert "D-0042: не найден — список документов: docreader list" in result.stdout.splitlines()
    assert cell(db, "D-0002", "indexing")[0] == "done"
    assert cell(db, "D-0001", "reading")[0] == "pending"


def test_missing_path_stops_before_anything(cli, db) -> None:
    result = cli("process", "нет/такого")

    assert result.exit_code == 1
    assert "Путь не найден: нет/такого" in result.stderr
    assert db.execute("SELECT count(*) FROM run").fetchone()[0] == 0


def test_folder_and_id_together(cli, db, tmp_path, use_engine, use_model, use_embedder) -> None:
    folder = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    first = folder.parent / "first"
    first.mkdir()
    (folder / "contract-1.pdf").rename(first / "contract-1.pdf")
    assert cli("add", first).exit_code == 0  # D-0001

    result = cli("process", folder, "D-0001")

    assert result.exit_code == 0, (result.stdout, result.stderr)
    for doc in ("D-0001", "D-0002"):
        assert cell(db, doc, "indexing")[0] == "done", doc


@pytest.mark.parametrize("case", ["empty folder", "only rejected", "only unknown id"])
def test_arguments_without_documents_touch_nothing(folder, cli, db, tmp_path, case) -> None:
    assert cli("add", folder).exit_code == 0  # unfinished documents in the registry
    other = tmp_path / "other"
    other.mkdir()
    if case == "only rejected":
        (other / "смета.txt").write_text("не договор", encoding="utf-8")
    args = ("D-0042",) if case == "only unknown id" else (other,)

    result = cli("process", *args)

    assert result.exit_code == (1 if case == "only unknown id" else 0), result.stdout
    assert db.execute("SELECT count(*) FROM run WHERE stage <> 'intake'").fetchone()[0] == 0
    lines = result.stdout.splitlines()
    assert lines[0] == "Делать нечего: все этапы выбранных документов выполнены"
    if case == "only rejected":
        assert any(line.startswith("Отклонено при приёме: ") for line in lines)
    if case == "only unknown id":
        assert "D-0042: не найден — список документов: docreader list" in lines
