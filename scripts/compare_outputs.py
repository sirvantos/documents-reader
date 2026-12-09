"""Compare the output of model-free commands before and after a refactor (feature 15, R-5).

Runs on the dev server only, on synthetic contracts, in a throwaway database whose name starts
with `docreader_test_` and a temp data folder; models are forbidden. See
`specs/021-code-quality-review/research.md` R-5.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

REPO = Path(__file__).resolve().parents[1]
TEST_DATABASE_PREFIX = "docreader_test_"
DEFAULT_ADMIN_URL = "postgresql:///postgres"
EXIT_DIFFERENT = 1
EXIT_REFUSED = 2
COMMAND_TIMEOUT = 600  # seconds: one command of the model-free chain


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def refusal(database_name: str, data_dir: Path, *, repo: Path, home: Path) -> str | None:
    """Why this database or data folder must not be used, or None (no I/O but `resolve`).

    The guard runs before anything is created: only a throwaway `docreader_test_*` database,
    never the working data folder `~/docreader-data` or a folder inside the repository
    (CLAUDE.md «Machines», «Data privacy»).
    """
    if not database_name.startswith(TEST_DATABASE_PREFIX):
        return (
            f"База «{database_name or '?'}» не временная: сравнение работает только в базе "
            f"с именем {TEST_DATABASE_PREFIX}…"
        )
    data = data_dir.expanduser().resolve()
    work = (home / "docreader-data").resolve()
    if _inside(data, work):
        return f"Папка данных {data} — рабочая ({work}): нужна временная папка"
    if _inside(data, repo.resolve()):
        return f"Папка данных {data} внутри репозитория: нужна временная папка вне него"
    return None


# --- normalisation --------------------------------------------------------------------


@dataclass(frozen=True)
class Context:
    """What differs between two runs of the same code (data-model §8)."""

    data_dir: Path
    database: str
    version: str
    today: str


_DATETIME = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
)
_DURATION = re.compile(
    r"(?<![\d:.,])(?:\d+:\d{2}:\d{2}(?:[.,]\d+)?|\d+[.,]\d+ (?:с|s)(?![\w]))"
)


_JSON_SECONDS = re.compile(r'("[a-z_]*seconds[a-z_]*": )[0-9][0-9.eE+-]*')


def normalize(text: str, ctx: Context) -> str:
    """Replace the run-specific values with fixed labels; everything else stays as it is."""
    out = text
    folders = sorted({str(ctx.data_dir), str(ctx.data_dir.resolve())}, key=len, reverse=True)
    for folder in folders:
        out = out.replace(folder, "<data>")
    out = out.replace(ctx.database, "<database>")
    if ctx.version:
        out = out.replace(ctx.version, "<version>")
    out = _DATETIME.sub("<time>", out)
    # «Добавлен: дата ЧЧ:ММ» — a time of today
    out = re.sub(re.escape(ctx.today) + r" \d{2}:\d{2}(?!:)", "<time>", out)
    out = out.replace(ctx.today, "<today>")
    out = _JSON_SECONDS.sub(r'\1"<duration>"', out)
    return _DURATION.sub("<duration>", out)


# --- snapshot -------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """One recorded command: its line, exit code and normalized output."""

    command: str
    exit_code: int
    output: str


def format_snapshot(entries: Sequence[Entry]) -> str:
    """Text form: `$ command`, `exit N`, `chars N`, then the output and a newline."""
    parts = [
        f"$ {e.command}\nexit {e.exit_code}\nchars {len(e.output)}\n{e.output}\n"
        for e in entries
    ]
    return "".join(parts)


def parse_snapshot(text: str) -> list[Entry]:
    entries: list[Entry] = []
    pos = 0
    while pos < len(text):
        header: list[str] = []
        for _ in range(3):
            end = text.index("\n", pos)
            header.append(text[pos:end])
            pos = end + 1
        command = header[0].removeprefix("$ ")
        exit_code = int(header[1].removeprefix("exit "))
        size = int(header[2].removeprefix("chars "))
        entries.append(Entry(command, exit_code, text[pos : pos + size]))
        pos += size + 1
    return entries


def _first_difference(before: str, after: str) -> str:
    left, right = before.split("\n"), after.split("\n")
    for number, (a, b) in enumerate(zip(left, right, strict=False), start=1):
        if a != b:
            return f"строка {number}: было «{a}», стало «{b}»"
    number = min(len(left), len(right)) + 1
    was = left[number - 1] if number <= len(left) else "(нет строки)"
    now = right[number - 1] if number <= len(right) else "(нет строки)"
    return f"строка {number}: было «{was}», стало «{now}»"


def compare(before: Sequence[Entry], after: Sequence[Entry]) -> list[str]:
    """One Russian message per command whose result differs."""
    old = {e.command: e for e in before}
    new = {e.command: e for e in after}
    messages: list[str] = []
    for command, entry in old.items():
        other = new.get(command)
        if other is None:
            messages.append(f"{command}: команды нет в новом снимке")
        elif other.exit_code != entry.exit_code:
            messages.append(
                f"{command}: код выхода был {entry.exit_code}, стал {other.exit_code}"
            )
        elif other.output != entry.output:
            messages.append(f"{command}: {_first_difference(entry.output, other.output)}")
    messages.extend(f"{c}: команды не было в прежнем снимке" for c in new if c not in old)
    return messages


# --- running the commands -------------------------------------------------------------

# Seeds the field values like scripts/demo_review.py; run by the code of --repo (R-5).
_SEED = """
import sys
from docreader import db, registry
from docreader.config import load_settings
from docreader.fields import FIELD_NAMES
from tests.integration.field_rows import insert_extraction

