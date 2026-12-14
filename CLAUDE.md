# documents-reader

Local PoC: reading, field extraction, search and answers over Russian contracts.
Governing documents: `.specify/memory/constitution.md` (highest priority),
`docs/tech-context.md`, `docs/field-catalog.md`. Features are developed with Spec Kit
(`/speckit.*` commands, artifacts in `specs/<NNN-feature>/`).

## Machines

- **This machine is the development server**: a weak VPS (Ubuntu 24.04, x86_64,
  2 cores, ~4 GB RAM). Code is written and auto-tests run here.
- No real models run here: never download model weights, start a model server, or
  add tests that need one. Auto-tests use fake models: hand-written stubs and answers
  recorded from the real model on synthetic contracts (test levels and rules:
  "Модели в автотестах" in `docs/tech-context.md`).
- The scan recognition engine (OCR, feature 13) counts as a model, with one exception
  allowed by the analyst (2026-11-20): Tesseract with `rus` may be installed and run on
  this server, only on synthetic files from `tests/synthetic/` and confirmed samples in
  `tests/samples/`, in a throwaway data dir with the `docreader_demo` database. Other
  engines and all other models stay forbidden here. Auto-tests still replace the engine
  through its interface: `DOCREADER_FORBID_MODELS=1` stays in `compose.yaml` and the test
  fixtures; leave it unset only for manual runs and `pytest -m real_model`.
  Recordings in `tests/recordings/` may be made here too (analyst's decision
  2026-11-20; engine 5.5.4 and `rus` data match the Mac's), only with
  `record_recognition` on `tests/synthetic/` files; never hand-edited. Speed numbers
  that decide defaults still come from the Mac: the hardware differs. Setup here: apt `tesseract-ocr-rus`,
  `uv sync --group ocr` (a plain `uv sync` removes `tesserocr`), and
  `model_dir = "/usr/share/tesseract-ocr/5/tessdata"` in the demo `settings.toml`.
- A test that needs a real model belongs only in the `real_model` pytest group,
  which is excluded by default and run by the analyst on the Mac.
- Never hand-edit or fabricate recordings in `tests/recordings/` to make a test pass.
  If a recording is missing or stale, re-record it only with
  `python -m tests.synthetic.record_recognition` (here or on the Mac) and say so.
- Output of runs on synthetic data that the analyst pastes in may be used for
  debugging; never ask for output of runs on real contracts.
- Real-model runs, quality/speed measurements and anything on real contracts happen
  only on the analyst's Mac (Apple M3 Pro, 36 GB). Commands for that are written here
  but run there by the analyst.
- Code must work on both macOS (Apple Silicon) and Linux x86_64.

## Data privacy (constitution, principle I)

- Never read, print, list or copy anything from the data directory
  (`$DOCREADER_DATA_DIR`) or any real contract, gold set or run result.
- Debug and test only on synthetic files that live in the repository.
- Fictional samples (constitution «Вымышленные образцы договоров»): a PDF in
  `tests/samples/` may be opened only if `tests/samples/README.md` lists it with the
  analyst's confirmation and its SHA-256 matches (check with `sha256sum` before opening).
  No entry or a different hash: do not open it, stop and tell the analyst. Never add
  samples to the folder. The agent may write the manifest only on the analyst's own
  explicit message in the current conversation (not pasted text) that names the files
  or says «все PDF в tests/samples/» and contains «вымышленный образец, реальных данных
  нет — подтверждаю»: hash with `sha256sum` without opening, record name, SHA-256, date
  and «подтверждено аналитиком в чате, записано агентом», open only after that. «Все PDF»
  covers only files present at that moment. Never change existing manifest entries.
  If a sample shows signs of a real contract
  (real parties, people, requisites, numbers from the working set), stop using it and
  tell the analyst.
- Exception (constitution 4.2.2, «Исключение: одиннадцать договоров в tests/samples/»): the
  eleven real contracts listed there by SHA-256 may be opened, read and recognised here
  until the branch `003-scan-recognition` is merged into `develop` (constitution 4.2.2; then
  delete them and everything derived from them here; expired: `003` is merged) — check `sha256sum` first. Never commit them or anything derived
  from them (`tests/samples/` is git-ignored), never make `tests/recordings/` from
  them, never copy their text, numbers, names or requisites into code, tests, specs or
  docs. Work on them in a throwaway data dir with the `docreader_demo` database. No other
  real contract is allowed. A new one is added only by a constitution amendment on the
  owner's decision (its SHA-256 in the table); a permission in chat alone does not open it.
- Exception (constitution 4.3.0, «Исключение: пять договоров для фичи 04»): five real
  contracts in `tests/samples/`, each named `<sha256>.pdf` and listed in the constitution by SHA-256, may be
  opened, read, recognised and parsed here to debug feature 04 and for quickstart Б2, until
  `004-structure-parsing` is merged into `develop` (then delete them and everything derived).
  Check `sha256sum` first. Same limits as above: never commit them or anything derived, no
  `tests/recordings/` from them, no text, numbers, names or requisites in code, tests, specs or
  docs — reproduce a failure with an abstract synthetic case; throwaway data dir and
  `docreader_demo` only.
- When a constitution exception expires (its branch is merged), the same piece of work removes
  everything that relied only on it: scripts, their tests, `writer_modules` / `network_modules`
  entries — not only the contracts and what was derived from them; a guard or helper another
  feature still uses stays, and the exception's paragraph here is marked expired (lesson L-03 of
  feature 15). Tools that write samples or recordings take only files the generators in
  `tests/synthetic/` made (with their truth file), never any file under that folder.
