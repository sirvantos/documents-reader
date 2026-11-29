# Quickstart: Просмотр страницы с подсветкой цитаты (фича 12b)

Часть А — сервер разработки (синтетические договоры, база `docreader_demo`, без моделей).
Часть Б — ноутбук аналитика (браузер, время SC-001, реальные договоры для SC-003).
Область и её сообщения — [contracts/page-view.md](contracts/page-view.md); команды
`eval highlight` — [contracts/cli.md](contracts/cli.md); правила «места нет» —
[research.md](research.md) R-3.

## Подготовка

```bash
uv sync
uv run pytest tests/unit/test_pageview_place.py tests/unit/test_pageview_input.py tests/unit/test_pageimage_turn.py tests/unit/test_make_pdfs.py
DOCREADER_TEST_DATABASE_URL=postgresql:///postgres uv run pytest tests/integration/test_pageview.py tests/integration/test_screen_page_view.py tests/integration/test_highlight_eval.py tests/integration/test_migration_0009.py
```

Ожидается: все тесты проходят.

## А. Сервер разработки

Временная папка данных и база `docreader_demo` (CLAUDE.md «Commands»); модели запрещены.
Браузера на сервере нет: изображения проверяются автотестами, а экран — `curl` и Б.

```bash
export DOCREADER_DATA_DIR=$(mktemp -d) DOCREADER_DATABASE_URL=postgresql:///docreader_demo DOCREADER_FORBID_MODELS=1
uv run docreader migrate
SRC=$(mktemp -d)
uv run python -c "import sys; from tests.synthetic.make_pdfs import make_contract_ru; make_contract_ru(sys.argv[1], pages=3)" "$SRC/c.pdf"
uv run docreader add "$SRC/c.pdf" && uv run docreader read --all
```

**А1. Миграция.** `uv run docreader migrate` применяет `0009_highlight` без ошибок;
повторный запуск — «нечего применять».

**А2. Выборка без значений.** `uv run docreader eval highlight pick` — код 1, «Нет
найденных значений полей: сначала `docreader extract`» (извлечения здесь нет: модели
запрещены). Выборка и загрузка на найденных значениях проверяются интеграционным тестом
`test_highlight_eval.py` (значения полей вставлены тестом).

**А3. Экран запускается с новой областью.** `uv run docreader ui`; `curl -s
http://127.0.0.1:8090/ | grep -c "Цитата"` — не ноль (поле области есть). После Ctrl+C
папка `$DOCREADER_DATA_DIR/screen/tmp/8090` пуста (изображения страниц удалены).

Итоги А1–А3 — в разделе «Итоги А» в конце этого файла.

## Б. Ноутбук аналитика

Команды запускает аналитик. Б1–Б3 — на синтетическом договоре или вымышленном образце
(экран можно показывать агенту); Б4 — на реальных договорах (экран агенту не передаётся;
передаются только строки вывода `eval highlight`).

**Б1. Цитата на странице (сценарий 1).** `uv run --env-file .env docreader ui --open`.
Ввести документ и фразу из него — открыта страница начала цитаты, выделены её строки
и только они; ввести `#start-end` значения поля из `docreader fields D-…` — то же.
Цитата, переходящая на следующую страницу — видна «Следующая часть», вторая часть
выделена. Время от «Показать» до изображения — не больше 2 с (SC-001), записать.

**Б2. Места нет (сценарий 2).** Фраза, которой нет в договоре — «Цитата не найдена
в тексте документа», ничего не выделено. Короткая фраза, которая встречается дважды —
«найдена в 2 местах», «Следующее место» переходит ко второму. Страница-скан —
выделены распознанные строки; развёрнутый скан показан в положении для чтения.

**Б3. Листание (сценарий 3).** Документ без цитаты — первая страница и «страница 1
из M»; «▶», «◀», номер страницы; номер больше M — сообщение, страница не меняется.

**Б4. SC-003 на реальных договорах.**

```bash
uv run --env-file .env docreader eval highlight pick --count 30
uv run --env-file .env docreader ui --open
# открыть каждую строку файла на экране, отметить верно/неверно в столбце mark
uv run --env-file .env docreader eval highlight load "$DOCREADER_DATA_DIR"/eval/highlight-….csv --label 12b-б4
```

Агенту можно передать вывод `pick` и `load` (числа и номера). Файл отметок и экран —
нет.

## Итоги А (сервер разработки, 2026-11-29)

Временная папка данных, база `docreader_demo`, `DOCREADER_FORBID_MODELS=1`, синтетический
`make_contract_ru(pages=3)`, добавлен и прочитан (`D-0001`).

- **А1 — да.** `migrate`: «Применена миграция 0009_highlight», код 0; повторно — «Схема
  актуальна», код 0.
- **А2 — да.** `eval highlight pick` без значений полей: «Нет найденных значений полей: сначала
  `docreader extract`», код 1.
- **А3 — да.** `ui`: адрес напечатан; в странице есть «Документ», «Цитата», «Страница»,
  «Показать». Обработчик области на работающем экране по `D-0001` и фразе «Подрядчик» отдал
  страницу 1 («страница 1 из 3»), в `screen/tmp/8090/pages/` — один PNG. Ctrl+C: «Экран
  остановлен», код 0, без трассировки; папка `screen/tmp/8090` пуста, порт свободен.
  Замечание: процесс, запущенный в фоне неинтерактивной оболочки, получает SIGINT
  игнорируемым и Ctrl+C не видит — это свойство запуска, не экрана; проверка повторена
  запуском с обычной обработкой SIGINT.

## Итоги Б (ноутбук аналитика)

_Заполняется аналитиком: Б1 время, Б1–Б3 да/нет, Б4 доля верных и номер записи._
