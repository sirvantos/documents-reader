---
description: "Task list for feature 15 (branch 021): code checks for security and duplication, review and lessons"
---

# Tasks: Проверка кода — безопасность и дублирование

**Input**: Design documents from `specs/021-code-quality-review/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: требуются — SC-005 (каждый из 7 видов нарушений находится), FR-009 (поведение не
изменилось); CLAUDE.md (test-first). Нарушения для проверок пишутся во временную папку теста
(`tmp_path`), никогда — в код проекта.

**Organization**: фазы по историям spec.md — US1 (безопасность, P1), US2 (дублирование, P1),
US4 (ревью перед отметкой, P2), US3 (обзор и исправления, P2), US5 (уроки, P2). US4 идёт
**до** US3 (plan.md «Порядок поставки»): исправления обзора уже проходят ревью. Общий каркас
`codecheck.py` и снимок вывода «до» (его нужно снять до первой правки `src/`) — Phase 2.
MVP — Phase 1–4.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US5)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  `[opus]` — главная сессия сама, тесты и код; `[sonnet]` — `implementer`, тесты к задаче
  пишет главная сессия заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  `[haiku]` — механическая задача, `implementer` с `model: "haiku"`; `[analyst]` — аналитик.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).
- **С T020 (US4)** каждая задача, меняющая код, скрипты, схему или тесты, до `[X]` проходит
  ревью отдельным проверяющим (FR-010); строка задачи дополняется «Ревью: кто — находки —
  что сделано».

## Phase 1: Setup

- [X] T001 [opus] Baseline time of the code check (SC-003, quickstart А4): on commit `c8f395b`, with nothing else running on the server, `time scripts/check.sh` once; record real/user time, test count and the commit in `specs/021-code-quality-review/research.md` R-4 (replace «Точный замер … — задача фичи» with the numbers)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: снимок вывода команд «до» (раньше любой правки `src/`) и каркас `codecheck.py`, на котором стоят US1 и US2.

- [X] T002 [P] [opus] Tests first in `tests/unit/test_compare_outputs.py` (no database; pure functions of `scripts/compare_outputs.py`): `normalize(text, ctx)` replaces the temp data-folder path, ISO times, durations («12,3 с», «0:03:30»), run numbers («запуск 17», `"run_id": 17`), `git describe` version and database name with fixed labels and leaves everything else byte-for-byte; `compare(before, after)` returns no differences for equal snapshots and names the command and the first differing line otherwise; the snapshot format round-trips (command line, exit code, output) — research R-5, data-model §8. In the same task the guard of the script (critical: privacy guard, as T020 of `specs/018-review-on-screen`), tests and the function itself by the main session: `refusal(database_name, data_dir)` returns a Russian reason for a database name without the `docreader_test_` prefix and for a data folder inside the repository or under `~/docreader-data`, `None` otherwise
- [X] T003 [sonnet] `scripts/compare_outputs.py` (research R-5): `--snapshot FILE` / `--compare FILE`, `--repo PATH` (run `uv run --project PATH docreader …` so the «before» snapshot can use a `git worktree` of the base commit); creates a throwaway database `docreader_test_compare_<pid>` and a temp data folder, calling the guard written in T002 before anything is created (the guard itself is not changed here), sets `DOCREADER_FORBID_MODELS=1`; fills it without models — `make_check_contracts` → `add`, `read`, `parse`, field values as `scripts/demo_review.py` does (`insert_extraction`, `_make_values_parseable`), `check`; runs `list`, `show`, `text`, `outline`, `clause` (with and without `--own`), `fields`, `check summary`, `eval template` (file content), `process` (exit 2 at extraction) in text and `--json` where the command has it; normalizes; drops the database in `finally`; exit 0 equal / 1 different / 2 refused — make T002 pass; then run it once against the branch and fix what a real run shows
- [X] T004 [opus] Snapshot «before» (FR-009, quickstart А5): `git worktree add $TMP/base c8f395b`; `uv run python scripts/compare_outputs.py --repo $TMP/base --snapshot $TMP/before.txt`; immediately `--compare $TMP/before.txt` on the branch → equal (the script itself is stable); keep `$TMP/before.txt` outside the repository until T040; record the base commit and the snapshot's SHA-256 in `specs/021-code-quality-review/research.md` R-5
- [X] T005 [P] [opus] Tests first in `tests/unit/test_codecheck.py`, the skeleton part (contracts/codecheck-cli.md): config read from `--config` (`paths`, `test_paths`, `duplicate_tokens`, `network_modules`, `writer_modules`; missing section, wrong type or an empty reason in a table → exit 2 with a Russian message); files walked only under `paths` and `test_paths`; output line format `путь:строка:столбец: КОД текст`, final line `== codecheck: N находок` / `== codecheck: находок нет`, exit 0/1; **DR301** — `# noqa` without codes, `# noqa: S608` with no text after the codes, `# type: ignore` / `# type: ignore[index]` without a reason in `src`-like paths → found; `# noqa: S608 — константы кода` and `# type: ignore[index]  # fetchone after INSERT … RETURNING` → accepted; in `test_paths` a reasonless `# noqa: E402` is ignored but a reasonless `# noqa: S105` or `# noqa: DR101` is found (FR-013, data-model §2); `--exceptions` lists every inline exception (place, codes, reason) and the rule-level ones from `pyproject.toml` with their reasons (FR-004): the `[tool.codecheck]` tables and the `S` codes of ruff `ignore` / `per-file-ignores`, whose reason is the comment on the code's line or the line above (read from the raw lines — `tomllib` drops comments); an `S` code there with no such comment → DR301 at `pyproject.toml:line` (FR-003)
- [X] T006 [sonnet] `scripts/codecheck.py` skeleton (stdlib only: `ast`, `tokenize`, `tomllib`, `argparse`): config, file walk, comment scanning with `tokenize`, DR301, `--exceptions`, output and exit codes; checks are functions registered in one list so US1/US2 add theirs — make T005 pass. Add `[tool.codecheck]` to `pyproject.toml` with `paths = ["src", "scripts"]`, `test_paths = ["tests"]`, `duplicate_tokens = 100`, empty `network_modules` / `writer_modules`; give reasons to the four reasonless `# type: ignore` in `src/docreader/questions.py:425`, `src/docreader/cli.py:137`, `src/docreader/gold.py:530`, `src/docreader/blind.py:309` (research R-2)

