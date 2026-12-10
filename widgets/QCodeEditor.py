from ui.designer import designer_form
from core.activity_log import record_action
from core.logging_config import get_logger
import re
from bisect import bisect_left
from pathlib import Path
from typing import List, Tuple, Optional, Any
import re
from enum import Enum

from design.colors import workbench_accent
from design.icons import line_icon, set_line_icon
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt, pyqtSignal, QPoint, QTimer, QRect, QSize
from PyQt6.QtGui import QColor, QSyntaxHighlighter, QFont, QTextCursor, QKeySequence, QTextCharFormat, QPainter, QPen, QMouseEvent, QWheelEvent, QTextDocument, QPaintEvent
from PyQt6.QtWidgets import QCompleter, QPlainTextEdit, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QApplication, QTextEdit, QFrame
from PyQt6.QtGui import QShortcut
from core.language_services import *
def _ui_font(point_size: int = 9, **kwargs):
    """Interface font for painters (normal width, not the condensed default)."""
    try:
        from app.styling import ui_qfont
        return ui_qfont(point_size, **kwargs)
    except Exception:
        return QFont("Inter", point_size)


def _ui_font_family() -> str:
    """Interface font for painter-built QFont objects (falls back gracefully)."""
    try:
        from app.styling import ui_font_family
        return ui_font_family()
    except Exception:
        return "Inter"
try:
    from pygments import lex
    from pygments.lexers import get_lexer_for_filename, get_lexer_by_name
    from pygments.token import Token
except ImportError:
    lex = get_lexer_for_filename = get_lexer_by_name = None
    Token = None
try:
    from core.workspace_index import WorkspaceIndex
except ImportError:
    WorkspaceIndex = None

try:
    from widgets.FindReplaceBar import FindReplaceBar
    from widgets.CodeLensBar import CodeLensBar
except ImportError:
    # pyrefly: ignore[missing-import]
    from FindReplaceBar import FindReplaceBar
    # pyrefly: ignore[missing-import]
    from CodeLensBar import CodeLensBar

class SelectionMode(Enum):
    """Режимы выделения текста"""
    NORMAL = "normal"
    RECTANGLE = "rectangle"


@designer_form
class EnhancedTextEdit(QPlainTextEdit):
    """Улучшенный текстовый редактор с поддержкой прямоугольного выделения"""
    
    rectangleSelectionChanged = pyqtSignal(bool)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.selection_mode = SelectionMode.NORMAL
        self.rectangle_start_pos = QPoint()
        self.rectangle_end_pos = QPoint()
        self.is_selecting_rectangle = False
        
        # Дополнительные выделения для прямоугольного выделения
        self.rectangle_selections = []
        
        # Настройка для прямоугольного выделения
        self.setMouseTracking(True)
        
    def mousePressEvent(self, event: QMouseEvent):
        """Обработка нажатия мыши"""
        completer = getattr(self, "completer", None)
        if completer is not None and completer.popup().isVisible():
            completer.popup().hide()
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.AltModifier:
            # Начало прямоугольного выделения (Alt+ЛКМ, как в VS Code)
            self.selection_mode = SelectionMode.RECTANGLE
            self.is_selecting_rectangle = True
            self.rectangle_start_pos = event.pos()
            self.rectangle_end_pos = event.pos()
            self.rectangle_selections.clear()
            self.rectangleSelectionChanged.emit(True)
            event.accept()
            return

        self.selection_mode = SelectionMode.NORMAL
        self.is_selecting_rectangle = False
        if self.rectangle_selections:
            self.rectangle_selections.clear()
            self.setExtraSelections([])
        self.rectangleSelectionChanged.emit(False)
        super().mousePressEvent(event)
    
    def mouseMoveEvent(self, event: QMouseEvent):
        """Обработка движения мыши"""
        if self.is_selecting_rectangle:
            self.rectangle_end_pos = event.pos()
            self.update_rectangle_selection()
            self.viewport().update()
        else:
            super().mouseMoveEvent(event)
    
    def mouseReleaseEvent(self, event: QMouseEvent):
        """Обработка отпускания мыши"""
        if self.is_selecting_rectangle:
            self.is_selecting_rectangle = False
            self.finalize_rectangle_selection()
            self.update_rectangle_selection()
            self.viewport().update()
        else:
            super().mouseReleaseEvent(event)
    
    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        window = self.window()
        current = window.get_current_editor() if hasattr(window, "get_current_editor") else None
        file_path = getattr(current, "file_path", None)
        if file_path and hasattr(window, "run_target"):
            run_action = menu.addAction("Запустить")
            run_action.triggered.connect(lambda: window.run_target(str(file_path), False))
        menu.exec(event.globalPos())

    def update_rectangle_selection(self):
        """Обновление прямоугольного выделения"""
        self.rectangle_selections.clear()
        
        # Получаем начальную и конечную позиции в координатах текста
        start_cursor = self.cursorForPosition(self.rectangle_start_pos)
        end_cursor = self.cursorForPosition(self.rectangle_end_pos)
        
        if not start_cursor.block().isValid() or not end_cursor.block().isValid():
            return
        
        # Определяем границы прямоугольника
        start_line = min(start_cursor.blockNumber(), end_cursor.blockNumber())
        end_line = max(start_cursor.blockNumber(), end_cursor.blockNumber())
        start_col = min(start_cursor.positionInBlock(), end_cursor.positionInBlock())
        end_col = max(start_cursor.positionInBlock(), end_cursor.positionInBlock())
        
        # Создаем выделения для каждой строки в прямоугольнике
        for line in range(start_line, end_line + 1):
            block = self.document().findBlockByNumber(line)
            if not block.isValid():
                continue
            cursor = QTextCursor(block)

            # Перемещаем курсор в пределах строки
            line_length = len(block.text())

            # Если строка достаточно длинная для выделения
            if start_col < line_length:
                actual_end_col = min(end_col, line_length)
                cursor.setPosition(block.position() + start_col)
                cursor.setPosition(block.position() + actual_end_col, QTextCursor.MoveMode.KeepAnchor)

                # Создаем дополнительное выделение
                selection = QTextEdit.ExtraSelection()
                selection.cursor = cursor

                # Стиль для прямоугольного выделения
                selection.format.setBackground(QColor("#264F78"))
                selection.format.setForeground(QColor("#FFFFFF"))

                self.rectangle_selections.append(selection)

        self.setExtraSelections(list(self.rectangle_selections))
    
    def finalize_rectangle_selection(self):
        """Финализация прямоугольного выделения"""
        if self.rectangle_selections:
            # Устанавливаем курсор в начало выделения
            first_selection = self.rectangle_selections[0]
            self.setTextCursor(first_selection.cursor)
            self.setExtraSelections(self.rectangle_selections)
        else:
            self.setExtraSelections([])

    def paintEvent(self, event: QPaintEvent):
        """Отрисовка редактора с прямоугольным выделением"""
        # Сначала рисуем стандартный редактор
        super().paintEvent(event)

        # Если идет процесс прямоугольного выделения, рисуем прямоугольник
        if not self.is_selecting_rectangle:
            return
        painter = QPainter(self.viewport())
        try:
            painter.setPen(QPen(QColor("#007ACC"), 1, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(0, 122, 204, 30))  # Полупрозрачная заливка
            rect = QRect(self.rectangle_start_pos, self.rectangle_end_pos).normalized()
            painter.drawRect(rect)
        finally:
            painter.end()

    def get_rectangle_selection_text(self) -> str:
        """Получение текста из прямоугольного выделения"""
        if not self.rectangle_selections:
            return ""

        lines = []
        for selection in self.rectangle_selections:
            text = selection.cursor.selectedText()
            if text:
                lines.append(text)

        return "\n".join(lines)

    def insert_text_in_rectangle(self, text: str):
        """Вставка текста в прямоугольное выделение"""
        if not self.rectangle_selections:
            return

        block_cursor = self.textCursor()
        block_cursor.beginEditBlock()
        try:
            # Запоминаем стартовые позиции до любой модификации документа,
            # иначе последующие курсоры "уедут" вместе со вставкой.
            starts = [selection.cursor.selectionStart() for selection in self.rectangle_selections]
            # Вставляем с конца документа, чтобы не сдвигать предыдущие позиции.
            lines_to_insert = text.split('\n')

            pairs = []
            for i, (start, selection) in enumerate(zip(starts, self.rectangle_selections)):
                insert_text = lines_to_insert[i] if i < len(lines_to_insert) else (lines_to_insert[-1] if lines_to_insert else "")
                pairs.append((start, selection.cursor.selectionEnd(), insert_text))

            for start, end, insert_text in sorted(pairs, key=lambda item: item[0], reverse=True):
                cur = QTextCursor(self.document())
                cur.setPosition(start)
                cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                cur.insertText(insert_text)
        finally:
            block_cursor.endEditBlock()

        # Восстанавливаем выделение после вставки
        self.update_rectangle_selection()
        self.viewport().update()

    def delete_rectangle_selection(self):
        """Удаление прямоугольного выделения"""
        if not self.rectangle_selections:
            return

        block_cursor = self.textCursor()
        block_cursor.beginEditBlock()
        try:
            ranges = [
                (selection.cursor.selectionStart(), selection.cursor.selectionEnd())
                for selection in self.rectangle_selections
            ]
            # С конца, чтобы позиции остались корректными.
            for start, end in sorted(ranges, key=lambda item: item[0], reverse=True):
                if end <= start:
                    continue
                cur = QTextCursor(self.document())
                cur.setPosition(start)
                cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                cur.removeSelectedText()
        finally:
            block_cursor.endEditBlock()

        self.rectangle_selections.clear()
        self.setExtraSelections([])
        self.selection_mode = SelectionMode.NORMAL
        self.rectangleSelectionChanged.emit(False)
        self.viewport().update()
    
    def copy_rectangle_selection(self):
        """Копирование прямоугольного выделения в буфер обмена"""
        text = self.get_rectangle_selection_text()
        if text:
            QApplication.clipboard().setText(text)
    
    def cut_rectangle_selection(self):
        """Вырезание прямоугольного выделения"""
        self.copy_rectangle_selection()
        self.delete_rectangle_selection()


@designer_form
class LineNumberArea(QWidget):
    """Область для отображения номеров строк"""
    
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
    
    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)
    
    def paintEvent(self, event):
        self.editor.line_number_area_paint_event(event)



