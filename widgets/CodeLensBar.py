"""PyScribe widgets/CodeLensBar.py: Intelligent Code Navigation, Clean Code & Quick Actions Hub.

Combines real-time telemetry from radar with modern IDE productivity tools:
- Breadcrumbs (File › Class › Method) with 1-click symbol picker outline
- Clean Code Refactoring & Advanced AST Auto-formatting (both for selection and full file)
- High-quality Docstring & Comment Generator (for selection, current function, or entire file)
- Code Telemetry & Algorithmic Complexity HUD popup
- Instant Run Block / Selection in the integrated terminal
- Live AST syntax validation chip
- Project-wide symbol reference search
"""
from __future__ import annotations
from ui.designer import designer_form

import ast
import os
import re
from pathlib import Path
from typing import List, Tuple, Optional, Dict, Any

from design.icons import set_line_icon
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QToolButton,
    QApplication, QMessageBox, QDialog, QVBoxLayout
)


class CodeSymbol:
    """Represents a navigable AST symbol in the document."""
    def __init__(self, name: str, kind: str, line: int, end_line: int, parent_name: Optional[str] = None):
        self.name = name
        self.kind = kind  # 'class' or 'function' or 'method'
        self.line = line
        self.end_line = end_line
        self.parent_name = parent_name


class CommentStripper:
    """Removes comments from a file while keeping code and string literals intact."""

    #: Declarations that must survive the cleanup: they are directives, not prose.
    KEPT_DIRECTIVE_PREFIXES = ("#!", "# -*-", "# coding")

    @staticmethod
    def strip_comments(code: str, *, language: str = "py", line_comment: str = "#",
                       block_start: str = "", block_end: str = "",
                       string_delimiters: Tuple[str, ...] = ('"', "'")) -> Tuple[str, int]:
        """Return ``(stripped_code, removed_count)``.

        Python goes through ``tokenize`` so ``#`` inside strings and comments inside
        multi-line string literals are not touched. Other languages use a small
        scanner that understands their line and block comment markers.
        """
        if not code:
            return code, 0
        lang = (language or "").lower().lstrip(".")
        if lang in ("py", "python", "pyw", "pyi"):
            return CommentStripper._strip_python(code)
        return CommentStripper._strip_generic(
            code, line_comment or "", block_start or "", block_end or "",
            tuple(string_delimiters or ('"', "'")),
        )

    @staticmethod
    def _strip_python(code: str) -> Tuple[str, int]:
        import io
        import tokenize

        if not code.strip():
            return code, 0
        lines = code.splitlines()
        try:
            tokens = list(tokenize.generate_tokens(io.StringIO(code).readline))
        except (tokenize.TokenError, IndentationError, SyntaxError, ValueError):
            # Нечитаемый для tokenize код чистим общим сканером.
            return CommentStripper._strip_generic(code, "#", "", "", ('"', "'"))

        drop_lines = set()
        removed = 0
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            row, column = token.start
            if row - 1 >= len(lines):
                continue
            text = lines[row - 1]
            if CommentStripper._is_directive(text.strip()):
                continue
            removed += 1
            if not text[:column].strip():
                drop_lines.add(row - 1)
            else:
                lines[row - 1] = text[:column].rstrip()
        if not removed:
            return code, 0
        kept = [line for index, line in enumerate(lines) if index not in drop_lines]
        stripped = "\n".join(kept)
        if code.endswith("\n"):
            stripped += "\n"
        return stripped, removed

    @staticmethod
    def _strip_generic(code: str, line_comment: str, block_start: str, block_end: str,
                       string_delimiters: Tuple[str, ...]) -> Tuple[str, int]:
        quotes = {quote for quote in string_delimiters if quote} or {'"', "'"}
        if not line_comment and not (block_start and block_end):
            return code, 0

        out_lines = []
        removed = 0
        in_block = False
        raw_lines = code.split("\n")
        trailing_newline = code.endswith("\n")
        if trailing_newline and raw_lines and raw_lines[-1] == "":
            raw_lines.pop()
        for raw in raw_lines:
            text = ""
            touched = False
            index, length = 0, len(raw)
            while index < length:
                if in_block:
                    end = raw.find(block_end, index)
                    if end == -1:
                        index = length
                        break
                    index = end + len(block_end)
                    in_block = False
                    touched = True
                    continue
                char = raw[index]
                if block_start and raw.startswith(block_start, index):
                    end = raw.find(block_end, index + len(block_start))
                    touched = True
                    removed += 1
                    if end == -1:
                        in_block = True
                        index = length
                        break
                    index = end + len(block_end)
                    continue
                if line_comment and raw.startswith(line_comment, index):
                    touched = True
                    removed += 1
                    index = length
                    continue
                if char in quotes:
                    cursor = index + 1
                    while cursor < length:
                        if raw[cursor] == "\\":
                            cursor += 2
                            continue
                        if raw[cursor] == char:
                            cursor += 1
                            break
                        cursor += 1
                    text += raw[index:cursor]
                    index = cursor
                    continue
                text += char
                index += 1
            text = text.rstrip()
            if touched and not text.strip():
                continue  # строка состояла только из комментария
            out_lines.append(text)

        if in_block:
            return code, 0  # незакрытый блочный комментарий — файл не трогаем
        stripped = "\n".join(out_lines)
        if trailing_newline:
            stripped += "\n"
        return stripped, removed

    @classmethod
    def _is_directive(cls, stripped_line: str) -> bool:
        return stripped_line.startswith(cls.KEPT_DIRECTIVE_PREFIXES)


class CleanCodeRefactorer:
    """Python formatting through Black with a semantic guard."""

    @staticmethod
    def format_code(code: str, language: str = "py", path=None) -> str:
        if not code.strip() or language.lower().lstrip(".") not in {"py", "python", "pyw", "pyi"}:
            return code
        import black

        opts = {"string_normalization": False, "is_pyi": language.lower().lstrip(".") == "pyi"}
        if path:
            config_path = black.find_pyproject_toml((str(path),))
            if config_path:
                config = black.parse_pyproject_toml(config_path)
                if "line_length" in config:
                    opts["line_length"] = int(config["line_length"])
                if "target_version" in config:
                    opts["target_versions"] = {black.TargetVersion[v.upper()] for v in config["target_version"]}
        before = ast.dump(ast.parse(code))
        formatted = black.format_str(code, mode=black.Mode(**opts))
        if ast.dump(ast.parse(formatted)) != before:
            raise ValueError("Форматирование изменило бы содержимое программы.")
        return formatted


