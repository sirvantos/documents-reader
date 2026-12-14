# Модель данных: фича 18

Новых таблиц и столбцов нет. Меняются допустимые значения `field` и набор правил.

## Поля группы «Сроки и гарантия»

| Поле | Вид (`fields.Kind`) | Каталог | Обязательное | Значение (приведённое) |
|---|---|---|---|---|
| `work_end_date` | `date` | «Сроки» | нет | `ГГГГ-ММ-ДД`; только день, месяц и год в записи |
| `warranty_works_months` | `number` | «Гарантия и обеспечение» | нет | целое число месяцев; годы × 12, годы + месяцы складываются |
| `performance_security_amount` | `amount` | «Гарантия и обеспечение» | нет | сумма в рублях, как у цены (`1234567.89`) |

Результаты — `found`, `not_found`, `rejected`, `failed`, как у остальных полей (`fields.Result`).
Цитата, пункт, страница — как у `field_value`. «Не найдено» — график, срок от события, месяц,
квартал, год, гарантия от события, дробные годы и дни, обеспечение только процентом или «не
предусмотрено». «Противоречие» (`rejected`) — несколько разных сроков гарантии на работы; общий срок
работ дважды с разными датами.

## Порядок и состав

- `fields.TERMS_FIELDS` — три `FieldSpec` в порядке выше, без `required`.
- `GROUP_FIELDS = VAT_FIELDS + PAYMENT_FIELDS + TERMS_FIELDS`; `EXTRACTED_NAMES` — шестнадцать
  имён.
- `DISPLAY_NAMES` — порядок каталога: …, `payment_*`, `contract_end_date`, `work_end_date`,
  `warranty_works_months`, `performance_security_amount`.
- `ExtractionGroup`: `TERMS` (`key="terms"`, `title="Сроки и гарантия"`, `prompt_label="сроков"`,
  `section_title=(?<![а-яё])(?:срок|гарант|обеспечени)`, `max_sections=None`); у `VAT` и `PAYMENT`
  `max_sections=1`.

## Миграция `0013_work_warranty_fields.sql`

`CHECK (field IN (...))` четырёх таблиц — `field_value`, `field_check`, `field_status`,
`field_decision` — расширяются до шестнадцати имён. Имена ограничений прежние
(`<таблица>_field_check`). Строки не меняются и не добавляются.

## Правило проверки

| Правило | Поля | Входы | Исходы |
|---|---|---|---|
| `work_end_before_contract_end` | `work_end_date` (помечается) | `work_end_date`, `contract_end_date` (читается) | `work_end_date` > `contract_end_date` — `violated`, `work_after_contract_end`; не позже — `passed`; нет одного из двух — `not_applied` |
| `value_in_range` (расширено) | + `warranty_works_months` | значение | ≤ 0 — `violated`, `out_of_range` |
| `amount_positive`, `amount_words` (расширены) | + `performance_security_amount` | значение, пропись в скобках | `not_positive`, `words_differ`, `words_unreadable` |

Статус поля и очередь проверки считаются прежним способом (`checks.py`): нарушенное правило — поле
«требует просмотра». `CHECKS_VERSION` — `18.1`.

## Версии

| Что | Было | Стало |
|---|---|---|
| Подсказка группы | — | `18.1` (`terms_prompt_version` в `--json`) |
| Подсказки `05.1`, `16.1`, `17.1` | без изменений | без изменений |
| Правила | `17.1` | `18.1` |
| Миграция | `0012` | `0013` |

## Состояние стадии извлечения

Части стадии: прототип, `vat`, `payment`, `terms` (порядок `GROUPS`); причина части — с префиксом
«Сроки и гарантия: …». Документ без строк `terms` (кроме `failed`) — работа стадии (дозаполнение);
остальные строки не пересчитываются.
