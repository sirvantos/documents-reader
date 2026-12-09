"""Command line interface `docreader` (see specs/001-document-intake/contracts/cli.md)."""

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import psycopg

from docreader import (
    answer,
    asking,
    blind,
    catalog,
    clauseview,
    db,
    decisions,
    evaluation,
    extraction,
    fieldview,
    gold,
    highlight_eval,
    indexing,
    parsing,
    passageview,
    pipeline,
    questions,
    reading,
    recognition,
    recognition_eval,
    registry,
    review,
    routing,
    search,
    table_answer,
    textview,
)
from docreader.answer_check import AnswerOutcome
from docreader.check_queue import build_queue, load_answers
from docreader.checks import run_checks, summarize
from docreader.config import Settings, inside_data_dir, load_settings
from docreader.errors import DocreaderError, EnvironmentProblem, UserError
from docreader.gold import GoldFileError
from docreader.ids import format_document_id, parse_clause_id, parse_document_id
from docreader.intake import run_intake
from docreader.render import (
    COUNTING_WARNING,
    NO_READ_DOCUMENTS,
    NO_REVIEW_PAGES,
    NO_SCAN_DOCUMENTS,
    NOTHING_TO_EXTRACT,
    NOTHING_TO_INDEX,
    parse_duration,
    process_event_json,
    render_answer_json,
    render_answer_text,
    render_check_load_text,
    render_check_queue_json,
    render_check_queue_text,
    render_check_report_json,
    render_check_report_text,
    render_check_summary_json,
    render_check_summary_text,
    render_check_text,
    render_check_undo_json,
    render_check_undo_text,
    render_clause_text,
    render_document_text,
    render_eval_blind_pick_json,
    render_eval_blind_pick_text,
    render_eval_blind_report_json,
    render_eval_blind_report_text,
    render_eval_compare_json,
    render_eval_compare_text,
    render_eval_export_json,
    render_eval_export_text,
    render_eval_fields_json,
    render_eval_fields_text,
    render_eval_load_json,
    render_eval_load_text,
    render_eval_questions_clauses_text,
    render_eval_questions_generate_text,
    render_eval_questions_load_text,
    render_eval_results_json,
    render_eval_results_text,
    render_eval_review_json,
    render_eval_review_text,
    render_eval_search_json,
    render_eval_search_text,
    render_eval_show_json,
    render_eval_show_text,
    render_eval_template_json,
    render_eval_template_text,
    render_extract_text,
    render_fields_text,
    render_find_text,
    render_index_text,
    render_intake_json,
    render_intake_text,
    render_list_text,
    render_outline_text,
    render_page_kinds_text,
    render_page_text,
    render_parse_text,
    render_passage_text,
    render_process_progress,
    render_process_summary,
    render_read_report_csv,
    render_read_report_text,
    render_read_text,
    render_reclassify_text,
    render_recognition_csv,
    render_recognition_table,
    render_recognize_eval_text,
    render_recognize_progress,
    render_recognize_text,
    render_review_csv,
    render_review_text,
    render_review_time_text,
    render_route_lines,
    render_routed_json,
    render_search_text,
    render_show_text,
    render_table_json,
    render_table_text,
    render_verify_text,
)
from docreader.table_answer import TableOutcome