class ModernSyntaxHighlighter(QSyntaxHighlighter):
    """
    Профессиональный подсветчик синтаксиса:
    - Полноценная поддержка многострочных комментариев и docstrings (/* ... */, \"\"\" ... \"\"\", ''' ... ''', <!-- ... -->, --[[ ... --]])
    - Автоматическое сохранение и передача состояния блоков через previousBlockState() / setCurrentBlockState()
    - Высокопроизводительный движок на базе скомпилированных регулярных выражений Python
    - Раздельная эстетичная подсветка: control flow, keywords, functions, classes, decorators, constants, numbers, strings
    - Надежная защита от ложного распознавания кода внутри комментариев и строк
    """
    STATE_NORMAL = 0
    _format_cache = {}

    def __init__(self, document, language_config: LanguageConfig, *, light_background: bool = False):
        super().__init__(document)
        self.language_config = language_config
        self._light_background = light_background
        self.lang_name = language_config.name.lower()
        opening, closing = language_config.block_comment_start, language_config.block_comment_end
        line_marks = [language_config.line_comment] if language_config.line_comment else []
        if self.lang_name in {"html", "htm", "xml"}:
            opening, closing, line_marks = "<!--", "-->", []
        elif self.lang_name in {"css", "json"}:
            line_marks = []
        elif self.lang_name == "php":
            line_marks.append("#")
        self._block_tokens = [(opening, closing)] if opening and closing else []
        if self.lang_name in {"python", "py"}:
            self._block_tokens = [(chr(34) * 3, chr(34) * 3), (chr(39) * 3, chr(39) * 3)]
        alternatives = [f"(?P<block{index}>{re.escape(begin)})"
                        for index, (begin, _end) in enumerate(self._block_tokens, 1)]
        if line_marks:
            alternatives.append("(?P<comment>" + "|".join(map(re.escape, line_marks)) + ")")
        quotes = list(language_config.string_delimiters)
        if self.lang_name in {"javascript", "js", "jsx", "ts", "tsx", "sh", "md"}:
            quotes.append(chr(96))
        if self.lang_name in {"clj", "ml", "json"}:
            quotes = [chr(34)]
        if quotes:
            alternatives.append("(?P<string>" + "|".join(
                re.escape(q) + r"(?:\\.|[^" + re.escape(q) + r"\\])*" + re.escape(q) for q in quotes
            ) + ")")
        self._tokens = re.compile("|".join(alternatives)) if alternatives else None

        # Formats
        self._comment_format = self._get_cached_format("#6A9955", QFont.Weight.Normal, True)
        self._docstring_format = self._get_cached_format("#6A9955", QFont.Weight.Normal, True)
        self._string_format = self._get_cached_format("#CE9178", QFont.Weight.Normal, False)

        self._rules = self._compile_rules()

    def _get_cached_format(self, color: str, weight: int = QFont.Weight.Normal, italic: bool = False) -> QTextCharFormat:
        if self._light_background:
            color = QColor(color).darker(190).name()
        cache_key = f"{color}_{weight}_{italic}"
        if cache_key not in self._format_cache:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            fmt.setFontWeight(weight)
            fmt.setFontItalic(italic)
            self._format_cache[cache_key] = fmt
        return self._format_cache[cache_key]

    def _compile_rules(self) -> List[Tuple[Any, QTextCharFormat]]:
        rules = []
        kw_list = set(self.language_config.keywords)
        if self.lang_name == "asm":
            patterns = [
                (r"^\s*[A-Za-z_.$?@][\w.$?@]*:", "#DCDCAA"),
                (r"(?i)\b(?:bits|use32|use64|section|segment|format|entry|include|"
                 r"global|extern|org|equ|align|db|dw|dd|dq|resb|resw|resd|resq|"
                 + "|".join(sorted(kw_list)) + r")\b", "#569CD6"),
                (r"(?i)\b(?:[re]?(?:ax|bx|cx|dx|si|di|sp|bp)|[abcd][lh]|"
                 r"r(?:[89]|1[0-5])[dwb]?|(?:xmm|ymm|zmm)\d+|[re]?ip)\b", "#4EC9B0"),
                (r"(?i)\b(?:0x[\da-f]+|[\da-f]+h|0b[01]+|\d+)\b", "#B5CEA8"),
            ]
            return [(re.compile(pattern), self._get_cached_format(color, QFont.Weight.Normal, False))
                    for pattern, color in patterns]

        # 1. Distinct control-flow keywords (VS Code purple #C586C0)
        flow_keywords = {
            "return", "yield", "if", "else", "elif", "for", "while", "do",
            "try", "except", "finally", "catch", "throw", "raise", "break",
            "continue", "switch", "case", "default", "goto", "with", "async", "await", "assert"
        }
        cf_matches = sorted(kw_list.intersection(flow_keywords), key=len, reverse=True)
        keyword_flags = re.IGNORECASE if self.lang_name in {"sql", "dockerfile"} else 0
        if cf_matches:
            p = r"\b(?:" + "|".join(re.escape(k) for k in cf_matches) + r")\b"
            rules.append((re.compile(p, keyword_flags), self._get_cached_format("#C586C0", QFont.Weight.Normal, False)))

        # 2. Other keywords (VS Code blue #569CD6)
        other_keywords = sorted(kw_list - flow_keywords, key=len, reverse=True)
        if other_keywords:
            p = r"\b(?:" + "|".join(re.escape(k) for k in other_keywords) + r")\b"
            rules.append((re.compile(p, keyword_flags), self._get_cached_format("#569CD6", QFont.Weight.Normal, False)))
        keyword_count = len(rules)

        # 3. Built-in types & constants (teal #4EC9B0)
        builtins = [
            "int", "str", "float", "bool", "list", "dict", "tuple", "set", "bytes", "object",
            "None", "True", "False", "null", "undefined", "true", "false", "void", "char",
            "double", "long", "short", "byte", "string", "boolean", "number", "any"
        ]
        b_matches = [b for b in builtins if b not in kw_list]
        if b_matches:
            p = r"\b(?:" + "|".join(re.escape(b) for b in b_matches) + r")\b"
            rules.append((re.compile(p), self._get_cached_format("#4EC9B0", QFont.Weight.Normal, False)))

        # 4. Function definitions & calls (yellow #DCDCAA)
        rules.append((re.compile(r"\b([A-Za-z_]\w*)\s*(?=\()"), self._get_cached_format("#DCDCAA", QFont.Weight.Normal, False)))

        # 5. Class names / Types in PascalCase (teal #4EC9B0)
        rules.append((re.compile(r"\b[A-Z][a-zA-Z0-9_]*\b"), self._get_cached_format("#4EC9B0", QFont.Weight.Normal, False)))

        # 6. Decorators (@decorator) (gold #D7BA7D)
        rules.append((re.compile(r"@\w+\b"), self._get_cached_format("#D7BA7D", QFont.Weight.Normal, False)))

        # 7. Numbers (light green #B5CEA8)
        rules.append((re.compile(r"\b(?:0[xX][0-9a-fA-F]+|0[bB][01]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b"), self._get_cached_format("#B5CEA8", QFont.Weight.Normal, False)))

        if self.lang_name in {"html", "xml", "css", "md", "yaml"}:
            rules.extend((re.compile(rule.pattern), self._get_cached_format(rule.color, rule.weight, rule.italic))
                         for rule in self.language_config.syntax_rules)
        # Keyword rules take precedence over generic type and function patterns.
        return rules[keyword_count:] + rules[:keyword_count]

    def highlightBlock(self, text: str):
        previous = self.previousBlockState()
        self.setCurrentBlockState(self.STATE_NORMAL)
        offsets = None
        if not text.isascii() and any(ord(character) > 0xFFFF for character in text):
            offsets = [0]
            for character in text:
                offsets.append(offsets[-1] + (2 if ord(character) > 0xFFFF else 1))

        def paint(start, end, fmt):
            if offsets is not None:
                start, end = offsets[start], offsets[end]
            self.setFormat(start, end - start, fmt)

        def close_block(state, start, content):
            closing = self._block_tokens[state - 1][1]
            finish = text.find(closing, content)
            if finish < 0:
                self.setCurrentBlockState(state)
                finish = len(text)
            else:
                finish += len(closing)
            paint(start, finish, self._comment_format)
            return finish

        position = close_block(previous, 0, 0) if 0 < previous <= len(self._block_tokens) else 0
        for pattern, fmt in self._rules:
            for match in pattern.finditer(text, position):
                paint(*match.span(), fmt)
        if self._tokens is None:
            return
        while match := self._tokens.search(text, position):
            kind = match.lastgroup
            if kind == "comment":
                paint(match.start(), len(text), self._comment_format)
                break
            if kind == "string":
                fmt = self._string_format
                if self.lang_name == "json" and text[match.end():].lstrip().startswith(":"):
                    fmt = self._get_cached_format("#9CDCFE")
                paint(*match.span(), fmt)
                position = match.end()
            else:
                position = close_block(int(kind[5:]), match.start(), match.end())



class CompletionDelegate(QtWidgets.QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QtCore.QSize(224, max(22, option.fontMetrics.height() + 4))

    def paint(self, painter, option, index):
        painter.save()
        if option.state & QtWidgets.QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#264F78"))
        kind = index.data(Qt.ItemDataRole.UserRole + 1) or "symbol"
        colors = {
            "keyword": "#569CD6",
            "class": "#4EC9B0",
            "function": "#DCDCAA",
            "member": "#DCDCAA",
            "module": "#C586C0",
            "builtin": "#C586C0",
            "local": "#9CDCFE",
            "workspace": "#4EC9B0"
        }
        glyph = {"keyword": "#", "class": "◇", "function": "ƒ", "member": "ƒ",
                 "module": "▣", "builtin": "·", "local": "𝑥", "workspace": "◇"}.get(kind, "·")
        painter.setPen(QColor(colors.get(kind, "#A8A8A8")))
        painter.setFont(option.font)
        icon_rect = QtCore.QRect(option.rect.left() + 4, option.rect.top(), 18, option.rect.height())
        painter.drawText(icon_rect, Qt.AlignmentFlag.AlignCenter, glyph)
        painter.setPen(QColor("#D4D4D4"))
        label_rect = option.rect.adjusted(26, 0, -6, 0)
        label = option.fontMetrics.elidedText(str(index.data(Qt.ItemDataRole.DisplayRole)),
                                             Qt.TextElideMode.ElideRight, label_rect.width())
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        painter.restore()

class CompletionModel(QtCore.QAbstractListModel):
    def __init__(self, items=None, parent=None):
        super().__init__(parent)
        self.items = items or []
    def rowCount(self, parent=QtCore.QModelIndex()):
        return len(self.items)
    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.items): return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole: return item[0]
        if role == Qt.ItemDataRole.UserRole: return item[0]
        if role == Qt.ItemDataRole.UserRole + 1: return item[1]
        return None

class SmartCompleter(QCompleter):
    insertText = pyqtSignal(str)
    def __init__(self, word_list=None, background_color="#1E1E1E", font_size=13, parent=None):
        super().__init__(parent)
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        self.setCompletionRole(Qt.ItemDataRole.DisplayRole)
        self.setModelSorting(QCompleter.ModelSorting.UnsortedModel)
        self.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.setMaxVisibleItems(8)
        self._suggestions = CompletionModel(parent=self)
        self.setModel(self._suggestions)
        self.activated[str].connect(self.insertText.emit)
        popup = self.popup()
        popup.setItemDelegate(CompletionDelegate(popup))
        popup.setUniformItemSizes(True)
        popup.setFont(_ui_font(9))
        popup.setObjectName("completionPopup")
        popup.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        popup.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        popup.setStyleSheet(f"""
            QListView#completionPopup {{ background: {background_color}; color: #D4D4D4; border: 1px solid #2B2B2B; border-radius: 3px; padding: 1px; outline: none; }}
            QListView#completionPopup::item:selected {{ background: #264F78; color: #FFFFFF; }}
        """)
        popup.setFixedWidth(260)

    def update_completions(self, items):
        model = self._suggestions
        if model.items != items:
            model.beginResetModel()
            model.items = items
            model.endResetModel()