class DocumentationGenerator:
    """Generates structured, professional, context-rich docstrings and comments across languages."""

    VERBS = {
        'get': 'Возвращает',
        'fetch': 'Выполняет запрос и извлекает',
        'retrieve': 'Извлекает из хранилища',
        'find': 'Выполняет поиск и возвращает',
        'search': 'Ищет элементы по критериям',
        'set': 'Устанавливает новое значение для',
        'update': 'Обновляет параметры',
        'modify': 'Модифицирует состояние',
        'create': 'Создает и инициализирует новый экземпляр',
        'build': 'Конструирует объект',
        'make': 'Формирует',
        'generate': 'Генерирует',
        'delete': 'Удаляет',
        'remove': 'Удаляет из коллекции',
        'clear': 'Очищает содержимое',
        'is': 'Проверяет, является ли',
        'has': 'Проверяет наличие',
        'can': 'Проверяет возможность',
        'check': 'Выполняет валидацию и проверку',
        'validate': 'Проверяет корректность структуры и значений',
        'parse': 'Выполняет синтаксический разбор',
        'format': 'Форматирует представление',
        'render': 'Отрисовывает графические элементы',
        'handle': 'Обрабатывает событие или входящие данные',
        'on': 'Обработчик события для',
        'send': 'Отправляет сетевое сообщение или запрос',
        'post': 'Публикует данные',
        'save': 'Сохраняет состояние в постоянное хранилище',
        'write': 'Записывает данные в целевой поток или файл',
        'read': 'Считывает данные из ресурса',
        'load': 'Загружает и десериализует',
        'open': 'Открывает ресурс или дескриптор',
        'close': 'Закрывает и освобождает системные ресурсы',
        'start': 'Запускает процесс или таймер',
        'stop': 'Останавливает выполнение',
        'run': 'Выполняет запуск рабочего процесса',
        'execute': 'Исполняет команду или алгоритм',
        'calculate': 'Вычисляет расчетное значение',
        'compute': 'Рассчитывает параметры',
        'count': 'Подсчитывает количество',
        'convert': 'Преобразует входные данные в целевой формат',
        'transform': 'Трансформирует структуру данных',
        'reset': 'Сбрасывает в исходное состояние по умолчанию',
        'init': 'Инициализирует базовые компоненты',
        'apply': 'Применяет настройки или изменения',
        'sync': 'Синхронизирует состояние между компонентами',
        'register': 'Регистрирует новый обработчик или компонент',
        'unregister': 'Отменяет регистрацию компонента',
        'connect': 'Устанавливает соединение',
        'disconnect': 'Разрывает соединение',
        'emit': 'Инициирует генерацию сигнала или события',
        'dispatch': 'Диспетчеризует действие в обработчик',
        'process': 'Обрабатывает последовательность элементов',
        'filter': 'Фильтрует набор данных по условию',
        'sort': 'Выполняет сортировку элементов',
    }

    PARAM_DOCS = {
        ('path', 'file_path', 'filepath', 'filename'): 'Путь к целевому файлу или директории в файловой системе.',
        ('url', 'uri', 'endpoint'): 'Сетевой адрес или URL-эндпоинт для отправки запроса.',
        ('timeout',): 'Максимальное время ожидания ответа в секундах.',
        ('data', 'payload', 'body', 'content'): 'Полезная нагрузка или входные данные для обработки.',
        ('id', 'user_id', 'item_id', 'guid', 'uuid'): 'Уникальный идентификатор целевой сущности.',
        ('config', 'settings', 'options', 'params'): 'Словарь или объект параметров конфигурации.',
        ('callback', 'handler', 'func'): 'Функция обратного вызова, вызываемая по завершении операции.',
        ('limit', 'max_items', 'count', 'size'): 'Максимальное количество возвращаемых или обрабатываемых элементов.',
        ('offset', 'page', 'index', 'idx'): 'Смещение или индекс начального элемента для выборки.',
        ('force', 'override', 'overwrite'): 'Флаг принудительного выполнения без дополнительных подтверждений.',
        ('enabled', 'is_active', 'visible'): 'Флаг активации или отображения соответствующего режима.',
        ('context', 'ctx'): 'Контекст выполнения с метаданными операции.',
        ('encoding',): "Символьная кодировка текстовых данных (например, 'utf-8').",
        ('buffer',): 'Буфер бинарных данных для чтения или записи.',
        ('key',): 'Ключ доступа или идентификатор параметра.',
        ('name',): 'Имя или символьное обозначение объекта.',
        ('host',): 'Сетевой хост или IP-адрес удаленного сервера.',
        ('port',): 'Сетевой порт сервиса.',
    }

    @classmethod
    def describe_name(cls, name: str) -> str:
        words = re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\b)|\d+', name)
        words = [w.lower() for w in words] or [name.lower()]
        verb = words[0]
        rest = " ".join(words[1:]) if len(words) > 1 else ""
        if verb in cls.VERBS:
            action = cls.VERBS[verb]
            if rest:
                return f"{action} {rest}."
            return f"{action} соответствующий объект."
        return f"Выполняет операцию {name.replace('_', ' ')}."

    @classmethod
    def describe_param(cls, arg_name: str, type_str: str = "") -> str:
        clean = arg_name.lower().strip('_')
        for keys, desc in cls.PARAM_DOCS.items():
            if clean in keys:
                return desc
        words = re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\b)|\d+', clean)
        if words:
            return f"Параметр {clean.replace('_', ' ')}."
        return f"Значение аргумента `{arg_name}`."

    @staticmethod
    def _docstring(summary, sections, indent):
        if not sections:
            return f'{indent}"""{summary}"""'
        lines = [f'{indent}"""{summary}']
        for heading, entries in sections:
            lines.extend(("", f"{indent}{heading}:"))
            for entry in entries:
                escaped = entry.replace("\\", "\\\\").replace('"""', '\\"""')
                lines.append(f"{indent}    {escaped}")
        lines.append(f'{indent}"""')
        return "\n".join(lines)

    @classmethod
    def generate_function_docstring(cls, func_node, indent=""):
        args = func_node.args
        params = [(a, "") for a in (*args.posonlyargs, *args.args) if a.arg not in ("self", "cls")]
        if args.vararg:
            params.append((args.vararg, "*"))
        params.extend((arg, "") for arg in args.kwonlyargs)
        if args.kwarg:
            params.append((args.kwarg, "**"))
        sections = []
        if params:
            sections.append(("Args", [
                f"{prefix}{arg.arg}: {ast.unparse(arg.annotation) if arg.annotation else cls.describe_param(arg.arg)}"
                for arg, prefix in params
            ]))
        body = list(func_node.body)
        returns = yields = False
        raises = {}
        while body:
            node = body.pop()
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            body.extend(ast.iter_child_nodes(node))
            returns |= isinstance(node, ast.Return) and node.value is not None
            yields |= isinstance(node, (ast.Yield, ast.YieldFrom))
            if isinstance(node, ast.Raise) and node.exc:
                exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
                if isinstance(exc, (ast.Name, ast.Attribute)):
                    raises[ast.unparse(exc)] = None
        if yields:
            sections.append(("Yields", ["Элементы генератора."]))
        elif returns or (func_node.returns and ast.unparse(func_node.returns) != "None"):
            hint = ast.unparse(func_node.returns) if func_node.returns else "Значение, возвращаемое функцией."
            sections.append(("Returns", [hint]))
        if raises:
            sections.append(("Raises", list(reversed(raises))))
        return cls._docstring(cls.describe_name(func_node.name), sections, indent)

    @classmethod
    def generate_class_docstring(cls, class_node, indent=""):
        return cls._docstring(f"Класс {class_node.name}.", [], indent)

    @classmethod
    def document_python(cls, code, *, line=None, filename=""):
        """Insert documentation at the body start, preserving code and existing docstrings."""
        tree = ast.parse(code)
        lines = code.split("\n")
        offsets = [0]
        for text in lines:
            offsets.append(offsets[-1] + len(text) + 1)

        def first_line(node):
            decorators = getattr(node, "decorator_list", ())
            if not decorators:
                return node.lineno
            row = decorators[0].lineno - 1
            while row > 0 and not lines[row].lstrip().startswith("@"):
                row -= 1
            return row + 1

        scopes = [n for n in ast.walk(tree)
                  if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
        if line is not None:
            scopes = [n for n in scopes if first_line(n) <= line <= n.end_lineno]
            scopes = sorted(scopes, key=lambda n: (first_line(n), n.col_offset), reverse=True)[:1]

        edits = []
        if line is None and tree.body and ast.get_docstring(tree) is None:
            name = Path(filename).stem if filename else "Python"
            name = re.sub(r'[^\w .-]', '_', name)
            edits.append((offsets[first_line(tree.body[0]) - 1], f'"""Модуль {name}."""\n\n'))

        for node in scopes:
            if ast.get_docstring(node) is not None:
                continue
            first = node.body[0]
            row = first_line(first) - 1
            source_line = lines[row]
            leading = source_line[:len(source_line) - len(source_line.lstrip(" \t"))]
            prefix = source_line.encode("utf-8")[:first.col_offset].decode("utf-8")
            inline = bool(prefix.strip()) and row + 1 == first.lineno
            padding = leading + ("\t" if "\t" in leading else "    ") if inline else leading
            create = cls.generate_class_docstring if isinstance(node, ast.ClassDef) else cls.generate_function_docstring
            doc = create(node, padding)
            if inline:
                edits.append((offsets[row] + len(prefix), "\n" + doc + "\n" + padding))
            else:
                edits.append((offsets[row], doc + "\n"))

        for position, addition in sorted(edits, key=lambda item: item[0], reverse=True):
            code = code[:position] + addition + code[position:]
        if edits:
            ast.parse(code)
        return code

    @classmethod
    def generate_multilang_docstring(
        cls, name: str, kind: str, lang: str, params: List[str] = None, return_type: str = "", indent: str = ""
    ) -> str:
        """Create structured docstrings formatted for specific programming languages."""
        lang = (lang or "").lower().lstrip(".")
        params = params or []
        summary = cls.describe_name(name) if kind != 'class' else f"Класс `{name}`."

        if lang in ('js', 'ts', 'jsx', 'tsx'):
            lines = [f"{indent}/**", f"{indent} * {summary}"]
            if params:
                lines.append(f"{indent} *")
                for p in params:
                    desc = cls.describe_param(p)
                    lines.append(f"{indent} * @param {p} {desc}")
            if return_type or kind != 'class':
                lines.append(f"{indent} * @returns {return_type or 'Результат выполнения операции.'}")
            lines.append(f"{indent} */")
            return "\n".join(lines) + "\n"

        elif lang in ('c', 'cpp', 'cc', 'cxx', 'h', 'hpp', 'cs', 'csharp', 'java', 'kt', 'kotlin', 'php'):
            lines = [f"{indent}/**", f"{indent} * {summary}"]
            if params:
                for p in params:
                    desc = cls.describe_param(p)
                    lines.append(f"{indent} * @param {p} {desc}")
            if return_type or kind != 'class':
                lines.append(f"{indent} * @return {return_type or 'Результат выполнения.'}")
            lines.append(f"{indent} */")
            return "\n".join(lines) + "\n"

        elif lang in ('go', 'golang'):
            return f"{indent}// {name} {summary[0].lower() + summary[1:] if len(summary) > 1 else summary}\n"

        elif lang in ('rs', 'rust'):
            lines = [f"{indent}/// {summary}"]
            if params:
                lines.append(f"{indent}///")
                lines.append(f"{indent}/// # Arguments")
                for p in params:
                    desc = cls.describe_param(p)
                    lines.append(f"{indent}/// * `{p}` - {desc}")
            return "\n".join(lines) + "\n"

        else:
            return f"{indent}/* {summary} */\n"


@designer_form
class CompactOutlinePopup(QDialog):
    """Compact, scrollable symbol outline popup with instant search filtering."""
    def __init__(self, symbols: List[CodeSymbol], on_jump, parent=None, title_text="Структура файла"):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.symbols = sorted(symbols, key=lambda s: s.line)
        self.on_jump = on_jump
        self.setFixedSize(460, 360)
        self.setStyleSheet("""
            QDialog {
                background: #161B22;
                border: 1px solid #30363D;
                border-radius: 8px;
            }
            QLineEdit {
                background: #0D1117;
                border: 1px solid #30363D;
                border-radius: 6px;
                color: #FFFFFF;

                font-size: 13px;
                padding: 6px 10px;
            }
            QLineEdit:focus {
                border-color: #58A6FF;
            }
            QListWidget {
                background: transparent;
                border: none;
                color: #E6EDF3;

                font-size: 12px;
                outline: none;
            }
            QListWidget::item {
                padding: 6px 10px;
                border-radius: 4px;
            }
            QListWidget::item:hover {
                background: #21262D;
            }
            QListWidget::item:selected {
                background: #1F6FEB;
                color: #FFFFFF;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        title = QLabel(f"{title_text} ({len(self.symbols)})")
        title.setStyleSheet("font-weight: bold; color: #58A6FF; font-size: 12px;")
        top_row.addWidget(title)
        top_row.addStretch()
        hint = QLabel("Esc — закрыть · Enter — перейти")
        hint.setStyleSheet("color: #8B949E; font-size: 11px;")
        top_row.addWidget(hint)
        layout.addLayout(top_row)

        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setPlaceholderText("Фильтр: введите имя функции или класса…")
        self.search_input.textChanged.connect(self._filter_items)
        self.search_input.returnPressed.connect(self._select_current)
        layout.addWidget(self.search_input)

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.itemDoubleClicked.connect(self._on_item_activated)
        self.list_widget.itemClicked.connect(self._on_item_activated)
        layout.addWidget(self.list_widget, 1)

        self._populate_list("")
        QTimer.singleShot(0, self.search_input.setFocus)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Down:
            self.list_widget.setFocus()
            if self.list_widget.count() > 0 and self.list_widget.currentRow() == -1:
                self.list_widget.setCurrentRow(0)
            return
        elif event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def _filter_items(self, text: str):
        self._populate_list(text.strip().lower())

    def _populate_list(self, query: str):
        self.list_widget.clear()
        for sym in self.symbols:
            display_name = f"{sym.parent_name}.{sym.name}" if sym.parent_name else sym.name
            if query and query not in display_name.lower():
                continue
            icon = "⚙️" if sym.kind in ('class', 'struct', 'interface', 'trait', 'enum', 'type') else "🔹"
            kind_label = (
                "Класс" if sym.kind == 'class'
                else "Структура" if sym.kind == 'struct'
                else "Интерфейс" if sym.kind == 'interface'
                else "Трейт" if sym.kind == 'trait'
                else "Перечисление" if sym.kind == 'enum'
                else "Тип" if sym.kind == 'type'
                else "Метод" if sym.kind == 'method'
                else "Функция"
            )
            item_text = f"{icon}  {display_name}  ·  {kind_label} (стр. {sym.line})"
            item = QtWidgets.QListWidgetItem(item_text)
            item.setData(Qt.ItemDataRole.UserRole, sym.line)
            self.list_widget.addItem(item)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _select_current(self):
        item = self.list_widget.currentItem()
        if item:
            self._on_item_activated(item)

    def _on_item_activated(self, item):
        line = item.data(Qt.ItemDataRole.UserRole)
        if line and self.on_jump:
            self.on_jump(line)
        self.accept()


GENERIC_LANG_PATTERNS: Dict[str, List[Tuple[str, str]]] = {
    'js': [
        ('class', r'^\s*(?:export\s+(?:default\s+)?)?class\s+([A-Za-z0-9_$]+)'),
        ('interface', r'^\s*(?:export\s+)?interface\s+([A-Za-z0-9_$]+)'),
        ('function', r'^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*([A-Za-z0-9_$]+)\s*\('),
        ('function', r'^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z0-9_$]+)\s*=>'),
        ('method', r'^\s*(?:(?:public|private|protected|static|async|get|set)\s+)*([A-Za-z0-9_$]+)\s*\([^)]*\)\s*\{'),
    ],
    'cpp': [
        ('class', r'^\s*(?:class|struct)\s+([A-Za-z0-9_]+)(?:\s*:[^{]*)?\s*\{'),
        ('function', r'^\s*(?:[A-Za-z0-9_<>:*&]+\s+)+([A-Za-z0-9_]+)\s*\([^;{)]*\)\s*(?:const)?\s*\{'),
    ],
    'cs': [
        ('class', r'^\s*(?:(?:public|private|protected|internal|abstract|sealed|static|partial)\s+)*(?:class|struct|interface|record)\s+([A-Za-z0-9_]+)'),
        ('method', r'^\s*(?:(?:public|private|protected|internal|static|virtual|override|abstract|async)\s+)+[A-Za-z0-9_<>\[\],\s]+\s+([A-Za-z0-9_]+)\s*\('),
    ],
    'java': [
        ('class', r'^\s*(?:(?:public|private|protected|abstract|final|static)\s+)*(?:class|interface|enum|record)\s+([A-Za-z0-9_]+)'),
        ('method', r'^\s*(?:(?:public|private|protected|static|final|abstract|synchronized)\s+)+[A-Za-z0-9_<>\[\],\s]+\s+([A-Za-z0-9_]+)\s*\('),
    ],
    'go': [
        ('struct', r'^\s*type\s+([A-Za-z0-9_]+)\s+struct\s*\{'),
        ('interface', r'^\s*type\s+([A-Za-z0-9_]+)\s+interface\s*\{'),
        ('method', r'^\s*func\s*\([^)]+\)\s*([A-Za-z0-9_]+)\s*\('),
        ('function', r'^\s*func\s+([A-Za-z0-9_]+)\s*\('),
    ],
    'rust': [
        ('struct', r'^\s*(?:pub(?:\([^)]+\))?\s+)?(?:struct|enum|union)\s+([A-Za-z0-9_]+)'),
        ('trait', r'^\s*(?:pub(?:\([^)]+\))?\s+)?trait\s+([A-Za-z0-9_]+)'),
        ('class', r'^\s*(?:pub(?:\([^)]+\))?\s+)?impl(?:\s+[A-Za-z0-9_<>]+)?\s+(?:for\s+)?([A-Za-z0-9_]+)'),
        ('function', r'^\s*(?:pub(?:\([^)]+\))?\s+)?(?:async\s+)?fn\s+([A-Za-z0-9_]+)\s*\('),
    ],
    'php': [
        ('class', r'^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait)\s+([A-Za-z0-9_]+)'),
        ('method', r'^\s*(?:(?:public|protected|private|static|final)\s+)+function\s+([A-Za-z0-9_]+)\s*\('),
        ('function', r'^\s*function\s+([A-Za-z0-9_]+)\s*\('),
    ],
    'py': [
        ('class', r'^\s*class\s+([A-Za-z0-9_]+)'),
        ('function', r'^\s*(?:async\s+)?def\s+([A-Za-z0-9_]+)'),
    ],
}


@designer_form
class CodeLensBar(QFrame):
    """PyScribe CodeLens & Context Action Hub."""

    actionTriggered = pyqtSignal(str)

    def __init__(self, modern_editor, parent=None):
        super().__init__(parent)
        self.modern_editor = modern_editor
        self.editor = getattr(modern_editor, 'editor', modern_editor)
        self._symbols: List[CodeSymbol] = []
        self._syntax_error_line: Optional[int] = None
        self._current_scope = {"class": None, "function": None}
        self._parse_pending = True

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(200)
        self._debounce_timer.timeout.connect(self._refresh_lens)

        self._setup_ui()
        self._connect_signals()
        self._refresh_lens()

    def _setup_ui(self):
        self.setObjectName("codeLensBar")
        # Visual styling (row height, fonts, chip colours) lives in
        # design/theme.qss so the breadcrumb strip matches the status strip.

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 3)
        layout.setSpacing(6)

        # 1. Breadcrumbs: File
        self.file_btn = QToolButton()
        self.file_btn.setProperty("class", "lensCrumbBtn")
        self.file_btn.setText("Файл")
        set_line_icon(self.file_btn, "document", 14)
        self.file_btn.setToolTip("Outline")
        self.file_btn.clicked.connect(self._show_outline_menu)
        layout.addWidget(self.file_btn)

        # Divider 1
        self.div_class = QLabel("›")
        self.div_class.setProperty("class", "lensDivider")
        self.div_class.hide()
        layout.addWidget(self.div_class)

        # Breadcrumbs: Class
        self.class_btn = QToolButton()
        self.class_btn.setProperty("class", "lensCrumbBtn")
        self.class_btn.setToolTip("Классы")
        self.class_btn.hide()
        self.class_btn.clicked.connect(self._show_classes_menu)
        layout.addWidget(self.class_btn)

        # Divider 2
        self.div_func = QLabel("›")
        self.div_func.setProperty("class", "lensDivider")
        self.div_func.hide()
        layout.addWidget(self.div_func)

        # Breadcrumbs: Function/Method
        self.func_btn = QToolButton()
        self.func_btn.setProperty("class", "lensCrumbBtn")
        self.func_btn.setToolTip("Функции")
        self.func_btn.hide()
        self.func_btn.clicked.connect(self._show_functions_menu)
        layout.addWidget(self.func_btn)

        layout.addStretch(1)

        # 2. Markdown preview — only for .md files, sits in the lens row like a
        #    VS Code code lens action.
        self.preview_btn = QToolButton()
        self.preview_btn.setProperty("class", "lensActionBtn")
        self.preview_btn.setText("Предпросмотр")
        self.preview_btn.setToolTip("Открыть отрисованный Markdown (Ctrl+Shift+V)")
        self.preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_btn.clicked.connect(self._on_preview_clicked)
        self.preview_btn.hide()
        layout.addWidget(self.preview_btn)

        # 3. Syntax Status Chip
        self.syntax_badge = QToolButton()
        self._set_syntax_badge("Синтаксис ОК")
        self.syntax_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.syntax_badge.setToolTip("Статус синтаксиса Python. Нажмите, чтобы открыть компактную структуру (Outline) или перейти к ошибке.")
        self.syntax_badge.clicked.connect(self._on_syntax_badge_clicked)
        layout.addWidget(self.syntax_badge)

    def _connect_signals(self):
        if hasattr(self.editor, 'cursorPositionChanged'):
            self.editor.cursorPositionChanged.connect(self._schedule_cursor_refresh)
        if hasattr(self.editor, 'textChanged'):
            self.editor.textChanged.connect(self._schedule_parse_refresh)

    def _schedule_cursor_refresh(self):
        self._debounce_timer.start(80)

    def _schedule_parse_refresh(self):
        self._parse_pending = True
        self._debounce_timer.start(200)

    def _detect_language(self) -> str:
        """Detect language of current editor file."""
        lang = getattr(self.modern_editor, 'language', '') or getattr(self.editor, 'language', '')
        if lang:
            return str(lang).lower().strip().lstrip('.')
        filepath = getattr(self.modern_editor, 'file_path', None)
        if filepath:
            ext = os.path.splitext(filepath)[1].lstrip('.').lower()
            if ext:
                return ext
        return 'py'

    @staticmethod
    def _parse_generic_symbols_with_status(code: str, lang: str) -> Tuple[List[CodeSymbol], Optional[Dict[str, Any]]]:
        """Generic symbol parser using regex and brace balancing for JS/TS/C/C++/C#/Java/Go/Rust/PHP."""
        symbols = []
        syntax_error = None
        lang_norm = (lang or "").lower().strip().lstrip(".")

        if lang_norm in ('javascript', 'js', 'typescript', 'ts', 'jsx', 'tsx'):
            pattern_key = 'js'
        elif lang_norm in ('c', 'cpp', 'c++', 'h', 'hpp', 'cxx', 'cc'):
            pattern_key = 'cpp'
        elif lang_norm in ('c#', 'cs', 'csharp'):
            pattern_key = 'cs'
        elif lang_norm in ('java',):
            pattern_key = 'java'
        elif lang_norm in ('go', 'golang'):
            pattern_key = 'go'
        elif lang_norm in ('rust', 'rs'):
            pattern_key = 'rust'
        elif lang_norm in ('php',):
            pattern_key = 'php'
        elif lang_norm in ('py', 'python'):
            pattern_key = 'py'
        else:
            pattern_key = 'js'

        patterns = GENERIC_LANG_PATTERNS.get(pattern_key, GENERIC_LANG_PATTERNS['js'])
        lines = code.splitlines()

        open_braces = 0
        brace_stack = []
        first_unmatched_close = None
        python_class = None

        for idx, line in enumerate(lines):
            line_num = idx + 1
            stripped = line.strip()

            if stripped.startswith(('//', '#', '/*', '*', '*/')):
                continue

            matched = False
            for kind, pat in patterns:
                m = re.match(pat, line)
                if m:
                    sym_name = m.group(1)
                    parent = None
                    if brace_stack:
                        for _, p_idx in reversed(brace_stack):
                            if 0 <= p_idx < len(symbols) and symbols[p_idx].kind in ('class', 'struct', 'interface', 'trait'):
                                parent = symbols[p_idx].name
                                if kind == 'function':
                                    kind = 'method'
                                break
                    elif pattern_key == 'py' and python_class is not None:
                        line_indent = len(line) - len(line.lstrip())
                        class_indent, class_name = python_class
                        if line_indent > class_indent:
                            parent = class_name
                            if kind == 'function':
                                kind = 'method'

                    symbols.append(CodeSymbol(sym_name, kind, line_num, line_num + 5, parent))
                    if pattern_key == 'py' and kind == 'class':
                        python_class = (len(line) - len(line.lstrip()), sym_name)
                    matched = True
                    break

            if pattern_key != 'py':
                c_open = line.count('{')
                c_close = line.count('}')
                for _ in range(c_open):
                    open_braces += 1
                    brace_stack.append((line_num, len(symbols) - 1 if matched else -1))
                for _ in range(c_close):
                    open_braces -= 1
                    if open_braces < 0 and first_unmatched_close is None:
                        first_unmatched_close = line_num
                    if brace_stack:
                        b_line, b_sym_idx = brace_stack.pop()
                        if 0 <= b_sym_idx < len(symbols):
                            symbols[b_sym_idx].end_line = max(symbols[b_sym_idx].line, line_num)

        if pattern_key == 'py':
            declarations = {sym.line: sym for sym in symbols}
            scopes = []
            for line_num, line in enumerate(lines, 1):
                stripped = line.lstrip()
                if not stripped:
                    continue
                indent = len(line) - len(stripped)
                while scopes and scopes[-1][0] >= indent:
                    _, sym = scopes.pop()
                    sym.end_line = line_num - 1
                if line_num in declarations:
                    scopes.append((indent, declarations[line_num]))
            for _, sym in scopes:
                sym.end_line = len(lines)

        if pattern_key != 'py':
            if open_braces > 0 and brace_stack:
                unclosed_line = brace_stack[-1][0]
                syntax_error = {'line': unclosed_line, 'text': f"Незакрытая скобка {{ (стр. {unclosed_line})"}
            elif open_braces < 0:
                syntax_error = {'line': first_unmatched_close or 1, 'text': f"Лишняя скобка }} (стр. {first_unmatched_close or 1})"}

        return symbols, syntax_error

    def _refresh_lens(self):
        cursor = self.editor.textCursor()
        line = cursor.blockNumber() + 1

        # 1. Update file label
        filepath = getattr(self.modern_editor, 'file_path', None)
        filename = os.path.basename(filepath) if filepath else "Без имени"
        self.file_btn.setText(filename)

        # 1b. Markdown gets a preview action in the lens row; hidden otherwise.
        lang = self._detect_language()
        is_markdown = lang in ('md', 'markdown', 'mdown', 'mkd')
        self.preview_btn.setVisible(is_markdown)
        if is_markdown:
            self.syntax_badge.hide()
        else:
            self.syntax_badge.show()

        # Cursor movement only updates the active breadcrumb. Parsing the
        # document here used to synchronously invoke Tree-sitter on every
        # cursor move; its native parser could stall or crash the UI thread.
        if self._parse_pending:
            self._parse_pending = False
            self._schedule_symbol_analysis()

        # 3. Find current scope and telemetry
        curr_class = None
        curr_func = None
        for sym in self._symbols:
            if sym.line <= line <= sym.end_line:
                if sym.kind in ('class', 'struct', 'interface', 'trait'):
                    curr_class = sym.name
                elif sym.kind in ('function', 'method'):
                    curr_func = sym.name

        self._current_scope = {"class": curr_class, "function": curr_func}

        if curr_class:
            self.div_class.show()
            self.class_btn.setText(f"    {curr_class}    ")
            self.class_btn.show()
        else:
            self.div_class.hide()
            self.class_btn.hide()

        if curr_func:
            self.div_func.show()
            self.func_btn.setText(f"   {curr_func}()    ")
            self.func_btn.show()
        else:
            self.div_func.hide()
            self.func_btn.hide()

    def _on_preview_clicked(self):
        """Ask the workbench to open the rendered Markdown preview."""
        filepath = getattr(self.modern_editor, 'file_path', None)
        self.actionTriggered.emit("preview_markdown")
        window = getattr(self.modern_editor, 'main_window', None)
        if window is None:
            window = self.window()
        action = getattr(window, 'action_preview_markdown', None)
        if callable(action):
            try:
                action()
                return
            except Exception:
                pass
        # Fall back to opening the file through the file manager.
        manager = getattr(window, 'file_manager', None)
        if manager is not None and filepath and hasattr(manager, 'open_markdown_file'):
            manager.open_markdown_file(str(filepath))

    def _schedule_symbol_analysis(self):
        if getattr(self, "_symbol_analysis_busy", False):
            self._parse_pending = True
            return
        document = self.editor.document()
        key = self._detect_language(), document.revision()
        code = document.toPlainText()
        self._symbol_analysis_busy = True

        def ready(result):
            self._symbol_analysis_busy = False
            if key == (self._detect_language(), self.editor.document().revision()):
                self._parse_pending = False
                self._apply_symbols(result)
                self._refresh_lens()
            elif not self._debounce_timer.isActive():
                self._schedule_parse_refresh()

        from services.background import run_async
        run_async(lambda: CodeLensBar._analyze_symbols(code, key[0]), on_done=ready,
                  on_error=lambda _: ready(([], None, "Синтаксис", "")))

    @classmethod
    def _analyze_symbols(cls, code: str, lang: str):
        if not code.strip():
            return [], None, "Синтаксис", ""

        if lang in ('py', 'python'):
            try:
                tree = ast.parse(code)
            except SyntaxError as exc:
                line = exc.lineno or 1
                symbols, _ = cls._parse_generic_symbols_with_status(code, 'py')
                return symbols, line, f"Синтаксис: строка {line}", ""

            symbols = []
            methods = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    symbols.append(CodeSymbol(node.name, 'class', node.lineno, node.end_lineno))
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            methods.add(item)
                            symbols.append(CodeSymbol(item.name, 'method', item.lineno, item.end_lineno, node.name))
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node not in methods:
                    symbols.append(CodeSymbol(node.name, 'function', node.lineno, node.end_lineno))
            return symbols, None, "Python OK", ""

        symbols, error = cls._parse_generic_symbols_with_status(code, lang)
        if error:
            return symbols, error['line'], error['text'], "Обнаружен дисбаланс фигурных скобок."
        return symbols, None, f"{lang.upper()} · скобки OK", "Проверен баланс фигурных скобок."

    def _apply_symbols(self, result):
        self._symbols, self._syntax_error_line, status, tooltip = result
        self._set_syntax_badge(status, error=self._syntax_error_line is not None)
        self.syntax_badge.setToolTip(tooltip or "Outline")

    def _set_syntax_badge(self, text, *, error=False):
        self.syntax_badge.setText(text)
        self.syntax_badge.setObjectName("syntaxStatusErr" if error else "syntaxStatusGood")
        self.syntax_badge.setStyleSheet("")
        set_line_icon(self.syntax_badge, "warning" if error else "check", size=12)

    def _on_syntax_badge_clicked(self):
        if self._syntax_error_line:
            self._jump_to_line(self._syntax_error_line)
        else:
            self._show_outline_menu()

    def _jump_to_line(self, line: int):
        cursor = self.editor.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Down, QtGui.QTextCursor.MoveMode.MoveAnchor, max(0, line - 1))
        self.editor.setTextCursor(cursor)
        self.editor.setFocus()
        self.editor.centerCursor()

    def _show_outline_menu(self):
        if not self._symbols:
            QMessageBox.information(self, "Структура файла", "В текущем файле не найдено объявлений классов или функций.")
            return
        popup = CompactOutlinePopup(self._symbols, self._jump_to_line, self, "Структура файла (Outline)")
        pt = self.syntax_badge.mapToGlobal(QtCore.QPoint(0, self.syntax_badge.height() + 4))
        screen_geo = (QApplication.screenAt(pt) or self.screen()).availableGeometry()
        if pt.x() + popup.width() > screen_geo.right():
            pt.setX(screen_geo.right() - popup.width() - 10)
        if pt.y() + popup.height() > screen_geo.bottom():
            pt.setY(pt.y() - popup.height() - self.syntax_badge.height() - 8)
        popup.move(pt)
        popup.exec()

    def _show_classes_menu(self):
        classes = [s for s in self._symbols if s.kind in ('class', 'struct', 'interface', 'trait')]
        if not classes:
            return
        popup = CompactOutlinePopup(classes, self._jump_to_line, self, "Классы и структуры")
        pt = self.class_btn.mapToGlobal(QtCore.QPoint(0, self.class_btn.height() + 4))
        popup.move(pt)
        popup.exec()

    def _show_functions_menu(self):
        funcs = [s for s in self._symbols if s.kind in ('function', 'method')]
        if not funcs:
            return
        popup = CompactOutlinePopup(funcs, self._jump_to_line, self, "Функции и методы")
        pt = self.func_btn.mapToGlobal(QtCore.QPoint(0, self.func_btn.height() + 4))
        popup.move(pt)
        popup.exec()

    def run_current_block(self):
        """Execute the current selection or current function in the integrated terminal."""
        cursor = self.editor.textCursor()
        selected = cursor.selectedText().replace('\u2029', '\n').strip()

        code_to_run = selected
        target_name = "выделенного фрагмента"
        if not code_to_run:
            line = cursor.blockNumber() + 1
            for sym in self._symbols:
                if sym.kind in ('function', 'method') and sym.line <= line <= sym.end_line:
                    lines = self.editor.toPlainText().splitlines()
                    code_to_run = "\n".join(lines[sym.line - 1:sym.end_line])
                    target_name = f"функции {sym.name}()"
                    break

        if not code_to_run:
            code_to_run = cursor.block().text().strip()
            target_name = "текущей строки"

        if not code_to_run:
            QMessageBox.information(self, "Запуск блока", "Нет выделенного кода или активной функции для выполнения.")
            return

        main_win = self.window()
        console_widget = getattr(main_win, 'console_widget', None)
        if console_widget:
            if hasattr(main_win, 'set_console_visibility'):
                main_win.set_console_visibility(True)
            if hasattr(console_widget, 'set_current_tab'):
                console_widget.set_current_tab("Терминал")
            terminal = console_widget.get_terminal()
            if terminal and hasattr(terminal, 'tabs'):
                current_tab = getattr(terminal, '_current', lambda: None)()
                if current_tab:
                    escaped = code_to_run.replace('"', '\\"').replace('\n', '; ')
                    cmd = f'python -c "{escaped}"'
                    current_tab.execute_command(cmd)
                    return

        QMessageBox.information(self, "Запуск блока", f"Код {target_name} отправлен на выполнение:\n\n{code_to_run[:200]}")

    def _replace_document(self, text):
        cursor = self.editor.textCursor()
        line, column = cursor.blockNumber(), cursor.positionInBlock()
        cursor.beginEditBlock()
        cursor.select(QtGui.QTextCursor.SelectionType.Document)
        cursor.insertText(text)
        cursor.endEditBlock()
        document = self.editor.document()
        block = document.findBlockByNumber(min(line, document.blockCount() - 1))
        cursor.setPosition(block.position() + min(column, block.length() - 1))
        self.editor.setTextCursor(cursor)

    def _format_message(self, message):
        window = self.window()
        status = getattr(window, "status_bar", None)
        if status is not None:
            status.showMessage(message, 4000)

    def format_entire_file(self, *, quiet=False):
        text = self.editor.toPlainText()
        try:
            formatted = CleanCodeRefactorer.format_code(
                text, self._detect_language(), getattr(self.modern_editor, "file_path", None)
            )
        except (ValueError, SyntaxError, OSError, ImportError, KeyError) as exc:
            if not quiet:
                self._format_message(f"Форматирование: {exc}")
            return False
        if formatted != text:
            self._replace_document(formatted)
            return True
        return False

    def format_selection(self):
        from textwrap import dedent, indent

        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            self.format_entire_file()
            return
        text = self.editor.toPlainText()
        document = self.editor.document()
        first = document.findBlock(cursor.selectionStart())
        end = cursor.selectionEnd()
        last = document.findBlock(end - 1)
        fragment_cursor = QtGui.QTextCursor(first)
        fragment_cursor.setPosition(last.position() + last.length() - 1,
                                    QtGui.QTextCursor.MoveMode.KeepAnchor)
        original = fragment_cursor.selectedText().replace("\u2029", "\n")
        fragment = dedent(original)
        padding = original[:len(original) - len(original.lstrip(" \t"))]
        try:
            formatted = CleanCodeRefactorer.format_code(
                fragment, self._detect_language(), getattr(self.modern_editor, "file_path", None)
            )
            replacement = indent(formatted.rstrip("\n"), padding)
            left = QtGui.QTextCursor(document)
            left.setPosition(first.position(), QtGui.QTextCursor.MoveMode.KeepAnchor)
            left_text = left.selectedText().replace("\u2029", "\n")
            right = QtGui.QTextCursor(document)
            right.setPosition(fragment_cursor.selectionEnd())
            right.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
            right_text = right.selectedText().replace("\u2029", "\n")
            if self._detect_language() not in ("py", "python", "pyw", "pyi"):
                return
            if ast.dump(ast.parse(left_text + replacement + right_text)) != ast.dump(ast.parse(text)):
                raise ValueError("Выдели самостоятельный блок Python.")
        except (ValueError, SyntaxError, OSError, ImportError, KeyError) as exc:
            self._format_message(f"Форматирование: {exc}")
            return
        if replacement != original:
            fragment_cursor.insertText(replacement)
            self.editor.setTextCursor(fragment_cursor)

    def _comment_syntax(self) -> Tuple[str, str, str, Tuple[str, ...]]:
        config = (getattr(self.editor, "language_config", None)
                  or getattr(self.modern_editor, "language_config", None))
        defaults = {'"', "'"}
        return (
            getattr(config, "line_comment", "") or "",
            getattr(config, "block_comment_start", "") or "",
            getattr(config, "block_comment_end", "") or "",
            tuple(getattr(config, "string_delimiters", None) or defaults),
        )

    def remove_all_comments(self):
        """Remove every comment from the file, keeping strings and code intact."""
        text = self.editor.toPlainText()
        if not text.strip():
            return False
        line_comment, block_start, block_end, delimiters = self._comment_syntax()
        stripped, removed = CommentStripper.strip_comments(
            text,
            language=self._detect_language(),
            line_comment=line_comment,
            block_start=block_start,
            block_end=block_end,
            string_delimiters=delimiters,
        )
        if not removed:
            self._format_message("Комментарии: в файле нет ни одного комментария.")
            return False
        self._replace_document(stripped)
        self._format_message(f"Комментарии: удалено — {removed}.")
        return True

    def generate_docstring_current(self):
        """Generate high-quality documentation for the function or class under cursor, or selected block."""
        cursor = self.editor.textCursor()
        line_idx = cursor.blockNumber() + 1
        code = self.editor.toPlainText()
        lang = self._detect_language()

        if lang in ("py", "python", "pyw", "pyi"):
            self._document_python(code, line=line_idx)
            return

        # 3. Multi-language or generic symbol fallback
        target_sym = None
        for sym in sorted(self._symbols, key=lambda s: (s.line <= line_idx <= max(s.line, s.end_line), -s.line), reverse=True):
            if sym.line <= line_idx <= max(sym.line, sym.end_line):
                target_sym = sym
                break

        if not target_sym:
            for sym in self._symbols:
                if sym.line == line_idx:
                    target_sym = sym
                    break

        if target_sym:
            lines = code.splitlines()
            if target_sym.line - 1 < len(lines):
                target_line = lines[target_sym.line - 1]
                indent = " " * (len(target_line) - len(target_line.lstrip()))
                params = []
                param_m = re.search(r'\((.*?)\)', target_line)
                if param_m:
                    raw_args = param_m.group(1).split(',')
                    for a in raw_args:
                        a_clean = a.strip()
                        if a_clean and a_clean not in ('self', 'cls', 'this'):
                            p_name = a_clean.split(':')[0].split('=')[0].strip().split()[-1].lstrip('*&')
                            if p_name and p_name.isidentifier():
                                params.append(p_name)

                if target_sym.line > 1 and lines[target_sym.line - 2].strip().startswith(("*/", "///", "//", "#", "--")):
                    return
                doc = DocumentationGenerator.generate_multilang_docstring(
                    target_sym.name, target_sym.kind, lang, params, indent=indent
                )
                lines[target_sym.line - 1:target_sym.line - 1] = doc.rstrip("\n").splitlines()
                self._replace_document("\n".join(lines) + ("\n" if code.endswith("\n") else ""))
                return

        self._format_message("Помести курсор внутрь функции или класса.")

    def _document_python(self, code, *, line=None):
        try:
            updated = DocumentationGenerator.document_python(
                code, line=line, filename=str(getattr(self.modern_editor, "file_path", "") or "")
            )
        except SyntaxError as exc:
            self._format_message(f"Docstrings: проверь синтаксис в строке {exc.lineno}.")
            return
        if updated != code:
            self._replace_document(updated)
        else:
            self._format_message("Нет функций или классов без docstring.")

    def generate_docstrings_entire_file(self):
        """Generate high-quality documentation for all classes, functions and module in the entire file."""
        code = self.editor.toPlainText()
        if not code.strip():
            return

        lang = self._detect_language()
        if lang in ("py", "python", "pyw", "pyi"):
            self._document_python(code)
            return

        # Multi-language or generic symbol fallback
        if not self._symbols:
            self._apply_symbols(self._analyze_symbols(code, lang))
        if not self._symbols:
            QMessageBox.information(self, "Документирование", "В файле не найдено функций или классов для документирования.")
            return

        lines = code.splitlines()
        syms_sorted = sorted(self._symbols, key=lambda s: s.line, reverse=True)
        count = 0

        for sym in syms_sorted:
            line_idx = sym.line - 1
            if line_idx >= len(lines):
                continue

            prev_idx = line_idx - 1
            if prev_idx >= 0 and any(lines[prev_idx].strip().startswith(p) for p in ('*/', '///', '//', '*', '#', '"""', "'''")):
                continue

            target_line = lines[line_idx]
            indent = " " * (len(target_line) - len(target_line.lstrip()))
            params = []
            param_m = re.search(r'\((.*?)\)', target_line)
            if param_m:
                raw_args = param_m.group(1).split(',')
                for a in raw_args:
                    a_clean = a.strip()
                    if a_clean and a_clean not in ('self', 'cls', 'this'):
                        p_name = a_clean.split(':')[0].split('=')[0].strip().split()[-1].lstrip('*&')
                        if p_name and p_name.isidentifier():
                            params.append(p_name)

            doc = DocumentationGenerator.generate_multilang_docstring(
                sym.name, sym.kind, lang, params, indent=indent
            )
            doc_lines = doc.rstrip('\n').splitlines()
            for dl in reversed(doc_lines):
                lines.insert(line_idx, dl)
            count += 1

        if count == 0:
            QMessageBox.information(self, "Документирование", "Все функции и классы в файле уже имеют описания!")
            return

        self._replace_document("\n".join(lines) + ("\n" if code.endswith("\n") else ""))

    def find_symbol_references(self):
        """Find occurrences of the word/symbol under cursor in the current project."""
        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            cursor.select(QtGui.QTextCursor.SelectionType.WordUnderCursor)
        word = cursor.selectedText().strip()

        if not word:
            return

        main_win = self.window()
        search_panel = getattr(main_win, 'search_panel', None)
        # SearchPanel exposes ``query`` (a QLineEdit) and ``search()``.
        if search_panel is not None and hasattr(search_panel, 'query'):
            if hasattr(main_win, 'activity_bar'):
                main_win.activity_bar.set_activity("search")
            search_panel.query.setText(word)
            if hasattr(search_panel, 'search'):
                search_panel.search()
            return

        # Fallback: in-file find bar.
        if hasattr(self.modern_editor, 'show_find_bar'):
            self.modern_editor.show_find_bar()
            find_bar = getattr(self.modern_editor, 'find_bar', None)
            if find_bar is not None:
                find_bar.find_input.setText(word)
                find_bar.find_next()