**Checkpoint**: снимок «до» снят; `codecheck.py` проверяет причины исключений и выводит их список.

---

## Phase 3: User Story 1 — проверка безопасности (Priority: P1) 🎯 MVP

**Goal**: обычная проверка кода находит пять видов небезопасных мест и называет файл, строку и причину; исключение — только с причиной.

**Independent Test**: внесённое во временную папку нарушение каждого вида найдено (`tests/unit/test_codecheck.py`, `tests/unit/test_ruff_security.py`); код проекта проходит.

- [X] T007 [P] [US1] [opus] Tests first in `tests/unit/test_ruff_security.py`: ruff run as a subprocess in `tmp_path` (`cwd=tmp_path`, `--no-cache`) with a copy of the project's `pyproject.toml` there — `per-file-ignores` patterns are resolved against the config's folder, so `--config` pointing at the repository would not apply `tests/**` to files in `tmp_path` (probe of the analysis, ruff 0.17.5) — on files written under `src/…`-like and `tests/…`-like paths: SQL from an f-string with a variable → `S608` (`src`); `subprocess.run(cmd_from_input, shell=True)` → `S602`/`S603`; `password = "hunter2"` → `S105` in both `src` and `tests`; `assert` in `tests` → nothing; `S608` in `tests` → nothing (per-file-ignores); `# noqa: S608 — причина` → nothing (FR-001, FR-013, SC-005)
- [X] T008 [US1] [opus] `pyproject.toml` `[tool.ruff.lint]`: add `S` to `select`; `S101`, `S311` to `ignore`, each with a comment giving the reason of research R-1; `external = ["DR"]`; `per-file-ignores` for `tests/**` — every `S` rule except `S105`, `S106`, `S107`: the codes `S101`–`S104`, `S108`, `S110`, `S112`, `S113` one by one and the prefixes `S2`–`S7` (prefixes work in `per-file-ignores`, probe of the analysis; so a rule not yet met in tests stays off too, FR-013), with the reason «правила тестов мягче (уточнение 2)». Make `uv run ruff check .` pass: each remaining finding in `src` and `scripts` (10 + 3 `S608`, `S607` in `src/docreader/runs.py`, `S603`/`S607` in scripts) gets `# noqa: КОД — причина` with its real reason (SQL from code constants — name the constant; `git describe` — fixed program, no input) or, if the reason is not yet clear, «до обзора (фича 15)» — such ones are settled in T026. Make T007 pass
- [X] T009 [US1] [opus] Tests first in `tests/unit/test_codecheck.py`, the network and secrets part: **DR101** `"https://api.example.org/v1"` in `src` and in `tests` → found; `"http://127.0.0.1:8080"`, `"http://localhost"`, `"http://[::1]:9"` → not; **DR102** `httpx2.Client(...)`, `openai.OpenAI(...)`, `socket.create_connection(...)`, `urllib.request.urlopen(...)`, `smtplib.SMTP(...)` in a module not in `network_modules` → found; the same in a listed module → not; **DR103** `subprocess.run(["scp", f, dest])`, `subprocess.run("curl …", shell=True)`, `os.system("rsync …")` → found, `subprocess.run(["git", "describe"])` → not; **DR106** a `-----BEGIN OPENSSH PRIVATE KEY-----` block, `"sk-…"` / `"ghp_…"` / `"AKIA…"` token-shaped strings → found; each with `# noqa: КОД — причина` → accepted, without reason → DR301 (SC-005, research R-2)
- [X] T010 [US1] [opus] DR101, DR102, DR103, DR106 in `scripts/codecheck.py` (privacy guards — critical, CLAUDE.md) — make T009 pass; fill `network_modules` in `pyproject.toml`: `docreader/llm.py`, `docreader/embedding.py`, `docreader/reranker.py` («к модели только по петлевому адресу, `config.is_local_model_url`»), `docreader/screen.py` («проба свободного порта на 127.0.0.1») — each reason checked against the code; run on the project: every finding gets a real exception reason or «до обзора (фича 15)» (`scripts/export_samples_04.py` `scp` — «до обзора (фича 15)», research R-2)
- [X] T011 [US1] [opus] Tests first in `tests/unit/test_codecheck.py` and `tests/unit/test_config.py`, the paths part: **DR104** `Path(p).write_text(…)`, `open(p, "w")`, `shutil.copy2`, `p.unlink()`, `p.mkdir()` in a `src` module or a `scripts` script not in `writer_modules` → found, in a listed module → not, `open(p)` (read) → not; **DR105** `path.resolve().relative_to(data_dir.resolve())` / `.is_relative_to(settings.data_dir…)` outside `config.py` → found; `config.inside_data_dir(path, data_dir)` returns the resolved path when it is inside (and not the folder itself unless allowed by a flag) and raises `UserError` with a Russian reason otherwise, symlinks resolved (FR-001 «путь из внешнего ввода без проверки против папки данных»)
- [X] T012 [US1] [opus] DR104, DR105 in `scripts/codecheck.py`; `inside_data_dir` in `src/docreader/config.py` — make T011 pass; fill `writer_modules` in `pyproject.toml` with the 15 modules of research R-2 and the 22 writing scripts of `scripts/` (U2), each with the reason read from its code (where the path comes from and what checks it); a reason not yet clear — «до обзора (фича 15)»; run on the project: every place DR105 finds — `evaluation.py` ×2, `cli.py`, `questions.py` ×3, `recognition_eval.py`, `review.py` ×2, `check_queue.py` in `src` and `scripts/prepare_b6.py` (ten and one at the analysis; `intake.py:367` if the rule matches it) — gets `# noqa: DR105 — до обзора (фича 15)` — replacing them is a fix of US3 (behaviour must be compared)
- [X] T013 [US1] [haiku] `scripts/check.sh`: after `== mypy` add `echo "== codecheck"` and `uv run python scripts/codecheck.py`; `compose.yaml` service `lint`: command `/opt/venv/bin/ruff check . && /opt/venv/bin/mypy && /opt/venv/bin/python scripts/codecheck.py`; update the header comment of `check.sh` (contracts/codecheck-cli.md «Шаг в обычной проверке кода»); run `scripts/check.sh -x -q` and `docker compose run --rm lint` (FR-006)