mixes = [
    {FIELD_NAMES[4]: "rejected"},
    {FIELD_NAMES[5]: "not_found"},
    {FIELD_NAMES[3]: "rejected", FIELD_NAMES[5]: "not_found"},
    {FIELD_NAMES[1]: "not_found"},
]
conn = db.connect(load_settings())
try:
    documents = sorted(d["id"] for d in registry.list_documents(conn))
    for index, document_id in enumerate(documents):
        mix = mixes[index % len(mixes)]
        insert_extraction(conn, document_id, variants=mix)
        amounts_found = not ({FIELD_NAMES[3], FIELD_NAMES[4]} & set(mix))
        with_vat = "1150000.00" if amounts_found and index % 2 == 1 else "1200000.00"
        normalized = {FIELD_NAMES[3]: "1000000.00", FIELD_NAMES[4]: with_vat,
                      FIELD_NAMES[5]: "2030-12-31"}
        with conn.transaction():
            for field, value in normalized.items():
                conn.execute(
                    "UPDATE field_value SET value_normalized = %s, value_text = %s"
                    " WHERE document_id = %s AND field = %s AND result = 'found'",
                    (value, value, document_id, field),
                )
finally:
    conn.close()
"""


class Runner:
    """Runs `docreader …` with the code of one checkout, in the throwaway environment."""

    def __init__(self, repo: Path, env: Mapping[str, str], ctx: Context) -> None:
        self.repo = repo
        self.env = dict(env)
        self.ctx = ctx
        self.entries: list[Entry] = []

    def _run(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 — fixed program uv, arguments built by this script
            ["uv", "run", "--quiet", "--project", str(self.repo), *argv],  # noqa: S607 — uv from PATH, as the project docs run it
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )

    def fill(self, *args: str) -> str:
        """A setup command: not recorded; a failure stops the comparison."""
        result = self._run(["docreader", *args])
        if result.returncode != 0:
            raise RuntimeError(f"docreader {' '.join(args)}: код {result.returncode}")
        return result.stdout

    def seed(self) -> None:
        result = self._run(["python", "-c", _SEED])
        if result.returncode != 0:
            raise RuntimeError(f"значения полей не записаны: {result.stderr[-300:]}")

    def record(self, *args: str) -> str:
        """Run a command, keep its normalized result, return the raw standard output."""
        result = self._run(["docreader", *args])
        combined = result.stdout + result.stderr
        self.entries.append(
            Entry(
                command="docreader " + " ".join(args),
                exit_code=result.returncode,
                output=normalize(combined, self.ctx),
            )
        )
        return result.stdout


def _walk_ids(node: Any, found: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in {"id", "clause_id"} and isinstance(value, str) and "/" in value:
                found.append(value)
            else:
                _walk_ids(value, found)
    elif isinstance(node, list):
        for item in node:
            _walk_ids(item, found)


def clause_ids(outline_json: str) -> list[str]:
    found: list[str] = []
    _walk_ids(json.loads(outline_json), found)
    return found


def run_commands(runner: Runner, data_dir: Path) -> None:
    """The model-free commands of research R-5 for every document, text and JSON."""
    documents = json.loads(runner.record("list", "--json"))
    runner.record("list")
    ids = sorted(d["id"] for d in documents)
    for document_id in ids:
        for command in ("show", "text", "outline", "fields"):
            runner.record(command, document_id)
            runner.record(command, document_id, "--json")
        outline = runner.record("outline", document_id, "--json")
        for clause in clause_ids(outline)[:2]:
            for extra in ((), ("--own",)):
                runner.record("clause", clause, *extra)
                runner.record("clause", clause, *extra, "--json")
    runner.record("check", "summary")
    runner.record("check", "summary", "--json")
    template = data_dir / "compare-template.csv"
    runner.record("eval", "template", "--out", template.name)
    content = template.read_text(encoding="utf-8") if template.exists() else "(файла нет)"
    runner.entries.append(
        Entry("file compare-template.csv", 0, normalize(content, runner.ctx))
    )
    runner.record("process")
    runner.record("process", "--json")


def build_and_run(repo: Path, admin_url: str, ctx: Context, env: Mapping[str, str]) -> list[Entry]:
    from tests.synthetic.make_pdfs import make_check_contracts  # lives in this repository

    inputs = ctx.data_dir / "compare-input"
    make_check_contracts(inputs)
    runner = Runner(repo, env, ctx)
    runner.fill("migrate")
    runner.fill("add", str(inputs))
    runner.fill("read")
    runner.fill("parse")
    runner.seed()
    runner.fill("check")
    run_commands(runner, ctx.data_dir)
    return runner.entries


def _git_describe(repo: Path) -> str:
    result = subprocess.run(
        ["git", "describe", "--always", "--dirty"],  # noqa: S607 — git from PATH, as runs.code_version does
        cwd=repo, capture_output=True, text=True, check=False,
    )
    return result.stdout.strip()


def collect(repo: Path) -> tuple[list[Entry], str | None]:
    """Entries of a fresh run, or (nothing, the reason of a refusal)."""
    name = f"{TEST_DATABASE_PREFIX}compare_{os.getpid()}"
    data_dir = Path(tempfile.mkdtemp(prefix="compare-data-"))
    reason = refusal(name, data_dir, repo=REPO, home=Path.home())
    if reason is not None:
        shutil.rmtree(data_dir, ignore_errors=True)
        return [], reason
    admin_url = os.environ.get("DOCREADER_TEST_DATABASE_URL", "").strip() or DEFAULT_ADMIN_URL
    url = make_conninfo(admin_url, dbname=name)
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env.update(
        DOCREADER_DATA_DIR=str(data_dir),
        DOCREADER_DATABASE_URL=url,
        DOCREADER_FORBID_MODELS="1",
    )
    ctx = Context(data_dir, name, _git_describe(repo), date.today().isoformat())
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        return build_and_run(repo, admin_url, ctx, env), None
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )
        shutil.rmtree(data_dir, ignore_errors=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--snapshot", type=Path, metavar="FILE", help="write a snapshot")
    mode.add_argument("--compare", type=Path, metavar="FILE", help="compare with a snapshot")
    parser.add_argument("--repo", type=Path, default=REPO, help="checkout whose code runs")
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    sys.path.insert(0, str(REPO))
    entries, reason = collect(repo)
    if reason is not None:
        print(f"compare_outputs: {reason}", file=sys.stderr)
        return EXIT_REFUSED
    if args.snapshot is not None:
        args.snapshot.write_text(format_snapshot(entries), encoding="utf-8")
        print(f"Записано команд: {len(entries)} — {args.snapshot}")
        return 0
    before = parse_snapshot(args.compare.read_text(encoding="utf-8"))
    differences = compare(before, entries)
    if not differences:
        print(f"различий нет ({len(entries)} команд)")
        return 0
    for message in differences:
        print(message)
    print(f"Различий: {len(differences)}")
    return EXIT_DIFFERENT


if __name__ == "__main__":
    raise SystemExit(main())