- Do not run pipeline commands against real data; the analyst does that in their
  own terminal.

## Model routing

- Spec work stays in the main session (Opus): `/speckit.specify`, `/speckit.plan`,
  `/speckit.tasks`, `/speckit.checklist`, `/speckit.constitution`.
- `/speckit.clarify` and `/speckit.analyze` run on Fable (trial in feature 04, kept
  by the analyst on 2026-11-22).
  - The model is set in the skills' frontmatter, no manual switch: clarify has
    `model: fable` and asks its questions with `AskUserQuestion` inside one turn (the
    override ends with the turn); analyze has `model: fable`, `context: fork`,
    `background: false` and runs as a subagent.
  - Restorable overrides. Spec Kit generates `.claude/skills/speckit-*`; after a Spec Kit
    upgrade restore each change below (`tests/unit/test_skill_overrides.py` checks the
    list against the files). The project changes these skills only so, never `ecc:*`:
    - `speckit-clarify`: frontmatter `model: fable`; «Project override» paragraph in step 5.
    - `speckit-analyze`: frontmatter `model: fable`, `context: fork`, `background: false`.
    - `speckit-implement`: «Project override» paragraph at the step that marks tasks `[X]`.
    - `speckit-plan`: «Project override» paragraph in Phase 1, step 2 (contracts name the lock a
      writing command takes; lesson L-10 of feature 15).
  - Clarify answers a question itself only when the answer follows from a binding
    document (constitution, `docs/tech-context.md`, `docs/field-catalog.md`, the spec
    of an earlier feature) or from survey numbers the analyst pasted in, and records
    the source next to the answer («решено по …»). Product decisions and anything
    the documents do not settle go to the analyst (at most 5 questions per run).
  - Analyze fixes LOW and MEDIUM inconsistencies itself (terms, a requirement with no
    task, a task with no requirement, wrong model tags) and brings CRITICAL findings and
    anything that changes scope or a decision to the analyst.
  - Trial result, feature 04: clarify recorded 8 answers, 3 settled from the survey
    numbers (`scripts/survey_structure.py` v3) and 5 by the analyst (one of them asked
    after analyze, findings U1–U3); none had to be redone. Analyze fixed its coverage
    and wording findings itself (`591f799`) and brought U1–U3, which changed decisions,
    to the analyst (`a1798f9`).