**Checkpoint**: проверка безопасности в `check.sh` и `lint`; код проекта проходит; все известные места — с причиной или «до обзора».

---

## Phase 4: User Story 2 — поиск дублирования (Priority: P1) 🎯 MVP

**Goal**: проверка называет оба места и длину каждого повтора не короче порога; порог и доля — по замеру до исправлений.

**Independent Test**: скопированная во временной папке функция найдена в обоих местах; код проекта проходит; замер записан.

- [X] T014 [US2] [opus] Tests first in `tests/unit/test_codecheck.py`, the duplicates part (threshold set low in a test config): a function copied into a second module → one DR201 line naming both places with lines and the token count; the copy with renamed variables and changed string literals → still found (names and literals normalized, research R-3); two copies inside one file → found; a copy shorter than the threshold → not; comments, docstrings and import lines do not count; `# noqa: DR201 — причина` on any line of the fragment in either place → not reported, without reason → DR301; files of `test_paths` are not searched (FR-013); `--duplicates` prints threshold, pairs (with and without exception) and the share of tokens of `paths` in a duplicate (data-model §4)
- [X] T015 [US2] [sonnet] DR201 and `--duplicates` in `scripts/codecheck.py`: tokenize, drop comments, docstrings, import lines; NAME (not keyword) → one symbol, STRING/f-string parts → one, NUMBER → one; windows of `duplicate_tokens`; merge overlapping windows on the same diagonal into one pair; report first line–last line of each place; the share as in data-model §4 — make T014 pass (scratch probe `dupprobe.py` of research R-3 shows the approach; write it anew, typed, ruff- and mypy-clean) — Review (T020): python- and security-reviewer; fixed in the task (DR103 wrappers, variables, `args=`; host after `@`; more writes; DR104 only via `writer_modules`; missing paths, unreadable files, stale list entries); M1, M2 and the low points go to the review (research R-7).
- [X] T016 [US2] [opus] Measure before fixes (FR-007, SC-002): on the branch with no `src` change since `c8f395b` except T006/T008/T010/T012 annotations, `uv run python scripts/codecheck.py --duplicates` with `duplicate_tokens` 80, 100, 150 (pairs, share, time); choose the threshold (proposal 100, research R-3) and record the choice and all three measures in research R-3 and in `pyproject.toml` (`duplicate_tokens`, comment with the date and the measure); every pair above the threshold gets `# noqa: DR201 — до обзора (фича 15)` on one line of one place so that `scripts/check.sh` passes; the list of pairs goes into the review (T021, T022)

