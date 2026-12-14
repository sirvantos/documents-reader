---
description: "Task list for feature 16 (branch feature/vat-fields): vat_rate, vat_amount, currency fields"
---

# Tasks: Поля «ставка НДС, сумма НДС, валюта»

**Input**: Design documents from `specs/022-vat-currency-fields/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: требуются — SC-001, SC-002, SC-004, CLAUDE.md (test-first). Реальная модель не запускается:
`ScriptedModel` и синтетические договоры из `tests/synthetic/`. Записи `tests/recordings/` не создаются
и не правятся (уровень 2 для группы — `[analyst]` на ноутбуке, T033). Замер SC-003 на эталоне —
`[analyst]` на ветке фичи до слияния (T032, принцип V).

**Organization**: фазы по историям spec.md — US1 (извлечь три поля, P1), US2 (арифметика, P1),
US3 (не рубли, P2), US4 (дозаполнение и показ, P2). Общий каркас (набор полей, миграция 0011,
настройка, приведение значений) — Phase 2. MVP — Phase 1–4.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US4)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до implement): `[opus]` — главная
  сессия сама, тесты и код; `[sonnet]` — `implementer`, тесты заранее пишет главная сессия отдельной
  задачей `[opus]`, исполнитель их не меняет; `[haiku]` — механическая задача; `[analyst]` — аналитик.
- Ревью перед `[X]`: `ecc:python-reviewer`; плюс `ecc:database-reviewer` для миграции 0011;
  плюс `ecc:security-reviewer` для `config.py` и модулей `writer_modules` (`evaluation.py`,
  `check_queue.py`). Каждый промпт начинается с «read
  `.claude/skills/docreader-review/SKILL.md` first». `scripts/check.sh` зелёный до `[X]`.

## Phase 1: Setup

- [X] T001 [opus] Снять снимок вывода «до» (нужен для quickstart А6) до первой правки `src/`: `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres uv run python scripts/compare_outputs.py --snapshot /tmp/compare-before-022.json`; путь снимка записать в конец `specs/022-vat-currency-fields/quickstart.md` одной строкой — **Не выполнено**: на сервере без окна подтверждений запрещены `git worktree add` и выгрузка `git archive`, а снимок «до» нужен с чистой базы (правки `src/` уже были). Снять на ноутбуке или с рабочей копией `develop`: `compare_outputs.py --snapshot … --repo <копия develop>`. — Выполнено 2026-12-14 вне конвейера (администратор сервера): снимок снят кодом `develop` на точке ответвления 850fa2c (`compare_outputs.py --snapshot /tmp/compare-before-022.json --repo <копия 850fa2c>`), 161 команда.
- [X] T002 [opus] Выяснить имена ограничений `CHECK` по `field` в `field_value`, `field_check`, `field_status`, `field_decision` и имя колонки заголовка в `clause` (`pg_constraint`, `src/docreader/migrations/0005*.sql`, `0008*.sql`, `0004*.sql`); записать в `specs/022-vat-currency-fields/research.md` R-2 и R-7 (заменить «Уточнить в задаче» / «узнать в базе»)

---

## Phase 2: Foundational (блокирует все истории)

**⚠️ До начала историй**: набор полей, миграция, настройка, виды значений.

- [X] T003 [opus] Тесты набора полей в `tests/unit/test_fields.py`: `PROTOTYPE_FIELDS` не изменился (6 имён, `FIELD_NAMES == PROTOTYPE`-имена), `VAT_FIELDS == (vat_rate, vat_amount, currency)` с видами `percent`, `amount`, `choice`, `EXTRACTED_FIELDS == PROTOTYPE_FIELDS + VAT_FIELDS`, `EXTRACTED_NAMES`, `spec("currency").choices == ("RUB", "иное")`, `required`: только `currency` из трёх; имена сверяются с `CHECK` миграций 0005, 0008 и 0011; тест-перечень «модуль → набор» (R-3: extraction, verify, checks, evaluation, checks_eval, fieldview, docview — извлекаемые; check_queue, decisions — извлекаемые через `checks.FIELDS`; rules, review, review_page, blind, table_query, table_answer, catalog.PROTOTYPE — прототип). Убедиться, что падают по правильной причине
- [X] T004 [opus] Реализовать в `src/docreader/fields.py`: `Kind.PERCENT = "percent"`, `Kind.CHOICE = "choice"`, `FieldSpec.choices: tuple[str, ...] = ()`, `VAT_FIELDS`, `EXTRACTED_FIELDS`, `EXTRACTED_NAMES`; `spec(name)` ищет по `EXTRACTED_FIELDS`; `FIELD_NAMES` остаётся именами прототипа; `currency.choices` из `catalog.field("currency").choices`; порядок показа — по каталогу (`vat_rate`, `vat_amount` после `amount_without_vat`, `currency` после `amount_with_vat`)
- [X] T005 [opus] Тест миграции `tests/integration/test_migration_0011.py` (имя содержит `migration_0011`): новые имена `vat_rate`, `vat_amount`, `currency` допустимы в `field_value`, `field_check`, `field_status`, `field_decision`; неизвестное имя отклоняется; строки, вставленные до миграции, целы (применить 0001–0010, вставить, применить 0011); по образцу `test_migration_0010.py`
- [X] T006 [opus] Миграция `src/docreader/migrations/0011_vat_currency_fields.sql` (R-7): `DROP CONSTRAINT … ADD CONSTRAINT …` по `field` в четырёх таблицах, девять имён (6 прототипа + 3), данные не менять; имена ограничений из T002. Ревью: `ecc:database-reviewer`
- [X] T007 [opus] Тесты настройки в `tests/unit/test_config_checks.py` (или существующий тест настроек `[checks]`): `[checks] vat_rates` по умолчанию `[0, 10, 20, 22]`; не список чисел или элемент вне 0–100 → ошибка настроек (код 1); список входит в отпечаток настроек проверок (`settings_fingerprint` меняется при изменении `vat_rates`); `vat_rate` (запасная ставка) не меняется
- [X] T008 [sonnet] Реализовать `vat_rates` в `CheckSettings` и разборе `[checks]` в `src/docreader/config.py`, включить в `settings_fingerprint`, добавить строку в `.env.example`/пример `settings.toml`, если там описаны настройки проверок; `vat_rates = [0, 10, 20, 22]` в `specs/022-vat-currency-fields/contracts/cli.md` уже описан. Ревью: `ecc:security-reviewer` (затронут `config.py`) — Ревью (главная сессия, вместо `ecc:*`): замечаний нет. Расхождение с contracts/cli.md: неверное `vat_rates` даёт код 2 (`EnvironmentProblem`, как у всех ошибок файла настроек), а не 1; оставлено как у остальных настроек, решение за аналитиком.
- [X] T009 [opus] Тесты приведения значений в `tests/unit/test_values_kinds.py`: `percent` — «20%», «20 %», «(20%)», «двадцать процентов» → `20`, «5,5%» → `5.5`, `0`; `find_in_quote` для `percent`: число перед «%», пропись рядом со словом «процент» (через `numwords`), для значения `0` — фраза об освобождении («НДС не облагается», «не облагается», «освобождён от НДС», «не является плательщиком НДС», «упрощённая система налогообложения»); `choice` для `currency`: `RUB` — «руб», «₽», `RUB` без учёта регистра; `иное` — доллар, евро, юань, `USD`, `EUR`, `CNY`, `$`, `€`, `¥`; нет признака → отклонено («в цитате нет признака валюты»); значение не из вариантов → «значение не из вариантов»
- [X] T010 [opus] Реализовать в `src/docreader/values.py` (R-4, R-5): `normalize` для `percent` — сначала `numwords` (слова → число), затем существующий `_normalize_percent`; `find_in_quote` для `percent` и `choice`; константа шаблона фраз «НДС нет» — единственное место (используется и `find_in_quote`, и, позже, `checks`); константа признаков валют рядом. Если `numwords.py` не разбирает «двадцать» — доработать словами→число там. Второй нормализатор не писать

**Checkpoint**: набор полей, миграция, настройка и приведение готовы.

---

## Phase 3: User Story 1 — Извлечь три новых поля (P1) 🎯 MVP

**Goal**: `vat_rate`, `vat_amount`, `currency` извлекаются отдельным запросом с цитатой и пунктом.

**Independent Test**: синтетический договор «без НДС …, НДС 20% …, всего с НДС …» → три поля `found` с цитатами (сценарий 1, SC-001, SC-002).

- [X] T011 [P] [US1] [opus] Тесты `tests/unit/test_extraction_vat_prompt.py`: `PROMPT_VERSION == "16.1"`; схема `VatAnswer` — три `FieldAnswer`, без `other_party`; `build_messages` содержит текст раздела и инструкции (ставка «как в тексте», `currency` из `RUB`/`иное`, «НДС не облагается» → `vat_rate` = `0` с цитатой фразы, `vat_amount` не найдена, не подставлять значения по умолчанию, поля относятся к общей цене договора, а не к цене отдельного года); `prompt_sha256()` стабилен; тест неизменности прототипа: `extraction_prompt.PROMPT_VERSION == "05.1"` и хеш `SYSTEM_PROMPT` как в `tests/unit/test_extraction_prompt.py`
- [X] T012 [P] [US1] [haiku] Генератор в `tests/synthetic/`: договоры для сценариев 1–3 и особых случаев (с истиной в truth-файле): ставка «20%», «20 %», «(20%)» между «с НДС» и суммой, прописью; цена в «рублях»/«руб.»; договор без НДС («НДС не облагается»); цена в долларах и в евро; нет сведений о НДС и валюте; ставка с противоречием («20%» в цене, «10%» в приложении); цены по годам и итог; раздел о цене в разном порядке разделов; формат — как существующие генераторы (`tests/synthetic/`), только текст, без реальных данных; тест генератора `tests/unit/test_make_vat.py`: файлы и truth-файлы на месте, текст каждого договора содержит свои строки
- [X] T013 [US1] [sonnet] Модуль `src/docreader/extraction_vat_prompt.py` (R-1): `PROMPT_VERSION = "16.1"`, системная подсказка, `VatAnswer`, `build_messages(...)`, `prompt_sha256()`; по образцу `extraction_prompt.py`, который не менять. Тесты T011 не править
- [X] T014 [US1] [opus] Тесты выбора раздела о цене в `tests/unit/test_extraction_vat_section.py` (на синтетических договорах T012 и таблице `clause`): первый раздел с корнем «цен», «стоимост», «расчёт» в заголовке; текст — от начала раздела до начала следующего; нет раздела или короче порога (именованная константа в `extraction.py`; значение фиксирует этот тест и оно вносится в R-2, пересматривается по замеру Б4) → весь показанный текст без второго запроса; раздел есть, но все три поля «не найдено» → один повторный запрос по всему тексту (не более двух запросов на договор)
- [X] T015 [US1] [opus] Тесты запроса группы и хранения в `tests/integration/test_extract_vat_group.py` (`ScriptedModel`): три строки группы `found` с цитатой, ключом пункта, страницами; `not_found` без значения и цитаты; цитата проверяется `verify.check_field` по полному тексту договора; ответ с `vat_rate = 0` и фразой «НДС не облагается» → `found`, `vat_amount` `not_found`; валюта не из списка → `rejected` «значение не из вариантов»; противоречие ставок → «противоречие»; ставка не подставляется из настройки, валюта не считается рублями; отказ запроса → три строки `failed` с причиной, строки прототипа не затронуты; повторный запуск заменяет строки группы, дубликатов нет; запись в `runs.run_settings`: `vat_prompt_version`, `vat_prompt_sha256`
- [X] T016 [US1] [opus] Реализовать в `src/docreader/verify.py` (`check_field` для `percent`/`choice`, `_LABELS` и `failed_results` по `EXTRACTED_FIELDS`) и `src/docreader/extraction.py`: выбор раздела о цене (R-2), запрос группы (до двух запросов), `store_group` (удаляет и вставляет только имена группы; «ровно три» строки), `store_prototype` (удаляет только имена прототипа: `DELETE … AND field = ANY(%s)`; «ровно шесть» остаётся), состояние стадии `extraction` как худшее из прежнего и нового (`failed` > `needs_review` > `done`, причины через «; »), блокировка строки `stages.lock` внутри транзакции записи; `extract ID`/`--all` — оба запроса; прототипный запрос и `extraction_prompt.py` не менять. Ревью: `ecc:python-reviewer` — Противоречие ставок записано как `rejected` с причиной «противоречие: в тексте другая ставка НДС» (предложенное значение сохраняется); форма — решение аналитика. После успешного повтора группы её часть причины стадии снимается.
- [X] T017 [P] [US1] [haiku] Вывод `extract` в `src/docreader/cli.py`/модуле вывода и `tests/unit/test_render_extraction.py`: в заголовке `vat_prompt_version`, в `--json` ключ `vat_prompt_version`; счётчики `found/not_found/rejected` и списки имён по всем извлекаемым полям документа, затронутым запуском; формат без значений и цитат (contracts/cli.md)

**Checkpoint**: сценарий 1 проходит на заглушке (кроме проверок арифметики).

---

## Phase 4: User Story 2 — Проверить арифметику (P1)

**Goal**: две проверки каталога при найденной сумме НДС, запасная проверка фичи 06 без неё, проверка ставки по списку, обязательная `currency`.

**Independent Test**: наборы значений без модели → статусы и причины по сценарию 2 (SC-002).

- [X] T018 [US2] [opus] Тесты правил в `tests/unit/test_checks_rules.py` (по таблице R-6; `Decimal`, `ROUND_HALF_UP` до `0.01`, без допуска): `vat_amount_matches` (без НДС × ставка / 100; расхождение в одну копейку — «не сошлось» с правилом и полями; ставка = 0 — «не применяется»); `with_vat_sum` (с НДС = без + НДС, точно); запасное `vat_consistent` — только если сумма НДС не найдена, ставка извлечённая, иначе из `[checks] vat_rate`, причина `rate_source:extracted|quote|setting`; при найденной сумме НДС — «не применяется»; `vat_rate = 0` → ни одна из трёх проверок не применяется (`exempt`), просмотр не нужен; `vat_rate_listed` (не из списка `vat_rates` → нарушено, `rate_not_listed`, просмотр); `required`: `currency` `not_found` → `required_missing` и просмотр, `vat_rate`/`vat_amount` `not_found` просмотра не требуют; нет полей → «не применяется» (`no_value`, `one_amount`); отсутствие строк группы — не ошибка; `amount_positive` не применяется к `vat_rate = 0`; `kind_valid` — на все три поля, `amount_positive` и `amount_words` — на `vat_amount` (вид `amount`); пропись процента с цифрами не сверяется (не в этой фиче); коды причин `vat_mismatch_amount`, `sum_mismatch` (data-model.md); источник ставки запасной проверки записан в причине при любом исходе, форму причины фиксирует этот тест и она вносится в R-6; фраза «НДС нет» в тексте договора — запасной признак только при отсутствии `vat_rate` (R-5): при найденной ставке ≠ 0 она проверку не отключает; ставка из настройки больше нигде не используется; `CHECKS_VERSION == "16.1"`
- [X] T019 [US2] [opus] Реализовать в `src/docreader/checks.py` (`FIELDS`, `_ALL` по `EXTRACTED_FIELDS`; правила `vat_amount_matches`, `with_vat_sum`, `vat_rate_listed`, запасное `vat_consistent`; `_EXEMPT` заменить общей константой из `values.py`; `CHECKS_VERSION = "16.1"`) — правила решений, без делегирования. Ревью: `ecc:python-reviewer`
- [X] T020 [US2] [opus] Интеграционные тесты проверок на базе в `tests/integration/test_check_vat.py` (по образцу `test_check_cli.py`, `check_fixtures.py`): статусы `field_status` для девяти полей; несошедшаяся сумма НДС → договор на просмотре с правилом и полями; устаревание статусов прежней версии `06.1` пересчитывается командой `check`; новые строки группы делают статус устаревшим (`load_document` берёт `max(run_id)`); `check summary` считает девять полей; решения аналитика по трём новым полям принимаются `check load` (исправленное значение видов `percent` и `choice` приводится `values.normalize`); `check queue` включает три новых поля, требующих просмотра; `check report` считает три новых поля, когда они есть в эталоне, и не падает, когда их нет
- [X] T021 [US2] [sonnet] Довести `src/docreader/checks_eval.py` (набор `EXTRACTED_NAMES`, R-3/R-9) и вывод `check` (`src/docreader/render*`/`cli.py`: коды `vat_amount_matches`, `with_vat_sum`, `vat_rate_listed`, `currency_rub`, `required_missing` в списках правил и причин) до зелёных T018–T020 и существующих тестов `tests/unit/test_check_*`, `tests/integration/test_check_*`; тесты не менять. Ревью: `ecc:python-reviewer` — Ревью главной сессии: замечаний нет. Ожидания тестов фичи 06 (версия 16.1, девять полей, источник ставки в причине) обновила главная сессия; фикстуры проверок отвечают группе валютой RUB (`check_fixtures.check_model`).

**Checkpoint**: сценарий 2 проходит.

---

## Phase 5: User Story 3 — Не рубли (P2)

**Goal**: договор в другой валюте помечается и требует просмотра.

**Independent Test**: синтетический договор с ценой в долларах/евро → `currency = иное`, причина «валюта не соответствует допущению».

- [X] T022 [US3] [opus] Тесты в `tests/unit/test_checks_rules.py` и `tests/integration/test_check_vat.py`: `currency = иное` → правило `currency_rub` нарушено, причина `currency_not_rub` с текстом «валюта не соответствует допущению», статус договора «просмотр»; `RUB` → правило выполнено; доллары и евро из генератора T012 проходят весь путь: ответ `ScriptedModel` → `found` с цитатой, содержащей признак валюты → проверка → просмотр
- [X] T023 [US3] [opus] Реализовать `currency_rub` в `src/docreader/checks.py` (правило решений — главная сессия, CLAUDE.md «Model routing») и подпись причины в выводе до зелёных T022. Ревью: `ecc:python-reviewer`

**Checkpoint**: сценарий 3 проходит.

---

## Phase 6: User Story 4 — Дозаполнить обработанные договоры и показать (P2)

**Goal**: `extract` без аргументов добирает только группу; новые поля видны в `fields`, экране, выгрузке.

**Independent Test**: база с готовым прототипом → после `extract` добавлены три строки группы, строки и решения прототипа побайтно равны (сценарий 4, SC-004).

- [X] T024 [US4] [opus] Тесты дозаполнения в `tests/integration/test_extract_backfill.py` (имя содержит `backfill`): документы с `extraction` в `done`/`needs_review` и без строк группы либо со строками `failed` выбираются и получают только запрос группы (прототипный запрос не вызывается — счётчик вызовов `ScriptedModel`); `field_value` и `field_decision` прототипа до и после равны (сравнение выборок); с ID и `--all` — оба запроса; отказ группы — три `failed`, стадия `failed`, документ берётся снова следующим запуском и получает только запрос группы (прототипный запрос не вызывается, строки прототипа равны; запросы выбираются по строкам `field_value`, contracts/cli.md); состояние стадии — худшее из прежнего и нового; `process` вызывает ту же функцию (`tests/integration/test_process*`-стиль); `process` без аргументов считает дозаполнение работой стадии извлечения: договор с готовым прототипом без строк группы попадает в охват, языковая модель проверяется до стадий, на этом сервере — код 2 (`DOCREADER_FORBID_MODELS`)
- [X] T025 [US4] [opus] Реализовать в `src/docreader/extraction.py` выбор через `stages.select_parsed_documents(..., also_due=_GROUP_MISSING)` (константный SQL), ветку «только группа» (по строкам `field_value`: строки прототипа есть и не `failed`, строк группы нет либо они `failed` — также при стадии `failed` после отказа группы) и запись; замок `pipeline.processing_lock` и «Обработка уже идёт…» (код 1) как у других обрабатывающих команд; Ctrl+C оставляет прежние строки; в `src/docreader/pipeline.py` охват без аргументов и `_candidates` стадии извлечения учитывают документы дозаполнения тем же выбором, что `extract` (по образцу индексации). Ревью: `ecc:python-reviewer` — Отбор: `extraction._GROUP_MISSING` (стадия не `pending`, строки прототипа не `failed`, строк группы нет или они `failed`), `extraction.backfill_due`; `extract` уже под `pipeline.processing_lock` (cli `_LOCKED_COMMANDS`). Запись ответов (`record_extraction`) пишет только прототипный запрос (`RecordingTransport(keep=…)`).
- [X] T026 [P] [US4] [opus] Тесты показа: `tests/integration/test_fieldview.py`, `tests/unit/test_docview*.py` (по существующим): девять полей, три новых рядом с ценой в порядке каталога, статус и решение аналитика видны; `docreader fields ID` печатает девять строк; `_NUMBER, _CUSTOMER, _CONTRACTOR = FIELD_NAMES[:3]` не сломан; выгрузка `eval fields`/`eval export` знает три поля; очередь проверок (`check queue`, вкладка «Очередь») показывает карточки трёх новых полей, требующих просмотра (виды `percent`, `choice`); страница проверки эталона (`eval review`) и слепая проверка — по-прежнему шесть полей (прототип); у договора без строк группы (ещё не дозаполнен) `fields` и экран показывают шесть строк без ошибки
- [X] T027 [US4] [sonnet] Реализовать показ в `src/docreader/fieldview.py`, `docview.py`, вывод `fields` и выгрузку (`src/docreader/evaluation.py`: `eval fields`/`eval export` по `EXTRACTED_NAMES`, R-9) по `EXTRACTED_FIELDS`; `rules.py`, `review.py`, `review_page.py`, `blind.py` оставить на прототипе (R-3); карточки очереди (`check_queue.py`, экран) — если их требуют тесты T026; до зелёных T026; тесты не менять. Ревью: `ecc:python-reviewer` и `ecc:security-reviewer` (`evaluation.py`, `check_queue.py` — `writer_modules`) — Ревью главной сессии: замечаний нет. `docview` своего набора не держит (показывает поля представления `fieldview`) — убран из перечня R-3 в `test_fields.py`. `scripts/review_extraction.py` и `scripts/quickstart_extraction.py` (замеры фичи 05) ограничены шестью полями прототипа.

**Checkpoint**: все четыре истории работают.

---

## Phase 7: Polish & Cross-Cutting

- [X] T028 [opus] Тест SC-004/FR-005 в `tests/unit/test_extraction_prompt.py` и `tests/integration/test_extract_recorded.py` не изменять; запустить их как есть: прототип неизменен, `git diff --stat -- tests/recordings` пуст — 46 тестов зелёные; `git diff --stat -- tests/recordings` пуст.
- [X] T029 [opus] `scripts/check.sh` зелёный (тесты, ruff, mypy, codecheck); `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres uv run python scripts/compare_outputs.py --compare /tmp/compare-before-022.json` — различаются только статусы `amount_without_vat`, `amount_with_vat`, новые поля, версия правил (`06.1` → `16.1`) и вывод `process`/`extract` там, где появилась работа группы (quickstart А6); исправить расхождения вне этого списка — `scripts/check.sh` зелёный (5665 тестов); сравнение `compare_outputs` не выполнено — нет снимка «до» (T001). — Сравнение выполнено 2026-12-14: 12 различий, все из списка допустимых (quickstart А6): причина статуса цены с НДС получила источник ставки `;rate_source:setting` (8 строк, FR-003a), версия правил 06.1 → 16.1 (2), `process` останавливается на «Извлечении» из-за работы группы (2). Полный `scripts/check.sh` зелёный в финальной проверке конвейера.
- [X] T030 [P] [haiku] Обновить `CLAUDE.md` (разделы `extract`, `check`, `fields`: три новых поля, `vat_rates`, `vat_prompt_version`, дозаполнение), `docs/tech-context.md` и `docs/field-catalog.md` (отметить `vat_rate`, `vat_amount`, `currency` как реализованные), `.env.example`/пример `settings.toml` при необходимости — В «Карте фич» статус «в работе» до T032.
- [X] T031 [opus] Дополнить `scripts/demo_review.py` тремя строками группы с синтетическими значениями (и его тест), затем демо quickstart А7 на сервере: throwaway-каталог данных и база `docreader_demo`, `scripts/demo_review.py`, `DOCREADER_FORBID_MODELS=1 uv run docreader ui`; проверить в таблице полей девять строк (только синтетика; страницу не отправлять агенту, если есть реальные данные — их здесь нет) — `scripts/demo_review.py` и его тест готовы (девять строк, карточка группы в очереди); ручное демо А7 (`docreader ui` с `docreader_demo`) не запускалось: команды с переменными окружения на этом сервере без подтверждения запрещены. — Демо А7 выполнено 2026-12-14 на синтетике (база `docreader_demo`, временный каталог, модели запрещены): 9 договоров, у каждого в таблице полей экрана 9 строк; `vat_rate`, `vat_amount`, `currency` — в группе «Цена» рядом с ценой. Таблица проверена функцией экрана `_fields_table`, не глазами; база и каталог удалены.
- [ ] T032 [analyst] **До слияния pull request в `develop`** (принцип V, SC-003). Ноутбук, ветка `feature/vat-fields` (quickstart Б2–Б3): миграция 0011, `extract` для дозаполнения и затем `check`, разметка трёх полей эталона, `eval fields` — запись в таблицу результатов при любом значении (цель ≥ 90% «верно»; при меньшей доле решение за владельцем при ревью). Агенту можно прислать только вывод `eval` в терминале. Пока записи нет, фича не закончена и ветка не сливается — Не выполнено; по решению владельца 2026-12-14 ветка слита до замера — отступление от принципа V записано в plan.md, «Отслеживание сложности». Выполняется на `develop`; снимает отступление.
- [ ] T033 [analyst] Ноутбук (quickstart Б1, Б4), слияние не задерживает: записи ответов группы `python -m tests.synthetic.record_extraction` (уровень 2 — отдельной задачей), замер скорости запроса группы и числа повторных запросов — Не выполнено; после слияния, на `develop` (слияние не задерживало).
- [X] T034 [opus] В описании pull request отдельной строкой записать: «Слияние ждёт T032: замер SC-003 на эталоне и запись в таблицу результатов (конституция, принцип V)»; T032 и T033 остаются `[ ]` — конвейер их не выполняет и не отмечает — Строка добавлена в описание PR #4 первой строкой 2026-12-14.

[AUTO] Находка C1 анализа (CRITICAL): замер (прежняя часть T032) перенесён с «после слияния» на «до слияния», задача разделена на T032 (условие слияния) и T033 (не условие), добавлена T034. Основание: принцип V и «Порядок работы» конституции; подробно — plan.md, «Проверка по конституции».

---

## Dependencies & Execution Order

- **Phase 1**: T001 до любой правки `src/`; T002 до T006.
- **Phase 2**: T003→T004; T005→T006 (T006 после T002); T007→T008; T009→T010; пары независимы друг от друга, можно вести параллельно. Все — до историй.
- **US1** (Phase 3): T011, T012 [P] → T013; T014 (после T002 и T012), T015 (после T012) → T016 (T016 после T004, T006, T010, T013); T017 после T016.
- **US2** (Phase 4): после T010 и T016 (нужны значения и строки группы); T018→T019; T020→T021 (T021 после T019).
- **US3** (Phase 5): после T019; T022→T023.
- **US4** (Phase 6): T024→T025 (после T016); T026→T027 (после T004; T026 [P] с T024).
- **Polish**: после всех историй; T030 [P] можно раньше T029; T034 — при создании pull request, после T031; T032 — после T031 на ветке фичи, **до слияния** в `develop`; T033 — после T031, в любое время.
- US2 и US3 касаются `checks.py`: не вести их параллельно.

## Parallel Examples

- Phase 2: T003+T005+T007+T009 (тесты) вместе, затем T004, T006, T008, T010.
- US1: T011 и T012 вместе; T017 (после T016) параллельно с T018.
- US4: T026 параллельно с T024.

## Implementation Strategy

1. **MVP**: Phase 1–4 — три поля извлекаются, арифметика проверяется. Остановка и проверка quickstart А1–А3.
2. Затем US3 (не рубли) и US4 (дозаполнение, показ) — А4, А5, А7.
3. Polish (А6, документы) и pull request с пометкой «слияние ждёт T032».
4. Замер аналитиком на ноутбуке на ветке фичи (Б2–Б3, T032) и запись в таблицу результатов — после этого слияние. Б1 и Б4 (T033) слияние не задерживают.
