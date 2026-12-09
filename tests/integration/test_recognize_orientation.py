"""F-038 (feature 15, T072): pages whose orientation detector failed are counted in the total.

`recognize --json` has `totals.orientation_failed`; the text total names them only when there
are any (the line stays as before otherwise). Scripted engine, no real engine. Written by the
main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

from docreader.ocr import EngineLine, EngineOutput
from tests.fakes.ocr import FailingEngine, ScriptedEngine
from tests.integration.test_recognize import add, recognize
from tests.synthetic import make_scans

LINE = EngineLine(text="Договор подряда", box=(10, 10, 400, 40), confidence=0.95)


def test_failed_orientation_is_counted(cli, tmp_path, use_engine) -> None:
    add(cli, tmp_path / "in", lambda p: make_scans.make_scan_clean(p, pages=2))
    use_engine(ScriptedEngine([EngineOutput(lines=(LINE,), orientation_failed=True)]))

    code, data, _ = recognize(cli)

    assert code == 0
    assert data is not None
    assert data["totals"]["orientation_failed"] == 2
    assert data["documents"][0]["orientation_failed"] == 2
    text = cli("recognize", "--force", "--all").stdout
    assert "сбой определения поворота 2" in text.splitlines()[-1]


def test_no_failure_keeps_the_total_line(cli, tmp_path, use_engine) -> None:
    add(cli, tmp_path / "in", make_scans.make_scan_clean)
    use_engine(ScriptedEngine([EngineOutput(lines=(LINE,), orientation=0)]))

    code, data, _ = recognize(cli)

    assert code == 0
    assert data is not None
    assert data["totals"]["orientation_failed"] == 0
    text = cli("recognize", "--force", "--all").stdout
    assert "поворот" not in text.splitlines()[-1]


def test_a_page_failing_after_the_detector_is_still_counted(cli, tmp_path, use_engine) -> None:
    # the first call reports the detector failure, the second (turned image) raises: the page
    # is an engine error and its detector failure is still counted (review of T072)
    add(cli, tmp_path / "in", lambda p: make_scans.make_scan_clean(p, pages=1))
    first = EngineOutput(lines=(LINE,), orientation=90, orientation_failed=True)
    use_engine(FailingEngine({2}, ScriptedEngine([first])))

    code, data, _ = recognize(cli)

    assert code == 0
    assert data is not None
    assert data["totals"]["pages"] == 1
    assert data["totals"]["errors"] == 1
    assert data["totals"]["orientation_failed"] == 1
