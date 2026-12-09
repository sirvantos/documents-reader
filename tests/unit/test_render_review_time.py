"""Duration helpers and the output of `review-time` (feature 12e, T017)."""

from __future__ import annotations

import pytest

from docreader.cli import parse_duration
from docreader.render_eval import format_duration, render_review_time_text


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("4:30", 270),
        ("1:02:03", 3723),
        ("75:00", 4500),
        ("0:01", 1),
        (" 4:30 ", 270),
        ("0:59:59", 3599),
        ("1:00:00", 3600),
    ],
)
def test_parse_duration(text: str, seconds: int) -> None:
    assert parse_duration(text) == seconds


@pytest.mark.parametrize(
    "text",
    ["0:00", "4:60", "abc", "-1:00", "", "1:2:3:4", "1:60:00", "1:00:60", "4", "a:30"],
)
def test_parse_duration_rejects(text: str) -> None:
    with pytest.raises(ValueError, match="Время вида ММ:СС или Ч:ММ:СС, больше нуля"):
        parse_duration(text)


@pytest.mark.parametrize("seconds", [1, 59, 60, 270, 3599, 3600, 3723, 90061])
def test_format_duration_round_trip(seconds: int) -> None:
    assert parse_duration(format_duration(seconds)) == seconds


def test_format_duration_examples() -> None:
    assert format_duration(270) == "4:30"
    assert format_duration(3723) == "1:02:03"
    assert format_duration(3600) == "1:00:00"


def _record(label: str) -> dict:
    return {
        "id": 12,
        "label": label,
        "values": 30,
        "screen_seconds": 270,
        "page_seconds": 540,
        "screen_per_value": 9.0,
        "page_per_value": 18.0,
        "ratio": 0.5,
    }


def test_render_review_time_with_label() -> None:
    assert render_review_time_text(_record("12e")) == "\n".join(
        [
            "Запись 12: этап review_time, метка «12e»",
            "Значений: 30",
            "Экран: 4:30 (270 с), 9.0 с на значение",
            "Страница очереди: 9:00 (540 с), 18.0 с на значение",
            "Отношение экран/страница: 0.50",
        ]
    )


def test_render_review_time_without_label() -> None:
    lines = render_review_time_text(_record("")).split("\n")
    assert lines[0] == "Запись 12: этап review_time"
    assert len(lines) == 5
