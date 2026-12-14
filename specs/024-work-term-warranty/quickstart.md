# Руководство по проверке: сроки, гарантия, обеспечение

Команды из корня репозитория. Сервер разработки — без реальной модели (`DOCREADER_FORBID_MODELS=1`);
записи ответов модели и замер на эталоне — на ноутбуке аналитика.

## А. Автотесты (сервер разработки)

Предусловие: `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres` (роль с `CREATEDB`).

1. Задачные тесты: `scripts/check.sh <файлы тестов задачи> 2>&1 | tail -n 60` — тесты, `ruff`,
   `mypy`, `codecheck` (DR201: второй копии механизма группы быть не должно).
2. Третья группа — только данные: `git diff origin/develop -- src/docreader/extraction.py` содержит только
   обобщение из research R-1/R-2 (флаг противоречия по общему классу, `group_sections`) и
   комментарии; частных веток для `terms` нет.
3. Регрессия групп «НДС и валюта» и «Оплата» (FR-004, SC-004): тесты фич 16 и 17 (`*_vat_*`,
   `*_payment_*`, `test_extraction_group_section.py`, `test_extraction_groups.py`) проходят без
   изменения ожиданий; допустимы только число полей/правил и литерал версии правил `"18.1"`. Тесты
   хешей подсказок `16.1` и `17.1` не меняются и зелёные.
4. Миграция: `tests/integration/test_migration_0013.py` — список имён в `CHECK` четырёх таблиц равен
   `fields.EXTRACTED_NAMES`, данные не изменены.
5. Весь набор — один раз в конце фичи: `scripts/check.sh` (последняя задача).

Поведение прежних команд на синтетике: `scripts/compare_outputs.py --snapshot` до и `--compare`
после — различия только в версии правил `18.1`, новых полях и строке подсказки `18.1`, как описано в
[contracts/cli.md](contracts/cli.md).

## Б. Сценарии на синтетических договорах (сервер, заглушки модели)

Генератор `tests/synthetic/make_terms.py` (договоры и файл истины); проверки в `tests/unit` и
`tests/integration`:

| Сц. | Случай | Ожидание |
|---|---|---|
| 1.1 | разделы «Сроки выполнения Работ», «Гарантии», «Обеспечение исполнения» | три поля `found`, цитата и пункт; первый запрос получил все три раздела в порядке текста |
| 1.2 | «60 месяцев», «60 (шестьдесят) месяцев», «шестьдесят месяцев», «5 (пять) лет»; «2,5 года», «2 года и 6 месяцев» | `60`; `30` |
| 1.3 | «по 31 декабря 2025 г.», «до 31.12.2025», «не позднее 31 декабря 2025 года» | `2025-12-31` |
| 1.4 | сведений нет | `not_found`, стадия `done` |
| 2.1–2.3 | работы позже / не позже окончания договора; нет одной из дат | `violated` («срок работ позже окончания договора») / `passed` / `not_applied` |
| 2.4–2.5 | гарантия 0 или меньше, обеспечение 0 или меньше; большие значения | `violated` (`out_of_range` у гарантии, `not_positive` у обеспечения); `passed` |
| 2.6 | поле «не найдено» | просмотра не требует |
| 3.1 | гарантия на работы 60, на оборудование 36 | `60`; ответ `36` с цитатой об оборудовании не подтверждается для `60` |
| 3.2 | обеспечение рядом с гарантийным обеспечением и штрафами | сумма обеспечения исполнения |
| 3.3 | действие договора по 25.03.2026, работы по 31.12.2025 | `2025-12-31` |
| 4.1 | база с прототипом, «НДС и валютой», «Оплатой» | только запрос «Сроки и гарантия»; прежние строки и решения не меняются |
| 4.2 | показ | новые поля после «Оплаты» в `fields`, выгрузке, на экране |

Особые случаи: срок по графику, срок от события, месяц/квартал/год без дня, пустые «__», несколько
этапов, гарантия от события, «730 дней», несколько сроков гарантии и несколько сумм обеспечения
(«противоречие»), процент с суммой и без, «не предусмотрено», пропись суммы обеспечения, срок
только в предмете (граница метода, research R-2).

## В. Демонстрация на сервере (throwaway-данные)

Только с временным каталогом данных и базой `docreader_demo`:

1. `uv run --env-file .env docreader extract --all` на демонстрационном наборе
   (`scripts/demo_review.py`) — код 2: модель здесь не запускается.
2. `uv run --env-file .env docreader fields D-0001` и `ui`: у договоров без строк группы поля
   пропущены без ошибки.

## Г. Ноутбук (`[analyst]`)

Конвейер этого не делает и результатов не видит.

1. Записи ответов модели для группы: `python -m tests.synthetic.record_extraction` (только синтетика).
2. `uv run --env-file .env docreader extract` на рабочем наборе: дозаполняются только три поля;
   вывод (числа, имена полей, причины) можно прислать.
3. Разметка трёх полей в эталоне, `eval load`, `eval fields --label "подсказка 18.1"` и запись в
   таблицу результатов. Цель SC-003: «верно» не менее 90%.

