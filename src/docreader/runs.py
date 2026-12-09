"""Pipeline run bookkeeping (research R-9): one row in `run` per pipeline run."""

from __future__ import annotations

import functools
import importlib.metadata
import subprocess
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from docreader.db import fetch_row


@functools.lru_cache(maxsize=1)
def code_version() -> str:
    """`git describe --always --dirty` for the package; without git `<package version>+nogit`."""
    try:
        result = subprocess.run(
            ["git", "describe", "--always", "--dirty"],  # noqa: S607 — fixed program git, no input in the arguments
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):  # noqa: DR302 — falls through to the «+nogit» version below
        pass
    return f"{importlib.metadata.version('docreader')}+nogit"  # git missing or failed


def start_run(
    conn: psycopg.Connection,
    stage: str,
    settings: dict,
    label: str | None = None,
) -> int:
    """Insert a run row; on the autocommit connection it survives rollbacks of later work."""
    row = fetch_row(
        conn.execute(
            "INSERT INTO run (stage, code_version, settings, label) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (stage, code_version(), Jsonb(settings), label),
        )
    )
    return row[0]


def set_run_details(
    conn: psycopg.Connection,
    run_id: int,
    *,
    model: str | None = None,
    prompt_version: str | None = None,
    settings: dict | None = None,
) -> None:
    """Set the model, prompt version and settings of a run; only the given ones change."""
    given: list[tuple[str, object]] = []
    if model is not None:
        given.append(("model", model))
    if prompt_version is not None:
        given.append(("prompt_version", prompt_version))
    if settings is not None:
        given.append(("settings", Jsonb(settings)))
    if not given:
        return
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(column)) for column, _ in given
    )
    conn.execute(
        sql.SQL("UPDATE run SET {} WHERE id = %s").format(assignments),
        [value for _, value in given] + [run_id],
    )


def finish_run(conn: psycopg.Connection, run_id: int) -> None:
    """Mark the run as finished."""
    conn.execute("UPDATE run SET finished_at = now() WHERE id = %s", (run_id,))