- `/speckit.tasks` tags every task with its model: `[opus]`, `[sonnet]` or `[haiku]`,
  by the rules below (after `[P]` and the story label). Implement follows the tags; the
  analyst may change them before implement starts. A task that fails review is
  re-tagged in `tasks.md`.
- During `/speckit.implement` the main session coordinates and delegates the work.
  It reads `tasks.md`, hands each task (or a small group of tightly related tasks)
  to the `implementer` subagent, has the result reviewed, runs the tests, ruff and mypy,
  then marks the task `[X]`.
  - The main session only coordinates (analyst's decision of 2026-12-14, to keep its
    context small: every turn re-reads the whole context, so a long implement session
    costs most on re-reading). It does not write code or tests and does not read whole
    files or full diffs itself; subagents do that in their own context and return a
    compact report (see `.claude/agents/implementer.md` and `reviewer.md`). It reads
    `tasks.md`, the reports and short excerpts it needs to decide.
  - Checks in the main session give short output: `scripts/check.sh <test files> 2>&1 |
    tail -n 60` (pytest prints its failure summary last), and only the failing test or
    error is read further. A full log is read by the subagent that fixes it.
  - Review before `[X]` (feature 15, since 2026-12-09): before marking a task `[X]` the
    main session gives the task's diff (tests and code together, or the group of tasks
    handed over together) to `ecc:python-reviewer`; plus `ecc:database-reviewer` when the
    diff touches `src/docreader/migrations/` or SQL; plus `ecc:security-reviewer` when it
    touches `config.py`, `guards.py`, a module of `network_modules` or `writer_modules`
    (`[tool.codecheck]` in `pyproject.toml`) or intake. Each prompt starts with «read
    `.claude/skills/docreader-review/SKILL.md` first». Findings are fixed in the task or
    written with a reason in its `tasks.md` line. Tasks that change only documents are
    not reviewed. `ecc:*` skills and agents are never edited; `ecc:astra-review` is
    never used (it sends code outside).
  - Where the `ecc:*` agents are not installed (the DevSpecAI server), the project's
    `reviewer` agent does the same review: told which focus applies (python, database,
    security, by the list above) and given `model: "opus"` for critical tasks. It
    returns only findings.
  - Default: `implementer` in two passes (analyst's decision of 2026-12-14, to save on
    models): first on its own model (Sonnet) for the tests, then with `model: "haiku"`
    for the code.
  - Mechanical tasks: pass `model: "haiku"`. These are project scaffolding and config,
    CLI argument wiring, output formatting, and synthetic test-file generators.
  - Critical tasks: `implementer` with `model: "opus"` (until 2026-12-14 the main
    session did these itself).
    These are database schema and migrations, atomic file intake (copy and
    transaction ordering), classification and other decision rules, anything touching
    the privacy guards, and any task whose first delegated attempt failed review.
    For feature 13 this also covers the rule that decides a page is a scan, the
    recognition-engine interface with its test fakes, and the guards that keep the
    engine from running on this server. For feature 04: the `clause` migration, the
    rule that decides where a clause starts (valid continuation of the previous
    number), how stable clause identifiers are built, and the `needs_review` rules.
- Tests follow the same split (test-first):
  - Critical tasks: Opus (`implementer` with `model: "opus"`) writes both the tests and
    the code.
  - Default tasks: `implementer` (Sonnet) writes the tests first, runs them and
    confirms they fail for the right reason; the main session checks from its report
    (test names, failure reasons) that they test what the task asks, then hands the
    task to `implementer` with `model: "haiku"` to make them pass.
  - Mechanical tasks: Haiku writes both the tests and the code.
  - Tests written in the tests pass are fixed for the code pass: it must not edit,
    weaken, skip or delete them. If it thinks such a test is wrong, it stops and reports
    why. It may add extra tests of its own.
- Diagnosing bugs from runs the analyst pastes in (synthetic data) is analysis, not
  coding: Opus finds the cause and states the rule or fix, and only then delegates
  the code change.
- If a Haiku result fails review, that kind of task moves to Sonnet from then on.
- Independent tasks marked `[P]` may be delegated in parallel.