**Checkpoint (MVP)**: обе проверки в обычной проверке кода, замер записан, код проходит. Проверка: quickstart А1–А2, `docker compose run --rm lint`.

---

## Phase 5: User Story 4 — ревью перед отметкой задачи (Priority: P2)

**Goal**: до `[X]` задача с кодом проходит ревью отдельным проверяющим с навыком ревью проекта; со схемой и SQL — проверяющим по базе.

**Independent Test**: на первой задаче исправления US3 строка задачи содержит ревью (кто, находки, что сделано) до `[X]` (quickstart А8).

- [X] T017 [P] [US4] [opus] `.claude/skills/docreader-review/SKILL.md` per contracts/review-skill.md (FR-017): frontmatter `name`, `description`; sections «Before you start», «Scope», «Check first», «Project documents win», «Report»; references to `CLAUDE.md` «Data privacy»/«Machines» and `docs/tech-context.md` «Правила кода», not copies; forbids the data folder, `tests/samples/`, writing `tests/recordings/`, sending code outside; ≤ ~80 lines
- [X] T018 [P] [US4] [opus] Tests first in `tests/unit/test_skill_overrides.py` (research R-9): parse the list of restorable overrides in `CLAUDE.md` «Model routing»; each listed skill file under `.claude/skills/` has its listed frontmatter fields (`model: fable`, `context: fork`, `background: false` where listed) and, where listed, a paragraph starting «**Project override (documents-reader):**»; every such paragraph in `.claude/skills/speckit-*/SKILL.md` is listed; `.claude/skills/docreader-review/SKILL.md` exists and is not a `speckit-*` skill. Fails now on the not-yet-listed implement override (T019)
- [X] T019 [US4] [opus] The rule «review before `[X]`» (FR-010, research R-7): `CLAUDE.md` «Model routing», the `/speckit.implement` bullet — before marking a task `[X]` the main session gives the task's diff (tests and code together, or the group of tasks handed over together) to `ecc:python-reviewer`, plus `ecc:database-reviewer` when the diff touches `src/docreader/migrations/` or SQL, plus `ecc:security-reviewer` when it touches `config.py`, `guards.py`, `network_modules`, `writer_modules` or intake; each prompt starts with «read `.claude/skills/docreader-review/SKILL.md` first»; findings fixed in the task or written with a reason in its `tasks.md` line; tasks changing only documents are not reviewed; `ecc:*` skills and agents are never edited, `ecc:astra-review` never used (FR-011). Rewrite the restorable-overrides sentence of «Model routing» as a list (clarify frontmatter + step 5 paragraph, analyze frontmatter, implement paragraph). `.claude/skills/speckit-implement/SKILL.md`: paragraph «**Project override (documents-reader):** …» at the step where tasks are marked `[X]`, pointing to CLAUDE.md. `.claude/agents/implementer.md`: one line — the coordinating session will have the code reviewed before `[X]`; report what you are unsure of. Make T018 pass
- [X] T020 [US4] [opus] Try the rule on T017–T019 themselves: they change no code, so no review is needed — record that in their lines; then review T014–T016 (`scripts/codecheck.py` DR201 part) with `ecc:python-reviewer` and the skill as the first real run; fix or record findings in T015's line; note in research R-7 what the run took (agents, time) — Done: T017–T019 change no program code (T018 is a test of documents), not reviewed; first real run recorded in research R-7.