class _Parser(argparse.ArgumentParser):
    """Argument errors are user errors: exit code 1 (code 2 is reserved for environment)."""

    def error(self, message: str) -> None:  # type: ignore[override]  # NoReturn in base
        self.print_usage(sys.stderr)
        print(f"{self.prog}: ошибка: {message}", file=sys.stderr)
        raise SystemExit(1)


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="docreader",
        description=(
            "Договоры: приём, распознавание и чтение, разбор на пункты, извлечение полей, "
            "поиск, ответы на вопросы и замер качества на эталоне. Подробно — README.md."
        ),
    )
    sub = parser.add_subparsers(dest="command", parser_class=_Parser, metavar="КОМАНДА")

    sub.add_parser("migrate", help="применить неприменённые миграции базы данных")

    p = sub.add_parser("add", help="добавить файлы или папки в реестр")
    p.add_argument("paths", nargs="+", metavar="путь", help="файл или папка (рекурсивно)")
    p.add_argument("--note", metavar="ТЕКСТ", help="заметка для каждого добавленного документа")
    p.add_argument("--label", metavar="МЕТКА", help="метка запуска")
    p.add_argument("--json", action="store_true", help="вывести отчёт в формате JSON")

    p = sub.add_parser("list", help="показать все документы")  # noqa: DR201 — до обзора (фича 15)
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("show", help="показать сведения о документе")
    p.add_argument("id", metavar="ID", help="идентификатор документа, например D-0001")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("remove", help="удалить документ")
    p.add_argument("id", metavar="ID", help="идентификатор документа")
    p.add_argument("--yes", action="store_true", help="не спрашивать подтверждения")

    p = sub.add_parser("verify", help="проверить целостность копий (SHA-256)")
    p.add_argument("ids", nargs="*", metavar="ID", help="идентификаторы (по умолчанию все)")

    p = sub.add_parser("reclassify", help="пересчитать вид страниц по текущим порогам")
    p.add_argument("ids", nargs="*", metavar="ID", help="идентификаторы (по умолчанию все)")
    p.add_argument("--label", metavar="МЕТКА", help="метка запуска")

    p = sub.add_parser("page-kinds-check", help="сверить виды страниц с ручной разметкой")
    p.add_argument("labels", metavar="labels.csv", help="CSV-файл с разметкой")

    p = sub.add_parser("read", help="прочитать текст документов")
    p.add_argument(
        "ids", nargs="*", metavar="ID", help="идентификаторы (по умолчанию — непрочитанные)"
    )
    p.add_argument("--all", action="store_true", help="перечитать все документы реестра")
    p.add_argument("--label", metavar="МЕТКА", help="метка запуска")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("parse", help="разобрать структуру документов")
    p.add_argument(
        "ids", nargs="*", metavar="ID", help="идентификаторы (по умолчанию — неразобранные)"  # noqa: DR201 — до обзора (фича 15)
    )
    p.add_argument("--all", action="store_true", help="разобрать все прочитанные документы")
    p.add_argument("--label", metavar="МЕТКА", help="метка запуска")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("extract", help="извлечь поля договоров")
    p.add_argument(
        "ids",
        nargs="*",
        metavar="ID",
        help="идентификаторы (по умолчанию — договоры с незаполненными полями)",
    )
    p.add_argument("--all", action="store_true", help="извлечь из всех доступных договоров")
    p.add_argument("--label", metavar="МЕТКА", help="метка запуска")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("check", help="проверить поля договоров правилами и выставить статусы")
    p.add_argument(
        "ids",
        nargs="*",
        metavar="ID",
        help=(
            "идентификаторы (по умолчанию — договоры без актуальных проверок); "
            "или подкоманда: summary, queue, load, undo, report"
        ),
    )
    p.add_argument("--all", action="store_true", help="проверить все договоры с извлечением")
    p.add_argument("--again", action="store_true", help="пересчитать и актуальные проверки")
    p.add_argument("--label", metavar="МЕТКА", help="для report: метка записи")
    p.add_argument("--out", metavar="ПАПКА", help="для queue: папка внутри папки данных")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("index", help="нарезать договоры на отрывки и построить индексы")
    p.add_argument(
        "ids",
        nargs="*",
        metavar="ID",
        help="идентификаторы (по умолчанию — договоры без актуальных индексов)",
    )
    p.add_argument("--all", action="store_true", help="перестроить индексы всех договоров")
    p.add_argument("--label", metavar="МЕТКА", help="метка запуска")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("passage", help="показать один отрывок")
    p.add_argument("id", metavar="ID", help="идентификатор пункта, например D-0001/5.2")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("ui", help="запустить веб-экран на этой машине")
    p.add_argument("--port", type=int, metavar="N", help="порт экрана (по умолчанию [screen] port)")
    p.add_argument("--open", action="store_true", help="открыть экран в браузере")

    p = sub.add_parser("search", help="найти отрывки по словам и по смыслу")
    p.add_argument("query", metavar="ЗАПРОС", help="слова для поиска")  # noqa: DR201 — до обзора (фича 15)
    p.add_argument("--no-rerank", action="store_true", help="без реранкера на этот запуск")
    p.add_argument("--results", type=int, metavar="N", help="сколько отрывков показать")
    p.add_argument("--document", metavar="ID", help="искать только в этом договоре (D-0015)")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("ask", help="ответить на вопрос по текстам договоров с проверкой цитат")
    p.add_argument("question", metavar="ВОПРОС", help="вопрос о договорах")
    p.add_argument("--document", metavar="ID", help="ответить по одному договору (D-0015)")
    p.add_argument("--passages", type=int, metavar="N", help="сколько отрывков дать модели")
    p.add_argument(
        "--auto", action="store_true", help="выбрать маршрут сам: таблица или текст (фича 11)"
    )
    p.add_argument(
        "--include-unreviewed",
        action="store_true",
        help="только с --auto: для маршрута «таблица»",
    )
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("ask-table", help="ответить на вопрос по таблице действующих значений полей")
    p.add_argument("question", metavar="ВОПРОС", help="вопрос о договорах")
    p.add_argument(
        "--include-unreviewed",
        action="store_true",
        help="учитывать и значения «требует просмотра» с найденным значением",
    )
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("recognize", help="распознать страницы-сканы")
    p.add_argument(
        "ids",
        nargs="*",
        metavar="ID",
        help="идентификаторы (по умолчанию — документы, где нужно распознавание)",
    )
    p.add_argument("--all", action="store_true", help="распознать все документы реестра")
    p.add_argument(
        "--force", action="store_true", help="распознать заново и страницы с готовым результатом"
    )
    p.add_argument("--pages", metavar="N[-M]", help="страница или диапазон страниц документа")
    p.add_argument("--label", metavar="МЕТКА", help="метка запуска")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("text", help="показать прочитанный текст документа")
    p.add_argument("id", metavar="ID", help="идентификатор документа, например D-0001")
    p.add_argument("--page", type=int, metavar="N", help="строки одной страницы")
    p.add_argument("--find", metavar="ФРАЗА", help="найти фразу в тексте")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("outline", help="показать оглавление разобранного документа")
    p.add_argument("id", metavar="ID", help="идентификатор документа, например D-0001")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("fields", help="показать поля договора")
    p.add_argument("id", metavar="ID", help="идентификатор документа, например D-0001")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("clause", help="показать пункт с подпунктами")
    p.add_argument(
        "id", metavar="ИДЕНТИФИКАТОР", help="идентификатор пункта, например D-0001/5.2"
    )
    p.add_argument("--own", action="store_true", help="только собственный текст пункта")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("read-report", help="отчёт о чтении документов")
    p.add_argument(
        "--csv",
        nargs="?",
        const="",
        default=None,
        metavar="ПУТЬ",
        help=(
            "сохранить отчёт в CSV (без пути — в папку reports каталога данных; "
            "путь — только внутри неё)"
        ),
    )
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("recognize-report", help="отчёт о распознавании сканов")
    p.add_argument(
        "--review", action="store_true", help="список страниц на просмотр вместо отчёта"
    )
    p.add_argument(
        "--csv",
        nargs="?",
        const="",
        default=None,
        metavar="ПУТЬ",
        help=(
            "сохранить отчёт в CSV (без пути — в папку reports каталога данных; "
            "путь — только внутри неё)"
        ),
    )
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("recognize-eval", help="замер качества распознавания")
    p.add_argument("folder", metavar="ПАПКА", help="папка проверенных текстов в папке данных")
    p.add_argument("--label", metavar="МЕТКА", help="метка замера")
    p.add_argument("--diff", action="store_true", help="напечатать список расхождений с текстом")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")

    p = sub.add_parser("process", help="принять файлы и провести документы через все этапы")
    p.add_argument(
        "items",
        nargs="*",
        metavar="ПУТЬ|ID",
        help="файлы, папки или идентификаторы D-0001; без аргументов — все документы "
        "с невыполненными этапами",
    )
    p.add_argument("--label", metavar="МЕТКА", help="метка всех запусков этапов")
    p.add_argument("--json", action="store_true", help="ход работы и итог строками JSON")

    p = sub.add_parser("eval", help="эталон, сравнение с ним и таблица результатов")
    eval_sub = p.add_subparsers(dest="eval_command", parser_class=_Parser, metavar="КОМАНДА")
    p = eval_sub.add_parser("load", help="загрузить эталон из шаблона (.csv) или ответов (.json)")
    p.add_argument(
        "file",
        metavar="ФАЙЛ",
        help="файл .csv (шаблон) или .json (ответы страницы проверки)",
    )
    p.add_argument(
        "--yes", action="store_true", help="заменить значения, которые файл убирает из эталона"
    )
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")
    p = eval_sub.add_parser("review", help="страница проверки шести полей прототипа")
    p.add_argument("ids", nargs="*", metavar="ID", help="документы (по умолчанию все с полями)")
    p.add_argument("--out", metavar="ПАПКА", help="папка сборки внутри папки данных")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")
    p = eval_sub.add_parser("fields", help="сравнить поля с эталоном и записать результат")
    p.add_argument("--label", default="", metavar="МЕТКА", help="метка записи")
    p.add_argument(
        "--source", choices=("extraction", "rules"), default="extraction",
        help="чьи значения сравнивать (по умолчанию результаты извлечения)",
    )
    p.add_argument("--from", dest="from_file", metavar="ФАЙЛ", help="результаты из файла .json")
    p.add_argument(
        "--fields", choices=("prototype", "queue1", "all"),
        help="набор полей (по умолчанию все размеченные)",
    )
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")
    p = eval_sub.add_parser("search", help="замер поиска на вопросах: две записи")
    p.add_argument("--label", default="", metavar="МЕТКА", help="метка записей")
    p.add_argument("--from", dest="from_file", metavar="ФАЙЛ", help="результаты из файла .json")
    p.add_argument("--json", action="store_true", help="вывод в формате JSON")
    _add_eval_results_parsers(eval_sub)

    return parser