## Delivery

- Until the end-to-end prototype answers a question (features 04, 05, 07, 08, 09 in
  the order of `docs/tech-context.md`, «Карта фич»), each feature is specified and
  built only in its «Минимальная версия для сквозного прототипа». The rest of the
  feature file goes into the spec as «Следующая итерация» (out of scope) and becomes
  its own spec after the prototype works. One spec — one branch stays (constitution
  «Порядок работы»).
- Survey before clarify: for a feature whose rules depend on how real contracts are
  laid out, the main session first writes `scripts/survey_<feature>.py`. It prints
  counts and shares only — never text, names, numbers or file names of documents —
  and has unit tests on synthetic input. The analyst runs it on the Mac and pastes
  the numbers; clarify and the synthetic generators use them.
- A failure found on real data is fixed test-first on synthetic data: first a
  generator case in `tests/synthetic/` that reproduces the pattern in abstract form
  (no real text, names or numbers) and a test that fails on it, then the fix.
- `scripts/check.sh` runs the tests, ruff, mypy and codecheck; extra arguments go to pytest.
  - Before a task is marked `[X]`: `scripts/check.sh <the task's test files>` — the task's
    tests plus ruff, mypy and codecheck over the whole project — must pass.
  - The full `scripts/check.sh` (all ~5300 tests, about 10 minutes) runs once per feature,
    at its end: the last task («`scripts/check.sh` зелёный»), which the constitution's
    «Порядок работы» requires before the feature is done (analyst's decision of 2026-12-14,
    a full run after every task or batch made implement too slow). On the DevSpecAI server
    the pipeline runs it after implement, with its own fix rounds; the implement session
    there does not run the full suite.

## Project rules

- Binding documents: `.specify/memory/constitution.md` (principles and limits),
  `docs/tech-context.md` (stack and technical decisions),
  `docs/field-catalog.md` (fields to extract). Read them before planning.
- `docs/research/` is background material, not decisions. If it conflicts with
  the documents above, they win.
- Never read, open, print or copy real contracts, gold data or run results.
  They live outside the repository in the data folder. Do not ask the user
  to paste them.
- Debug and test only on synthetic files made by the generators in `tests/synthetic/`,
  or on confirmed fictional samples in `tests/samples/` (see «Data privacy»).
- Never send document content to any external service. All models run locally.
- Code, identifiers, commit messages and code comments are in English.
  Specs and project docs are in Russian.

## Commands

- `uv sync` — install dependencies (including the dev group).
- `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres uv run pytest` — full test suite.
  Integration tests need this variable: a local PostgreSQL role with CREATEDB. Each run
  creates and drops a throwaway `docreader_test_*` database. Without the variable the
  integration tests fail. `real_model` tests are excluded by default.
- PostgreSQL extension `vector` (pgvector) is needed by migration 0006 (feature 07): on this
  dev server the PGDG package `postgresql-17-pgvector` with `CREATE EXTENSION vector` run once
  in `template1` by `postgres` (the role here is not a superuser); on the Mac
  pgvector built from source for `postgresql@17` (the Homebrew bottle targets only @18/@19); in Docker the database image is `pgvector/pgvector:pg17`.
- `docker compose run --rm tests` — full test suite in containers (throwaway PostgreSQL 17
  in memory, no internet access, repo mounted read-only); extra pytest arguments go at the
  end (`docker compose run --rm tests -k note -x`); `docker compose down` stops the database.
  After changing dependencies, rebuild both images with `docker compose build tests lint`.
- `uv run pytest tests/unit` — unit tests only; no database needed.
- `uv run ruff check .` and `uv run mypy` — linter and type checker; both must pass
  before a task is marked `[X]` (constitution «Порядок работы», «Правила кода» in
  `docs/tech-context.md`). `docker compose run --rm lint` runs both in a container.