**Checkpoint**: правило действует; дальнейшие задачи с кодом отмечаются только после ревью.

---

## Phase 6: User Story 3 — обзор уже написанного кода и исправления (Priority: P2)

**Goal**: список находок по безопасности, дублированию, устройству модулей и потерям ошибок с решениями аналитика; выбранное исправлено, поведение не изменилось.

**Independent Test**: `review.md` — каждая находка с решением; `compare_outputs.py --compare` — различий нет; `scripts/check.sh` проходит (quickstart А5, А7).

- [X] T021 [US3] [opus] Run the review (research R-6, FR-011): five agents in parallel, each prompt starting with «read `.claude/skills/docreader-review/SKILL.md` first» and naming its scope — `ecc:security-reviewer` (FR-001 kinds over `src/` and `scripts/`, the `writer_modules` reasons, the «до обзора» exceptions of T008/T010/T012), `ecc:python-reviewer` (all `src/` and `scripts/`, the new `codecheck.py` and `compare_outputs.py` included), `ecc:architect` (module structure: `render.py`, `cli.py`, `evaluation.py`, SQL across modules, the «pick — load» pairs `blind.py`/`highlight_eval.py`/`check_queue.py`), `ecc:database-reviewer` (SQL, migrations, transactions per «Правила кода»), `ecc:silent-failure-hunter` (principle VII); the security reviewer also reads the guards in tests — `tests/conftest.py` (`DOCREADER_FORBID_MODELS`, the test database), `tests/synthetic/recording.py` and the `record_*` commands, the model fakes in `tests/fakes/` (U3); the rest of `tests/` is not reviewed; input — the output of `uv run ruff check . --select S --no-cache` without noqa (`--ignore-noqa`) and `uv run python scripts/codecheck.py --duplicates`. No other reviewers
- [X] T022 [US3] [opus] Write `specs/021-code-quality-review/review.md` per contracts/review-record.md: header (date, commit, reviewers and scopes, the T016 measure, counts by kind and severity); table «Находки» — all check findings grouped by cause, the agents' findings merged when the same, severity of security findings by the FR-008 scale («высокая — через внешний ввод (аргументы команды, поля экрана, содержимое файла договора) можно добиться, чтобы данные ушли с машины, …»), advice against the constitution or `docs/tech-context.md` marked «отклонена» with the document and clause (FR-012); empty «Решение» for the analyst
- [ ] T023 [US3] [analyst] Decide on every finding in `review.md` (исправить / оставить с причиной); the session may ask in chat with `AskUserQuestion` grouped by kind and write the answers; no high-severity finding left without a decision (SC-001)
- [ ] T024 [US3] [opus] Turn the decisions into fix tasks: append Phase 6a «Исправления по обзору» to this `tasks.md` (IDs from T050 on), one task per group of related findings, each with its findings `F-…`, files, model tag by «Model routing» (privacy guards, SQL and decision rules — `[opus]`), tests first where behaviour could change, the review line requirement, and how the fix is verified — a fix in code that only a real model run exercises (the `network_modules`, the recognition engine adapter) names the automatic tests that cover the changed lines, and if there are none the finding goes back to the analyst (FR-009 asks for no real-model run); fill «Задача» in `review.md`. Every «до обзора (фича 15)» exception is covered: by a fix task or by a «оставить» decision whose reason replaces it (T026)
- [ ] T025 [US3] Execute Phase 6a (the tasks appended by T024), each with review before `[X]` (Phase 5)
- [ ] T026 [US3] [opus] Settle exceptions: no «до обзора (фича 15)» left in the repository (`grep -rn "до обзора (фича 15)" src scripts tests pyproject.toml` — empty); every remaining exception reason matches the decision in `review.md`; `uv run python scripts/codecheck.py --exceptions` reviewed against `review.md`
- [ ] T027 [US3] [opus] Prove behaviour unchanged (FR-009): `uv run python scripts/compare_outputs.py --compare $TMP/before.txt` → no differences (a difference is a fix error: revert that fix, not the snapshot; if a fix changed the seed of the snapshot — `tests/synthetic/make_pdfs.py`, `tests/integration/field_rows.py`, `scripts/demo_review.py` — or `compare_outputs.py` itself, say so in `review.md` «Итог» and compare with the seed of the base commit); `scripts/check.sh` passes; `uv run python scripts/codecheck.py --duplicates` after fixes — record in `review.md` «Итог» and research R-3 (pairs without exception 0, share ≤ before; SC-002); counts of fixed, left, rejected (SC-001)