def _add_eval_results_parsers(eval_sub: argparse._SubParsersAction) -> None:
    """`eval template|blind|results|show|compare|export|questions`."""
    json_help = "вывод в формате JSON"
    p = eval_sub.add_parser("template", help="пустой шаблон эталона (.csv)")
    p.add_argument(
        "--fields", choices=("prototype", "queue1", "all"), default="queue1",
        help="набор полей (по умолчанию очередь 1)",
    )
    p.add_argument("--documents", nargs="+", metavar="ID", help="документы (по умолчанию все)")
    p.add_argument("--out", metavar="ФАЙЛ", help="файл внутри папки данных, которого ещё нет")
    p.add_argument("--json", action="store_true", help=json_help)

    p = eval_sub.add_parser("blind", help="слепой контроль эталона")
    blind_sub = p.add_subparsers(dest="blind_command", parser_class=_Parser, metavar="КОМАНДА")
    p = blind_sub.add_parser("pick", help="выбрать документы слепой разметки и записать шаблон")
    p.add_argument("--again", action="store_true", help="выбрать заново")
    p.add_argument("--json", action="store_true", help=json_help)
    p = blind_sub.add_parser("report", help="итог слепого контроля: запись в таблицу результатов")
    p.add_argument("--label", default="", metavar="МЕТКА", help="метка записи")
    p.add_argument("--json", action="store_true", help=json_help)
    p = blind_sub.add_parser("load", help="загрузить слепую разметку из шаблона (.csv)")
    p.add_argument("file", metavar="ФАЙЛ", help="заполненный шаблон .csv")
    p.add_argument("--yes", action="store_true", help="заменить значения, которые файл убирает")
    p.add_argument("--json", action="store_true", help=json_help)

    p = eval_sub.add_parser("highlight", help="проверка выделения на экране (SC-003)")
    h_sub = p.add_subparsers(dest="highlight_command", parser_class=_Parser, metavar="КОМАНДА")
    p = h_sub.add_parser("pick", help="выбрать цитаты для проверки выделения на экране")
    p.add_argument("--count", type=int, default=highlight_eval.PICK_COUNT, metavar="N",
                   help="сколько цитат выбрать (по умолчанию 30)")
    p.add_argument("--seed", type=int, metavar="S",
                   help="зерно выборки (по умолчанию от времени, печатается)")
    p = h_sub.add_parser(
        "load", help="загрузить отметки проверки выделения: запись в таблицу результатов"
    )
    p.add_argument("file", metavar="ФАЙЛ", help="файл отметок .csv")
    p.add_argument("--label", default="", metavar="МЕТКА", help="метка записи")

    p = eval_sub.add_parser(
        "review-time", help="время просмотра: экран против страницы очереди (SC-004)"
    )
    p.add_argument("--values", type=int, required=True, metavar="N", help="число значений")
    p.add_argument("--screen", required=True, metavar="ММ:СС", help="время на экране")
    p.add_argument("--page", required=True, metavar="ММ:СС", help="время на странице очереди")
    p.add_argument("--label", default="", metavar="МЕТКА", help="метка записи")
    p.add_argument("--json", action="store_true", help=json_help)

    p = eval_sub.add_parser("results", help="таблица результатов")
    p.add_argument("--stage", metavar="ЭТАП", help="только записи этого этапа")
    p.add_argument("--json", action="store_true", help=json_help)
    p = eval_sub.add_parser("show", help="метрики записи и её случаи")
    p.add_argument("record", type=int, metavar="ЗАПИСЬ", help="номер записи")
    p.add_argument("--field", metavar="ПОЛЕ", help="только случаи этого поля")
    p.add_argument("--outcome", metavar="ИСХОД", help="только случаи с этим исходом")
    p.add_argument("--confirmed", action="store_true",
                   help="слепой контроль: только пары с подтверждённым значением системы")
    p.add_argument("--json", action="store_true", help=json_help)
    p = eval_sub.add_parser("compare", help="сравнить две записи одного этапа")
    p.add_argument("a", type=int, metavar="A", help="номер первой записи")
    p.add_argument("b", type=int, metavar="B", help="номер второй записи")
    p.add_argument("--json", action="store_true", help=json_help)
    p = eval_sub.add_parser("export", help="таблица результатов в CSV")
    p.add_argument("--out", metavar="ФАЙЛ", help="файл внутри папки данных, которого ещё нет")
    p.add_argument("--json", action="store_true", help=json_help)

    p = eval_sub.add_parser("questions", help="вопросы для замера поиска")
    q_sub = p.add_subparsers(dest="questions_command", parser_class=_Parser, metavar="КОМАНДА")
    p = q_sub.add_parser("load", help="загрузить вопросы из файлов .toml")
    p.add_argument("files", nargs="+", metavar="ФАЙЛ", help="файлы вопросов .toml")
    p.add_argument("--origin", choices=("own", "set08", "set09"), help="откуда вопросы")
    p.add_argument("--json", action="store_true", help=json_help)
    p = q_sub.add_parser("generate", help="предложить вопросы по эталону")
    p.add_argument("--false-premise", type=int, default=10, metavar="N",
                   help="сколько вопросов с ложной посылкой (по умолчанию 10)")
    p.add_argument("--out", metavar="ФАЙЛ", help="файл внутри папки данных, которого ещё нет")
    p.add_argument("--json", action="store_true", help=json_help)
    p = q_sub.add_parser("clauses", help="подобрать пункты по ответам замера фичи 09")
    p.add_argument("--answers", required=True, metavar="ФАЙЛ", help="файл ответов .json")
    p.add_argument("--questions", required=True, metavar="ФАЙЛ", help="файл вопросов .toml")
    p.add_argument("--out", metavar="ФАЙЛ", help="файл внутри папки данных, которого ещё нет")
    p.add_argument("--json", action="store_true", help=json_help)


