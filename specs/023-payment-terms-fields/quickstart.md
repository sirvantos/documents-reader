# Руководство по проверке: поля оплаты

Команды из корня репозитория. Сервер разработки — без реальной модели (`DOCREADER_FORBID_MODELS=1`); замер на эталоне — на ноутбуке аналитика.

## А. Автотесты (сервер разработки)

Предусловие: `DOCREADER_TEST_DATABASE_URL=postgresql:///postgres` (роль с `CREATEDB`).

1. Задачные тесты: `scripts/check.sh <файлы тестов задачи> 2>&1 | tail -n 60` — тесты, `ruff`, `mypy`, `codecheck` (в том числе DR201 «дубликаты»: вторая копия механизма группы не проходит).
2. Регрессия группы «НДС и валюта» без изменения ожиданий (FR-004, SC-004): `uv run pytest tests/unit/test_extraction_vat_prompt.py tests/unit/test_extraction_vat_section.py tests/integration/test_extract_vat_group.py tests/integration/test_extract_backfill.py tests/integration/test_check_vat.py tests/integration/test_fieldview_vat.py`. Единственная допустимая правка в них — литерал версии правил `"16.1"` → `"17.1"` в `test_check_vat.py` (T013).
3. Миграция: `tests/integration/test_migration_0012.py` — список имён в `CHECK` четырёх таблиц равен `fields.EXTRACTED_NAMES`, данные не изменены.
4. Весь набор — один раз в конце фичи: `scripts/check.sh` (последняя задача).

Ожидание: все тесты зелёные; поведение прежних команд на синтетике не изменилось — `scripts/compare_outputs.py --snapshot` до и `--compare` после (вывод 161 команды без моделей совпадает, кроме строки версии `17.1` и новых полей, которые описаны в контракте).

## Б. Сценарии на синтетических договорах (сервер, заглушки модели)

Таблица «сценарий — случай — ожидание» проверяется в `tests/unit` и `tests/integration` по синтетическим договорам из `tests/synthetic/`:

| Сц. | Случай | Ожидание |
|---|---|---|
| 1.1 | аванс, срок, удержание в разделе «Порядок оплаты» | четыре поля `found`, цитата и пункт |
| 1.2 | «7 рабочих дней», «семи (7) рабочих дней», «7 (семи) рабочих дней» | `payment_days` = `7`, `payment_day_kind` = `рабочих`; календарные дни — `календарных` |
| 1.3 | «30%», «30 %», «тридцать процентов», «30 (тридцать) процентов» | `30` |
| 1.4 | поля нет | `not_found` |
| 2.1–2.4 | доля 120, срок 0, значения в пределах, поля нет | `violated` / `passed` / `not_applied`, причина «вне допустимых пределов» |
| 3.1 | основная и особая схемы | `payment_days` и вид — из основной |
| 3.2 | «с учётом выплаченного авансового платежа» без пункта | `advance_share` — `not_found` |
| 3.3 | «аванс не предусмотрен» | `advance_share` = `0`, цитата с фразой |
| 3.4 | удержание только в особой схеме | `found`, цитата с условием |
| 3.5 | аванс частями | `rejected`, «противоречие», сумма не вычислена |
| 3.6 | «не позднее 25 числа» | `payment_days` и вид — `not_found`; ответ модели `25` отклоняется |
| 4.1 | база с извлечёнными прототипом и «НДС и валютой» | запускается только запрос «Оплата»; прежние строки и решения не меняются |
| 4.2 | показ | группа «Оплата» между «Ценой» и «Сроками» на экране, в `fields`, в выгрузке |

Особые случаи: срок без вида дней, аванс суммой, вид дней не из списка, срок от даты получения счёта.

## В. Демонстрация на сервере (throwaway-данные)

Только с временным каталогом данных и базой `docreader_demo`:

1. `uv run --env-file .env docreader extract --all` на демонстрационном наборе (`scripts/demo_review.py`) останавливается с кодом 2 — модель здесь не запускается; это ожидаемо.
2. `uv run --env-file .env docreader fields D-0001` и `ui` показывают группу «Оплата» у договоров, где строки есть (набор демонстрации); у остальных поля группы пропущены без ошибки.

## Г. Замер на ноутбуке (`[analyst]`, до слияния)

Выполняет аналитик; конвейер этого не делает и результатов не видит.

1. Запись ответов модели для группы: `python -m tests.synthetic.record_extraction` (только синтетика).
2. `uv run --env-file .env docreader extract` на рабочем наборе: дозаполняются только поля оплаты; вывод (числа, имена полей, причины) можно прислать.
3. Разметка четырёх полей в эталоне (`eval template --documents …`, только эти столбцы), `eval load`, затем `eval fields --label "подсказка 17.1"` и запись в таблицу результатов. Цель SC-003: «верно» не менее 90% по четырём полям.
4. Пока записи нет, фича не считается законченной («Порядок работы», принцип V).