### Phase 6a: Исправления по обзору (решения аналитика 2026-12-09)

Первая очередь — пять находок высокой важности (решение аналитика: исправить). Остальные
находки ждут решения (T023).

- [X] T050 [US3] [opus] F-001: `--csv` of `read-report` and `recognize-report` (`src/docreader/cli.py` `_cmd_read_report`, `_write_report_csv`): one writer; an explicit path through `config.inside_data_dir(Path(arg), settings.data_dir)`, an existing file refused («поверх не пишу», as `evaluation.new_file_path`), a generated name in `reports/` gets a counter, opened with mode `"x"`; the DR104 reason of `cli.py` in `[tool.codecheck] writer_modules` without «до обзора». Tests first in `tests/integration/test_read_report.py`, `test_recognize_report.py`: a path outside the data folder → exit 1, no file; an existing file → exit 1, unchanged; explicit paths of the old tests move inside `data_dir`. Security review (writer module) — Review (python, security): fixed — path printed as given, counter test with frozen time, folder errors as messages, half-written file removed, symlink tests; left — the race of a folder swapped for a symlink between the check and the write (only someone who can already write into the data folder; `O_NOFOLLOW` with `dir_fd` is not worth it for a single-user PoC)
- [X] T051 [US3] [opus] F-002: `scripts/quickstart_answers.py`, `quickstart_table.py`, `quickstart_routing.py`, `quickstart_search.py`, `make_search_questions.py`: the folder of output files (next to `--questions`, or `--out`) checked by `config.inside_data_dir` before any model or database work; outside → message, exit 1. Tests first in the scripts' unit tests; DR104 reasons of these scripts without «до обзора». Security review — Review (python, security): fixed — `make_search_questions --out` checks the file too (a link out refused), tests for paths inside, a link out, exit 2 without the data folder; left — a folder swapped for a symlink between the check and the write (only the analyst's own account; the measurement prints the paths as given)
- [X] T052 [US3] [opus] F-003: delete `scripts/export_samples_04.py`, `tests/unit/test_export_samples_04.py` and its `writer_modules` entry (constitution 4.3.0: the exception ended with the merge of `004-structure-parsing`); `grep -rn export_samples_04` — only history docs (specs of 004) remain — Deletion only; `grep -rn export_samples_04` leaves only specs of feature 15
- [X] T053 [US3] [sonnet] F-015: one document selection for the stages after parsing in `src/docreader/stages.py` (`select_parsed_documents`, shared check of `--all` with numbers and the empty run) used by `extraction.py` and `indexing.py`, and by `parsing.py` where it fits; output letter for letter unchanged. Opus first writes unit tests of the shared function (`tests/unit/test_stages_select.py` or integration where the database is needed), confirms they fail; the existing tests of `parse`, `extract`, `index` stay as they are. The DR201 marks of these pairs removed. Python review (+ database review: SQL moves) — Review (python, database): fixed — `also_due` typed `LiteralString` (a constant query only), the «не разобран» rule reuses `parsed()` of `available()`, the column order of `_STATUS` noted at `_ParseStatus`; left — the «Документ … не найден» text also in `parsing._select` (one line, below the duplicate threshold). Deliberate output change: `extract` on a document parsed with no clauses or no text says «не разобран» (as `index`), was «разбор устарел» — test `test_parsed_without_clauses_is_not_parsed`. Also fixed here: 9 integration tests of the measurement scripts kept their questions file outside the data folder after T051 (moved into `data_dir`)
- [X] T054 [US3] [sonnet] F-016: one stage result (`StageRun` dataclass in `stages.py`, `totals` as `TypedDict` per stage) for `ParseRun`, `ExtractRun`, `IndexRun`; one `_run_lines` in `render.py` for the shared tail (skipped, stopped, interrupted); one `_print_stage_run` in `cli.py` for `_cmd_parse`, `_cmd_extract`, `_cmd_index` (exit 130, 2, «nothing to do»); text and `--json` letter for letter unchanged (existing tests and `compare_outputs.py --compare`). After T053. The DR201 marks of these pairs removed. Python review — Review (python): no CRITICAL/HIGH, output unchanged (JSON key order pinned by `tests/unit/test_stage_run.py`); fixed — the `StageDoc` type variable shared from `stages.py` instead of a copy in `render.py`, blank-line leftovers in `cli.py`; left — `StageRun.totals` typed `Any` in the base (each run narrows it to its `TypedDict`; a Protocol adds a layer for nothing), `ParseRun.stopped` always `None` and hidden from JSON by `HAS_STOPPED` (splitting the base is worse), the `SkippedDocument as SkippedDocument` re-export in `extraction.py` (tests import it from there); the shared text tail is `render._run_text` (returns the text, not lines)

