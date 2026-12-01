# Контракт: вкладка «Документы» (фича 12d)

Решения — [research.md](../research.md), типы — [data-model.md](../data-model.md).

## Программный вход

```python
# docview.py — без Gradio и без базы
def build_rows(documents: list[dict], cells: list[DocRow]) -> tuple[DocListRow, ...]
def table_cells(rows: Sequence[DocListRow]) -> list[list[str]]
def filter_rows(rows: Sequence[DocListRow], text: str) -> tuple[DocListRow, ...]
def review_line(row: DocListRow) -> str
def build_fields_table(document_id: str, view: FieldsView | DocreaderError,
                       statuses: Mapping[str, FieldStatusView] | None) -> FieldsTable
def build_details(document: dict, copy: str) -> DetailsView

# screen.py — обработчики, без печати
def documents_load(settings) -> tuple[DocListRow, ...]
def document_open(settings, port, document_id, state) -> DocumentArea
def page_open_number(settings, port, document_id, page, state) -> PageArea
```

- `documents_load` = `registry.list_documents` + `table_answer.load_rows`, `docview.build_rows`.
- `document_open` = `fieldview.load_fields` (или его `UserError`) + `fieldview.load_statuses`
  + `registry.show_document` + `pageview.copy_state` → `DocumentArea(fields: FieldsTable,
  details: DetailsView, page: PageArea)`; страница — первая, через `page_show` 12b с пустой
  цитатой. Документа нет — `DocreaderError` с причиной, список перечитывается.
- Кнопка значения — `screen.page_open_link` 12c со ссылкой `FieldRow.link`.
- `page_open_number` — страница N документа без цитаты (`page_show` 12b).
- Выбор документа и щелчок по строке страницы заполняют поле «Документ» области просмотра
  и очищают «Цитата» (12b FR-011); кнопка значения заполняет оба, как ссылки 12c
  (`link_fields`).
- Ничего не пишет в базу, не печатает, не пишет в журнал (12a FR-011, FR-015); поле
  «Договор» окна вопросов не меняется (FR-013).

## Вкладка на экране

| Элемент | Что делает |
|---|---|
| Поле «Отбор» | часть ID, имени файла, номера или стороны; список сужается при вводе (FR-008) |
| Кнопка «Обновить» | перечитывает список из реестра |
| Таблица списка | ID · Файл · Номер · Заказчик · Подрядчик · Распознавание · Чтение · Структура · Извлечение · Проверки · Индексация (шесть этапов `STAGES`, названия как у `show`); щелчок по строке выбирает документ |
| Причины | строка «Требует просмотра: этап — причина; …» выбранного документа (`docview.review_line`, FR-002) |
| Таблица полей | заголовок как у `fields`; группы каталога; по полю: подпись, значение, статус (⚠ у «требует просмотра» и «отклонено») с причинами, решение, цитата, «Открыть: D-…/п., стр. N» |
| «Сведения о документе» | свёрнуто; строки как у `show`, проверка копии |
| «Страницы (N)» | свёрнуто внутри сведений; таблица страниц, щелчок по строке открывает страницу справа |

## Изменения команд (research R-2, R-3)

`docreader fields D-…` — под каждым полем строка статуса и, если есть, строка решения:

```text
номер договора   найдено   12/34  (как в тексте: «№ 12/34»)
                 D-0001/1, стр. 1
                 «…»
                 статус: принято
цена с НДС       найдено   1200000.00 …
                 статус: требует просмотра — сумма прописью не совпадает
                 решение аналитика: исправлено на «1 250 000,00»
```

Без проверок — после заголовка строка «Статусы: проверки не выполнены или устарели —
docreader check D-…». `--json`: у поля ключ `status` (`status`, `reasons`, `decision`,
`decision_value`, `decision_holds`) или `null`; у документа — `text_sha256`.

`docreader show D-…` — в строке этапа запуск текущего результата:
`  Извлечение: готово (запуск 12, 2026-11-30 14:05, версия 1399e36, метка б4)`; метки
нет — без «метка …»; запуска нет — без скобок. `--json`: у этапа ключ `run`.

## Тексты

| Где | Текст |
|---|---|
| нет документов | Данных пока нет — добавьте договоры: docreader add ПАПКА (12a) |
| документ не выбран | Выберите договор в списке. |
| отбор ничего не нашёл | Ничего не найдено по «…». |
| решение не действует | решение аналитика: … — принято на прежнем значении системы и не действует |
| копия файла (сведения) | на месте / копия не найдена в папке данных / копия изменена (SHA-256 не совпадает); проверить: docreader verify |