Снимок «до» (T001): `/tmp/compare-before-024.json`, 161 команда, коммит `bc242bd` (до первой правки `src/`).

## Д. Изменённые тесты прошлых фич (T027)

Список собран из строк T003–T020 `tasks.md` и сверен с `git diff origin/develop --stat -- tests/`:
29 файлов прошлых фич изменены (новые файлы фичи 024 в список не входят). У каждого файла причина
записана в строке задачи; файлов без причины нет. Правила: (а) — только числа и счётчики полей;
(б) — литерал версии правил `"17.1"` → `"18.1"`; (в) — имена полей и ключи по решению Q6
(`clarifications.md`, 2026-12-15).

- `tests/fakes/llm.py` — T010: запрос «Сроки и гарантия» у `ScriptedModel` и ответ `RecordedModel`; прежние ответы не менялись.
- `tests/integration/extraction_fixtures.py` — T015 (ревью): общие помощники сценариев, добавление.
- `tests/integration/test_ask_table_cli.py` — T012 (б): стр. 182.
- `tests/integration/test_check_catch.py` — T012 (в): стр. 64.
- `tests/integration/test_check_cli.py` — T012: (б) 74, 169; (а) 76, 83, 105; (в) 68–69.
- `tests/integration/test_check_payment.py` — T012: (б) 169, 172; (в) 105–109.
- `tests/integration/test_check_queue_cli.py` — T012: (б) 69, 89; (а) 45, 63.
- `tests/integration/test_check_report.py` — T012 (б): 66, 75.
- `tests/integration/test_check_summary_payment.py` — T012: (а) 46, 50; (в) 47–49.
- `tests/integration/test_check_vat.py` — T012: (б) 236, 339; (в) 141–142, 254–257.
- `tests/integration/test_demo_review.py` — T018/T020 (а): `9 * 13` → `9 * 16`.
- `tests/integration/test_docview_payment.py` — T018 (а): 13 → 16, 9 → 12.
- `tests/integration/test_extract.py` — T010: (а) 106, 111, 415, 423, 425; (в) импорт `TERMS_FIELDS`, `TERMS_NAMES`, 107, 417.
- `tests/integration/test_extract_backfill_groups.py` — T017 (в): стр. 104, `TERMS` в `_drop` и импорт; ожидание не менялось.
- `tests/integration/test_extract_payment_group.py` — T010 (в): стр. 60, 79, 106, `terms` в `kinds` (повтор при «не найдено»).
- `tests/integration/test_extract_vat_group.py` — T010 (а): стр. 245, 13 → 16.
- `tests/integration/test_fieldview_payment.py` — T018 (а): 13 → 16, 10 → 13, срез `names[-5:]` → `names[-8:-3]`.
- `tests/integration/test_fieldview_vat.py` — T018 (а): 13 → 16.
- `tests/integration/test_migration_0008.py` — T004: `test_field_is_one_of_the_six`, +3 имени (`terms`), как в фиче 17.
- `tests/integration/test_migration_0012.py` — T004 (а): стр. 36, 13 → 16.
- `tests/unit/test_checks_range.py` — T012: (б) 151; (в) 66, 73, 107, 188 (стр. 188 — три поля вычтены из ожидаемого набора; вне правила (в), записано в T012).
- `tests/unit/test_checks_rules.py` — T012: (б) 316; (а) 161; (в) 204.
- `tests/unit/test_demo_review_values.py` — T020: новый тест `test_demo_values_pass_the_terms_rules`.
- `tests/unit/test_extraction_group_section.py` — T007: добавлены тесты, прежние не менялись.
- `tests/unit/test_extraction_groups.py` — T009: `test_groups_order_is_vat_payment_then_terms` (ожидание три группы); ожидания `VAT`, `PAYMENT` не менялись.
- `tests/unit/test_extraction_vat_section.py` — T009 (в): стр. 99 импорт `TERMS_FIELDS`, стр. 115 третий элемент списка имён дозаполнения.
- `tests/unit/test_field_sets_by_module.py` — T019: случаи для `TERMS_FIELDS` (добавлены).
- `tests/unit/test_fields.py` — T003: `test_0012_checks_hold_the_extracted_names` закреплён на 13 именах фичи 17; `test_extracted_fields_are_the_prototype_then_the_groups` (+`TERMS_FIELDS`, 16); `test_display_order_follows_the_catalog` (+3 имени); `test_group_names_are_the_vat_payment_and_terms_fields`.
- `tests/unit/test_stage_run.py` — T011 и Q6: ключ `terms_prompt_version` в списке ключей (стр. 48).

## Е. Требование → тест (T023)

Каждый тест найден в репозитории (поиск по имени). FR-006 проверяется задачей T022 (`codecheck`:
DR101–DR107, `[tool.codecheck]` в `pyproject.toml` не изменён, импорты новых модулей), а не pytest-тестом.
SC-003 — замер аналитика на эталоне (раздел Г, пункт 3), в таблицу не входит.