**Checkpoint**: обзор закрыт, исправления сделаны, поведение подтверждено.

---

## Phase 7: User Story 5 — уроки обзора в правилах работы агентов (Priority: P2)

**Goal**: у каждого рода исправленных находок — урок с решением аналитика или причина, почему он не нужен; принятые внесены туда, где агенты их прочтут, и не потеряются при обновлении Spec Kit.

**Independent Test**: таблица «Уроки» `review.md` полна; принятые внесены (файл и коммит); `tests/unit/test_skill_overrides.py` проходит (quickstart А7).

- [ ] T028 [US5] [opus] Draft lessons (FR-014): table «Уроки» in `review.md` per contracts/review-record.md — for each kind of fixed findings: why it appeared (which rule was missing or unclear, looking at the code history `git log -S` where useful), the lesson in one or two sentences, the place; a lesson a program can check is proposed as a `codecheck` or ruff rule; a place `speckit-*` only with an entry in the restorable list; a lesson touching principles I or III, or against the constitution — not proposed, the conflict written (spec Edge Cases)
- [ ] T029 [US5] [analyst] Decide on every lesson (принять / не нужен с причиной); for a constitution lesson — explicit owner decision with date and reason (FR-016)
- [ ] T030 [US5] [opus] Tests first for every accepted lesson placed as a check rule: a new case in `tests/unit/test_codecheck.py` (violation found, exception with reason accepted), failing before the rule
- [ ] T031 [US5] [opus] Apply accepted lessons (FR-015): check rules in `scripts/codecheck.py` / `pyproject.toml` (make T030 pass, run on the project); text lessons into `docs/tech-context.md` «Правила кода», `CLAUDE.md`, `.claude/agents/implementer.md`, `.claude/skills/speckit-*/SKILL.md` as «**Project override (documents-reader):**» paragraphs with an entry in the CLAUDE.md restorable list, `.claude/skills/docreader-review/SKILL.md` section «Check first» one line each with `L-NN`; nothing under `~/.claude` or any `ecc:*` file; fill «Внесено» (file, commit) in `review.md`; `uv run pytest tests/unit/test_skill_overrides.py` passes
- [ ] T032 [US5] [opus] Only if T029 accepted a constitution lesson: amend `.specify/memory/constitution.md` in its own commit — the rule, date, reason, version by «Изменение конституции» (MINOR for a new rule, PATCH for a clarification), «Последнее изменение»; principles I and III untouched; update references in `CLAUDE.md` if any