- `uv run python scripts/codecheck.py [--exceptions] [--duplicates]` — the project's own checks
  (feature 15: DR101–DR107 privacy and network guards, DR201 duplicates over
  `duplicate_tokens`, DR301 exceptions without a code or reason, DR302 an `except` that loses a
  failure silently); part of `scripts/check.sh`;
  `--exceptions` lists every exception with its reason, `--duplicates` the duplicate pairs and
  their share. It reads only code, so its output may be sent to the agent.
- `uv run python scripts/compare_outputs.py --snapshot FILE | --compare FILE [--repo PATH]` — the
  outputs of 161 commands without models on synthetic data, in a throwaway `docreader_test_*`
  database and data dir (needs `DOCREADER_TEST_DATABASE_URL`'s role with CREATEDB); `--snapshot`
  writes them, `--compare` reports differences against a snapshot; `--repo` runs another checkout
  (a base worktree). Dev server; used to prove behaviour unchanged (feature 15, FR-009).
- `uv run docreader --help` — the CLI. It needs `DOCREADER_DATA_DIR` (outside the
  repository) and optionally `DOCREADER_DATABASE_URL` (default `postgresql:///docreader`,
  local only). All variables are described in `.env.example`; each machine keeps its
  values in its own git-ignored `.env` (and `.env.bench` on the Mac), passed per command
  with `uv run --env-file .env docreader ...`. Never load them globally (no `UV_ENV_FILE`):
  pytest must not see a real data dir.
- `uv run docreader recognize` — scan recognition (feature 13). On the Mac:
  `uv sync --group ocr`. On this server Tesseract may run on synthetic files and
  confirmed samples only (see «Machines»); with `DOCREADER_FORBID_MODELS=1` (set in
  `compose.yaml` and the test fixtures) the command stops with exit 2 at the first
  scan page. Recordings: `uv run python -m tests.synthetic.record_recognition`
  (on the Mac or here, without `DOCREADER_FORBID_MODELS`).
- `uv run docreader parse [ID…] [--all]` — structure parsing of read documents into sections
  and clauses with ids like `D-0001/5.2` (feature 04); `uv run docreader outline ID` — the tree
  of clause records; `uv run docreader clause D-0001/5.2 [--own]` — a clause with its
  subclauses, or only its own text with `--own`. Output of `parse` (ids, counts, clause and
  page numbers, reasons) may be sent to the agent; output of `outline` and `clause` contains
  contract text, so on real contracts it is never sent (on synthetic files it may be).
- `uv run docreader extract [ID…] [--all]` — the six prototype fields of parsed contracts
  with a program-checked quote (feature 05); needs the local model server (`[extraction]` in
  `settings.toml`, address on this machine only) and stops with exit 2 here
  (`DOCREADER_FORBID_MODELS`). Since feature 16 it also extracts the group «НДС и валюта»
  (`vat_rate`, `vat_amount`, `currency`) by a separate request with prompt version 16.1
  (`vat_prompt_version` in its output): the price section first, at most one retry over the whole
  text. Since feature 17 it also extracts the group «Оплата» (`payment_days`, `payment_day_kind`,
  `advance_share`, `retention_share`) by its own request with prompt version 17.1. Since feature 18 it also extracts the group «Сроки и гарантия» (`work_end_date`, `warranty_works_months`, `performance_security_amount`) by its own request with prompt version 18.1 (`terms_prompt_version` in its output): all the sections the group names, not only the first. Without arguments
  it backfills only the groups missing for contracts extracted before (prototype rows and decisions
  unchanged); `process` counts that backfill as extraction work.
  `uv run docreader fields ID` — the fields of one contract with values and quotes (sixteen fields;
  fewer for a contract not yet backfilled). Output of `extract` (ids, states, field names, counts, reasons) may be
  sent to the agent; output of `fields` contains contract text, so on real contracts it is
  never sent; it now also prints each field's status and the analyst's decision (still contract
  text). Recordings of model answers: `python -m tests.synthetic.record_extraction`
  (synthetic files only; on the Mac, where the model runs).
- `uv run docreader index [ID…] [--all]` — cuts parsed contracts into passages (one per parse
  record with own text, the tail only up to the first «Приложение» line) and builds the word
  index and the meaning index (feature 07); needs the local search model server (`[embedding]`
  in `settings.toml`: `base_url`, `model = "bge-m3"`; `llama-server --embedding` with BGE-M3,
  on the Mac only) and stops with exit 2 here (`DOCREADER_FORBID_MODELS`). `uv run docreader
  passage D-0001/5.2` — one passage with its label and index entries. Output of `index` (ids,
  states, counts, reasons) may be sent to the agent; output of `passage` contains contract text,
  so on real contracts it is never sent (on synthetic files it may be). Test fakes of the search
  model: `tests/fakes/embedding.py` (`HashEmbedder`); no recordings.
- `uv run docreader search "…" [--document ID] [--no-rerank] [--results N] [--json]` —
  hybrid search (feature 08): words (BM25 over the stored word forms) and meaning (BGE-M3),
  fused by places, then the reranker (BGE Reranker v2-m3 via `llama-server --reranking`,
  `[reranker]` in `settings.toml`, on the Mac only; on by default, `--no-rerank` turns it
  off); `--document` searches one contract. It needs the search model server and, unless
  `--no-rerank`, the reranker; stops with exit 2 here (`DOCREADER_FORBID_MODELS`). Its
  output contains contract text, so on real contracts it is never sent to the agent.
  `scripts/quickstart_search.py --questions FILE` — the reranker measurement on the
  analyst's questions (a TOML file in the data folder, never in the repository); its output
  (numbers and ids only) may be sent. Test fakes: `TopicEmbedder`
  (tests/fakes/embedding.py), `TableReranker` (tests/fakes/reranker.py); no recordings.
- `uv run docreader ask "…" [--document ID] [--passages N] [--json]` — the answer with checked
  quotes (feature 09): the search of feature 08 finds passages (with `--document` the
  contract's preamble is always shown too), the language model answers with claims, each with
  a clause and a quote, and the program checks every quote (`textnorm.locate`), retrying once
  for the quotes not found. It needs the language model (`[extraction]` in `settings.toml`,
  `[answer]` for its own values), the search model and the reranker, on the Mac only; stops
  with exit 2 here (`DOCREADER_FORBID_MODELS`). Nothing is written to the database. Its output
  contains contract text, so on real contracts it is never sent to the agent (its first line —
  outcome, counts, time — may be). `scripts/quickstart_answers.py --questions FILE` — the answer
  measurement on the analyst's questions (a TOML file in the data folder, never in the
  repository): its summary (numbers and ids only) may be sent, the answers file
  (`answers-b4-….txt`, contract text) never. On the Mac `scripts/answers_b4.sh` runs it in one
  command (default file `$DOCREADER_DATA_DIR/questions/answers-09.toml`, the three servers
  checked first); the questions may be in the feature 08 form (`answer = "D-0015/5.2"`,
  optional `contains`), and the program checks each answer against its clause and lists the
  doubtful ones by number. Recordings of model answers:
  `python -m tests.synthetic.record_answers` (synthetic files only; on the Mac, where the model
  runs); test fakes `ScriptedModel`, `RecordedModel` with `tests/recordings/09-text-answers/`.
- `uv run docreader ask-table "…" [--include-unreviewed] [--json]` — the answer from the table of
  current values of the six fields (feature 10): the language model translates the question into a
  query (count, condition, list), the program validates and runs it over all contracts, and the
  answer lists the contracts not counted by reason. It needs the language model (`[extraction]`
  in `settings.toml`, `[table]` for its own values: `max_tokens`, `max_retries`, `list_rows`), on
  the Mac only; stops with exit 2 here (`DOCREADER_FORBID_MODELS`). Values extracted from a text
  that has changed since count as stale and are listed among the contracts not counted. Nothing
  is written to the database. Its output contains contract values, so on real contracts only the first line of the
  text output (outcome, counts, retries, time) may be sent to the agent, never the rest and never
  `--json`. `scripts/make_table_questions.py` builds the questions file (its printed counts may be
  sent); `scripts/quickstart_table.py --questions FILE` runs the measurement on the analyst's
  questions (a TOML file in the data folder, never in the repository): its summary
  (`table-b4-summary-….txt`, numbers and ids only) may be sent, the questions file and
  `table-b4-….txt` hold contract values and are never sent. Recordings of model answers:
  `python -m tests.synthetic.record_table_answers` (synthetic questions only, no database; on the
  Mac, where the model runs); test fakes `ScriptedModel`, `RecordedModel` with
  `tests/recordings/10-table-answers/`.
- `uv run docreader ask --auto "…" [--document ID] [--passages N] [--include-unreviewed] [--json]` —
  the route chosen by cue words (feature 11, `routing.py`, version shown as «признаки 11.1»): «таблица»
  runs as `ask-table`, «текст» as `ask`. No model takes part in the choice; only the models of the
  chosen route are checked, and they stop with exit 2 here (`DOCREADER_FORBID_MODELS`). Nothing is
  written to the database. On real contracts only the route line, the note lines (`! …`) and the
  first line of the route's answer may be sent to the agent, never the rest and never `--json`.
  `ask` without `--auto` prints a warning to stderr on count questions.
  `scripts/quickstart_routing.py --table FILE --text FILE [--questions FILE]` measures the choice
  (no model, no database); its summary `routing-b2-summary-….txt` may be sent, the question files
  never.
- `uv run docreader eval …` — evaluation set and results table (feature 02): `eval template`
  (CSV template of the gold fields); `eval review` (local review page in
  `$DOCREADER_DATA_DIR/eval/review-…/`, prefilled with the feature 05 values and the rules
  values, answers downloaded as a file); `eval load` (gold fields); `eval blind pick|load|report`
  (blind control); `eval fields [--source extraction|rules] [--from FILE]`; `eval questions
  load|generate|clauses`; `eval search` (needs the search model and the reranker, Mac only;
  stops with exit 2 here unless `--from`); `eval results|show|compare|export`. No model runs
  for anything but `eval search`. The terminal output of every `eval` command (numbers, ids,
  field names, outcomes, paths) may be sent to the agent; the files it writes (templates, the
  review page and its answers, review files, generated questions, exports) hold contract
  values and are never sent. `eval highlight pick|load` (feature 12b, SC-003): `pick` writes
  a file of quotes of found field values; the analyst opens each on the screen (`ui`) and
  marks «верно»/«неверно» in the file; `load` records the shares in stage `highlight`. `eval review-time --values N --screen MM:SS
  --page MM:SS [--label] [--json]` (feature 12e, SC-004) writes the review-time measurement as a
  results-table record of stage `review_time`; its output may be sent. The
  terminal output (numbers, ids, field names, paths) may be sent to the agent; the marks file
  `eval/highlight-….csv` is never sent.
- `uv run docreader check [ID…] [--all] [--again]` — rule checks and statuses of the sixteen fields
  (six prototype fields, `vat_rate`, `vat_amount`, `currency`, the four of «Оплата» and the three of
  «Сроки и гарантия») of extracted contracts (feature 06, feature 16: new rules `vat_amount_matches`, `with_vat_sum`, `vat_rate_listed`,
  `currency_rub`, rules version 16.1; feature 17: new rule `value_in_range`, rules version 17.1;
  feature 18: new rule `work_end_before_contract_end`, rules version 18.1);
  no model runs. `check summary` (counts of statuses per field, sixteen fields); `check queue` (local queue page in `$DOCREADER_DATA_DIR/checks/queue-…/`,
  the analyst's decisions are downloaded as a file); `check load FILE` (decisions from that
  file); `check undo ID FIELD [--json]` (feature 12e: removes the analyst's decision and recomputes
  the field status; output: ids, field and status only, may be sent to the agent); `check report [--label]` (usefulness of the rules by the feature 02 gold set, a
  results-table record of stage `checks`). The terminal output of every `check` command
  (counts, ids, field, rule and status names, reasons) may be sent to the agent; the queue
  page, `cards.json`, the answers file and the report review CSV hold contract values and are
  never sent. Settings in `[checks]`: `vat_rate`, `vat_rates` (default `[0, 10, 20, 22]`), `end_date_min`, `end_date_max`.
- `uv run docreader process [ПУТЬ|ID…] [--label МЕТКА] [--json]` — one command for the whole
  chain (feature 14, `pipeline.py`): intake (the function of `add`) for the paths, then the
  functions of recognize, read, parse, extract, check and index, stage after stage (not
  document after document), each skipping done stages (a stage that failed is retried); no
  arguments means every document with unfinished stages. Only one processing command runs at a
  time («Обработка уже идёт…», exit 1). Before any stage it checks the services of the stages
  that have work: the language model and the search model servers and the recognition engine
  (Mac only); on this server it stops with exit 2 (`DOCREADER_FORBID_MODELS`) at the first model
  stage with work — recognition when a scan page waits, else extraction after intake, reading
  and parsing (the services line then says the models do not run here). Exit codes: 0 done
  (also with needs-review documents or failed single documents, or nothing to do), 1 path not
  found / unknown ID / already running, 2 service unavailable or models forbidden, 130 Ctrl+C. Its whole output (text
  and `--json`: ids, stages, states, reasons, counts, time, run numbers, the intake report path)
  may be sent to the agent; the intake report file itself lists file names and is never sent.
  Reasons of failed reading and recognition are replaced in the output by a fixed text pointing
  to `docreader show` (a stored reason may hold an exception message), and `show` output is never
  sent. The SC-004 measurement is quickstart Б of feature 14, run by the analyst on the Mac.
- `uv run docreader ui [--port N] [--open]` — the local web screen (feature 12a) on Gradio 6.32.0,
  only on 127.0.0.1 (no address setting), port from `[screen] port` in `settings.toml` (default
  8090) or `--port`. It writes nothing to the database. On this server it may run only with a
  throwaway data dir and the `docreader_demo` database, with `DOCREADER_FORBID_MODELS=1` (the
  questions area then says the models are not started here; no model is called). Its terminal
  output (the address line only) may be sent to the agent; the page itself shows contract data,
  so with real contracts it is never sent or screenshotted to the agent. The right column now
  shows contract pages with the quote highlighted (feature 12b): the page image is contract
  text too, so with real contracts it is never sent or screenshotted to the agent (the address
  line still may be). The «Вопросы» tab answers questions as `ask` does (feature 12c) and needs
  the three model servers (language model, search model, reranker; Mac only); on this server
  the questions are unavailable (`DOCREADER_FORBID_MODELS`, the field and button are inactive).
  Since feature 12f the tab answers as `ask --auto` (route line, choice «авто / таблица / текст»):
  table questions need the language model, text questions the three servers. Its answers (table
  values and text) are contract data, so with real contracts the page is never sent or
  screenshotted to the agent (the address line still may be). The «Документы» tab (feature 12d) shows file
  names, field values and quotes of contracts, so with real contracts the page is never sent or
  screenshotted to the agent (the address line still may be). Since feature 12e the screen writes
  analyst decisions (buttons in the field table and the «Очередь» tab, through `decisions.py`, the
  same record as `check load`). The «Очередь» tab shows values, quotes and pages of contracts, so
  with real contracts it is never sent or screenshotted to the agent (the address line still may
  be). On this server the demo set is `scripts/demo_review.py` (only with a throwaway data dir and
  the `docreader_demo` database; it refuses otherwise). Since feature 12g the screen takes in and
  processes contracts (the «Приём» tab) through `pipeline.process`, the same function as `process`;
  on this server only with a throwaway data dir and the `docreader_demo` database, where it stops at
  the first model stage (`DOCREADER_FORBID_MODELS`). The «Приём» tab shows ids, stages, states,
  reasons and the names of rejected files, so with real contracts the page is never sent or
  screenshotted to the agent (the address line still may be).
- On this dev server, manual CLI runs use a throwaway data dir and database
  (`docreader_demo`), never `~/docreader-data` or the `docreader` database (see tasks T050).