| Требование | Тест (файл::имя) |
|---|---|
| FR-001 извлечение трёх полей с цитатой и пунктом | `tests/integration/test_extract_terms_group.py::test_found_fields_carry_value_quote_and_clause`; `tests/integration/test_extract_terms_scenarios.py::test_1_1_three_fields_found_with_quote_and_clause` |
| FR-002 дата ГГГГ-ММ-ДД только с днём, месяцем и годом; гарантия в целых месяцах | `tests/unit/test_values_months.py::test_work_end_date_normalizes`; `tests/unit/test_values_months.py::test_work_end_date_without_day_not_normalized`; `tests/unit/test_values_months.py::test_months_normalize`; `tests/unit/test_values_months.py::test_months_not_normalized` (дни, недели, дробные годы); `tests/unit/test_verify_terms.py::test_years_of_warranty_become_months`; `tests/unit/test_verify_terms.py::test_fractional_years_without_whole_months_rejected`; `tests/unit/test_values_months.py::test_security_amount_normalizes` (сумма — как у цены) |
| FR-003 правило «работы позже договора»; пределы гарантии и обеспечения > 0; «не применяется» | `tests/unit/test_checks_terms.py::test_work_end_after_contract_end_is_violated`; `tests/unit/test_checks_terms.py::test_warranty_zero_or_less_is_out_of_range`; `tests/unit/test_checks_terms.py::test_security_zero_or_less_is_not_positive`; `tests/unit/test_checks_terms.py::test_a_missing_date_is_not_applied`; `tests/integration/test_check_terms.py::test_work_after_contract_end_goes_to_review`; `tests/integration/test_check_terms.py::test_zero_warranty_or_security_goes_to_review` |
| FR-004 прежние поля, значения, цитаты, проверки, решения и ответы модели не меняются | `tests/integration/test_extract_backfill_terms.py::test_extract_asks_only_the_terms_request` (снимок до и после); `tests/unit/test_extraction_conflict_answer.py::test_prompt_hashes_do_not_change`; `tests/unit/test_extraction_terms_prompt.py::test_earlier_prompt_versions_are_unchanged` |
| FR-005 поля в `fields`, выгрузке и на экране; группа «Сроки и гарантия»; извлечение только недостающих | `tests/integration/test_fieldview_terms.py::test_fields_command_prints_sixteen_rows_in_order`; `tests/integration/test_fieldview_terms.py::test_fields_json_lists_the_terms_fields_after_payment`; `tests/integration/test_docview_terms.py::test_terms_fields_stand_under_catalog_sections_after_payment`; `tests/integration/test_extract_backfill_terms.py::test_extract_asks_only_the_terms_request` |
| FR-007 вычисляемые значения и день вне записи срока не записываются | `tests/integration/test_extract_terms_scenarios.py::test_percent_only_and_not_provided_are_not_found`; `tests/integration/test_extract_terms_scenarios.py::test_a_term_only_in_the_subject_is_not_found_and_not_asked_again`; `tests/unit/test_values_months.py::test_work_end_date_not_in_quote_without_day`; `tests/unit/test_verify_terms.py::test_work_end_date_without_day_rejected` |
| FR-008 три поля необязательные; «не найдено» не требует просмотра | `tests/unit/test_checks_terms.py::test_no_terms_field_is_required`; `tests/unit/test_checks_terms.py::test_not_found_needs_no_review`; `tests/integration/test_check_terms_scenarios.py::test_not_found_terms_do_not_go_to_review`; `tests/integration/test_extract_terms_group.py::test_not_found_writes_three_rows_and_keeps_the_state_done` |
| FR-009 несколько разных сроков гарантии или сумм дают «противоречие» | `tests/integration/test_extract_terms_scenarios.py::test_several_warranty_terms_are_a_contradiction_with_the_first_proposed`; `tests/integration/test_extract_terms_scenarios.py::test_several_security_sums_are_a_contradiction_without_a_sum` |
| SC-001 каждое найденное значение имеет цитату из текста | `tests/integration/test_extract_terms_scenarios.py::test_every_found_value_has_a_quote_of_the_text`; `tests/unit/test_verify_terms.py::test_work_end_date_not_in_quote_rejected`; `tests/integration/test_extract_terms_group.py::test_a_number_not_in_the_quote_is_rejected_and_is_the_groups_part_of_the_reason` |
| SC-002 сценарии 1–3, решения аналитика и особые случаи | `tests/integration/test_extract_terms_scenarios.py::test_the_scenario_variants_exist_in_the_generator`; `tests/integration/test_check_terms_scenarios.py::test_works_after_the_contract_end_go_to_review`; `tests/integration/test_check_summary_terms.py::test_a_decision_on_each_terms_field_is_taken`; `tests/integration/test_check_summary_terms.py::test_rejected_terms_field_takes_a_correction` |
| SC-004 прежние поля на тех же договорах дают прежние значения | `tests/integration/test_extract_backfill_terms.py::test_extract_asks_only_the_terms_request` (снимок); `tests/unit/test_extraction_conflict_answer.py::test_prompt_hashes_do_not_change`; регрессия вывода без моделей — задача T021 (`scripts/compare_outputs.py --compare`, не pytest) |