**Checkpoint**: уроки внесены; следующая фича работает по ним.

---

## Phase 8: Polish & Cross-Cutting Concerns

- [ ] T033 [P] [opus] `docs/tech-context.md`: «Правила кода» — new item «Проверки безопасности и дублирования»: ruff `S` and `codecheck.py` (codes DR101–DR106, DR201, DR301), exception syntax `# noqa: КОД — причина`, `writer_modules`/`network_modules`, `config.inside_data_dir`, the threshold with the before/after measure; «Карта фич» row 15 — done (plan `specs/021-code-quality-review/`), quickstart status; move the review skill's «принятые уроки» link from `review.md` to «Правила кода» (contracts/review-skill.md)
- [ ] T034 [P] [haiku] `CLAUDE.md` «Commands»: `uv run python scripts/codecheck.py [--exceptions] [--duplicates]` (part of `scripts/check.sh`; output may be sent — code only) and `uv run python scripts/compare_outputs.py --snapshot|--compare FILE [--repo PATH]` (synthetic data, throwaway `docreader_test_*` database; dev server); `scripts/check.sh` line — «tests, ruff, mypy and codecheck»
- [ ] T035 [opus] Time after (SC-003, quickstart А4): `time scripts/check.sh` with nothing else running; compare with T001 (≤ +20%); record in research R-4
- [ ] T036 [opus] Quickstart А1–А8 on the dev server; `docker compose run --rm lint` and `docker compose run --rm tests` (FR-006, А6); record «Итоги А» in `specs/021-code-quality-review/quickstart.md`; remove the `git worktree` of T004 and the snapshot
- [ ] T037 [analyst] Quickstart Б1 on the Mac: `git pull`, `scripts/check.sh` passes (tests, ruff, mypy, codecheck); send the last lines

---

## Dependencies & Execution Order

- T001 first (quiet server). T002 → T003 → T004 (before any `src/` change by T006+). T005 → T006.
- US1: T007 ∥ T009 after T006; T011 after T009 (the same `tests/unit/test_codecheck.py`); T008 after T007; T010 after T009; T012 after T011 and T010 (the same `codecheck.py` and `pyproject.toml`); T013 after T008, T010, T012.
- US2: T014 after T011 (the same test file); T015 after T014 and T013 (the same `codecheck.py` — after the US1 parts); T016 after T015.
- US4: T017 ∥ T018 after Phase 4; T019 after T018; T020 after T017, T019.
- US3: T021 after T020; T022 → T023 → T024 → T025 → T026 → T027.
- US5: T028 after T027; T029 → T030 → T031 → T032.
- Polish: T033, T034 after T031; T035 after T033–T034; T036 after T035; T037 after T036.

## Parallel Example

```text
Phase 2:  T002 → T003 → T004   ∥   T005 → T006
US1:      T007 [opus] ruff tests  ∥  T009 [opus] network tests → T011 [opus] path tests (same test file)
US2:      T014 [opus] duplicate tests after T011 (same test file — different test functions)
US4:      T017 [opus] review skill  ∥  T018 [opus] overrides test
US3:      T021 — five review agents in parallel
```

## Implementation Strategy

1. Phase 1–2: замер времени, снимок «до», каркас `codecheck.py`.
2. Phase 3–4 (MVP): проверки безопасности и дублирования в `check.sh` и `lint`, замер — quickstart А1–А3.
3. Phase 5: ревью перед отметкой — до первого исправления.
4. Phase 6: обзор, решения аналитика, исправления с ревью, сравнение вывода.
5. Phase 7: уроки, решения аналитика, внесение.
6. Phase 8: документы, замер времени после, quickstart А на сервере, Б — аналитик на Mac.
