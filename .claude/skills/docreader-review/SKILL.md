---
name: docreader-review
description: Правила ревью кода documents-reader — что проверять в первую очередь, на какие правила проекта ссылаться, что запрещено. Read before any code review in this repository.
---

# Code review in documents-reader

Read this before reviewing code here: the review of a task before it is marked `[X]`, or a
review of an area you were given. It holds this project's rules; your own review method
stays as it is.

## Before you start

- Read `CLAUDE.md`, sections «Data privacy» and «Machines», and `docs/tech-context.md`,
  section «Правила кода». They are binding; this skill only points at them.
- Never open, list or print the data folder (`$DOCREADER_DATA_DIR`, `~/docreader-data`) or
  anything in `tests/samples/`; never write to `tests/recordings/`.
- Never send code or text to an outside service or another model; never run anything
  against real data or the `docreader` database. Reading the repository and running
  `uv run pytest tests/unit`, `uv run ruff check .`, `uv run mypy`,
  `uv run python scripts/codecheck.py` is enough.

## Scope

- Review before `[X]`: the task's diff, tests and code together (`git diff` and the new
  files the coordinating session names).
- Review of an area: exactly the files or questions given in the prompt.

## Check first

Places where this project already went wrong, or where a mistake costs most:

- **Principle I guards.** Model addresses only through `config.is_local_model_url`; the
  database only local; `DOCREADER_FORBID_MODELS` stops every model here; the screen only on
  `127.0.0.1`. A network call outside `[tool.codecheck] network_modules` is a finding.
- **Paths.** A file is written only inside the data folder, checked with
  `config.inside_data_dir`; a writing module is listed in `writer_modules` with a true
  reason (where the path comes from, what checks it). A new path from the user or a file
  without that check is a finding even in a listed module — the program cannot see it.
- **SQL.** Values only as parameters (`%s`); names from code through `psycopg.sql` or a
  `# noqa: S608 — <which constant>` exception; transactions as «Правила кода» say.
- **L-01 Path from outside.** A path from an argument, the browser or a database row is
  checked with `config.inside_data_dir` / `config.new_file_path` before anything is written or
  removed there.
- **L-05 Built strings.** A table or column name in SQL is `psycopg.sql.Identifier`, never a
  `str` parameter under an S608 exception; TOML and JSON are written by a serializer, not an
  f-string; every database URL, tests included, is checked for locality before `CREATE` /
  `DROP`.
- **Nothing is lost silently.** `zip(..., strict=...)`, `except Exception` only at the
  boundary of one document, every `failed` / `needs_review` carries its reason.
- **Repetition.** A new copy of something that exists
  (`uv run python scripts/codecheck.py --duplicates`).
- **Results between modules** are `dataclass` or `TypedDict`, not loose dicts or tuples.
- **Exceptions** (`# noqa`, `# type: ignore`) name the code and the real reason.
- **Accepted lessons:** `docs/tech-context.md` «Правила кода» (items marked «урок L-NN»); the
  history of each, with the findings it came from, is the table «Уроки» in
  `specs/021-code-quality-review/review.md`.

## Project documents win

Do not advise against `.specify/memory/constitution.md` or `docs/tech-context.md` — for
example a layer of abstractions «for later» (principle VIII), a new dependency for what a
few lines do, a cloud service. If such advice seems needed, write it as a disagreement
with the rule it contradicts, not as a finding to fix.

## Report

- Each finding: place (file and lines; for a repetition both places), cause, severity,
  proposal.
- Severity of a security finding by FR-008 of `specs/021-code-quality-review/spec.md`:
  high — outside input can make data leave the machine, read or write outside the data
  folder, or run a foreign SQL query or command, and any secret in code; medium — the same
  kind, but outside input does not reach it now; low — hardening. Other findings: by their
  effect on the next changes.
- No findings — say so plainly. Do not fix anything unless the prompt asks you to.
