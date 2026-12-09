"""Pure helpers of scripts/quickstart_routing.py (feature 11, quickstart Б2; task T011).

The measurement routes every question of the analyst's sets (features 09 and 10) by cue
words and compares the route with the expected one; no model, no database. The summary
holds numbers, file tags, question numbers and group codes only — never a question
(principle I). Written by the main session; the implementer must not edit, weaken, skip or
delete these tests (CLAUDE.md «Model routing»).

Interface:
- `read_questions(path, file_tag, default_route) -> list[RoutingQuestion]`;
  `RoutingQuestion(file_tag, number, text, route)`: `number` from 1 in file order; `route`
  — the key `route` of the question if given, else `default_route`; any `[[question]]`
  shape is read (feature 10: `text`, `source`, `expected`…; feature 09: `text`,
  `document`, `expected`; own: `text`, `route`); no `text` or a `route` other than
  `table`/`text` → `QuestionsFileError` naming the file tag and the number, never the text;
- `judge(question) -> RouteDecision` — `routing.choose_route(question.text)`, no document;
- `summarize(pairs) -> Summary` over `(RoutingQuestion, RouteDecision)` pairs;
  `render(summary) -> list[str]`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "quickstart_routing", ROOT / "scripts" / "quickstart_routing.py")
assert _spec is not None and _spec.loader is not None
qr = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = qr
_spec.loader.exec_module(qr)

SECRET = "ВОПРОС-СЕКРЕТ-3301"  # noqa: S105 — not a password: marker text that must stay out of the output


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


TABLE_FILE = (
    '[[question]]\ntext = "Сколько договоров дороже миллиона?"\nsource = "template"\n'
    'expected = {action = "count", field = "amount_with_vat", op = "gt", value = "1000000"}\n\n'
    '[[question]]\ntext = "Кто подписал договор с «Альфой»?"\nsource = "analyst"\n'
    'expected_outcome = "refused"\nroute = "text"\n\n'
    '[[question]]\ntext = "Какой срок оплаты?"\nsource = "analyst"\n'
    'expected_outcome = "refused"\n'
)
TEXT_FILE = (
    '[[question]]\ntext = "Какой срок оплаты?"\ndocument = "D-0001"\nexpected = "answer"\n\n'
    '[[question]]\ntext = "Предусмотрен ли аванс?"\ndocument = "D-0001"\nexpected = "none"\n\n'
    '[[question]]\ntext = "Какие договоры дороже миллиона?"\ndocument = "D-0002"\n'
    'expected = "answer"\n'
)
OWN_FILE = (
    '[[question]]\ntext = "Погода завтра"\nroute = "text"\n\n'
    '[[question]]\ntext = "Сколько договоров с «Бетой» и какой у них срок оплаты?"\n'
    'route = "table"\n'
)


def test_reads_every_shape(tmp_path: Path) -> None:
    table = qr.read_questions(write(tmp_path, "t.toml", TABLE_FILE), "table", "table")
    assert [(q.file_tag, q.number, q.route) for q in table] == [
        ("table", 1, "table"), ("table", 2, "text"), ("table", 3, "table")]
    text = qr.read_questions(write(tmp_path, "a.toml", TEXT_FILE), "text", "text")
    assert [q.route for q in text] == ["text", "text", "text"]
    assert text[0].text == "Какой срок оплаты?"
    own = qr.read_questions(write(tmp_path, "o.toml", OWN_FILE), "questions", "text")
    assert [q.route for q in own] == ["text", "table"]


@pytest.mark.parametrize(
    "body",
    [f'[[question]]\nsource = "analyst"\nnote = "{SECRET}"\n',
     f'[[question]]\ntext = "{SECRET}"\nroute = "both"\n',
     f'[[question]]\ntext = "{SECRET}"\nroute = 3\n',
     f'[[question]]\ntext = "   "\nnote = "{SECRET}"\n'],
)
def test_bad_questions_refused_by_tag_and_number(tmp_path: Path, body: str) -> None:
    path = write(tmp_path, "q.toml", '[[question]]\ntext = "Сколько договоров?"\n\n' + body)
    with pytest.raises(qr.QuestionsFileError) as info:
        qr.read_questions(path, "questions", "text")
    assert "questions" in str(info.value) and "2" in str(info.value)
    assert SECRET not in str(info.value)


def test_judge_ignores_the_document_of_the_file(tmp_path: Path) -> None:
    text = qr.read_questions(write(tmp_path, "a.toml", TEXT_FILE), "text", "text")
    decisions = [qr.judge(q) for q in text]
    assert [d.route for d in decisions] == ["text", "text", "table"]
    assert all(d.method != "document" for d in decisions)


def run(tmp_path: Path) -> object:
    questions = (qr.read_questions(write(tmp_path, "t.toml", TABLE_FILE), "table", "table")
                 + qr.read_questions(write(tmp_path, "a.toml", TEXT_FILE), "text", "text")
                 + qr.read_questions(write(tmp_path, "o.toml", OWN_FILE), "questions", "text"))
    return qr.summarize([(q, qr.judge(q)) for q in questions])


def test_summary_counts(tmp_path: Path) -> None:
    s = run(tmp_path)
    # table: 1 right, 1 «какой срок оплаты» expected table — wrong (text); own «бета» right
    # text: «кто подписал» right, «срок оплаты», «аванс» right, «какие договоры» wrong,
    #       «погода» right (default)
    assert (s.questions, s.table_right, s.table_total, s.text_right, s.text_total) == (
        8, 2, 3, 4, 5)
    assert s.errors == [("table", 3), ("text", 3)]
    assert s.methods == {"cues": 7, "default": 1}
    assert s.second_parts == 1


def test_render(tmp_path: Path) -> None:
    lines = qr.render(run(tmp_path))
    assert lines == [
        "Б2. Замер выбора маршрута: 8 вопросов (признаки 11.1)",
        "  верно: таблица 2 из 3, текст 4 из 5",
        "  ошибки: table 3; text 3",
        "  способ: по признакам 7, по умолчанию 1",
        "  вторая часть не выполнена: 1",
    ]


def test_render_without_errors(tmp_path: Path) -> None:
    questions = qr.read_questions(write(tmp_path, "o.toml", OWN_FILE), "questions", "text")
    lines = qr.render(qr.summarize([(q, qr.judge(q)) for q in questions]))
    assert lines[2] == "  ошибки: нет"
    assert lines[0] == "Б2. Замер выбора маршрута: 2 вопроса (признаки 11.1)"


def test_summary_holds_no_question_text(tmp_path: Path) -> None:
    text = "\n".join(qr.render(run(tmp_path)))
    for word in ("договоров", "оплаты", "аванс", "Альфой", "Бетой", "Погода"):
        assert word not in text


def test_main_needs_a_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert qr.main([]) == 1
    assert "--table" in capsys.readouterr().err
