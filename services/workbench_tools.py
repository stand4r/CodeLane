"""Tool schemas and access requirements for Kvelyra's workbench."""
import os


def choice(*values):
    return {"type": "string", "enum": list(values)}


TEXT = {"type": "string"}
NUMBER = {"type": "integer", "minimum": 1}
GRAPH_MODE = choice("modules", "classes", "functions", "variables", "binaries", "imports", "exports")

_DEFAULT_BROWSER = (
    "браузер Windows по умолчанию" if os.name == "nt" else "браузер по умолчанию"
)
TOOLS = {
    "test_results": ("read", "Прочитать результаты последнего запуска pytest в панели тестов текущего проекта.",
                     {"failed_only": {"type": "boolean"}, "offset": NUMBER, "limit": NUMBER}, []),
    "preview_document": ("read", "Открыть HTML или Markdown во встроенном предпросмотре. Учитывает правки в открытом редакторе.",
                         {"path": TEXT}, ["path"]),
    "git_read": ("read", "Получить статус, diff, историю или ветки Git открытого проекта.",
                 {"action": choice("status", "diff", "log", "branches"), "path": TEXT,
                  "staged": {"type": "boolean"}}, ["action"]),
    "git_change": ("write", "Добавить или снять с индекса файл Git либо создать локальный коммит из индекса.",
                   {"action": choice("stage", "unstage", "commit"), "path": TEXT, "message": TEXT}, ["action"]),
    "explorer_reveal": ("read", "Выделить файл или папку в Проводнике проекта.",
                        {"path": TEXT}, ["path"]),
    "explorer_open": ("read", "Открыть файл проекта в подходящей вкладке Kvelyra.",
                       {"path": TEXT}, ["path"]),
    "explorer_edit": ("write", "Создать папку, удалить, переименовать или переместить путь проекта. "
                               "move требует destination, для папки при delete нужен recursive=true.",
                      {"action": choice("mkdir", "move", "delete"), "path": TEXT, "destination": TEXT,
                       "recursive": {"type": "boolean"}},
                      ["action", "path"]),
    "editor_control": ("read", "Выбрать или закрыть сохранённую вкладку с файлом, разделить редактор или объединить панели.",
                       {"action": choice("select", "close", "split_right", "split_down", "merge"), "path": TEXT},
                       ["action"]),
    "editor_save": ("write", "Сохранить изменённую вкладку указанного файла проекта.", {"path": TEXT}, ["path"]),
    "browser_control": ("full", f"Открыть {_DEFAULT_BROWSER} (new или home). "
                                "Назад, вперёд, обновить и вкладки системный браузер не принимает.",
                        {"action": choice("new", "select", "close", "back", "forward", "reload", "home"),
                         "tab": NUMBER}, ["action"]),
    "browser_read": ("read", "Недоступно: страница открыта в системном браузере, её текст отсюда не читается.",
                     {}, []),
    "browser_search": ("full", f"Открыть поисковый запрос в {_DEFAULT_BROWSER}. Текст страницы отсюда не читается.",
                       {"query": TEXT}, ["query"]),
    "analysis_details": ("read", "Данные анализатора проекта: ошибки, символы или зависимости. Для фильтра задавай путь относительно проекта.",
                         {"section": choice("summary", "issues", "symbols", "dependencies"), "path": TEXT,
                          "limit": NUMBER, "offset": NUMBER}, ["section"]),
    "dependency_graph": ("read", "Прочитать граф проекта или показать его во вкладке. offset с 1.",
                         {"mode": GRAPH_MODE, "show": {"type": "boolean"}, "limit": NUMBER,
                          "offset": NUMBER}, []),
    "lsp_query": ("read", "LSP и резервные анализаторы: статус, структура, определение или ссылки. Строка и столбец с 1.",
                  {"action": choice("status", "outline", "definition", "references"),
                   "path": TEXT, "line": NUMBER, "column": NUMBER, "symbol": TEXT}, ["action", "path"]),
    "todo_list": ("read", "Прочитать доску задач проекта.", {"limit": NUMBER, "offset": NUMBER}, []),
    "todo_edit": ("write", "Создать, изменить или удалить задачу проекта. Для update/remove нужен id. "
                  "path + symbol привязывают задачу к объекту кода (Class.method), path + line — к месту в файле.",
                  {"action": choice("add", "update", "remove"), "id": TEXT, "title": TEXT,
                   "details": TEXT, "priority": choice("urgent", "high", "medium", "low"),
                   "status": choice("todo", "doing", "done"), "path": TEXT,
                   "line": NUMBER, "symbol": TEXT}, ["action"]),
    "project_config": ("read", "Прочитать настройки открытого проекта.", {}, []),
    "project_config_edit": ("write", "Обновить название, описание, команду запуска или активные анализаторы.",
                            {"name": TEXT, "description": TEXT, "launch_command": TEXT,
                             "analyzers": {"type": "array", "uniqueItems": True,
                                           "items": choice("structure", "dependencies", "health")}}, []),
    "terminal_output": ("read", "Прочитать хвост вывода активного терминала, состояние процесса и список вкладок.",
                        {"lines": NUMBER, "tab": NUMBER}, []),
    "terminal_control": ("command", "Показать терминал, управлять вкладками, очистить вывод или прервать команду. tab с 1.",
                         {"action": choice("show", "new", "select", "close", "clear", "interrupt"),
                          "tab": NUMBER}, ["action"]),
    "terminal_execute": ("command", "Запустить команду в видимой вкладке терминала. wait_seconds=0 возвращает подтверждение старта; при ожидании возвращает вывод и код выхода.",
                         {"command": TEXT, "wait_seconds": {"type": "integer", "minimum": 0, "maximum": 90}}, ["command"]),
    "workbench_control": (
        "command",
        "Управлять интерфейсом Kvelyra напрямую, без мыши и снимков экрана: "
        "панели, редактор, терминал, сохранение и запуск файла. "
        "Адрес и поиск открываются в "
        + ("браузере Windows по умолчанию. " if os.name == "nt" else "браузере по умолчанию. ")
        + "Файл с путём создавай через write_file. Вкладки — "
        "editor_control и terminal_control. "
        "computer_control не используй для самого Kvelyra.",
        {"action": choice(
            "show_explorer", "show_search", "show_git", "show_todo", "show_intelligence",
            "show_settings", "show_extensions", "show_browser", "show_documentation",
            "show_problems", "show_terminal", "hide_terminal", "toggle_sidebar",
            "save_all", "run_file", "new_file", "close_file", "next_tab", "previous_tab",
            "command_palette", "zoom_in", "zoom_out", "goto_line", "undo", "redo",
            "toggle_comment", "duplicate_line", "delete_line", "save_file",
            "goto_symbol", "quick_open", "focus_editor",
        ), "line": NUMBER},
        ["action"],
    ),
    "read_log": ("read", "Прочитать хвост журнала Kvelyra. Выбери application, activity или crash.",
                 {"kind": choice("application", "activity", "crash"), "lines": NUMBER}, ["kind"]),
}