@designer_form
class CodeEditor(EnhancedTextEdit):
    """Основной редактор кода с поддержкой различных языков и прямоугольного выделения"""
    
    textChangedAnimated = pyqtSignal()
    focusChanged = pyqtSignal(bool)

    def __init__(self, parent=None, language: str = "", settings: dict = None, workspace_index=None, extension_manager=None):
        super().__init__(parent)
        self.settings = settings or {}
        self.language = language
        self.workspace_index = workspace_index
        self.extension_manager = extension_manager
        
        # Получаем конфигурацию языка
        self.language_config = self._get_language_config(language)
        
        self._setup_editor()
        self._setup_autocomplete()
        self._setup_line_numbers()
        
        # Таймеры для отложенных операций
        self.analysis_timer = QTimer(self)
        self.analysis_timer.setSingleShot(True)
        self.analysis_timer.timeout.connect(self._delayed_analysis)
        
        self.completion_timer = QTimer(self)
        self.completion_timer.setSingleShot(True)
        self.completion_timer.timeout.connect(self._trigger_completion)
        
        # Подключаем сигнал прямоугольного выделения
        self.rectangleSelectionChanged.connect(self._on_rectangle_selection_changed)
    
    def _get_language_config(self, language: str) -> LanguageConfig:
        """Получение конфигурации языка"""
        config = LanguageProviderFactory.get_language_config(language)
        if not config:
            # Конфигурация по умолчанию для неподдерживаемых языков
            config = LanguageConfig(
                name="Plain Text",
                extensions=["txt"],
                keywords=[],
                syntax_rules=[],
                auto_indent=False,
                brace_auto_close=False
            )
        return config
    
    def _setup_editor(self):
        """Настройка базовых параметров редактора"""
        font_size = int(self.settings.get("editor_font_size", self.settings.get("fontsize", 13)))
        from app.styling import DEFAULT_EDITOR_FONT
        font_family = str(self.settings.get("editor_font", DEFAULT_EDITOR_FONT))
        bg_color = self.settings.get("editor_background", self.settings.get("second_color", "#1E1E1E"))
        text_color = self.settings.get("text_primary", self.settings.get("text_color", "#D4D4D4"))
        
        self._base_font_size = font_size
        self.current_font_size = font_size
        self._apply_font_size(font_size)

        # Document margin prevents text from clipping or clinging to line numbers
        if self.document():
            self.document().setDocumentMargin(4)
        
        # Word wrap setting
        wrap_enabled = bool(self.settings.get("word_wrap", False))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if wrap_enabled else QPlainTextEdit.LineWrapMode.NoWrap)
        
        # Настройка табуляции
        self.tab_width = 4
        self.setTabStopDistance(self.tab_width * self.fontMetrics().horizontalAdvance(' '))
        
        # Подсветка синтаксиса
        self.highlighter = ModernSyntaxHighlighter(self.document(), self.language_config)
        syntax_enabled = bool(self.settings.get("syntax_highlighting", True))
        if not syntax_enabled:
            self.highlighter.setDocument(None)
    
    def _setup_line_numbers(self):
        """Настройка области номеров строк"""
        self.line_number_area = LineNumberArea(self)
        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)
        self.cursorPositionChanged.connect(self._reposition_completion)
        self.textChanged.connect(lambda: self.analysis_timer.start(450))
        self.cursorPositionChanged.connect(self._on_cursor_position_changed)
        
        show_lines = bool(self.settings.get("show_line_numbers", True))
        self.line_number_area.setVisible(show_lines)
        self.update_line_number_area_width()
        self.highlight_current_line()

    def _on_cursor_position_changed(self):
        """Гарантирует видимость начала строки при навигации к первым символам."""
        if self.textCursor().positionInBlock() <= 2 and self.horizontalScrollBar().value() > 0:
            self.horizontalScrollBar().setValue(0)

    def set_line_numbers_visible(self, visible: bool):
        if hasattr(self, 'line_number_area'):
            self.line_number_area.setVisible(bool(visible))
            self.update_line_number_area_width()

    def set_syntax_highlighting_enabled(self, enabled: bool):
        if hasattr(self, 'highlighter'):
            self.highlighter.setDocument(self.document() if enabled else None)
    
    def _setup_autocomplete(self):
        """Настройка системы автодополнения"""
        self._local_completions = (None, (), {})
        self._completion_context = None
        self.completer = SmartCompleter(
            [], 
            self.settings.get("editor_background", self.settings.get("second_color", "#1E1E1E")),
            int(self.settings.get("editor_font_size", self.settings.get("fontsize", 13)))
        )
        self.completer.setWidget(self)
        self.completer.insertText.connect(self._insert_completion)
    
    def _on_rectangle_selection_changed(self, active: bool):
        """Обработка изменения режима прямоугольного выделения"""
        if active:
            # Меняем курсор на крестик для прямоугольного выделения
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            # Возвращаем стандартный курсор
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
    
    def _reposition_completion(self):
        if self._completion_context and self._completion_context[:3] != self._completion_key():
            self._dismiss_completion()

    def _completion_key(self):
        return self.language, self.document().revision(), self.textCursor().position()

    def _dismiss_completion(self):
        self._completion_context = None
        self.completion_timer.stop()
        self.completer.popup().hide()

    def setFont(self, font: QFont):
        super().setFont(font)
        if hasattr(self, "document") and self.document():
            self.document().setDefaultFont(font)
            self.document().setDocumentMargin(4)
        fm = self.fontMetrics()
        char_w = fm.horizontalAdvance(' ') if hasattr(fm, 'horizontalAdvance') else fm.width(' ')
        self.setTabStopDistance(getattr(self, 'tab_width', 4) * char_w)
        if hasattr(self, 'line_number_area'):
            self.line_number_area.setFont(font)
            self.update_line_number_area_width()
            self.line_number_area.update()
        cf = self.currentCharFormat()
        cf.setFont(font)
        pt = font.pointSize()
        if pt <= 0:
            pt = font.pixelSize()
        if pt > 0:
            cf.setFontPointSize(pt)
        self.setCurrentCharFormat(cf)
        # Возвращаемся к началу строки после смены шрифта (дальше в очереди
        # событий), чтобы не обращаться к уже удалённому виджету.
        QTimer.singleShot(0, self._scroll_back_to_line_start)

    def _scroll_back_to_line_start(self):
        try:
            self.horizontalScrollBar().setValue(0)
        except (RuntimeError, AttributeError):
            pass

    def apply_editor_font(self, family: str, point_size: int) -> None:
        """Apply a font to the widget and to text that already carries a face.

        Typing stores the family on each character. Changing only the widget
        font leaves that text on the previous face, so the setting looks ignored.
        """
        point_size = max(7, min(48, int(point_size)))
        family = str(family or "").strip() or self.font().family()
        if isinstance(getattr(self, "settings", None), dict):
            self.settings["editor_font"] = family
        self.current_font_size = point_size
        font = QFont(family, point_size)
        if QtGui.QFontDatabase.isFixedPitch(family):
            font.setStyleHint(QFont.StyleHint.Monospace)
        else:
            font.setStyleHint(QFont.StyleHint.SansSerif)
        font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
        self.setFont(font)
        document = self.document()
        if document is None or document.isEmpty() or self._characters_use_font(family, point_size):
            return
        position = self.textCursor().position()
        anchor = self.textCursor().anchor()
        was_modified = document.isModified()
        document.blockSignals(True)
        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        try:
            cursor.select(QTextCursor.SelectionType.Document)
            fmt = QTextCharFormat()
            fmt.setFontFamilies([family])
            fmt.setFontPointSize(point_size)
            cursor.mergeCharFormat(fmt)
        finally:
            cursor.endEditBlock()
            document.blockSignals(False)
            document.setModified(was_modified)
        restored = self.textCursor()
        restored.setPosition(min(anchor, document.characterCount() - 1))
        restored.setPosition(min(position, document.characterCount() - 1), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(restored)

    def _characters_use_font(self, family: str, point_size: int) -> bool:
        cursor = QTextCursor(self.document())
        fmt = cursor.charFormat()
        families = [name for name in fmt.fontFamilies() if name]
        current = families[0] if families else fmt.font().family()
        size = fmt.fontPointSize()
        if size <= 0:
            size = fmt.font().pointSize()
        return current == family and int(round(size)) == int(point_size)

    def _apply_font_size(self, size: int):
        """Гарантированное масштабирование шрифта редактора, синхронизирующее исходный и вводимый текст."""
        size = max(7, min(48, int(size)))
        from app.styling import DEFAULT_EDITOR_FONT
        font_family = str(self.settings.get("editor_font", DEFAULT_EDITOR_FONT)) or self.font().family()
        self.apply_editor_font(font_family, size)
        self.settings["editor_font_size"] = self.current_font_size
        parent = self.parent()
        if parent is not None and hasattr(parent, "settings") and isinstance(parent.settings, dict):
            parent.settings["editor_font"] = font_family
            parent.settings["editor_font_size"] = self.current_font_size

    def _zoom_in(self):
        curr = getattr(self, 'current_font_size', None)
        if not curr or curr <= 0:
            curr = self.font().pointSize()
        if not curr or curr <= 0:
            curr = getattr(self, '_base_font_size', 13)
        self._apply_font_size(curr + 1)

    def _zoom_out(self):
        curr = getattr(self, 'current_font_size', None)
        if not curr or curr <= 0:
            curr = self.font().pointSize()
        if not curr or curr <= 0:
            curr = getattr(self, '_base_font_size', 13)
        self._apply_font_size(curr - 1)

    def _reset_zoom(self):
        base = getattr(self, '_base_font_size', 13)
        self._apply_font_size(base)

    def wheelEvent(self, event: QWheelEvent):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self._zoom_in()
            elif delta < 0:
                self._zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    def run_selected_code(self):
        """Execute the selected code snippet in the integrated terminal."""
        cursor = self.textCursor()
        selected = cursor.selectedText().replace('\u2029', '\n')
        if not selected.strip():
            selected = cursor.block().text()
        if not selected.strip():
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), "Выделите фрагмент кода для запуска")
            return

        if self.language not in ("py", "python"):
            QtWidgets.QMessageBox.warning(self, "Запуск фрагмента", "Запуск выделенного кода поддерживается для Python.")
            return

        from core.snippet_runner import python_selection_command
        from utils.toolchain_detector import python_interpreter, resolve_toolchain
        from utils.settings_manager import get_settings_manager

        try:
            toolchains = get_settings_manager().get_setting("toolchains", {}) or {}
            interpreter = python_interpreter(resolve_toolchain("python", None, toolchains))
            command = python_selection_command(selected, interpreter)
        except (RuntimeError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, "Запуск фрагмента", str(exc))
            return

        main_win = self.window()
        console_widget = getattr(main_win, 'console_widget', None)
        if console_widget:
            if hasattr(main_win, 'set_console_visibility'):
                main_win.set_console_visibility(True)
            elif hasattr(main_win, 'toggle_terminal') and not getattr(main_win, 'terminal_visible', True):
                main_win.toggle_terminal()
            if hasattr(console_widget, 'set_current_tab'):
                console_widget.set_current_tab("Terminal")
            terminal = console_widget.get_terminal()
            if terminal:
                current_tab = getattr(terminal, '_current', lambda: None)()
                if current_tab and hasattr(current_tab, 'run_command'):
                    current_tab.run_command(command)
                    return
        QtWidgets.QMessageBox.warning(self, "Запуск фрагмента", "Встроенный терминал недоступен.")

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()

        # Navigation stays in the menu. Formatting, docstrings and analysis live on the code lens.
        act_goto_def = menu.addAction(line_icon("code"), "Перейти к определению")
        act_goto_def.setShortcut(QKeySequence("F12"))
        act_goto_def.triggered.connect(self.action_goto_definition)

        act_find_ref = menu.addAction(line_icon("search"), "Найти ссылки")
        act_find_ref.setShortcut(QKeySequence("Shift+F12"))
        act_find_ref.triggered.connect(self.action_find_references)

        language_status = menu.addAction("Возможности языка и LSP…")
        language_status.triggered.connect(self.show_language_status)

        cursor = self.textCursor()
        selected_text = cursor.selectedText().replace('\u2029', '\n').strip()
        window = self.window()
        current = window.get_current_editor() if hasattr(window, "get_current_editor") else None
        file_path = getattr(current, "file_path", None)
        can_run_file = bool(file_path and hasattr(window, "run_target"))
        if selected_text or can_run_file:
            menu.addSeparator()
        if selected_text:
            act_run = menu.addAction(line_icon("play"), "Запустить выделенный фрагмент кода")
            act_run.setShortcut(QKeySequence("Ctrl+Enter"))
            act_run.triggered.connect(self.run_selected_code)
        if can_run_file:
            run_file_act = menu.addAction("Запустить весь файл")
            run_file_act.triggered.connect(lambda: window.run_target(str(file_path), False))
            if Path(file_path).suffix.lower() in {".py", ".pyw"}:
                debug_file_act = menu.addAction("Отладить Python файл")
                debug_file_act.triggered.connect(lambda: window.run_target(str(file_path), True))

        menu.exec(event.globalPos())

    def show_language_status(self):
        from core.code_analysis.service import UnifiedCodeAnalysisService

        path = self.get_file_path() or f"untitled.{self.language or 'txt'}"
        status = UnifiedCodeAnalysisService.get_instance().get_language_status(path)
        if status["lsp_active"]:
            detail = f"LSP работает: {status['server_name']}. Семантический переход и диагностика доступны."
        elif status.get("server_found"):
            detail = f"Сервер найден ({status['server_name']}), но сейчас не запущен. Откройте проект или проверьте журнал ошибок LSP."
        elif status.get("treesitter"):
            detail = "Доступен синтаксический поиск. Семантические переходы и диагностика требуют LSP."
        else:
            detail = "Доступен поиск по тексту. Семантические переходы и диагностика требуют LSP."
        hint = status.get("install_hint", "")
        setting = f"lsp_{status['lang_id']}_path"
        QtWidgets.QMessageBox.information(
            self, "Возможности языка",
            f"{status['display_name']}\n\n{detail}\n\n{hint}\n"
            f"Настройте путь на странице «Инструменты» → «Языковые серверы (LSP)» ({setting})."
        )

    def get_file_path(self) -> Optional[str]:
        p = self._get_modern_editor_parent()
        if p and getattr(p, "file_path", None):
            return str(p.file_path)
        return getattr(self, "_file_path", None)

    def _get_symbol_under_cursor(self) -> Tuple[str, int, int]:
        cursor = self.textCursor()
        line = cursor.blockNumber() + 1
        col = cursor.positionInBlock()
        sel = cursor.selectedText().strip()
        if sel and "\n" not in sel and len(sel) < 100:
            return sel, line, col
        cursor.select(QTextCursor.SelectionType.WordUnderCursor)
        word = cursor.selectedText().strip()
        return word, line, col

    def _jump_to_location(self, loc):
        if not loc or not getattr(loc, "file_path", None):
            return
        win = self.window()
        file_path = str(loc.file_path)
        line = getattr(loc, "line", 1) or 1
        col = getattr(loc, "col", 0) or 0

        current_fp = self.get_file_path()
        if current_fp and Path(current_fp).resolve() == Path(file_path).resolve():
            cursor = self.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            for _ in range(max(0, line - 1)):
                cursor.movePosition(QTextCursor.MoveOperation.Down)
            if col > 0:
                cursor.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, col)
            self.setTextCursor(cursor)
            self.centerCursor()
            self.setFocus()
            return

        if hasattr(win, "open_analysis_location"):
            win.open_analysis_location(file_path, line)
        elif hasattr(win, "file_manager") and hasattr(win.file_manager, "open_file"):
            win.file_manager.open_file(file_path)
            ed = win.get_current_editor() if hasattr(win, "get_current_editor") else None
            if ed and hasattr(ed, "editor"):
                c = ed.editor.textCursor()
                c.movePosition(QTextCursor.MoveOperation.Start)
                for _ in range(max(0, line - 1)):
                    c.movePosition(QTextCursor.MoveOperation.Down)
                if col > 0:
                    c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, col)
                ed.editor.setTextCursor(c)
                ed.editor.centerCursor()
                ed.editor.setFocus()

    def action_goto_definition(self):
        word, line, col = self._get_symbol_under_cursor()
        file_path = self.get_file_path()
        if not file_path:
            file_path = "untitled.py" if self.language in ("py", "python") else f"untitled.{self.language or 'txt'}"

        from core.code_analysis.service import UnifiedCodeAnalysisService
        service = UnifiedCodeAnalysisService.get_instance()
        service.on_document_changed(file_path, self.toPlainText())

        locations = service.goto_definition(
            file_path, line, col,
            current_line_text=self.textCursor().block().text(),
            symbol_name=word
        )
        if not locations:
            win = self.window()
            if hasattr(win, "status_bar"):
                win.status_bar.showMessage(f"Определение для '{word}' не найдено", 3000)
            return

        if len(locations) == 1:
            self._jump_to_location(locations[0])
        else:
            from widgets.SymbolNavigationDialog import show_symbol_dialog
            show_symbol_dialog(
                self,
                f"Определения для '{word}' ({len(locations)})",
                locations,
                on_select=self._jump_to_location
            )

    def action_find_references(self):
        word, line, col = self._get_symbol_under_cursor()
        file_path = self.get_file_path()
        if not file_path:
            file_path = "untitled.py" if self.language in ("py", "python") else f"untitled.{self.language or 'txt'}"

        from core.code_analysis.service import UnifiedCodeAnalysisService
        service = UnifiedCodeAnalysisService.get_instance()
        service.on_document_changed(file_path, self.toPlainText())

        locations = service.find_references(
            file_path, line, col,
            symbol_name=word,
            include_declaration=True
        )
        if not locations:
            win = self.window()
            if hasattr(win, "status_bar"):
                win.status_bar.showMessage(f"Ссылки для '{word}' не найдены", 3000)
            return

        from widgets.SymbolNavigationDialog import show_symbol_dialog
        show_symbol_dialog(
            self,
            f"Ссылки на '{word}' ({len(locations)})",
            locations,
            on_select=self._jump_to_location
        )

    def action_goto_openapi(self):
        word, line, col = self._get_symbol_under_cursor()
        file_path = self.get_file_path()
        if not file_path:
            return
        from core.code_analysis.service import UnifiedCodeAnalysisService
        service = UnifiedCodeAnalysisService.get_instance()
        service.on_document_changed(file_path, self.toPlainText())

        locations = service.resolve_openapi(file_path, line, col, current_line_text=self.textCursor().block().text())
        if not locations:
            win = self.window()
            if hasattr(win, "status_bar"):
                win.status_bar.showMessage("Связанный контракт OpenAPI не найден", 3000)
            return

        if len(locations) == 1:
            self._jump_to_location(locations[0])
        else:
            from widgets.SymbolNavigationDialog import show_symbol_dialog
            show_symbol_dialog(
                self,
                f"Связи OpenAPI для '{word or 'маршрута'}' ({len(locations)})",
                locations,
                on_select=self._jump_to_location
            )

    def action_show_call_hierarchy(self):
        word, line, col = self._get_symbol_under_cursor()
        file_path = self.get_file_path()
        if not file_path:
            return
        from core.code_analysis.service import UnifiedCodeAnalysisService
        from core.code_analysis.lsp_client import LspLocation
        service = UnifiedCodeAnalysisService.get_instance()
        service.on_document_changed(file_path, self.toPlainText())

        incoming, outgoing = service.get_call_hierarchy(file_path, line, col)
        locs: List[LspLocation] = []
        for it in incoming:
            locs.append(LspLocation(
                file_path=it.file_path,
                line=it.line,
                col=it.col,
                preview=f"Входящий вызов из {it.name}",
                kind="semantic",
                badge=f"[Вызов: {it.name}]",
            ))
        for it in outgoing:
            locs.append(LspLocation(
                file_path=it.file_path,
                line=it.line,
                col=it.col,
                preview=f"Исходящий вызов к {it.name}",
                kind="semantic",
                badge=f"[Вызов: {it.name}]",
            ))

        if not locs:
            win = self.window()
            if hasattr(win, "status_bar"):
                win.status_bar.showMessage(f"Иерархия вызовов для '{word}' не найдена (требуется LSP)", 3000)
            return

        from widgets.SymbolNavigationDialog import show_symbol_dialog
        show_symbol_dialog(
            self,
            f"Иерархия вызовов '{word}' ({len(locs)})",
            locs,
            on_select=self._jump_to_location
        )

    def mouseReleaseEvent(self, event: QMouseEvent):
        """Обработка отпускания мыши (включая Ctrl+Click для перехода к определению)."""
        if event.button() == Qt.MouseButton.LeftButton and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            cursor = self.cursorForPosition(event.pos())
            self.setTextCursor(cursor)
            self.action_goto_definition()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _format_selection_clean_code(self):
        p = self._get_modern_editor_parent()
        if p and hasattr(p, 'code_lens') and p.code_lens:
            p.code_lens.format_selection()
        else:
            try:
                from widgets.CodeLensBar import CleanCodeRefactorer
                cursor = self.textCursor()
                sel = cursor.selectedText().replace('\u2029', '\n')
                if sel:
                    cursor.insertText(CleanCodeRefactorer.refactor_code(sel))
            except Exception:
                pass

    def _format_entire_file_clean_code(self):
        p = self._get_modern_editor_parent()
        if p and hasattr(p, 'code_lens') and p.code_lens:
            p.code_lens.format_entire_file()
        else:
            try:
                from widgets.CodeLensBar import CleanCodeRefactorer
                self.setPlainText(CleanCodeRefactorer.refactor_code(self.toPlainText()))
            except Exception:
                pass

    def _generate_docstring_selection(self):
        p = self._get_modern_editor_parent()
        if p and hasattr(p, 'code_lens') and p.code_lens:
            p.code_lens.generate_docstring_current()

    def _generate_docstrings_entire_file(self):
        p = self._get_modern_editor_parent()
        if p and hasattr(p, 'code_lens') and p.code_lens:
            p.code_lens.generate_docstrings_entire_file()

    def _explain_code_intelligence(self):
        cursor = self.textCursor()
        selected_text = cursor.selectedText().replace('\u2029', '\n').strip()
        if not selected_text:
            selected_text = cursor.block().text().strip()
        if not selected_text:
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), "Выделите фрагмент кода или строку для анализа")
            return

        try:
            from services.code_intelligence_service import CodeIntelligenceService
            from widgets.CodeExplainerDialog import CodeExplainerDialog
            data = CodeIntelligenceService.explain_code_snippet(selected_text, getattr(self, 'language', 'python'))
            dlg = CodeExplainerDialog(data, selected_text, self)
            dlg.exec()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка разбора", f"Не удалось разобрать фрагмент: {exc}")

    # Backward compatibility alias
    _student_explain_code = _explain_code_intelligence

    def line_number_area_width(self):
        """Вычисление ширины области номеров строк с аккуратным отступом"""
        digits = len(str(max(1, self.blockCount())))
        fm = self.fontMetrics()
        digit_w = fm.horizontalAdvance('9') if hasattr(fm, 'horizontalAdvance') else fm.width('9')
        # left padding (8) + digits width + right margin before separator (6)
        space = max(34, 8 + digit_w * max(2, digits) + 6)
        return space
    
    def update_line_number_area_width(self, _=None):
        """Обновление ширины области номеров строк и геометрии полосы."""
        if hasattr(self, 'line_number_area') and not self.line_number_area.isVisible():
            self.setViewportMargins(0, 0, 0, 0)
            return
        w = self.line_number_area_width()
        self.setViewportMargins(w, 0, 0, 0)
        if hasattr(self, 'line_number_area'):
            cr = self.contentsRect()
            self.line_number_area.setGeometry(QRect(cr.left(), cr.top(), w, cr.height()))
            self.line_number_area.update()
    
    def update_line_number_area(self, rect, dy):
        """Обновление области номеров строк"""
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), self.line_number_area.width(), rect.height())
        
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width()
    
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "completer") and self.completer.popup().isVisible():
            self._dismiss_completion()
        self.update_line_number_area_width()
    
    def line_number_area_paint_event(self, event):
        """Отрисовка номеров строк с четким разделителем"""
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), self.palette().base())
        
        # Разделительная линия
        area_w = self.line_number_area.width()
        painter.setPen(QPen(QColor("#2B2B2B"), 1))
        painter.drawLine(area_w - 1, 0, area_w - 1, self.line_number_area.height())
        
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = top + self.blockBoundingRect(block).height()
        
        current_line = self.textCursor().blockNumber() + 1
        font_metrics = self.fontMetrics()
        line_height = font_metrics.height()
        
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                
                pt = self.font().pointSize()
                if pt <= 0:
                    pt = self.font().pixelSize()
                if pt <= 0:
                    pt = 13
                if block_number + 1 == current_line:
                    painter.setPen(QColor(workbench_accent()))
                    painter.setFont(QFont(self.font().family(), pt, QFont.Weight.Bold))
                else:
                    painter.setPen(QColor("#6E7681"))
                    painter.setFont(self.font())
                
                painter.drawText(0, int(top), area_w - 6, 
                                int(line_height), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, number)
            
            block = block.next()
            top = bottom
            bottom = top + self.blockBoundingRect(block).height()
            block_number += 1

    def _find_matching_bracket(self, text: str, bracket: str, pos: int) -> int:
        pairs = {'(': ')', '[': ']', '{': '}', ')': '(', ']': '[', '}': '{'}
        opening = '([{'
        is_forward = bracket in opening
        target = pairs.get(bracket)
        if not target:
            return -1
        step = 1 if is_forward else -1
        depth = 0
        cur = pos + step
        limit = min(len(text), cur + 3000) if is_forward else max(0, cur - 3000)
        while 0 <= cur < len(text) and (cur <= limit if is_forward else cur >= limit):
            ch = text[cur]
            if ch == bracket:
                depth += 1
            elif ch == target:
                if depth == 0:
                    return cur
                depth -= 1
            cur += step
        return -1

    def _get_bracket_selections(self) -> List[QTextEdit.ExtraSelection]:
        selections = []
        tc = self.textCursor()
        text = self.toPlainText()
        pos = tc.position()
        if not text:
            return selections

        bracket_pos = -1
        bracket_char = ''
        if pos < len(text) and text[pos] in "()[]{}":
            bracket_pos = pos
            bracket_char = text[pos]
        elif pos > 0 and text[pos - 1] in "()[]{}":
            bracket_pos = pos - 1
            bracket_char = text[pos - 1]

        if bracket_pos != -1:
            match_pos = self._find_matching_bracket(text, bracket_char, bracket_pos)
            bracket_format = QTextCharFormat()
            bracket_format.setBackground(QColor("#3B5166"))
            bracket_format.setForeground(QColor("#FFFFFF"))

            # Highlight current bracket
            sel1 = QTextEdit.ExtraSelection()
            c1 = self.textCursor()
            c1.setPosition(bracket_pos)
            c1.setPosition(bracket_pos + 1, QTextCursor.MoveMode.KeepAnchor)
            sel1.cursor = c1
            sel1.format = bracket_format
            selections.append(sel1)

            if match_pos != -1:
                sel2 = QTextEdit.ExtraSelection()
                c2 = self.textCursor()
                c2.setPosition(match_pos)
                c2.setPosition(match_pos + 1, QTextCursor.MoveMode.KeepAnchor)
                sel2.cursor = c2
                sel2.format = bracket_format
                selections.append(sel2)
            else:
                warn_format = QTextCharFormat()
                warn_format.setBackground(QColor("#5A1D1D"))
                warn_format.setForeground(QColor("#FF8080"))
                sel1.format = warn_format

        return selections

    def _get_occurrence_selections(self) -> List[QTextEdit.ExtraSelection]:
        selections = []
        tc = self.textCursor()
        if tc.hasSelection():
            word = tc.selectedText().strip()
        else:
            word_cur = QTextCursor(tc)
            word_cur.select(QTextCursor.SelectionType.WordUnderCursor)
            word = word_cur.selectedText().strip()

        if not word or len(word) < 2 or not word.isidentifier():
            return selections

        doc = self.document()
        find_cur = QTextCursor(doc)
        occurrence_format = QTextCharFormat()
        occurrence_format.setBackground(QColor("#243B53"))

        count = 0
        while count < 80:
            find_cur = doc.find(word, find_cur, QTextDocument.FindFlag.FindWholeWords)
            if find_cur.isNull():
                break
            sel = QTextEdit.ExtraSelection()
            sel.cursor = find_cur
            sel.format = occurrence_format
            selections.append(sel)
            count += 1

        return selections

    def highlight_current_line(self):
        """Подсветка текущей строки, парных скобок и контекстных вхождений идентификатора"""
        extra_selections = []
        
        if not self.isReadOnly():
            selection = QTextEdit.ExtraSelection()
            line_color = QColor("#2D3139")
            line_color.setAlpha(80)
            selection.format.setBackground(line_color)
            selection.format.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
            selection.cursor = self.textCursor()
            selection.cursor.clearSelection()
            extra_selections.append(selection)

        # Подсветка одинаковых вхождений идентификатора/слова
        extra_selections.extend(self._get_occurrence_selections())

        # Подсветка парных скобок
        extra_selections.extend(self._get_bracket_selections())
        
        # Добавляем прямоугольные выделения, если они есть
        if hasattr(self, 'rectangle_selections'):
            extra_selections.extend(self.rectangle_selections)
        
        self.setExtraSelections(extra_selections)

    # Line operations (VS Code semantics)

    def _selected_block_range(self):
        """Return (first_block_number, last_block_number) touched by the selection."""
        cursor = self.textCursor()
        doc = self.document()
        start_pos = cursor.selectionStart()
        end_pos = cursor.selectionEnd()
        first = doc.findBlock(start_pos).blockNumber()
        last_block = doc.findBlock(end_pos)
        # If the selection ends exactly at the start of a block, that block is
        # not really included (VS Code behaves the same way).
        if last_block.blockNumber() > first and last_block.position() == end_pos:
            last = last_block.blockNumber() - 1
        else:
            last = last_block.blockNumber()
        return first, last

    def _document_lines(self) -> List[str]:
        return self.toPlainText().split('\n')

    def _replace_document_lines(self, lines: List[str], anchor_block: int, anchor_col: int,
                                select_blocks: Optional[Tuple[int, int]] = None):
        """Re-write the document in one undo step and restore the cursor/selection."""
        cursor = self.textCursor()
        cursor.beginEditBlock()
        try:
            full = QTextCursor(self.document())
            full.select(QTextCursor.SelectionType.Document)
            full.removeSelectedText()
            full.insertText('\n'.join(lines))
        finally:
            cursor.endEditBlock()

        doc = self.document()
        anchor_block = max(0, min(anchor_block, doc.blockCount() - 1))
        block = doc.findBlockByNumber(anchor_block)
        col = max(0, min(anchor_col, len(block.text())))
        new_cursor = QTextCursor(block)
        new_cursor.setPosition(block.position() + col)
        if select_blocks:
            first, last = select_blocks
            first = max(0, min(first, doc.blockCount() - 1))
            last = max(first, min(last, doc.blockCount() - 1))
            start = doc.findBlockByNumber(first).position()
            end_block = doc.findBlockByNumber(last)
            end = end_block.position() + len(end_block.text())
            if last == doc.blockCount() - 1:
                end = doc.characterCount() - 1
            new_cursor.setPosition(start)
            new_cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(new_cursor)

    def _move_line_up(self):
        """Переместить текущую строку/блок вверх (Alt+Up)"""
        first, last = self._selected_block_range()
        if first <= 0:
            return
        cursor = self.textCursor()
        col = cursor.positionInBlock()
        had_selection = cursor.hasSelection()
        lines = self._document_lines()
        block_lines = lines[first:last + 1]
        del lines[first:last + 1]
        new_first = first - 1
        lines[new_first:new_first] = block_lines
        self._replace_document_lines(
            lines, new_first, col,
            select_blocks=(new_first, last - 1) if had_selection else None,
        )

    def _move_line_down(self):
        """Переместить текущую строку/блок вниз (Alt+Down)"""
        first, last = self._selected_block_range()
        lines = self._document_lines()
        if last >= len(lines) - 1:
            return
        cursor = self.textCursor()
        col = cursor.positionInBlock()
        had_selection = cursor.hasSelection()
        for i in range(last, first - 1, -1):
            lines[i], lines[i + 1] = lines[i + 1], lines[i]
        self._replace_document_lines(
            lines, first + 1, col,
            select_blocks=(first + 1, last + 1) if had_selection else None,
        )

    def _duplicate_block_up(self):
        """Дублировать текущую строку/блок вверх (Shift+Alt+Up)"""
        first, last = self._selected_block_range()
        lines = self._document_lines()
        block_lines = lines[first:last + 1]
        lines[first:first] = block_lines
        cursor = self.textCursor()
        self._replace_document_lines(
            lines, first, cursor.positionInBlock(),
            select_blocks=(first, first + (last - first)),
        )

    def _duplicate_block_down(self):
        """Дублировать текущую строку/блок вниз (Shift+Alt+Down)"""
        first, last = self._selected_block_range()
        lines = self._document_lines()
        block_lines = lines[first:last + 1]
        lines[last + 1:last + 1] = block_lines
        cursor = self.textCursor()
        self._replace_document_lines(
            lines, first + (last - first) + 1, cursor.positionInBlock(),
            select_blocks=(first + (last - first) + 1, last + (last - first) + 1),
        )

    def _duplicate_line_up(self):
        """Дублировать строку/блок вверх (Shift+Alt+Up)"""
        self._duplicate_block_up()

    def _duplicate_line_down(self):
        """Дублировать строку/блок вниз (Shift+Alt+Down)"""
        self._duplicate_block_down()

    def _delete_block(self):
        """Удалить текущую строку/блок (Ctrl+Shift+K), корректно обрабатывая последнюю строку."""
        first, last = self._selected_block_range()
        lines = self._document_lines()
        del lines[first:last + 1]
        if not lines:
            lines = ['']
        anchor = min(first, len(lines) - 1)
        cursor = self.textCursor()
        self._replace_document_lines(lines, anchor, cursor.positionInBlock())

    def _select_next_occurrence(self):
        """Выбрать следующее вхождение слова или текущее слово (Ctrl+D)"""
        tc = self.textCursor()
        if not tc.hasSelection():
            tc.select(QTextCursor.SelectionType.WordUnderCursor)
            self.setTextCursor(tc)
            return

        selected = tc.selectedText()
        doc = self.document()
        find_cur = doc.find(selected, tc, QTextDocument.FindFlag.FindCaseSensitively)
        if find_cur.isNull():
            # Зацикливание к началу документа
            find_cur = doc.find(selected, 0, QTextDocument.FindFlag.FindCaseSensitively)
        if not find_cur.isNull():
            self.setTextCursor(find_cur)
    
    def _insert_completion(self, completion: str):
        """Вставить выбранный вариант и закрыть список подсказок."""
        completion = str(completion).split("\t", 1)[0]
        prefix = str(self.completer.completionPrefix())
        tc = self.textCursor()
        if prefix:
            tc.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(prefix))
            tc.removeSelectedText()
        tc.insertText(completion)
        self.setTextCursor(tc)
        self._dismiss_completion()
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def _accept_completion(self):
        popup = self.completer.popup()
        index = popup.currentIndex()
        if not index.isValid() and self.completer.completionCount():
            index = self.completer.completionModel().index(0, 0)
        if index.isValid():
            self._insert_completion(index.data(Qt.ItemDataRole.DisplayRole))
        else:
            popup.hide()
    
    def _trigger_completion(self, *, explicit=False):
        """Интеллектуальное автодополнение (Jedi IntelliSense + Workspace Index + AST + Extensions)."""
        tc = self.textCursor()
        line_before = tc.block().text()
        # QTextCursor columns are UTF-16 offsets, while Jedi takes code points.
        line_before = line_before.encode("utf-16-le")[:tc.positionInBlock() * 2].decode("utf-16-le")
        match = re.search(r"[^\W\d]\w*$", line_before)
        prefix = match.group(0) if match else ""
        member = re.search(r"([^\W\d]\w*)\.\w*$", line_before)
        member_access = line_before.endswith(".") or bool(member)
        if not prefix and not explicit and not member_access:
            self._dismiss_completion()
            return

        key = self._completion_key()
        self._completion_context = (*key, explicit)
        completion_items = {}
        text = None
        prefix_lower = prefix.lower()
        _, local_names, local_types = self._local_completions

        is_python = (self.language.lower() in ("python", "py", "")
                     or self.language_config.name.lower() == "python")
        if is_python:
            cached_key, cached_items = getattr(self, "_jedi_cache", (None, {}))
            if cached_key == key:
                completion_items.update(cached_items)
            elif not getattr(self, "_jedi_busy", False) and (explicit or member_access or len(prefix) >= 2):
                self._jedi_busy = True
                text = self.toPlainText()
                parent_mod = self._get_modern_editor_parent()
                file_path = str(getattr(parent_mod, "file_path", "") or "temp.py")
                line, column = tc.blockNumber() + 1, len(line_before)

                def compute(source=text):
                    import jedi
                    kinds = {"function": "function", "method": "function",
                             "class": "class", "module": "module", "keyword": "keyword"}
                    return {item.name: kinds.get(item.type, "local")
                            for item in jedi.Script(code=source, path=file_path).complete(line=line, column=column)}

                def ready(items):
                    self._jedi_busy = False
                    self._jedi_cache = (key, items)
                    self._refresh_completion()

                from services.background import run_async
                run_async(compute, on_done=ready, on_error=lambda _: ready({}))

        if not member_access:
            for word in self.language_config.keywords:
                if word.lower().startswith(prefix_lower):
                    completion_items.setdefault(word, "keyword")
            start = bisect_left(local_names, (prefix_lower, ""))
            for folded, word in local_names[start:start + 81]:
                if not folded.startswith(prefix_lower):
                    break
                completion_items.setdefault(word, "local")

        if self.workspace_index is not None:
            if not member_access:
                for word in self.workspace_index.complete(prefix, self.language, limit=80):
                    completion_items.setdefault(word, "workspace")
            elif member:
                class_name = local_types.get(member.group(1))
                if class_name:
                    for word in self.workspace_index.complete_members(class_name, prefix):
                        completion_items.setdefault(word, "member")

        # 5. Провайдеры автодополнения из установленных расширений
        if self.extension_manager is not None:
            for provider in self.extension_manager.get_completion_providers():
                try:
                    if hasattr(provider, "complete"):
                        try:
                            items = provider.complete(self, prefix)
                        except TypeError:
                            items = provider.complete(text if text is not None else self.toPlainText(), self.language, prefix)
                        for item in items or []:
                            label = getattr(item, "label", str(item))
                            completion_items[str(label)] = "builtin"
                except Exception:
                    logger.exception("Completion provider error")

        ranks = {"workspace": 2, "keyword": 1}
        filtered = sorted(
            ((word, kind) for word, kind in completion_items.items()
             if word and word != prefix and word.lower().startswith(prefix_lower)),
            key=lambda item: (not item[0].startswith(prefix), ranks.get(item[1], 0), item[0].lower()),
        )[:80]
        popup = self.completer.popup()
        selected = popup.currentIndex().data() if popup.isVisible() else None
        self.completer.update_completions(filtered)
        self.completer.setCompletionPrefix(prefix)
        if filtered:
            rect = self.cursorRect()
            rect.translate(-self.fontMetrics().horizontalAdvance(prefix), 0)
            self.completer.complete(rect)
            row = next((i for i, (word, _) in enumerate(filtered) if word == selected), 0)
            popup.setCurrentIndex(self.completer.completionModel().index(row, 0))
        else:
            popup.hide()

    def _refresh_completion(self):
        context = self._completion_context
        if context and context[:3] == self._completion_key() and (self.hasFocus() or self.completer.popup().isVisible()):
            self._trigger_completion(explicit=context[3])

    def _delayed_analysis(self):
        key = self.language, self.document().revision()
        if self._local_completions[0] == key or getattr(self, "_local_analysis_busy", False):
            return
        source = self.toPlainText()
        self._local_analysis_busy = True

        def compute():
            analyzer = CodeAnalyzer(key[0])
            analyzer.analyze_code(source)
            names = sorted({(name.lower(), name) for name in analyzer.get_completion_list()})
            constructor_types = {}
            for match in re.finditer(r"\b([^\W\d]\w*)\s*=\s*([A-Za-z_]\w*)\s*\(", source):
                name, class_name = match.groups()
                constructor_types.setdefault(name, class_name)
            return names, constructor_types

        def ready(result):
            self._local_analysis_busy = False
            if key == (self.language, self.document().revision()):
                self._local_completions = (key, *result)
                self._refresh_completion()
            elif not self.analysis_timer.isActive():
                self.analysis_timer.start(450)

        from services.background import run_async
        run_async(compute, on_done=ready, on_error=lambda _: ready(((), {})))

    def _get_modern_editor_parent(self):
        p = self.parent()
        while p and not hasattr(p, 'show_find_bar'):
            p = p.parent()
        return p

    def _indent_selection(self):
        cursor = self.textCursor()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        doc = self.document()
        start_block = doc.findBlock(start)
        end_block = doc.findBlock(end)
        tab_spaces = " " * getattr(self, 'tab_width', 4)

        cursor.beginEditBlock()
        try:
            block = start_block
            while block.isValid():
                c = QTextCursor(block)
                c.insertText(tab_spaces)
                if block == end_block:
                    break
                block = block.next()
        finally:
            cursor.endEditBlock()

    def _unindent_selection(self):
        cursor = self.textCursor()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        doc = self.document()
        start_block = doc.findBlock(start)
        end_block = doc.findBlock(end)
        tab_w = getattr(self, 'tab_width', 4)

        cursor.beginEditBlock()
        try:
            block = start_block
            while block.isValid():
                text = block.text()
                c = QTextCursor(block)
                spaces_to_remove = 0
                for char in text[:tab_w]:
                    if char == ' ':
                        spaces_to_remove += 1
                    elif char == '\t':
                        spaces_to_remove = 1
                        break
                    else:
                        break
                if spaces_to_remove > 0:
                    c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, spaces_to_remove)
                    c.removeSelectedText()
                if block == end_block:
                    break
                block = block.next()
        finally:
            cursor.endEditBlock()

    def _toggle_comment_current(self):
        p = self._get_modern_editor_parent()
        if p and hasattr(p, '_toggle_comment'):
            p._toggle_comment()

    def _duplicate_line_current(self):
        p = self._get_modern_editor_parent()
        if p and hasattr(p, '_duplicate_line'):
            p._duplicate_line()

    def _delete_line_current(self):
        p = self._get_modern_editor_parent()
        if p and hasattr(p, '_delete_line'):
            p._delete_line()

    def keyPressEvent(self, event):
        """Обработка нажатий клавиш с расширенными возможностями"""
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)

        # F12: перейти к определению (Go to Definition), Shift+F12: найти ссылки (Find References)
        if event.key() == Qt.Key.Key_F12:
            if shift:
                self.action_find_references()
            else:
                self.action_goto_definition()
            event.accept()
            return

        # 0. Масштабирование шрифта редактора (Ctrl++, Ctrl+=, Ctrl+-, Ctrl+_, Ctrl+0, Numpad)
        is_zoom_in = ctrl and not alt and event.key() in (Qt.Key.Key_Equal, Qt.Key.Key_Plus)
        is_zoom_out = ctrl and not alt and event.key() in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore)
        is_zoom_reset = ctrl and not alt and event.key() == Qt.Key.Key_0

        if is_zoom_in:
            self._zoom_in()
            event.accept()
            return
        if is_zoom_out:
            self._zoom_out()
            event.accept()
            return
        if is_zoom_reset:
            self._reset_zoom()
            event.accept()
            return

        # 1. Ctrl+Space: автодополнение
        if ctrl and event.key() == Qt.Key.Key_Space:
            self._trigger_completion(explicit=True)
            return

        # 2. Перемещение строк вверх/вниз (Alt+Up, Alt+Down)
        #    Shift+Alt+<стрелка> обрабатывается раньше, чтобы не конфликтовать.
        if alt and not ctrl and (event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down)):
            if shift:
                if event.key() == Qt.Key.Key_Up:
                    self._duplicate_line_up()
                else:
                    self._duplicate_line_down()
            elif event.key() == Qt.Key.Key_Up:
                self._move_line_up()
            else:
                self._move_line_down()
            return

        # 4. Выбор следующего вхождения (Ctrl+D)
        if ctrl and not shift and not alt and event.key() == Qt.Key.Key_D:
            self._select_next_occurrence()
            return

        # 5. Прямоугольное выделение
        if event.key() == Qt.Key.Key_Escape and self.selection_mode == SelectionMode.RECTANGLE:
            # Leaving rectangle mode with Esc used to live in a second, dead
            # keyPressEvent definition that the class body overrode.
            self.selection_mode = SelectionMode.NORMAL
            self.rectangle_selections.clear()
            self.rectangleSelectionChanged.emit(False)
            self.viewport().update()
            return
        if self.selection_mode == SelectionMode.RECTANGLE and self.rectangle_selections:
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.delete_rectangle_selection()
                return
            elif ctrl and event.key() == Qt.Key.Key_C:
                self.copy_rectangle_selection()
                return
            elif ctrl and event.key() == Qt.Key.Key_X:
                self.cut_rectangle_selection()
                return
            elif event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
                self.insert_text_in_rectangle("\n")
                return
            elif event.text() and not event.modifiers():
                self.insert_text_in_rectangle(event.text())
                return

        # 6. Отступы блоков клавишами Tab / Shift+Tab
        if event.key() == Qt.Key.Key_Backtab or (event.key() == Qt.Key.Key_Tab and shift):
            self._unindent_selection()
            return
        elif event.key() == Qt.Key.Key_Tab and not self.completer.popup().isVisible():
            if self.textCursor().hasSelection():
                self._indent_selection()
                return

        # 7. Горячие клавиши рабочей среды.
        # Важно: НЕ перехватываем стандартные клавиши редактирования текста
        # (Ctrl+C/V/X/A/Z/Y/D/W/Del) — их обрабатывает сам QPlainTextEdit,
        # а действия уровня приложения приходят через QShortcut в главном окне.
        if ctrl and event.key() == Qt.Key.Key_P:
            win = self.window()
            if shift and hasattr(win, 'show_command_palette'):
                win.show_command_palette()
                return
            if not shift and hasattr(win, 'action_quick_open'):
                win.action_quick_open()
                return
        if event.key() == Qt.Key.Key_F1:
            win = self.window()
            if hasattr(win, 'show_command_palette'):
                win.show_command_palette()
                return
        if event.key() == Qt.Key.Key_F5:
            win = self.window()
            if ctrl and hasattr(win, "action_run_project"):
                win.action_run_project()
                return
            if shift and hasattr(win, "action_debug_from_shortcut"):
                win.action_debug_from_shortcut()
                return
            if hasattr(win, "action_run_from_f5"):
                win.action_run_from_f5()
                return
            if hasattr(win, "action_run_file"):
                win.action_run_file()
                return
        if ctrl and event.key() == Qt.Key.Key_G:
            win = self.window()
            if hasattr(win, 'action_goto_line'):
                win.action_goto_line()
                return
        if ctrl and shift and event.key() == Qt.Key.Key_B:
            p = self._get_modern_editor_parent()
            if p and hasattr(p, 'toggle_code_lens'):
                p.toggle_code_lens()
                return
        if ctrl and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            p = self._get_modern_editor_parent()
            if p and hasattr(p, '_run_current_block_shortcut'):
                p._run_current_block_shortcut()
                return
        if ctrl and (event.key() in (Qt.Key.Key_QuoteLeft, Qt.Key.Key_AsciiTilde) or event.text() == '`'):
            win = self.window()
            if hasattr(win, 'toggle_terminal'):
                win.toggle_terminal()
                return
        if ctrl and (event.key() == Qt.Key.Key_Backslash or event.text() == '\\'):
            win = self.window()
            if hasattr(win, 'toggle_sidebar'):
                win.toggle_sidebar()
                return
        if ctrl and shift and event.key() == Qt.Key.Key_F:
            win = self.window()
            if hasattr(win, '_focus_search'):
                win._focus_search()
                return
        if ctrl and event.key() == Qt.Key.Key_Slash:
            self._toggle_comment_current()
            return
        if ctrl and shift and event.key() == Qt.Key.Key_K:
            self._delete_line_current()
            return
        if ctrl and not shift and event.key() == Qt.Key.Key_F:
            p = self._get_modern_editor_parent()
            if p:
                p.show_find_bar()
                return
        if ctrl and not shift and event.key() == Qt.Key.Key_H:
            p = self._get_modern_editor_parent()
            if p:
                p.show_replace_bar()
                return

        # 8. Удаление парных скобок и кавычек при Backspace
        if event.key() == Qt.Key.Key_Backspace and not self.textCursor().hasSelection():
            cursor = self.textCursor()
            block_text = cursor.block().text()
            pos = cursor.positionInBlock()
            if 0 < pos < len(block_text):
                prev_ch = block_text[pos - 1]
                next_ch = block_text[pos]
                pairs = {'(': ')', '[': ']', '{': '}', '"': '"', "'": "'"}
                if pairs.get(prev_ch) == next_ch:
                    cursor.deletePreviousChar()
                    cursor.deleteChar()
                    self.setTextCursor(cursor)
                    return

        # 9. Автозакрытие скобок и пропуск закрывающих
        if getattr(self.language_config, 'brace_auto_close', True):
            if self._handle_auto_closure(event):
                return

        # 10. Умные отступы при Enter с расщеплением фигурных скобок
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._handle_smart_indent()
            return

        # 11. Комплитер
        if self.completer.popup().isVisible():
            if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Enter, Qt.Key.Key_Return):
                self._accept_completion()
                return
            if event.key() == Qt.Key.Key_Escape:
                self._dismiss_completion()
                return
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                QtWidgets.QApplication.sendEvent(self.completer.popup(), event)
                return

        if event.key() == Qt.Key.Key_Escape:
            self._dismiss_completion()

        typed = event.text()
        super().keyPressEvent(event)
        if (typed and (typed[-1].isalnum() or typed[-1] in "_.") and not ctrl
                or event.key() == Qt.Key.Key_Backspace):
            self.completion_timer.start(85)
        elif typed:
            self._dismiss_completion()

    def _handle_auto_closure(self, event):
        """Автоматическое закрытие скобок и кавычек с поддержкой пропуска и оборачивания выделения"""
        closure_map = {'"': '"', "'": "'", '(': ')', '[': ']', '{': '}'}
        closing_chars = {')', ']', '}', '"', "'"}
        char = event.text()

        if char in closing_chars:
            cursor = self.textCursor()
            if not cursor.hasSelection():
                block_text = cursor.block().text()
                pos = cursor.positionInBlock()
                if pos < len(block_text) and block_text[pos] == char:
                    cursor.movePosition(QTextCursor.MoveOperation.Right)
                    self.setTextCursor(cursor)
                    return True

        if char in closure_map:
            cursor = self.textCursor()
            if cursor.hasSelection():
                sel = cursor.selectedText()
                cursor.insertText(char + sel + closure_map[char])
                return True
            else:
                cursor.insertText(char + closure_map[char])
                cursor.movePosition(QTextCursor.MoveOperation.Left)
                self.setTextCursor(cursor)
                return True
        return False

    def _handle_smart_indent(self):
        """Умное добавление отступов при нажатии Enter с расщеплением фигурных скобок"""
        cursor = self.textCursor()
        current_block = cursor.block()
        line_text = current_block.text() if current_block.isValid() else ""

        col = cursor.positionInBlock()
        prefix = line_text[:col]
        indent = len(prefix) - len(prefix.lstrip(' \t'))
        base_indent = prefix[:indent]
        tab_spaces = ' ' * getattr(self, 'tab_width', 4)

        # Расщепление при нажатии Enter между парными скобками: {} или () или []
        if 0 < col < len(line_text):
            prev_ch = line_text[col - 1]
            next_ch = line_text[col]
            if (prev_ch == '{' and next_ch == '}') or (prev_ch == '(' and next_ch == ')') or (prev_ch == '[' and next_ch == ']'):
                cursor.beginEditBlock()
                cursor.insertText('\n' + base_indent + tab_spaces + '\n' + base_indent)
                cursor.movePosition(QTextCursor.MoveOperation.Up)
                cursor.movePosition(QTextCursor.MoveOperation.EndOfLine)
                cursor.endEditBlock()
                self.setTextCursor(cursor)
                return

        if getattr(self, 'language_config', None) and getattr(self.language_config, 'auto_indent', False):
            if prefix.rstrip().endswith((':', '{', '[', '(', '=>')):
                base_indent += tab_spaces

        cursor.insertText('\n' + base_indent)
    
    def set_language(self, language: str):
        """Изменение языка программирования"""
        self.language = language
        self._local_completions = (None, (), {})
        self._dismiss_completion()
        self._jedi_cache = (None, {})
        self.language_config = self._get_language_config(language)
        self.highlighter = ModernSyntaxHighlighter(self.document(), self.language_config)
        self.analysis_timer.start(450)