Снимок «до» (T001): `/tmp/compare-before-023.json` (сервер DevSpecAI, `develop` 2960219, 161 команда).

## Покрытие требований тестами (T025)

Мини-аудит 2026-12-14: каждый тест ниже найден в репозитории (`grep` по имени). Сокращения: `u/` — `tests/unit/`, `i/` — `tests/integration/`. Состояние задач на момент аудита: T011, T012, T013, T018, T019 открыты (T011, T018, T019 — код и тесты готовы, ждут решения аналитика; T012 не выполнена, её тестов `u/test_render_extraction_payment.py` и `i/test_extract_output_payment.py` ещё нет).

| Требование | Тесты | Примечание |
|---|---|---|
| FR-001 извлечение четырёх полей с цитатой, пунктом и проверкой цитаты | `u/test_fields.py::test_payment_fields_names_labels_and_kinds`, `::test_payment_fields_match_the_catalog`; `u/test_extraction_groups.py::test_payment_group`; `u/test_extraction_payment_prompt.py::test_answer_has_exactly_the_four_keys`; `u/test_extraction_group_ask.py::test_found_days_kind_and_zero_advance`, `::test_quote_not_in_the_text_is_rejected`; `i/test_extract_payment_group.py::test_requests_go_prototype_then_vat_then_payment`, `::test_first_payment_request_reads_the_payment_section`; `i/test_extract_payment_scenarios.py::test_1_1_four_fields_found_with_quote_and_clause`; `i/test_migration_0012.py::test_payment_names_are_accepted` | вывод `extract` (версия `17.1`) — тесты T012, ещё не написаны |
| FR-002 срок — целое число дней, вид — вариант каталога, доли — проценты | `u/test_values_number.py::test_number_kind_normalizes`, `::test_number_found_in_quote`, `::test_day_kind_found_in_quote`, `::test_day_kind_outside_variants`, `::test_percent_thirty_with_and_without_field`; `u/test_values_kinds.py::test_number`, `::test_percent`; `u/test_numwords.py::test_genitive_units`, `::test_genitive_tens`; `u/test_fields.py::test_payment_day_kind_choices`, `::test_number_kind`; `i/test_extract_payment_scenarios.py::test_1_2_days_in_words_and_brackets`, `::test_1_2_calendar_days`, `::test_1_3_share_spellings_give_thirty` | |
| FR-003 доли вне 0–100%, срок ≤ 0 — с причиной; нет поля — «не применяется» | `u/test_checks_range.py::test_share_bounds_are_inclusive`, `::test_share_outside_bounds_is_violated`, `::test_payment_days_above_zero`, `::test_no_value_is_not_applied`, `::test_reason_label_in_russian`, `::test_out_of_range_needs_review_with_the_reason`; `i/test_check_payment.py::test_out_of_range_goes_to_review`, `::test_fields_output_names_the_range_reason` | T013 открыта, тесты есть |
| FR-004 прежние поля, цитаты, проверки, решения и записи модели не меняются | `i/test_extract_payment_group.py::test_payment_answer_leaves_prototype_and_vat_rows_alone`; `i/test_extract_store_groups.py::test_group_write_keeps_the_prototype_and_other_group_parts`; `i/test_extract_backfill_groups.py::test_extract_asks_only_the_missing_payment_group`, `::test_failed_payment_backfill_keeps_the_other_parts` (снимок `field_value`, `field_decision`, `field_check`, `field_status`); `i/test_check_payment.py::test_vat_rate_status_and_rules_unchanged`; `u/test_extraction_payment_prompt.py::test_vat_prompt_is_unchanged`; `u/test_fields.py::test_prototype_is_unchanged`; `u/test_numwords.py::test_nominative_forms_unchanged`; `i/test_extract_recorded.py::test_recorded_answers_give_the_truth` (записи `tests/recordings/05-field-extraction/` фичей не менялись); прогон `compare_outputs.py` (T021) | тесты прошлых фич: решение аналитика 2026-12-14 меняет числа в трёх тестах (T011); два теста `i/test_fieldview_vat.py` красные — ждут решения (T019) |
| FR-005 показ группой «Оплата» в `fields`, выгрузке, на экране; извлечение только недостающих полей | `i/test_fieldview_payment.py::test_fields_view_has_thirteen_fields_payment_after_the_price`, `::test_fields_command_prints_thirteen_rows_with_statuses`, `::test_fields_command_on_a_contract_without_payment_rows_still_works`; `i/test_docview_payment.py::test_payment_group_stands_after_the_price_before_the_dates`, `::test_payment_group_rows_are_the_four_fields_in_order`; `u/test_fieldview_groups.py::test_payment_group_stands_after_the_price_before_the_dates`; выгрузка `fields --json`: `i/test_fields.py::test_json_shape` (порядок = `DISPLAY_NAMES`); `u/test_fields.py::test_display_order_follows_the_catalog`; дозаполнение: `i/test_extract_backfill_groups.py::test_missing_payment_group_is_due_alone`, `::test_extract_asks_only_the_missing_payment_group`, `::test_process_backfills_the_payment_group` | T018, T019 открыты (решение аналитика); отдельной выгрузки значений полей, кроме `fields --json`, в коде нет |
| FR-006 локально, без сети | `scripts/codecheck.py` DR101–DR107 и неизменный `[tool.codecheck.network_modules]` (T024); `u/test_codecheck_security.py::test_network_client_outside_list_is_found`; `i/test_extract.py::test_forbidden_on_this_machine` | T024 ещё открыта |
| FR-007 «не найдено» не отправляет на просмотр | `u/test_fields.py::test_payment_fields_are_optional`; `u/test_checks_range.py::test_no_payment_field_is_required`, `::test_not_found_needs_no_review`; `i/test_check_payment.py::test_not_found_needs_no_review`; `i/test_extract_payment_group.py::test_payment_not_found_writes_four_rows_and_keeps_the_state_done`; `i/test_extract_store_groups.py::test_payment_not_found_does_not_worsen_the_state`; `i/test_extract_payment_scenarios.py::test_1_4_no_field_is_not_found_and_stage_is_done`, `::test_not_found_fields_do_not_send_the_contract_to_review` | |
| FR-008 вид — только записанный в тексте; срок датой или числом месяца — «не найдено» | `u/test_values_number.py::test_day_kind_mark_missing`, `::test_number_not_confirmed_without_days_word`; `u/test_extraction_group_ask.py::test_day_kind_without_its_word_in_the_quote_is_rejected`, `::test_day_of_the_month_is_not_confirmed_by_the_quote`; `u/test_extraction_payment_prompt.py::test_date_or_day_of_month_is_not_found`; `i/test_extract_payment_scenarios.py::test_3_6_term_by_date_is_not_found_for_term_and_kind`, `::test_3_6_the_day_of_the_month_given_as_a_term_is_rejected`, `::test_no_kind_of_days_keeps_the_term_and_leaves_the_kind_not_found`, `::test_kind_without_the_word_in_the_quote_is_rejected` | |
| FR-009 удержание из особой схемы; разные значения и аванс частями — «противоречие» без сложения | `u/test_verify_conflict.py::test_found_field_with_the_flag_is_rejected_as_a_contradiction`, `::test_contradiction_has_no_value_so_parts_are_not_summed`, `::test_answer_with_the_flag_gives_a_contradiction_through_the_group_request`; `u/test_extraction_payment_prompt.py::test_retention_only_from_special_scheme_with_condition_in_quote`; `i/test_extract_payment_scenarios.py::test_3_4_retention_from_the_special_scheme_keeps_the_condition`, `::test_3_5_advance_in_parts_is_rejected_as_contradiction_without_a_sum`, `::test_retention_written_twice_with_different_values_is_a_contradiction` | |
| SC-001 у найденных значений цитата есть в тексте | `u/test_extraction_group_ask.py::test_quote_not_in_the_text_is_rejected`; `u/test_values_number.py::test_number_found_in_quote`, `::test_day_kind_found_in_quote`, `::test_zero_rejected_without_its_own_phrase`; `i/test_extract_payment_scenarios.py::test_1_1_four_fields_found_with_quote_and_clause` | |
| SC-002 все случаи сценариев 1–3 и особые случаи на синтетике | сц. 1 и 3, особые случаи: `i/test_extract_payment_scenarios.py` (`test_1_1`…`test_3_6`, `::test_advance_given_as_a_sum_is_not_found`, `::test_kind_not_from_the_list_is_rejected_as_not_from_the_choices`, `::test_term_from_the_invoice_is_the_same_term_with_the_event_in_the_quote`, `::test_no_kind_of_days_keeps_the_term_and_leaves_the_kind_not_found`, `::test_the_scenario_files_are_the_truth_files`); генератор: `u/test_make_payment.py::test_variants_are_distinct_and_cover_the_cases`; сц. 2: `i/test_check_payment.py`, `u/test_checks_range.py` (см. FR-003) | сц. 2 — T013 открыта |
| SC-004 прежние поля дают те же значения | как FR-004; `i/test_extract_backfill_groups.py::test_extract_asks_both_missing_groups_in_one_run`; T021: 2 различия, оба допустимы (версия правил `17.1`) | T019: два теста фичи 16 красные до решения аналитика |

Требований без теста нет (12 из 12). Не хватает только тестов вывода `extract` из T012 (заголовок и `--json` с `payment_prompt_version`) — они относятся к contracts/cli.md, а не к отдельному FR.
