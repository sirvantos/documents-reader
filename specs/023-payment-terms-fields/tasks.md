---
description: "Task list for feature 17 (branch feature/payment-terms): payment_days, payment_day_kind, advance_share, retention_share"
---

# Tasks: Поля «срок оплаты, вид дней, аванс, удержание»

**Input**: Design documents from `specs/023-payment-terms-fields/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: требуются — SC-001, SC-002, SC-004, CLAUDE.md (test-first). Реальная модель не запускается:
`ScriptedModel` и синтетические договоры из `tests/synthetic/`. Записи `tests/recordings/` не создаются
и не правятся (уровень 2 для группы — `[analyst]` на ноутбуке, T027). Замер SC-003 на эталоне —
`[analyst]` до слияния (T028, принцип V).

**Organization**: фазы по историям spec.md — US1 (извлечь четыре поля, P1), US2 (пределы, P1),
US3 (две схемы и ловушки, P2), US4 (дозаполнение и показ, P2). Общий каркас (набор полей, миграция 0012,
список групп, приведение значений) — Phase 2. MVP — Phase 1–4.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US4)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до implement): `[opus]` — критическая
  задача, `implementer` с `model: "opus"` пишет и тесты, и код; `[sonnet]` — обычная: `implementer`
  пишет тесты и подтверждает, что они падают, затем `implementer` с `model: "haiku"` пишет код (тесты
  первого прохода не менять); `[haiku]` — механическая, тесты и код пишет Haiku; `[analyst]` — аналитик.
- Задача «тесты + код» — одна строка; файлы тестов названы в ней. Ревью перед `[X]`:
  `ecc:python-reviewer` (или `reviewer` проекта); плюс database-ревью для миграции 0012 и SQL
  (`stages.py`, `extraction.py`); плюс security-ревью для `config.py`, `guards.py`, модулей
  `network_modules`/`writer_modules` (модули этой фичи в списки `[tool.codecheck]` не входят: security-ревью
  нужно, только если задача всё же тронет `config.py`, `guards.py` или модуль из списков). Каждый промпт начинается с «read `.claude/skills/docreader-review/SKILL.md`
  first». `scripts/check.sh <файлы тестов задачи>` зелёный до `[X]`; полный прогон — только T026.
- Поведение, вывод, подсказка `16.1`, записи и тесты группы «НДС и валюта» не меняются (FR-004):
  их тесты не править, ожидания не ослаблять.

## Phase 1: Setup

- [ ] T001 [opus] Снять снимок вывода «до» до первой правки `src/` (нужен для quickstart А): `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres uv run python scripts/compare_outputs.py --snapshot /tmp/compare-before-023.json`; путь записать в конец `specs/023-payment-terms-fields/quickstart.md` одной строкой. Если снять нельзя (чистая база недоступна) — записать причину в строку задачи и снять с копией `develop` через `--repo` — **не выполнено (implement 2026-12-14): команда `compare_outputs.py --snapshot` отклонена правами сессии (запуск через Bash не разрешён), запасной путь `--repo` упирается в тот же запрет; снимок «до» нужно снять до первой правки `src/`**
- [X] T002 [opus] Выяснить имена ограничений `CHECK` по `field` в `field_value`, `field_check`, `field_status`, `field_decision` (по `src/docreader/migrations/0011_vat_currency_fields.sql`) и записать в `specs/023-payment-terms-fields/research.md` R-7 одной строкой

---

## Phase 2: Foundational (блокирует все истории)

**⚠️ До начала историй**: набор полей, миграция, список групп, приведение значений.

- [X] T003 [opus] Набор полей: тесты в `tests/unit/test_fields.py`, код в `src/docreader/fields.py`. `Kind.NUMBER = "number"`; `PAYMENT_FIELDS == (payment_days: Kind.NUMBER «срок оплаты, дней», payment_day_kind: Kind.CHOICE choices=("рабочих","календарных") «вид дней оплаты», advance_share: Kind.PERCENT «доля аванса», retention_share: Kind.PERCENT «гарантийное удержание»)`, все четыре необязательные (`required` ложь); `EXTRACTED_FIELDS == PROTOTYPE_FIELDS + VAT_FIELDS + PAYMENT_FIELDS` (13 полей), `EXTRACTED_NAMES`; `FIELD_NAMES` остаётся шестью именами прототипа; `GROUP_NAMES` — имена всех полей групп (VAT и оплата); `DISPLAY_NAMES`: после `currency` — `payment_days`, `payment_day_kind`, `advance_share`, `retention_share`, затем `contract_end_date`; `spec(name)` находит новые поля; тесты прежних наборов (прототип, `VAT_FIELDS`) без изменений — *сделано: добавлен `GROUP_FIELDS` (plan.md); в `values.normalize` минимальная ветка `Kind.NUMBER` → `_normalize_number` (иначе падали `test_number*`); тест CHECK 0011 в `test_fields.py` закреплён на девяти именах фичи 16. Ревью: MEDIUM (нет unit-теста «CHECK 0012 == EXTRACTED_NAMES») передан в T004; LOW переданы в T006: `_KIND_WORD` без `Kind.NUMBER` и простой `ValueError` вместо `ValueNotNormalized`, мёртвая ветка `kind == "number"` в `normalize_field`, `find_in_quote(Kind.NUMBER)` пока уходит в `_find_name`. `scripts/check.sh tests/unit/test_fields.py tests/unit/test_values_kinds.py` зелёный (165). Красный после T003: `tests/unit/test_checks_rules.py::test_kind_valid_not_applied_without_a_value` ждёт девять полей `kind_valid`, теперь тринадцать — правится в T013 (Phase 4, не в этом прогоне)*
- [ ] T004 [opus] Миграция 0012: тест `tests/integration/test_migration_0012.py` (по образцу `test_migration_0011.py`: новые имена допустимы в `field_value`, `field_check`, `field_status`, `field_decision`; неизвестное имя отклоняется; строки до миграции целы; список имён в `CHECK` четырёх таблиц равен `fields.EXTRACTED_NAMES`); `src/docreader/migrations/0012_payment_terms_fields.sql`: `DROP CONSTRAINT <таблица>_field_check` и `ADD CONSTRAINT` с тем же именем и списком из тринадцати имён (6 прототипа + 3 НДС + 4 оплата), данные не менять; тест `test_migration_0011.py` сейчас параметризован `fields.EXTRACTED_NAMES` (`test_every_extracted_name_is_accepted`): если с тринадцатью именами он зелёный — не трогать; если нет — закрепить в нём список девяти имён фичи 16 (`PROTOTYPE` + `VAT_NAMES`), остальные ожидания не менять. Ревью: database-ревью — **код и тесты написаны, не отмечено (implement 2026-12-14): команда `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres scripts/check.sh tests/integration/test_migration_0012.py tests/integration/test_migration_0011.py tests/integration/test_migration_0008.py tests/unit/test_fields.py` отклонена правами сессии (префикс переменной базы не разрешён), интеграционные тесты не запускались. Без базы зелёно: `scripts/check.sh tests/unit/test_fields.py` (51, ruff, mypy, codecheck), в том числе unit-тест «CHECK 0012 == EXTRACTED_NAMES» (из ревью T003). Ревью (database + python, opus): находок нет. Изменены ожидания: `test_migration_0011::test_rows_written_before_survive` — `[0] == "0011_vat_currency_fields"` (как 0009/0010), `test_migration_0008` — живой CHECK включает четыре имени оплаты (как в фиче 16). Отметить `[X]` после зелёного запуска этой команды**
- [X] T005 [P] [sonnet] Пропись в родительном падеже в `src/docreader/numwords.py`, тесты в `tests/unit/test_numwords.py`: «семи», «пяти», «десяти», «двадцати», «тридцати», «сорока», «шестидесяти», «девяноста» и т. п. дают числа; существующие формы и результаты, в том числе `amount_words`, не меняются (прежние тесты зелёные) — *ревью: одна LOW-находка (таблица родительного падежа — одна строка пар «слово число», ошибка в числе токенов ловится только при импорте через `zip(strict=True)`) оставлена: форма выбрана, чтобы DR201 не находил копию именительного блока; прочее без находок; `scripts/check.sh tests/unit/test_numwords.py` зелёный (70)*
- [X] T006 [sonnet] Приведение значений в `src/docreader/values.py`, тесты в `tests/unit/test_values_kinds.py` и `tests/unit/test_values_number.py` (R-3, R-4, R-5): (а) `normalize(Kind.NUMBER, v)`: сначала `_normalize_number` каталога («7», «7 (семь) рабочих дней»), иначе пропись без цифр («семи рабочих дней») через `numwords`, иначе `ValueNotNormalized(Kind.NUMBER)` с текстом каталога «значение не приводится к целому числу»; ветка `number` в `normalize_field` идёт в `normalize`; (б) `find_in_quote(Kind.NUMBER, n, quote)`: число из цифр (с необязательной скобкой прописи) или пропись перед словом `рабоч…|календарн…|дн…|сут…`; «25 числа месяца» не подтверждается; (в) `CURRENCY_MARKS` → `CHOICE_MARKS` (две валюты и два вида дней: `рабоч\w*`, `календарн\w*`); причина отсутствия метки по имени поля: `currency` — прежняя «в цитате нет признака валюты», `payment_day_kind` — «в цитате нет слова о виде дней»; вариант не из списка — «значение не из вариантов»; (г) `find_in_quote(..., field=None)` — необязательный `field`; значение `0` для процента подтверждают `ZERO_MARKS[field]` (`advance_share`: «аванс … не предусмотрен/не выплачивается/не производится/отсутствует» в пределах одного предложения и «без аванса/авансирования»; `retention_share`: то же для удержания); без `field` — прежнее поведение (`NO_VAT`), «НДС не облагается» не подтверждает аванс `0`, `0` без фразы отклоняется; проценты «30%», «30 %», «тридцать процентов», «30 (тридцать) процентов» → `30`. Прежние тесты `currency` и `vat_rate` зелёные без правок. Зависит от T003, T005 — *решение главной сессии по (а): запасной путь через пропись — только если за прописью идёт слово о днях (`рабоч…|календарн…|дн…|сут…`), как в примере R-3 «семи рабочих дней»; голое «семь» по-прежнему не приводится (прежний `test_number_errors` без правок). Причина отсутствия метки у `payment_day_kind` — `NO_DAY_KIND_MARK` в `verify.py`. Ревью: одна LOW-находка оставлена — в `ZERO_MARKS` (`values.py`) точка в «п. 3.2»/«ст. 5» обрывает предложение, ноль тогда не подтверждается и поле уходит на проверку (ошибка в безопасную сторону). `scripts/check.sh tests/unit/test_values_number.py tests/unit/test_values_kinds.py` зелёный (196); `tests/unit` — 4118 прошли, красный только известный `test_checks_rules.py::test_kind_valid_not_applied_without_a_value` (T013)*

**Checkpoint**: набор полей, миграция и приведение готовы.

- [ ] T007 [opus] Список групп: тесты `tests/unit/test_extraction_groups.py`, код `src/docreader/extraction_groups.py` (R-1): `ExtractionGroup(key, title, fields, prompt, section_title)` — данные без разбора ответа; `GROUPS = (VAT, PAYMENT)`; `VAT`: ключ `vat`, title «НДС и валюта», `VAT_FIELDS`, `extraction_vat_prompt` (`16.1`); `PAYMENT`: `payment`, «Оплата», `PAYMENT_FIELDS`, `extraction_payment_prompt` (`17.1`); имена полей групп не пересекаются и входят в `EXTRACTED_NAMES`. Модуль подсказки оплаты создаётся в T008, поэтому T008 выполняется раньше этой задачи (он зависит только от T003). Зависит от T003, T008 — **не выполнено (implement 2026-12-14): прогон ограничен Phase 2, а T008 (модуль подсказки `17.1`) — в Phase 3; выполнить после T008**

---

## Phase 3: User Story 1 — Извлечь четыре поля оплаты (P1) 🎯 MVP

**Goal**: `payment_days`, `payment_day_kind`, `advance_share`, `retention_share` извлекаются отдельным запросом с цитатой и пунктом; значения приводятся.

**Independent Test**: на синтетическом договоре с разделом «Порядок оплаты» и `ScriptedModel` четыре поля — `found` с цитатой и пунктом; «7 рабочих дней»/«семи (7) рабочих дней» → `7`/`рабочих`; «30%»/«тридцать процентов» → `30`; нет сведений → `not_found`.

- [X] T008 [US1] [sonnet] Подсказка группы `src/docreader/extraction_payment_prompt.py`, тесты `tests/unit/test_extraction_payment_prompt.py` (R-2): `PROMPT_VERSION = "17.1"`, `PaymentFieldAnswer(FieldAnswer)` с `conflict: bool = False`, `PaymentAnswer` с четырьмя ключами, `build_messages`, `prompt_sha256`; правила в тексте подсказки: основная схема — первая или безусловная, особые начинаются «в случае», «если»; срок — по основной оплате выполненных работ, не по авансу; `payment_days` — только число дней, срок датой или числом месяца → `found=false`; `payment_day_kind` — строго `рабочих`/`календарных`, только если слово есть в тексте; доли — как написаны; «аванс не предусмотрен» → `found=true`, `0`, цитата с фразой; «с учётом выплаченного аванса» без пункта об авансе → `found=false`; аванс суммой → `found=false`; удержание только в особой схеме — значение оттуда с цитатой, где видно условие; несколько разных значений (в том числе части аванса) → `found=true`, `conflict=true`, значение и цитата первого. Тесты: версия, ключи схемы, наличие каждого правила в тексте, хеш стабилен, `extraction_vat_prompt.py` не изменён (его тесты зелёные). Зависит от T003 — *тесты Sonnet, код Haiku; ревью (python) нашло две MEDIUM: запрет особых схем противоречил правилу удержания (теперь только `payment_days`, `payment_day_kind`, `advance_share`, удержание — исключение) и правило `conflict` не отделяло особые схемы (по R-6 флаг для всех четырёх полей, значения особых схем с основной не конфликтуют); плюс LOW: `clause` в правиле аванса 0, проверки правил на одной строке, причина `noqa: DR201` (дубль формы `ExtractionAnswer`). Исправлено (Sonnet — по правилу «Haiku не прошёл ревью»), повторное ревью — находок нет. `scripts/check.sh tests/unit/test_extraction_payment_prompt.py tests/unit/test_extraction_vat_prompt.py` зелёный (65)*
- [X] T009 [P] [US1] [sonnet] Раздел первого запроса: тесты `tests/unit/test_extraction_group_section.py`, код в `src/docreader/extraction.py` — `group_section(heads, shown_end, pattern)` (заголовок раздела `kind='section'` по `(?<![а-яё])(?:оплат|платеж|расч[её]т)`, минимум 50 знаков как `MIN_PRICE_SECTION_CHARS`); `price_section` остаётся обёрткой для `vat` с прежним поведением (её тесты `tests/unit/test_extraction_vat_section.py` не меняются). Нет раздела — раздел не выбран (повтор по всему тексту — T010). Зависит от T007 — *выполнено до T007 (implement 2026-12-14): шаблон приходит аргументом, `extraction_groups` не нужен; тесты передают шаблон оплаты локальной константой, в коде шаблон оплаты появится в `PAYMENT.section_title` (T007). Ревью (python): две LOW оставлены — тест обёртки сравнивает `price_section` с `group_section(_PRICE_TITLE)` (прежнее поведение держат неизменённые тесты `test_extraction_vat_section.py`); имя `MIN_PRICE_SECTION_CHARS` и комментарий у него ценовые, имя закреплено задачей. `scripts/check.sh tests/unit/test_extraction_group_section.py tests/unit/test_extraction_vat_section.py` (вместе с тестами T008) зелёный*
- [ ] T010 [US1] [opus] Запрос группы по списку: тесты `tests/unit/test_extraction_group_ask.py` и `tests/integration/test_extract_payment_group.py`, код в `src/docreader/extraction.py`: `_ask_group(group, …)` вместо `vat`-версии; один запрос по разделу группы; если раздела нет или первый запрос не нашёл ни одного поля группы — один повтор по всему тексту (`MAX_GROUP_REQUESTS = 2`); порядок запросов на документ: прототип, «НДС и валюта», «Оплата»; каждое найденное поле проходит `verify.check_field` (цитата в тексте, `values.normalize`, `values.find_in_quote` с именем поля); `payment_day_kind` без слова о виде дней — `rejected`/«в цитате нет слова о виде дней»; срок «25 числа» из ответа модели — `rejected` («значение не подтверждено цитатой»); вид не из списка — «значение не из вариантов»; результат группы не меняет результаты прототипа и другой группы. Прежние тесты группы «НДС и валюта» (`tests/integration/test_extract_vat_group.py` и др.) зелёные без правок. Зависит от T006, T007, T008, T009 — **не выполнено (implement 2026-12-14, прогон Phase 3): нужен `GROUPS` из T007 (Phase 2, вне границ этого прогона; T007 теперь можно делать — T008 готов); кроме того, интеграционные тесты требуют `DOCREADER_TEST_DATABASE_URL=…`, а команда с этой переменной отклонена правами сессии (см. T004)**
- [ ] T011 [US1] [opus] Запись групп и состояние стадии: тесты `tests/unit/test_extraction_state.py` (состояние) и `tests/integration/test_extract_store_groups.py`, код в `src/docreader/extraction.py` (R-1, data-model «Состояние», «Допустимые наборы»): `store_groups(conn, doc, results, group_states, …)` принимает прототип целиком (6) и/или любую группу целиком (по результату на поле), сочетания 6, 3, 4, 6+3, 6+4, 3+4, 6+3+4; иначе `ValueError` до записи; замена строк группы `DELETE … field = ANY(names)` + `INSERT` в одной транзакции документа с блокировкой строки стадии `stages.lock`; состояние — худшее из частей (`failed` > `needs_review` > `done`), причины через «; » с префиксом `«<title>: »`; запись одной группы снимает из сохранённой причины только части этой группы; `failed` прототипа не сбрасывается успехом группы; «не найдено» у полей оплаты состояние не ухудшает (FR-007). Замена `GROUP_REASON`/`_group_part`/`_without_group_part`/`store_group` — старые имена не оставлять копией (DR201); тесты фичи 16 на состояние и запись зелёные без правок ожиданий. Ревью: python + database. Зависит от T010 — **не выполнено (implement 2026-12-14): ждёт T010; интеграционные тесты с базой в этой сессии не запускаются (права)**
- [ ] T012 [US1] [sonnet] Вывод `extract`: тесты `tests/unit/test_render_extraction_payment.py` (новый файл; `tests/unit/test_render_extraction.py` фичи 16 не править), `tests/integration/test_extract_output_payment.py`, код `src/docreader/render.py` и `src/docreader/extraction.py` (`ExtractRun`, настройки запуска): заголовок «подсказка 05.1, подсказка НДС 16.1, подсказка оплаты 17.1» (прежний фрагмент не меняется), `--json` — ключи `prompt_version`, `vat_prompt_version` (как раньше) и `payment_prompt_version` (`17.1`); `ExtractRun.group_prompt_versions` по ключам групп, при этом `ExtractRun(vat_prompt_version=…)` продолжает работать (так его строит `test_render_extraction.py`); настройки запуска пишут версию и хеш подсказки `<key>_prompt_sha256`; счётчики `found/not_found/rejected` и имена полей — по полям, затронутым запуском. Зависит от T011 — **не выполнено (implement 2026-12-14): ждёт T011; интеграционные тесты с базой в этой сессии не запускаются (права)**

**Checkpoint**: US1 — четыре поля извлекаются и записываются; прежние поля не тронуты.

---

## Phase 4: User Story 2 — Проверить пределы (P1)

**Goal**: доли вне 0–100 и срок ≤ 0 помечаются; отсутствие поля — «не применяется».

**Independent Test**: проверки на подготовленных значениях, без модели.

- [ ] T013 [US2] [opus] Правило `value_in_range`: тесты `tests/unit/test_checks_range.py` и `tests/integration/test_check_payment.py`, код `src/docreader/checks.py` (R-8): над `advance_share`, `retention_share` (0–100 включительно) и `payment_days` (> 0); значение в пределах — `passed`; вне — `violated` с кодом `out_of_range`, причина «вне допустимых пределов» в `REASON_LABELS`; нет значения — `not_applied` с `no_value`; `kind_valid` применяется к четырём полям сам (по `EXTRACTED_NAMES`); `vat_rate` в правило не входит, его `vat_rate_listed` и результат не меняются; `_REQUIRED` не меняется (все четыре необязательные); `CHECKS_VERSION = "17.1"` — документы, проверенные до фичи, пересчитываются; статус поля: просмотр при нарушении или `rejected`, «не найдено» просмотра не требует. Прежние тесты проверок зелёные без правок, кроме одного: литерал версии правил `checks_version == "16.1"` меняется на `"17.1"` (найти `grep -rn '"16.1"' tests`: в том числе `tests/integration/test_check_vat.py`, `test_check_cli.py`, `test_check_report.py`, `test_check_queue_cli.py`, `test_ask_table_cli.py`); `vat_prompt_version == "16.1"` не трогать; другие ожидания не менять; список изменённых строк записать в строку задачи. Зависит от T003, T004
- [ ] T014 [P] [US2] [haiku] `check summary` и очередь: тесты `tests/integration/test_check_summary_payment.py`, код (если нужен) в `src/docreader/checks.py`/`check_queue.py`/`decisions.py`: счётчики статусов по тринадцати полям; очередь и решения аналитика (`decisions.py`, `check load`, `check undo`) принимают имена четырёх полей. Если после T003–T004 всё работает без правок кода — оставить только тесты. Зависит от T004, T013

**Checkpoint**: US1 + US2 — MVP (извлечение и пределы).

---

## Phase 5: User Story 3 — Две схемы и ловушки (P2)

**Goal**: основная схема, «аванс без пункта», `0`, удержание в особой схеме, части аванса, срок датой.

**Independent Test**: синтетические договоры сценария 3 и особых случаев со `ScriptedModel`.

- [ ] T015 [US3] [opus] Противоречие: тесты `tests/unit/test_verify_conflict.py`, код `src/docreader/verify.py` (R-6): `check_conflict(result, answer_conflict)` — найденное поле с флагом `conflict` становится `rejected` с причиной «противоречие: в тексте несколько разных значений», `proposed_value` и цитата сохраняются; сумма частей не вычисляется; без флага результат не меняется; существующий механизм противоречия по ставкам НДС работает как раньше; `_ask_group` передаёт флаг ответа (правка `src/docreader/extraction.py` — только передача). Зависит от T010
- [ ] T016 [P] [US3] [haiku] Синтетические договоры в `tests/synthetic/` (генератор случаев, с файлом истины; ни одной строки из реальных договоров): срок цифрами, прописью («семи (7)», «7 (семи)»), рабочие и календарные дни; две схемы (основная и особая «в случае исключения из реестра МСП»); «с учётом выплаченного авансового платежа» без пункта об авансе; «аванс не предусмотрен»; аванс суммой; удержание только в особой схеме; аванс частями («20% после подписания, ещё 10% после поставки материалов»); срок «не позднее 25 числа месяца, следующего за отчётным»; срок без вида дней; оплата этапами с разными сроками; срок от даты получения счёта; удержание, записанное дважды с разными значениями; тесты генератора в `tests/unit/` по образцу существующих
- [ ] T017 [US3] [sonnet] Сценарные тесты `tests/integration/test_extract_payment_scenarios.py` на договорах из T016 и `ScriptedModel` (таблица quickstart Б): 1.1–1.4, 3.1 (срок и вид — из основной схемы), 3.2 (`not_found`, не `0`), 3.3 (`0` с цитатой «не предусмотрен»), 3.4 (удержание из особой схемы, цитата с условием), 3.5 (`rejected`/«противоречие», сумма не вычислена), 3.6 (`not_found` для срока и вида; ответ модели `25` отклоняется), особые случаи (срок без вида дней — `payment_days` найден, вид `not_found`; аванс суммой — `not_found`; вид не из списка — «значение не из вариантов»; оплата этапами — срок основной оплаты выполненных работ, не аванса; срок от счёта или от даты получения документов — тот же срок, событие отсчёта в цитате; удержание с двумя разными значениями — `rejected`/«противоречие»; «не найдено» у любого поля договор на просмотр не отправляет). Если тест падает из-за кода — вернуть в T006/T010/T015, не подгонять тест. Зависит от T011, T013, T015, T016

**Checkpoint**: US3 — ловушки закрыты автотестами (SC-002).

---

## Phase 6: User Story 4 — Дозаполнение и показ (P2)

**Goal**: у договоров с готовым прототипом и «НДС и валютой» извлекаются только поля оплаты; показ группой «Оплата».

**Independent Test**: база с прототипом и группой НДС, запуск `extract` — запрос только «Оплата», прежние строки и решения не меняются; `fields`, экран, выгрузка показывают группу между «Ценой» и «Сроками».

- [ ] T018 [US4] [opus] Дозаполнение по группам: тесты `tests/integration/test_extract_backfill_groups.py` и `tests/unit/test_stages_also_due_ids.py`, код `src/docreader/extraction.py`, `src/docreader/stages.py`, `src/docreader/pipeline.py` (R-1, data-model «Дозаполнение»): `backfill_due` возвращает `{doc_id: [группы без строк]}` одним параметризованным запросом на группу (`field = ANY(%s)`, имена из `group.fields`, не копия в SQL); группа ждёт, если прототипные строки есть и не `failed` (контрольное `contract_number`), стадия `extraction` не `pending` и у группы нет строк с `result <> 'failed'`; ждущие группы запускаются вместе, прототип не трогается; значения, цитаты, проверки и решения аналитика по прототипу и по уже извлечённым группам не меняются (FR-004, сц. 4.1); `select_parsed_documents(also_due_ids=…)` — необязательное множество id, `also_due` остаётся для `indexing`, логика объединения с `pending`/`failed` и `only` прежняя; `pipeline.backfill_due` — договор с недостающей группой — работа стадии извлечения (охват `process`; на этом сервере код 2). Старый `_GROUP_MISSING` (SQL по трём именам) удалить. Тесты `tests/integration/test_extract_backfill.py` (фича 16) зелёные без правок ожиданий. Ревью: python + database. Зависит от T011
- [ ] T019 [US4] [sonnet] Показ: тесты `tests/integration/test_fieldview_payment.py`, `tests/integration/test_docview_payment.py`, `tests/unit/test_fieldview_groups.py`, код `src/docreader/fieldview.py`, `src/docreader/docview.py`: группа «Оплата» после «Цены», до «Сроков» в `fields`, на экране «Документы и поля» и в выгрузке; поле любой группы без строки (до дозаполнения) пропускается без ошибки «поля неполные» — проверка по `fields.GROUP_NAMES`, а не по `VAT_NAMES`; значение, цитата, пункт, статус, решение — как у прототипа; тесты `tests/integration/test_fieldview_vat.py` зелёные без правок. Зависит от T003, T011
- [ ] T020 [P] [US4] [sonnet] Обход набора полей: `src/docreader/rules.py`, `evaluation.py`, `review.py`, `checks_eval.py`, `review_page`/`blind` — пройти по набору (R-8 фичи 16, тот же обход, `grep` по `VAT_FIELDS`, `VAT_NAMES`, `PROTOTYPE_FIELDS`): модули, которые работают по извлекаемым полям (`evaluation`, `checks_eval`, `fieldview`, `docview`), берут `EXTRACTED_*`; `rules.py`, `review.py`, `review_page`, `blind`, `table_query`, `table_answer` остаются на прототипе (страница проверки эталона и слепая проверка — шесть полей). `fieldview.py` и `docview.py` правит T019, здесь они только в перечне теста. Тесты `tests/unit/test_field_sets_by_module.py` — перечень «модуль → набор» (по образцу теста фичи 16). `eval fields` сравнивает четыре поля с эталоном, когда они там есть; без них — пропуск без ошибки. Зависит от T003
- [ ] T021 [US4] [haiku] Регрессия вывода без моделей на синтетике: `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres uv run python scripts/compare_outputs.py --compare /tmp/compare-before-023.json`; различия допустимы только в версии `17.1` и новых полях (по contracts/cli.md); любое другое различие — вернуть задаче-источнику; результат (число различий и их тип) записать в строку задачи. Зависит от T001, T018, T019, T020

**Checkpoint**: US4 — дозаполнение и показ работают; прежнее поведение подтверждено.

---

## Phase 7: Polish & cross-cutting

- [ ] T022 [haiku] Документы: `docs/field-catalog.md` (раздел «Оплата»: отметить четыре поля как извлекаемые фичей 17, вид `number` для срока), `docs/tech-context.md` (список групп `GROUPS`, подсказка `17.1`, правило `value_in_range`, миграция 0012, `CHECKS_VERSION = "17.1"`), `CLAUDE.md` (команды `extract`, `fields`, `check`, `process`: девять → тринадцать полей, группа «Оплата», `payment_prompt_version`; `check summary` по тринадцати полям). Правки документов не проходят ревью. Зависит от T021
- [ ] T023 [P] [haiku] Проверка скриптов, считающих поля: `grep` по `scripts/` (`demo_review.py`, `quickstart_*.py`, `make_table_questions.py`) на жёсткие списки девяти или шести полей; поправить те, что должны брать `EXTRACTED_NAMES`, остальные оставить; тесты скриптов зелёные. Зависит от T003
- [ ] T024 [opus] Проверка кода проекта: `uv run python scripts/codecheck.py --duplicates` — DR201 не находит копий механизма группы (вторая копия `_ask_group`, `store_group*`, SQL дозаполнения); `--exceptions` — новых исключений без кода и причины нет; если находит — свести к `GROUPS`. FR-006: `[tool.codecheck.network_modules]` в `pyproject.toml` не изменён, DR101–DR107 зелёные (новые модули сеть не открывают, запрос идёт через прежний `llm.py`). Зависит от T018
- [ ] T025 [opus] Мини-аудит покрытия: каждое требование FR-001…FR-009 и SC-001, SC-002, SC-004 имеет тест из T003–T020 (FR-006 — проверку `codecheck` из T024) (таблица «требование → тест» в конец `specs/023-payment-terms-fields/quickstart.md`); недостающий тест — новая задача. Зависит от T021
- [ ] T026 [opus] `scripts/check.sh` зелёный: полный прогон (тесты, `ruff`, `mypy`, `codecheck`) — один раз в конце фичи; результат (число тестов, время) записать в строку задачи. На сервере DevSpecAI конвейер запускает его после implement. Зависит от T001–T025

## Для аналитика (не выполняется конвейером)

- [ ] T027 [analyst] Запись ответов модели для группы на ноутбуке: `python -m tests.synthetic.record_extraction` (только синтетика; существующие записи не править). Зависит от T026
- [ ] T028 [analyst] Замер SC-003 до слияния (принцип V): разметить четыре поля в эталоне (`eval template --documents …`, только эти столбцы), `eval load`, `uv run --env-file .env docreader extract` на рабочем наборе (дозаполняются только поля оплаты), `eval fields --label "подсказка 17.1"`; цель — «верно» не менее 90% по четырём полям. Если владелец решит слить до замера, отступление записывается в «Отслеживание сложности» плана (как в фиче 16). Зависит от T027

---

## Dependencies & execution order

- Phase 1 → Phase 2 → истории. T003 блокирует почти всё; T004 (миграция) нужна интеграционным тестам с базой (T010 и далее); T005 → T006; T008 → T007 → T009, T010 (T008 стоит в Phase 3 по истории, но выполняется до T007: список групп ссылается на модуль подсказки).
- US1 (T008–T012) → MVP. US2 (T013–T014) зависит только от Phase 2 и может идти параллельно с US1 после T003/T004. US3 (T015–T017) зависит от T010. US4 (T018–T021) зависит от T011; T020 — от T003.
- Критический путь: T003 → T008 → T007 → T010 → T011 → T018 → T021 → T026.

## Parallel opportunities

- После T003: T005, T008, T020, T023 (разные файлы); T013 — после T003 и T004.
- После T007: T009; T016 (синтетика) — в любой момент после T003.
- US2 (T013–T014) параллельно с US1; T014 и T020 — параллельно с T018.

## Implementation strategy

- **MVP**: Phase 1–4 (T001–T014): поля, миграция, список групп, извлечение, запись, пределы.
- Затем US3 (ловушки, автотесты SC-002), затем US4 (дозаполнение, показ, регрессия).
- Группа «НДС и валюта» — только регрессия: её тесты ожиданий не меняют; любое расхождение — ошибка новой задачи.
- Замер на эталоне (T028) — до слияния; без него фича не считается законченной.