@designer_form
class ModernCodeEditor(QWidget):
    """Современный редактор кода с поддержкой различных языков и прямоугольного выделения"""
    
    rectangleSelectionActive = pyqtSignal(bool)
    
    def __init__(self, parent=None, language: str = "", settings: dict = None, workspace_index=None, extension_manager=None):
        super().__init__(parent)
        self.language = language
        self.settings = settings or {}
        self.workspace_index = workspace_index
        self.extension_manager = extension_manager
        self.file_path = None
        self._markdown_preview = None
        self._markdown_splitter = None
        
        self._setup_ui()
        self._setup_shortcuts()
        self._setup_status_bar()

    def show_markdown_preview(self, file_path: str, *, toggle: bool = True):
        """Show a live Markdown preview beside the source in this editor tab."""
        from widgets.MarkdownViewerWidget import MarkdownViewerWidget

        if self._markdown_preview is None:
            splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)
            index = self._root_layout.indexOf(self.editor)
            self._root_layout.removeWidget(self.editor)
            splitter.addWidget(self.editor)
            preview = MarkdownViewerWidget(file_path=file_path, parent=splitter)
            splitter.addWidget(preview)
            splitter.setChildrenCollapsible(False)
            splitter.setStretchFactor(0, 1)
            splitter.setStretchFactor(1, 1)
            self._root_layout.insertWidget(index, splitter, 1)
            preview.open_editor_requested.connect(self.hide_markdown_preview)
            preview.open_preview_requested.connect(self._open_markdown_link)
            self._markdown_splitter = splitter
            self._markdown_preview = preview
        elif toggle and self._markdown_preview.isVisible():
            self.hide_markdown_preview()
            return self._markdown_preview

        self._markdown_preview.file_path = file_path
        self._markdown_preview.bind_source(self.editor)
        self._markdown_preview.show()
        half_width = max(320, self._markdown_splitter.width() // 2)
        self._markdown_splitter.setSizes([half_width, half_width])
        return self._markdown_preview

    def hide_markdown_preview(self, *_args):
        if self._markdown_preview is not None:
            self._markdown_preview.hide()
            self.editor.setFocus()

    def _open_markdown_link(self, path: str):
        manager = getattr(self.window(), "file_manager", None)
        if manager is not None:
            manager.open_markdown_file(path)
    
    def set_completion_context(self, workspace_index=None, extension_manager=None):
        self.workspace_index = workspace_index
        self.extension_manager = extension_manager
        self.editor.workspace_index = workspace_index
        self.editor.extension_manager = extension_manager

    def _setup_ui(self):
        """Настройка пользовательского интерфейса с поиском и кодовым радаром."""
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)
        
        # 1. Основной редактор кода
        self.editor = CodeEditor(language=self.language, settings=self.settings, workspace_index=self.workspace_index, extension_manager=self.extension_manager)
        self._root_layout.addWidget(self.editor, 1)

        # 2. Панель быстрого поиска и замены (Ctrl+F / Ctrl+H)
        try:
            self.find_bar = FindReplaceBar(self)
            self.find_bar.hide()
            self._root_layout.insertWidget(0, self.find_bar)
        except Exception:
            self.find_bar = None

        try:
            self.code_lens = CodeLensBar(self)
            insert_idx = 1 if (hasattr(self, 'find_bar') and self.find_bar) else 0
            self._root_layout.insertWidget(insert_idx, self.code_lens)
            self.code_radar = self.code_lens  # backwards-compatibility alias
        except Exception:
            self.code_lens = None
            self.code_radar = None
    
    def _setup_status_bar(self):
        """Настройка компактного статус-бара редактора с переключателем CodeLens."""
        self.status_bar_frame = QFrame()
        self.status_bar_frame.setObjectName("editorStatusBarFrame")
        # Styling comes from design/theme.qss (QFrame#editorStatusBarFrame +
        # QToolButton.statusActionBtn) so the strip matches every other bar.
        sb_layout = QHBoxLayout(self.status_bar_frame)
        sb_layout.setContentsMargins(10, 0, 10, 0)
        sb_layout.setSpacing(6)

        self.status_bar = QLabel()
        self.status_bar.setObjectName("editorStatusBar")
        sb_layout.addWidget(self.status_bar)

        sb_layout.addStretch(1)

        # Центральная часть: индикатор занятости (stop_busy_indicator / start_busy_indicator)
        self.center_status_widget = QWidget()
        center_layout = QHBoxLayout(self.center_status_widget)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(6)

        try:
            from widgets.LoadingSpinner import MiniSpinner
            self.editor_spinner = MiniSpinner(self.center_status_widget)
            self.editor_spinner.hide()
            center_layout.addWidget(self.editor_spinner)
            self._busy_spinner_delay = QTimer(self.center_status_widget)
            self._busy_spinner_delay.setSingleShot(True)
            self._busy_spinner_delay.timeout.connect(self.editor_spinner.start)
        except Exception:
            self.editor_spinner = None

        self.center_status_label = QLabel("")
        self.center_status_label.setObjectName("editorCenterStatus")
        center_layout.addWidget(self.center_status_label)
        sb_layout.addWidget(self.center_status_widget)

        sb_layout.addStretch(1)

        # 1. Action: Clean Code Menu
        self.clean_code_btn = QtWidgets.QToolButton()
        self.clean_code_btn.setProperty("class", "statusActionBtn")
        self.clean_code_btn.setText("Форматировать")
        set_line_icon(self.clean_code_btn, "code")
        self.clean_code_btn.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.clean_code_btn.setToolTip("Форматировать Python (Shift+Alt+F)")
        clean_menu = QtWidgets.QMenu(self.clean_code_btn)

        act_clean_all = clean_menu.addAction("Форматировать весь файл")
        act_clean_all.triggered.connect(self.format_entire_file)

        act_clean_sel = clean_menu.addAction("Форматировать выделенный фрагмент")
        act_clean_sel.triggered.connect(self.format_selection)

        clean_menu.addSeparator()
        act_strip_comments = clean_menu.addAction("Удалить все комментарии из файла")
        act_strip_comments.setToolTip("Убрать построчные и блочные комментарии, не затрагивая строковые литералы")
        act_strip_comments.triggered.connect(self.remove_all_comments)

        self.clean_code_btn.setMenu(clean_menu)
        sb_layout.addWidget(self.clean_code_btn)

        # 2. Action: Documentation Menu
        self.docstring_btn = QtWidgets.QToolButton()
        self.docstring_btn.setProperty("class", "statusActionBtn")
        self.docstring_btn.setText("Docstrings")
        set_line_icon(self.docstring_btn, "document")
        self.docstring_btn.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.docstring_btn.setToolTip("Добавить docstrings")
        doc_menu = QtWidgets.QMenu(self.docstring_btn)

        act_doc_curr = doc_menu.addAction("Для функции или класса")
        act_doc_curr.triggered.connect(self.generate_docstring_current)

        act_doc_all = doc_menu.addAction("Документировать весь файл")
        act_doc_all.triggered.connect(self.generate_docstrings_entire_file)

        self.docstring_btn.setMenu(doc_menu)
        sb_layout.addWidget(self.docstring_btn)

        # 3. Action: CodeLens Toggle
        self.lens_toggle_btn = QtWidgets.QToolButton()
        self.lens_toggle_btn.setObjectName("lensToggleBtn")
        self.lens_toggle_btn.setText("CodeLens")
        self.lens_toggle_btn.setToolTip("Включить / скрыть панель CodeLens и экспресс-действий (Ctrl+Shift+B)")
        self.lens_toggle_btn.clicked.connect(self.toggle_code_lens)
        sb_layout.addWidget(self.lens_toggle_btn)

        self._root_layout.addWidget(self.status_bar_frame, 0)

        # Подключаем сигналы для обновления статус-бара
        self.editor.cursorPositionChanged.connect(self.update_status_bar)
        self.editor.textChanged.connect(self.update_status_bar)
        self.editor.rectangleSelectionChanged.connect(self._on_rectangle_selection_status)
    
    def _on_rectangle_selection_status(self, active: bool):
        """Обновление статуса прямоугольного выделения"""
        self.rectangleSelectionActive.emit(active)
        self.update_status_bar()
    
    def update_status_bar(self):
        """Обновление статус-бара"""
        cursor = self.editor.textCursor()
        line = cursor.blockNumber() + 1
        column = cursor.positionInBlock() + 1
        lines = self.editor.document().blockCount()
        
        # Информация о выделении
        if self.editor.selection_mode == SelectionMode.RECTANGLE and self.editor.rectangle_selections:
            rect_info = f" [RECT: {len(self.editor.rectangle_selections)} lines]"
        else:
            rect_info = ""
        
        # Информация о режиме
        mode = "RECT" if self.editor.selection_mode == SelectionMode.RECTANGLE else "INS"
        wrap_info = " | Wrap: ON" if self.editor.lineWrapMode() == QPlainTextEdit.LineWrapMode.WidgetWidth else ""
        
        self.status_bar.setText(f"Ln {line}, Col {column} | Lines: {lines} | Mode: {mode}{rect_info}{wrap_info}")
    
    def _setup_shortcuts(self):
        """Настройка горячих клавиш с контекстом WidgetWithChildrenShortcut"""
        shortcuts = {
            "Ctrl+=": self._zoom_in,
            "Ctrl++": self._zoom_in,
            "Ctrl+Shift+=": self._zoom_in,
            "Ctrl+Shift++": self._zoom_in,
            "Ctrl+-": self._zoom_out,
            "Ctrl+_": self._zoom_out,
            "Ctrl+0": self._reset_zoom,
            "Ctrl+/": self._toggle_comment,
            "Ctrl+D": self.editor._select_next_occurrence,
            "Ctrl+Shift+K": self._delete_line,
            "Alt+Up": self.editor._move_line_up,
            "Alt+Down": self.editor._move_line_down,
            "Shift+Alt+Up": self.editor._duplicate_line_up,
            "Shift+Alt+Down": self.editor._duplicate_line_down,
            "Ctrl+F": self.show_find_bar,
            "Ctrl+H": self.show_replace_bar,
            "Ctrl+Home": lambda: self.editor.moveCursor(QtGui.QTextCursor.MoveOperation.Start),
            "Ctrl+End": lambda: self.editor.moveCursor(QtGui.QTextCursor.MoveOperation.End),
            "Ctrl+Shift+B": self.toggle_code_lens,
            "Ctrl+Shift+R": self.toggle_code_lens,
            "Ctrl+Return": self._run_current_block_shortcut,
            "Ctrl+Enter": self._run_current_block_shortcut,
            "Alt+Z": self.toggle_word_wrap,
            "Shift+Alt+F": self.format_entire_file,
            "Escape": self._on_escape_pressed,
            "Alt+C": self._copy_rectangle,
            "Alt+X": self._cut_rectangle,
            "Alt+V": self._paste_rectangle,
            "Alt+Delete": self._delete_rectangle,
        }
        
        self._shortcuts = []
        for key_sequence, callback in shortcuts.items():
            sc = QShortcut(QKeySequence(key_sequence), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(callback)
            self._shortcuts.append(sc)

    def _on_escape_pressed(self):
        if hasattr(self, 'find_bar') and self.find_bar and self.find_bar.isVisible():
            self.find_bar.hide_bar()
            return
        if self.editor.selection_mode == SelectionMode.RECTANGLE:
            self._cancel_rectangle_selection()

    def show_find_bar(self):
        if hasattr(self, 'find_bar') and self.find_bar:
            self.find_bar.show_find()

    def show_replace_bar(self):
        if hasattr(self, 'find_bar') and self.find_bar:
            self.find_bar.show_replace()

    def toggle_code_lens(self):
        if hasattr(self, 'code_lens') and self.code_lens:
            self.code_lens.setVisible(not self.code_lens.isVisible())

    def toggle_code_radar(self):
        self.toggle_code_lens()

    def _run_current_block_shortcut(self):
        if hasattr(self.editor, 'run_selected_code') and self.editor.textCursor().hasSelection():
            self.editor.run_selected_code()
            return
        if hasattr(self, 'code_lens') and self.code_lens:
            self.code_lens.run_current_block()

    def toggle_word_wrap(self):
        current_mode = self.editor.lineWrapMode()
        new_mode = QPlainTextEdit.LineWrapMode.NoWrap if current_mode == QPlainTextEdit.LineWrapMode.WidgetWidth else QPlainTextEdit.LineWrapMode.WidgetWidth
        self.editor.setLineWrapMode(new_mode)
        self.update_status_bar()

    def toPlainText(self) -> str:
        return self.editor.toPlainText()

    def setPlainText(self, text: str):
        self.editor.setPlainText(text)

    def undo(self):
        self.editor.undo()

    def redo(self):
        self.editor.redo()

    def cut(self):
        self.editor.cut()

    def copy(self):
        self.editor.copy()

    def paste(self):
        self.editor.paste()

    def selectAll(self):
        self.editor.selectAll()

    def select_all(self):
        self.editor.selectAll()

    def textCursor(self):
        return self.editor.textCursor()

    def setTextCursor(self, cursor):
        self.editor.setTextCursor(cursor)

    def document(self):
        return self.editor.document()

    def setFocus(self, reason=Qt.FocusReason.OtherFocusReason):
        self.editor.setFocus(reason)
    
    def format_entire_file(self):
        if hasattr(self, 'code_lens') and self.code_lens:
            self.code_lens.format_entire_file()

    def format_selection(self):
        if hasattr(self, 'code_lens') and self.code_lens:
            self.code_lens.format_selection()

    def remove_all_comments(self):
        """Удалить все комментарии из файла (пункт меню «Форматировать»)."""
        if hasattr(self, 'code_lens') and self.code_lens:
            return self.code_lens.remove_all_comments()
        return False

    def action_goto_definition(self):
        return self.editor.action_goto_definition()

    def action_find_references(self):
        return self.editor.action_find_references()

    def action_goto_openapi(self):
        return self.editor.action_goto_openapi()

    def action_show_call_hierarchy(self):
        return self.editor.action_show_call_hierarchy()

    def generate_docstring_current(self):
        if hasattr(self, 'code_lens') and self.code_lens:
            self.code_lens.generate_docstring_current()

    def generate_docstrings_entire_file(self):
        if hasattr(self, 'code_lens') and self.code_lens:
            self.code_lens.generate_docstrings_entire_file()

    def _zoom_in(self):
        """Увеличение масштаба"""
        self.editor._zoom_in()

    def _zoom_out(self):
        """Уменьшение масштаба"""
        self.editor._zoom_out()

    def _reset_zoom(self):
        """Сброс масштаба"""
        self.editor._reset_zoom()

    def start_busy_indicator(self, message: str = "Выполняется операция..."):
        """Показ анимации и текста статуса в центре строки редактора"""
        if hasattr(self, 'editor_spinner') and self.editor_spinner:
            self._busy_spinner_delay.start(150)
        if hasattr(self, 'center_status_label') and self.center_status_label:
            self.center_status_label.setText(message)
            accent = workbench_accent()
            self.center_status_label.setStyleSheet(
                f"color: {accent};  font-size: 11px; font-weight: 500;"
            )
        self._animate_status_strip(active=True)

    def stop_busy_indicator(self, ready_message: str = "Готово"):
        """Остановка анимации и показ сообщения готовности в центре строки редактора"""
        if hasattr(self, 'editor_spinner') and self.editor_spinner:
            self._busy_spinner_delay.stop()
            self.editor_spinner.stop()
            self.editor_spinner.hide()
        if hasattr(self, 'center_status_label') and self.center_status_label:
            self.center_status_label.setText(ready_message)
            ready = QColor(workbench_accent()).lighter(108).name()
            self.center_status_label.setStyleSheet(
                f"color: {ready};  font-size: 11px; font-weight: 500;"
            )
        self._animate_status_strip(active=False)

    def _animate_status_strip(self, active: bool):
        """Мягкое появление / затухание полосы статуса редактора."""
        label = getattr(self, 'center_status_label', None)
        if label is None:
            return
        try:
            from widgets.animations import fade_in, fade_out, DURATION
        except Exception:
            return
        if active:
            fade_in(label, duration=DURATION["fast"])
        else:
            fade_out(label, duration=DURATION["slow"])

    def flash_status(self, color: str | None = None):
        """Подсветка нижней строки статуса при сохранении/запуске."""
        try:
            from widgets.animations import flash
            frame = getattr(self, 'status_bar_frame', None)
            if frame is not None:
                flash(frame, color=color)
        except Exception:
            pass
    
    def _toggle_comment(self):
        """Комментирование / раскомментирование строк (Bash/Vim-style, как в VS Code).

        Выбранные строки обрабатываются целиком: если ВСЕ непустые строки уже
        закомментированы — комментарий снимается, иначе комментарий добавляется
        наружу отступа (с сохранением относительных отступов).
        """
        cursor = self.editor.textCursor()
        first, last = self.editor._selected_block_range()
        comment_char = getattr(self.editor.language_config, 'line_comment', '#') or '#'
        if not comment_char.strip():
            return

        doc = self.editor.document()
        block_texts = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]

        def _leading_ws(text: str) -> int:
            return len(text) - len(text.lstrip(' \t'))

        def _is_commented(text: str) -> bool:
            stripped = text.strip()
            return bool(stripped) and text.lstrip().startswith(comment_char)

        non_empty = [t for t in block_texts if t.strip()]
        all_commented = bool(non_empty) and all(_is_commented(t) for t in non_empty)

        new_texts = []
        if all_commented:
            for text in block_texts:
                indent = _leading_ws(text)
                body = text[indent:]
                if body.startswith(comment_char):
                    body = body[len(comment_char):]
                    # Убираем ровно один пробел, который добавляли при комментировании.
                    if body.startswith(' '):
                        body = body[1:]
                new_texts.append(text[:indent] + body)
        else:
            min_indent = min(
                (_leading_ws(t) for t in block_texts if t.strip()), default=0
            )
            for text in block_texts:
                if not text.strip():
                    new_texts.append(text)
                    continue
                indent = _leading_ws(text)
                rel = indent - min_indent
                body = text[indent:]
                new_texts.append(' ' * (min_indent + rel) + comment_char + ' ' + body)

        lines = self.editor._document_lines()
        lines[first:last + 1] = new_texts
        anchor_col = cursor.positionInBlock()
        had_selection = cursor.hasSelection()
        self.editor._replace_document_lines(
            lines, first, min(anchor_col, len(new_texts[0]) if new_texts else 0),
            select_blocks=(first, last) if had_selection else None,
        )
    
    def _duplicate_line(self):
        """Дублирование текущей строки/блока (VS Code semantics)."""
        self.editor._duplicate_block_down()

    def _delete_line(self):
        """Удаление текущей строки/блока."""
        self.editor._delete_block()
    
    def _start_rectangle_selection(self):
        """Начало прямоугольного выделения (обрабатывается в mousePressEvent)"""
        pass
    
    def _cancel_rectangle_selection(self):
        """Отмена прямоугольного выделения"""
        self.editor.selection_mode = SelectionMode.NORMAL
        if hasattr(self.editor, 'rectangle_selections'):
            self.editor.rectangle_selections.clear()
        self.editor.setExtraSelections([])
        self.rectangleSelectionActive.emit(False)
        self.update_status_bar()
    
    def _copy_rectangle(self):
        """Копирование прямоугольного выделения"""
        self.editor.copy_rectangle_selection()
    
    def _cut_rectangle(self):
        """Вырезание прямоугольного выделения"""
        self.editor.cut_rectangle_selection()
    
    def _paste_rectangle(self):
        """Вставка в прямоугольное выделение"""
        clipboard = QApplication.clipboard()
        text = clipboard.text()
        if text and self.editor.selection_mode == SelectionMode.RECTANGLE:
            self.editor.insert_text_in_rectangle(text)
    
    def _delete_rectangle(self):
        """Удаление прямоугольного выделения"""
        self.editor.delete_rectangle_selection()
    
    def set_file_path(self, file_path: str, *, snapshot=..., text_format=None):
        """Установка пути к файлу и автоматическое определение языка"""
        self.file_path = Path(file_path)
        if snapshot is ...:
            from core.file_snapshot import snapshot_bytes
            from core.text_file import decode_text_file

            try:
                data = self.file_path.read_bytes()
            except FileNotFoundError:
                snapshot = None
            else:
                snapshot = snapshot_bytes(data)
                if text_format is None:
                    _, text_format = decode_text_file(data)
        self._disk_snapshot = snapshot
        self._text_file_format = text_format
        
        language = LanguageProviderFactory.language_for_path(self.file_path)
        if language and language != self.language:
            self.set_language(language)

        try:
            from core.code_analysis.service import UnifiedCodeAnalysisService
            UnifiedCodeAnalysisService.get_instance().on_document_opened(str(self.file_path), self.get_code())
        except Exception:
            pass
    
    def set_language_by_extension(self, extension: str):
        """Установка языка по расширению файла"""
        provider = LanguageProviderFactory.get_provider_by_extension(extension)
        if provider:
            self.set_language(extension.lstrip("."))
    
    def set_language(self, language: str):
        """Явная установка языка"""
        self.language = language
        self.editor.set_language(language)
    
    def get_file_path(self) -> Optional[Path]:
        return self.file_path

    def get_file_name(self) -> str:
        return self.file_path.name if self.file_path else "Untitled"

    def save_file(self, *, notify_lsp=True) -> bool:
        from core.file_snapshot import snapshot_bytes, snapshot_file
        from core.text_file import TextFileFormat

        self.last_save_error = ""
        if getattr(self, "_large_load_active", False):
            self.last_save_error = "Дождитесь окончания загрузки файла."
            return False
        try:
            if not self.file_path:
                return False
            # Never overwrite a binary file with UTF-8 text.
            suffix = self.file_path.suffix.lower()
            if suffix in {".bin", ".exe", ".out", ".dll", ".so", ".dylib",
                          ".elf", ".hex", ".rom", ".img", ".iso", ".dat"}:
                return False
            expected = getattr(self, "_disk_snapshot", None)
            if snapshot_file(self.file_path) != expected:
                self.last_save_error = "Файл изменён на диске. Сохраните правки через «Сохранить как»."
                return False
            if suffix in {".py", ".pyw", ".pyi"} and getattr(self, "code_lens", None):
                from utils.settings_manager import get_settings_manager

                try:
                    format_on_save = get_settings_manager().get_setting("format_on_save", False)
                except RuntimeError:
                    format_on_save = False
                if format_on_save:
                    self.code_lens.format_entire_file(quiet=True)
            text_format = getattr(self, "_text_file_format", None) or TextFileFormat()
            text = self.editor.document().toRawText().replace("\u2029", "\n")
            try:
                payload = text_format.encode(text)
            except UnicodeEncodeError:
                self.last_save_error = f"Кодировка {text_format.encoding} не поддерживает некоторые символы. Используйте «Сохранить как UTF-8…»."
                return False
            target = QtCore.QSaveFile(str(self.file_path))
            if not target.open(QtCore.QIODevice.OpenModeFlag.WriteOnly):
                self.last_save_error = target.errorString()
                return False
            if target.write(payload) != len(payload):
                self.last_save_error = target.errorString()
                target.cancelWriting()
                return False
            if snapshot_file(self.file_path) != expected:
                target.cancelWriting()
                self.last_save_error = "Файл изменился во время записи. Сохраните правки через «Сохранить как»."
                return False
            if not target.commit():
                self.last_save_error = target.errorString()
                return False
            self._disk_snapshot = snapshot_bytes(payload)
            self._text_file_format = text_format.after_save(payload)
            record_action("file_saved")
            if hasattr(self.editor, "document") and self.editor.document():
                self.editor.document().setModified(False)
            if notify_lsp:
                try:
                    from core.code_analysis.service import UnifiedCodeAnalysisService
                    UnifiedCodeAnalysisService.get_instance().on_document_saved(str(self.file_path))
                except Exception:
                    pass
            return True
        except Exception as e:
            self.last_save_error = str(e)
            logger.exception("Save error")
            return False

    def save_file_as(self, file_path: str, *, utf8=False) -> bool:
        from core.file_snapshot import snapshot_file
        from core.text_file import TextFileFormat

        original_path = self.file_path
        original_snapshot = getattr(self, "_disk_snapshot", None)
        original_format = getattr(self, "_text_file_format", None)
        try:
            destination = Path(file_path)
            same_file = bool(original_path and destination.resolve() == original_path.resolve())
            self.file_path = destination
            if not same_file:
                self._disk_snapshot = snapshot_file(destination)
            if utf8:
                self._text_file_format = (original_format or TextFileFormat()).as_utf8()
            if not self.save_file(notify_lsp=same_file):
                self.file_path = original_path
                self._disk_snapshot = original_snapshot
                self._text_file_format = original_format
                return False
            if not same_file:
                self.set_file_path(file_path, snapshot=self._disk_snapshot, text_format=self._text_file_format)
            return True
        except Exception as e:
            self.file_path = original_path
            self._disk_snapshot = original_snapshot
            self._text_file_format = original_format
            self.last_save_error = str(e)
            logger.exception("Save as error")
            return False
    
    def get_code(self) -> str:
        return self.editor.toPlainText()
    
    def set_code(self, code: str):
        self.editor.setPlainText(code)
        # The editor already types with the configured font, so re-formatting
        # the whole document is only needed when the sizes are out of sync.
        # Doing it unconditionally cost ~200 ms per opened file (the whole
        # document is selected and merged into a new char format) and that
        # freeze was visible as stalled animations on every tab open.
        current_size = self.editor.font().pointSize()
        if current_size <= 0:
            current_size = self.editor.font().pixelSize()
        desired = int(self.settings.get("editor_font_size",
                                        self.settings.get("fontsize", 13)) or 13)
        if current_size <= 0:
            current_size = desired
        if current_size != desired:
            self.editor._apply_font_size(desired)
        if hasattr(self.editor, "document") and self.editor.document():
            self.editor.document().setModified(False)

    def load_large_file(self, content: str, file_path: str, *, snapshot, text_format):
        """Insert large text in small GUI batches so timers and repaint keep running."""
        self._large_load_active = True
        self.file_path = Path(file_path)
        self._disk_snapshot = snapshot
        self._text_file_format = text_format
        self.editor.setReadOnly(True)
        undo_enabled = self.editor.isUndoRedoEnabled()
        self.editor.setUndoRedoEnabled(False)
        self.editor.set_syntax_highlighting_enabled(False)
        self.editor.blockSignals(True)
        self.start_busy_indicator(f"Загрузка {self.file_path.name}…")
        timer = QTimer(self)
        timer.setInterval(0)
        self._large_load_timer = timer
        position = 0

        def append_chunk():
            nonlocal position
            end = min(len(content), position + 32_768)
            cursor = QTextCursor(self.editor.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(content[position:end])
            position = end
            if position < len(content):
                self.center_status_label.setText(
                    f"Загрузка {self.file_path.name}: {position * 100 // len(content)}%")
                return
            timer.stop()
            timer.deleteLater()
            self._large_load_timer = None
            self.editor.blockSignals(False)
            self.editor.document().setModified(False)
            self.editor.setUndoRedoEnabled(undo_enabled)
            self.editor.setReadOnly(False)
            self._large_load_active = False
            self.stop_busy_indicator("Готово · подсветка отключена для большого файла")
            try:
                from core.code_analysis.service import UnifiedCodeAnalysisService
                UnifiedCodeAnalysisService.get_instance().on_document_opened(
                    str(self.file_path), content)
            except Exception:
                pass

        timer.timeout.connect(append_chunk)
        timer.start()

    def is_modified(self) -> bool:
        if hasattr(self.editor, "document") and self.editor.document():
            return self.editor.document().isModified()
        return False



logger = get_logger("QCodeEditor")