def _cmd_migrate(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    versions = db.apply_migrations(conn)
    if not versions:
        print("Схема актуальна")
    for version in versions:
        print(f"Применена миграция {version}")
    return 0


def _cmd_add(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    outcome = run_intake(conn, settings, args.paths, note=args.note, label=args.label)
    if args.json:
        text = render_intake_json(outcome.report)
    else:
        text = render_intake_text(outcome.report, str(outcome.report_path))
    print(text, end="" if text.endswith("\n") else "\n")
    if outcome.interrupted:
        print("Прервано", file=sys.stderr)
        return 130
    return 0


def _cmd_list(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    docs = registry.list_documents(conn)
    if args.json:
        print(json.dumps(docs, ensure_ascii=False, indent=2))
    else:
        print(render_list_text(docs))
    return 0


def _cmd_show(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seq = parse_document_id(args.id)
    doc = registry.show_document(conn, settings, seq)
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        print(render_show_text(doc))
    return 0


def _cmd_remove(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seq = parse_document_id(args.id)
    row = registry.find_document(conn, seq)
    if row is None:
        raise UserError(
            f"Документ {format_document_id(seq)} не найден — список документов: docreader list"
        )
    print("Будет удалено:")
    print(f"  {row['id']}  {row['original_name']}  {row['page_count']} стр.")
    print(f"  копия: {settings.data_dir / row['copy_path']}")
    if not args.yes:
        if not sys.stdin.isatty():
            raise UserError("Нет подтверждения: stdin не терминал — добавьте --yes")
        print("Для подтверждения введите идентификатор документа: ", end="", flush=True)
        try:
            confirmed = parse_document_id(sys.stdin.readline()) == seq
        except UserError:
            confirmed = False
        if not confirmed:
            raise UserError("Удаление отменено")
    result = registry.remove(conn, settings, seq)
    print(f"Удалён {result['document_id']}")
    if result["warning"]:
        print(f"! {result['warning']}", file=sys.stderr)
    return 0


def _cmd_verify(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seqs = [parse_document_id(i) for i in args.ids] or None
    result = registry.verify(conn, settings, seqs)
    print(render_verify_text(result))
    return 1 if result["problems"] else 0


def _cmd_reclassify(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    seqs = [parse_document_id(i) for i in args.ids]
    result = registry.reclassify(conn, settings, seqs or None, label=args.label)
    print(render_reclassify_text(result), end="")
    return 0


def _cmd_page_kinds_check(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    result = registry.page_kinds_check(conn, args.labels)
    print(render_page_kinds_text(result), end="")
    if result["accuracy"] < 0.95:
        raise UserError(
            "Точность ниже 95% — подберите пороги в settings.toml и выполните "
            "docreader reclassify"
        )
    return 0


def _cmd_read(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    if args.all and args.ids:
        raise UserError("Нельзя указать --all вместе с идентификаторами")
    seqs = [parse_document_id(i) for i in args.ids] or None
    result = reading.read_documents(
        conn, settings, seqs, all_documents=args.all, label=args.label
    )
    if result["run_id"] is None and not result["documents"]:
        print("Нечего читать: все документы прочитаны (перечитать: docreader read --all)")
        return 0
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_read_text(result))
    if result["interrupted"]:
        print("Прервано", file=sys.stderr)
        return 130
    return 0


NOTHING_TO_PARSE = (
    "Нечего разбирать: все документы разобраны (заново: docreader parse --all)"
)


def _cmd_parse(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:  # noqa: DR201 — до обзора (фича 15)
    if args.all and args.ids:
        raise UserError("Нельзя указать --all вместе с идентификаторами")
    seqs = [parse_document_id(i) for i in args.ids] or None
    result = parsing.parse_documents(
        conn, settings, seqs, all_documents=args.all, label=args.label
    )
    if result.run_id is None and not result.documents and not result.skipped:
        print(NOTHING_TO_PARSE)
        return 0
    if args.json:
        print(json.dumps(result.to_json(), ensure_ascii=False, indent=2))
    else:
        print(render_parse_text(result))
    if result.interrupted:
        print("Прервано", file=sys.stderr)
        return 130
    return 0  # noqa: DR201 — до обзора (фича 15)


def _cmd_extract(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    if args.all and args.ids:
        raise UserError("Нельзя указать --all вместе с идентификаторами")
    seqs = [parse_document_id(i) for i in args.ids] or None
    result = extraction.extract_documents(
        conn, settings, seqs, all_documents=args.all, label=args.label
    )
    if result.run_id is None and not result.documents and not result.skipped:
        print(NOTHING_TO_EXTRACT)
        return 0
    if args.json:
        print(json.dumps(result.to_json(), ensure_ascii=False, indent=2))
    else:
        print(render_extract_text(result))
    if result.interrupted:
        print("Прервано", file=sys.stderr)
        return 130
    if result.stopped is not None:
        return 2
    return 0




def _cmd_check(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    if args.ids and args.ids[0] == "summary":
        summary = summarize(conn, settings)
        print(
            render_check_summary_json(summary) if args.json
            else render_check_summary_text(summary)
        )
        return 0
    if args.ids and args.ids[0] == "queue":
        built = build_queue(
            conn, settings, args.ids[1:] or None, Path(args.out) if args.out else None
        )
        print(render_check_queue_json(built) if args.json else render_check_queue_text(built))
        return 0
    if args.ids and args.ids[0] == "report":
        if len(args.ids) > 1:
            raise UserError("check report: лишние аргументы")
        done = evaluation.check_report(conn, settings, label=args.label or "")
        print(render_check_report_json(done) if args.json else render_check_report_text(done))
        return 0
    if args.ids and args.ids[0] == "load":
        if len(args.ids) != 2:
            raise UserError("check load: укажите один файл ответов страницы очереди")
        loaded = load_answers(conn, settings, Path(args.ids[1]))
        print(json.dumps(loaded.to_json(), ensure_ascii=False, indent=2) if args.json
              else render_check_load_text(loaded))
        return 0
    if args.ids and args.ids[0] == "undo":
        if len(args.ids) != 3:
            raise UserError("check undo: укажите идентификатор документа и поле")
        doc = format_document_id(parse_document_id(args.ids[1]))
        undone = decisions.undo(conn, settings, doc, args.ids[2], None)
        print(render_check_undo_json(undone) if args.json else render_check_undo_text(undone))
        return 0
    if args.all and args.ids:
        raise UserError("Нельзя указать --all вместе с идентификаторами")
    ids = [format_document_id(parse_document_id(i)) for i in args.ids] or None
    report = run_checks(conn, settings, ids, all_=args.all, again=args.again)
    if args.json:
        print(json.dumps(report.to_json(), ensure_ascii=False, indent=2))
    elif report.run_id is None and not report.skipped:
        print("Нет договоров, которым нужна проверка: все проверки актуальны")
    else:
        print(render_check_text(report))
    return 0


def _cmd_index(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    if args.all and args.ids:
        raise UserError("Нельзя указать --all вместе с идентификаторами")
    seqs = [parse_document_id(i) for i in args.ids] or None
    result = indexing.index_documents(
        conn, settings, seqs, all_documents=args.all, label=args.label
    )
    if result.run_id is None and not result.documents and not result.skipped:
        print(NOTHING_TO_INDEX)
        return 0
    if args.json:
        print(json.dumps(result.to_json(), ensure_ascii=False, indent=2))
    else:
        print(render_index_text(result))
    if result.interrupted:
        print("Прервано", file=sys.stderr)
        return 130
    if result.stopped is not None:
        return 2
    return 0


NOTHING_TO_RECOGNIZE = (
    "Нечего распознавать: все страницы-сканы распознаны "
    "(заново: docreader recognize --all --force)"
)


def _print_recognize_progress(
    doc_id: str, page: int, done: int, total: int, seconds: float
) -> None:
    print(
        render_recognize_progress(doc_id, page, done, total, seconds),
        file=sys.stderr,
        flush=True,
    )


def parse_page_range(text: str) -> list[int]:
    """Parse `--pages`: «3» → [3], «2-3» → [2, 3]; anything else is a user error."""
    parts = text.split("-")
    if len(parts) in (1, 2) and all(p.isascii() and p.isdigit() for p in parts):
        first, last = int(parts[0]), int(parts[-1])
        if 1 <= first <= last:
            return list(range(first, last + 1))
    raise UserError(f"--pages {text}: укажите номер страницы или диапазон N-M, N ≤ M")


def _cmd_recognize(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seqs = [parse_document_id(i) for i in args.ids] or None
    pages = parse_page_range(args.pages) if args.pages is not None else None
    result = recognition.recognize_documents(
        conn,
        settings,
        seqs,
        all_documents=args.all,
        label=args.label,
        force=args.force,
        pages=pages,
        progress=_print_recognize_progress,
    )
    if result.run_id is None and not result.documents:
        print(NOTHING_TO_RECOGNIZE)
        return 0
    data = result.to_json()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(render_recognize_text(data))
    if result.interrupted:
        print("Прервано", file=sys.stderr)
        return 130
    return 0


def _cmd_text(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seq = parse_document_id(args.id)
    if args.find is not None:
        if args.page is not None:
            raise UserError("Укажите либо --page, либо --find")
        view = textview.find_phrase(conn, seq, args.find, with_context=not args.json)
        text = "" if args.json else render_find_text(view)
    elif args.page is None:
        view = textview.load_document_text(conn, seq)
        text = render_document_text(view)
    else:
        view = textview.load_page(conn, seq, args.page)
        text = render_page_text(view)
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
    else:
        print(text)
    return 0


def _cmd_outline(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seq = parse_document_id(args.id)
    outline = clauseview.load_outline(conn, seq)
    if args.json:
        print(json.dumps(outline.to_json(), ensure_ascii=False, indent=2))
    else:
        print(render_outline_text(outline))
    return 0


def _cmd_fields(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seq = parse_document_id(args.id)
    view = fieldview.load_fields(conn, seq)
    statuses = fieldview.load_statuses(conn, settings, view.document_id)
    if args.json:
        data = view.to_json()
        for item in data["fields"]:
            status = statuses.get(item["field"]) if statuses is not None else None
            item["status"] = status.to_json() if status is not None else None
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(render_fields_text(view, statuses))
    return 0


def _cmd_clause(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    seq, key = parse_clause_id(args.id)
    view = clauseview.load_clause(conn, seq, key, own=args.own)
    if args.json:
        print(json.dumps(view.to_json(), ensure_ascii=False, indent=2))
    else:
        print(render_clause_text(view))
    return 0


def _cmd_passage(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    view = passageview.load_passage(conn, args.id)
    if args.json:
        print(json.dumps(view.to_json(), ensure_ascii=False, indent=2))
    else:
        print(render_passage_text(view))
    return 0


def _check_passages(args: argparse.Namespace, settings: Settings) -> None:
    asking.check_passages(settings, args.passages)


def _text_exit(result: answer.Answer) -> int:
    return 1 if result.outcome == AnswerOutcome.FAILED else 0


def _table_exit(result: table_answer.TableAnswer) -> int:
    """The `ask-table` stderr message and exit code of a rejected or failed answer."""
    if result.outcome is TableOutcome.REJECTED:
        print(f"Запрос модели недопустим: {result.reason}", file=sys.stderr)
        return 1
    if result.outcome is TableOutcome.FAILED:
        print(f"Ошибка ответа модели: {result.reason}", file=sys.stderr)
        return 1
    return 0


def _print_table_answer(
    result: table_answer.TableAnswer, settings: Settings, as_json: bool
) -> int:
    if as_json:
        print(render_table_json(result))
    elif result.outcome not in (TableOutcome.REJECTED, TableOutcome.FAILED):
        print(render_table_text(result, settings.table.list_rows), end="")
    return _table_exit(result)


def _cmd_ask(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    if args.auto:
        return _cmd_ask_auto(args, settings, conn)
    if args.include_unreviewed:
        raise UserError("--include-unreviewed — только с --auto; по таблице — docreader ask-table")
    _check_passages(args, settings)
    if routing.counting_cue(args.question) is not None:  # feature 11, research R-6
        print(COUNTING_WARNING, file=sys.stderr)
    result = answer.ask(
        conn,
        settings,
        args.question,
        document_id=args.document,
        passages=args.passages,
    )
    if args.json:
        print(render_answer_json(result))
    else:
        print(render_answer_text(result), end="")
    return _text_exit(result)


def _cmd_ask_auto(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    """`ask --auto`: the route by cue words, then the output of that route (feature 11).

    The route and the answer come from `asking.ask_routed`, the order the screen uses too
    (feature 12f, research R-1).
    """
    routed = asking.ask_routed(
        conn,
        settings,
        args.question,
        args.document,
        passages=args.passages,
        include_unreviewed=args.include_unreviewed,
    )
    decision, notes = routed.decision, routed.notes
    table_result, text_result = routed.table, routed.text
    if table_result is not None:
        if args.json:
            print(render_routed_json(decision, notes, table_result.to_json()))
            return _table_exit(table_result)
        print("\n".join(render_route_lines(decision, notes)), end="\n\n")
        return _print_table_answer(table_result, settings, False)
    assert text_result is not None  # one of the two routes ran
    if args.json:
        print(render_routed_json(decision, notes, text_result.to_json()))
    else:
        print("\n".join(render_route_lines(decision, notes)), end="\n\n")
        print(render_answer_text(text_result), end="")
    return _text_exit(text_result)


def _cmd_ask_table(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    result = table_answer.ask_table(
        conn, settings, args.question, include_unreviewed=args.include_unreviewed
    )
    return _print_table_answer(result, settings, args.json)


def _cmd_search(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    result = search.search(
        conn,
        settings,
        args.query,
        rerank=False if args.no_rerank else None,
        results=args.results,
        document_id=args.document,
    )
    if args.json:
        print(json.dumps(result.to_json(), ensure_ascii=False, indent=2))
    else:
        print(render_search_text(result), end="")
    return 0


def _cmd_read_report(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    report = textview.reading_report(conn)
    if args.csv is not None:
        target = _write_report_csv(render_read_report_csv(report), args.csv, settings, "reading")
        print(f"Отчёт сохранён: {target}")
    elif args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif not report["documents"]:
        print(NO_READ_DOCUMENTS)
    else:
        print(render_read_report_text(report))
    return 0


def _write_report_csv(text: str, arg: str | None, settings: Settings, prefix: str) -> Path:
    """Write a CSV report with a BOM; without a path, into the reports folder.

    The report holds contract values, so an explicit path must lie inside the data folder
    and is never written over (F-001, feature 15); a generated name gets a counter. The
    path is returned as given, for the «Отчёт сохранён» line.
    """
    if arg:
        target = Path(arg)
        try:
            _write_new_file(inside_data_dir(target, settings.data_dir), text)
        except FileExistsError:
            raise UserError(
                f"Файл {target.name} уже есть — укажите другой путь, поверх не пишу"
            ) from None
        return target
    inside_data_dir(settings.reports_dir, settings.data_dir)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    number = 1
    while True:
        suffix = "" if number == 1 else f"-{number}"
        target = settings.reports_dir / f"{prefix}-{stamp}{suffix}.csv"
        try:
            _write_new_file(target, text)
        except FileExistsError:
            number += 1
            continue
        return target


def _write_new_file(target: Path, text: str) -> None:
    """Create `target` with a BOM, never over an existing file (FileExistsError).

    Other failures become a `UserError`; a file left half written is removed.
    """
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # also FileExistsError: a part of the folder path is a file
        raise UserError(f"Файл {target} не записан: {exc.strerror or exc}") from None
    try:
        fh = open(target, "x", encoding="utf-8-sig", newline="")
    except FileExistsError:
        raise
    except OSError as exc:
        raise UserError(f"Файл {target} не записан: {exc.strerror or exc}") from None
    try:
        with fh:
            fh.write(text)
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise UserError(f"Файл {target} не записан: {exc.strerror or exc}") from None


def _cmd_recognize_report(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    if args.review:
        pages = [asdict(page) for page in textview.recognition_review(conn, settings)]
        if args.csv is not None:
            target = _write_report_csv(
                render_review_csv(pages), args.csv, settings, "recognition-review"
            )
            print(f"Отчёт сохранён: {target}")
        elif args.json:
            print(json.dumps({"pages": pages}, ensure_ascii=False, indent=2))
        elif not pages:
            print(NO_REVIEW_PAGES)
        else:
            print(render_review_text(pages))
        return 0

    report = textview.recognition_report(conn, settings).to_json()
    if args.csv is not None:
        target = _write_report_csv(
            render_recognition_csv(report), args.csv, settings, "recognition"
        )
        print(f"Отчёт сохранён: {target}")
    elif args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif not report["documents"]:
        print(NO_SCAN_DOCUMENTS)
    else:
        print(render_recognition_table(report))
    return 0


def _cmd_recognize_eval(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    result = recognition_eval.run_eval(
        conn, settings, args.folder, label=args.label, diff=args.diff
    )
    data = result.to_json(with_diffs=args.diff)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(render_recognize_eval_text(data, str(result.report_path), with_diff=args.diff))
    return 0


def _review_build(data: bytes) -> str:
    """The build id of a review answers file (its cards are found by this id)."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise GoldFileError("файл ответов не читается: это не JSON в кодировке UTF-8") from None
    build = doc.get("build") if isinstance(doc, dict) else None
    if not isinstance(build, str) or not build:
        raise GoldFileError("в файле ответов нет поля build: сохраните ответы со страницы проверки")
    return build


def _file_label(path: Path, data_dir: Path) -> str:
    """The file name stored with the load: relative to the data folder when it is inside it."""
    try:
        return path.resolve().relative_to(data_dir.resolve()).as_posix()  # noqa: DR105 — до обзора (фича 15)
    except ValueError:
        return path.name


def _cmd_eval(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    if args.eval_command == "review":
        built = review.build_review(
            conn, settings, list(args.ids) or None, Path(args.out) if args.out else None
        )
        print(render_eval_review_json(built) if args.json else render_eval_review_text(built))
        return 0
    if args.eval_command == "fields":
        record = evaluation.compare_fields(
            conn, settings, label=args.label, source=args.source,
            from_file=Path(args.from_file) if args.from_file else None, field_set=args.fields,
        )
        print(render_eval_fields_json(record) if args.json else render_eval_fields_text(record))
        return 0
    if args.eval_command == "search":
        measured = evaluation.measure_search(
            conn, settings, label=args.label,
            from_file=Path(args.from_file) if args.from_file else None,
            data_dir=settings.data_dir,
        )
        print(render_eval_search_json(measured) if args.json else render_eval_search_text(measured))
        return 0
    handler = _EVAL_HANDLERS.get(args.eval_command)
    if handler is not None:
        return handler(args, settings, conn)
    if args.eval_command != "load":  # no subcommand given
        raise UserError("укажите команду группы eval, например: docreader eval load ФАЙЛ")
    path = Path(args.file)
    suffix = path.suffix.lower()
    if suffix not in {".csv", ".json"}:
        raise UserError("ожидается файл .csv (шаблон) или .json (ответы страницы проверки)")
    try:
        data = path.read_bytes()
    except OSError:
        raise UserError(f"файл не читается: {path}") from None
    if suffix == ".csv":
        registry = {row[0] for row in conn.execute("SELECT id FROM document").fetchall()}
        parsed = gold.parse_template(data, registry)
    else:
        cards = gold.find_build_cards(settings.data_dir, _review_build(data))
        parsed = gold.parse_review_answers(data, cards)
    report = gold.load(
        conn,
        parsed,
        file_name=_file_label(path, settings.data_dir),
        file_bytes=data,
        yes=args.yes,
    )
    if args.json:
        print(render_eval_load_json(parsed, report))
    else:
        print(render_eval_load_text(parsed, report))
    return 1 if report.needs_confirmation else 0


def _cmd_eval_template(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    registry = [r[0] for r in conn.execute("SELECT id FROM document ORDER BY id").fetchall()]
    if args.documents:
        wanted = [format_document_id(parse_document_id(d)) for d in args.documents]
        unknown = [d for d in wanted if d not in registry]
        if unknown:
            raise UserError(f"Документа нет в реестре: {', '.join(unknown)}")
        documents = sorted(set(wanted))
    else:
        documents = registry
    fields = {
        "prototype": catalog.PROTOTYPE, "queue1": catalog.QUEUE1,
        "all": catalog.PROTOTYPE + tuple(f for f in catalog.CATALOG if f not in catalog.PROTOTYPE),
    }[args.fields]
    path = evaluation.new_file_path(
        settings.data_dir, Path(args.out) if args.out else None, "template"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gold.write_template(fields, documents))
    label = evaluation.relative_label(path, settings.data_dir)
    if args.json:
        print(render_eval_template_json(label, len(documents), len(fields)))
    else:
        print(render_eval_template_text(label, len(documents), len(fields), args.fields))
    return 0


def _cmd_eval_blind(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    if args.blind_command == "pick":
        report = blind.run_pick(conn, settings.data_dir, again=args.again)
        print(
            render_eval_blind_pick_json(report) if args.json
            else render_eval_blind_pick_text(report)
        )
        return 0
    if args.blind_command == "report":
        result = blind.blind_report(conn, settings.data_dir, args.label)
        print(render_eval_blind_report_json(result) if args.json
              else render_eval_blind_report_text(result))
        return 0
    if args.blind_command != "load":
        raise UserError(
            "укажите команду: docreader eval blind pick, eval blind load ФАЙЛ или eval blind report"
        )
    path = Path(args.file)
    if path.suffix.lower() != ".csv":
        raise UserError("ожидается заполненный шаблон .csv")
    try:
        data = path.read_bytes()
    except OSError:
        raise UserError(f"файл не читается: {path}") from None
    parsed = blind.parse_blind_file(conn, data)
    loaded = gold.load(
        conn, parsed, file_name=_file_label(path, settings.data_dir), file_bytes=data,
        yes=args.yes,
    )
    print(render_eval_load_json(parsed, loaded) if args.json
          else render_eval_load_text(parsed, loaded))
    return 1 if loaded.needs_confirmation else 0


def _cmd_eval_highlight(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    if args.highlight_command == "pick":
        if args.count < 1:
            raise UserError("--count: целое ≥ 1")
        picked = highlight_eval.pick(conn, settings, count=args.count, seed=args.seed)
        for line in highlight_eval.pick_lines(picked, settings):
            print(line)
        return 0
    if args.highlight_command != "load":
        raise UserError(
            "укажите команду: docreader eval highlight pick или eval highlight load ФАЙЛ"
        )
    loaded_marks = highlight_eval.load(
        conn, settings, Path(args.file), label=args.label
    )
    for line in highlight_eval.load_lines(loaded_marks):
        print(line)
    return 0


def _cmd_eval_review_time(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    try:
        screen_seconds = parse_duration(args.screen)
        page_seconds = parse_duration(args.page)
    except ValueError as exc:
        raise UserError(str(exc)) from None
    record = evaluation.record_review_time(
        conn, settings, values=args.values, screen_seconds=screen_seconds,
        page_seconds=page_seconds, label=args.label,
    )
    print(json.dumps(record, ensure_ascii=False) if args.json
          else render_review_time_text(record))
    return 0


def _cmd_eval_results(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    rows = evaluation.list_results(conn, args.stage)
    print(render_eval_results_json(rows) if args.json else render_eval_results_text(rows))
    return 0


def _cmd_eval_show(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    shown = evaluation.show_record(
        conn, args.record, args.field, args.outcome, confirmed=args.confirmed
    )
    print(render_eval_show_json(shown) if args.json else render_eval_show_text(shown))
    return 0


def _cmd_eval_compare(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    report = evaluation.compare_records(conn, args.a, args.b)
    print(render_eval_compare_json(report) if args.json else render_eval_compare_text(report))
    return 0


def _cmd_eval_export(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    report = evaluation.export_results(
        conn, settings.data_dir, Path(args.out) if args.out else None
    )
    print(render_eval_export_json(report) if args.json else render_eval_export_text(report))
    return 0


def _cmd_eval_questions(
    args: argparse.Namespace, settings: Settings, conn: psycopg.Connection
) -> int:
    command = args.questions_command
    if command == "load":
        origin = questions.QuestionOrigin(args.origin) if args.origin else None
        loaded = questions.load_questions(
            conn, [Path(f) for f in args.files], settings.data_dir, origin
        )
        print(
            json.dumps(loaded.to_json(), ensure_ascii=False, indent=2) if args.json
            else render_eval_questions_load_text(loaded)
        )
        return 0
    if command == "generate":
        generated = questions.generate_questions(
            conn, settings.data_dir, Path(args.out) if args.out else None, args.false_premise
        )
        print(
            json.dumps(generated.to_json(), ensure_ascii=False, indent=2) if args.json
            else render_eval_questions_generate_text(generated)
        )
        return 0
    if command == "clauses":
        proposed = questions.propose_clauses(
            Path(args.answers), Path(args.questions), settings.data_dir,
            Path(args.out) if args.out else None,
        )
        print(
            json.dumps(proposed.to_json(), ensure_ascii=False, indent=2) if args.json
            else render_eval_questions_clauses_text(proposed)
        )
        return 0
    raise UserError("укажите команду: eval questions load, generate или clauses")


_Handler = Callable[[argparse.Namespace, Settings, psycopg.Connection], int]

_EVAL_HANDLERS: dict[str, _Handler] = {
    "template": _cmd_eval_template,
    "blind": _cmd_eval_blind,
    "highlight": _cmd_eval_highlight,
    "review-time": _cmd_eval_review_time,
    "results": _cmd_eval_results,
    "show": _cmd_eval_show,
    "compare": _cmd_eval_compare,
    "export": _cmd_eval_export,
    "questions": _cmd_eval_questions,
}


def _cmd_process(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    paths, ids = pipeline.split_arguments(args.items, Path.exists)
    request = pipeline.ProcessRequest(paths=paths, ids=ids, label=args.label)

    def on_event(event: pipeline.ProcessEvent) -> None:
        if args.json:
            print(process_event_json(event), flush=True)
            return
        line = render_process_progress(event)
        if line is not None:
            print(line, file=sys.stderr, flush=True)

    result = pipeline.process(conn, settings, request, on_event)
    if args.json:
        print(process_event_json(result), flush=True)
    else:
        print(render_process_summary(result))
    if result.outcome is pipeline.Outcome.INTERRUPTED:
        print("Прервано", file=sys.stderr)
    return pipeline.exit_code(result)


def _cmd_ui(args: argparse.Namespace, settings: Settings, conn: psycopg.Connection) -> int:
    from docreader import screen  # lazy: Gradio is imported only by this command

    port = args.port if args.port is not None else settings.screen.port
    if not 1024 <= port <= 65535:
        raise UserError("Порт должен быть от 1024 до 65535")
    if not screen.port_free(port):
        raise EnvironmentProblem(
            f"Порт {port} занят — укажите другой: docreader ui --port N "
            "или [screen] port в settings.toml"
        )
    screen.run(settings, port, args.open)
    return 0


_HANDLERS: dict[str, _Handler] = {
    "ui": _cmd_ui,
    "migrate": _cmd_migrate,
    "add": _cmd_add,
    "list": _cmd_list,
    "show": _cmd_show,
    "remove": _cmd_remove,
    "verify": _cmd_verify,
    "reclassify": _cmd_reclassify,
    "page-kinds-check": _cmd_page_kinds_check,
    "read": _cmd_read,
    "parse": _cmd_parse,
    "extract": _cmd_extract,
    "check": _cmd_check,
    "index": _cmd_index,
    "recognize": _cmd_recognize,
    "text": _cmd_text,
    "outline": _cmd_outline,
    "fields": _cmd_fields,
    "clause": _cmd_clause,
    "passage": _cmd_passage,
    "search": _cmd_search,
    "ask": _cmd_ask,
    "ask-table": _cmd_ask_table,
    "read-report": _cmd_read_report,
    "recognize-report": _cmd_recognize_report,
    "recognize-eval": _cmd_recognize_eval,
    "eval": _cmd_eval,
    "process": _cmd_process,
}


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # --help gives 0, argument errors give 1
        return exc.code if isinstance(exc.code, int) else 1
    if args.command is None:
        parser.print_help(sys.stderr)
        return 1

    try:
        settings = load_settings()
        conn = db.connect(settings)
        try:
            if args.command != "migrate":
                db.ensure_schema_current(conn)
            return _HANDLERS[args.command](args, settings, conn)
        finally:
            conn.close()
    except DocreaderError as exc:
        print(str(exc), file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("Прервано", file=sys.stderr)
        return 130
