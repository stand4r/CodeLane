"""PyScribe widgets/TerminalWidget.py: integrated interactive terminal.

The terminal renders a *real* shell (PowerShell by default on Windows, bash/zsh
on POSIX) inside an editable text buffer with a prompt line you can type into.

Key behaviours
--------------
* Correct encoding for every platform (UTF-8 through ``chcp 65001`` on Windows,
  ``utf-8`` on POSIX) so Cyrillic paths and output are never mojibake.
* Prefers PowerShell for Windows so the displayed prompt ``user@host:path$``
  matches what the shell really prints.
* Inline completion popup (files, directories and commands) with keyboard
  navigation, instead of dumping a wall of matches into the buffer.
* Semantic colouring of output: errors, warnings, successes, paths, numbers.
* Smooth visual feedback: new-output highlight, command flash, exit-code badges,
  animated tab creation and completion popup.

Public classes: ``InteractiveTerminalEdit``, ``TerminalTab``, ``TerminalWidget``.
"""
from ui.designer import designer_form
import os
import base64
import platform
import time
import re
import shlex
import shutil
import socket
from pathlib import Path
from typing import List, Optional, Tuple

from core.activity_log import record_action
from core.subprocess_utils import refreshed_user_path
from PyQt6 import QtCore, QtGui, QtWidgets
from design.icons import set_line_icon

from utils.settings_manager import get_settings_manager
from widgets.terminal_process import TerminalProcess
from widgets.terminal_stream import TerminalStream, line_role, split_ansi, strip_ansi

IS_WINDOWS = platform.system() == "Windows"
_INPUT_CONTROL_CHARS = dict.fromkeys((*range(32), *range(127, 160)))
_CTRL = QtCore.Qt.KeyboardModifier.ControlModifier
_SHIFT = QtCore.Qt.KeyboardModifier.ShiftModifier
_KEY = QtCore.Qt.Key
_TERMINAL_SHORTCUTS = {
    _CTRL: {
        _KEY.Key_A, _KEY.Key_C, _KEY.Key_E, _KEY.Key_L, _KEY.Key_U, _KEY.Key_V,
        _KEY.Key_W, _KEY.Key_Equal, _KEY.Key_Plus, _KEY.Key_Minus, _KEY.Key_0,
    },
    _CTRL | _SHIFT: {_KEY.Key_C, _KEY.Key_V, _KEY.Key_Plus, _KEY.Key_Equal},
}

_LEGACY_SESSION_LINE = re.compile(
    r"(?:"
    r"Восстановлена сессия терминала\. Запущен новый процесс оболочки\.|"
    r"─+ Новая сессия · \d{2}\.\d{2}\.\d{4} \d{2}:\d{2} ─+|"
    r"Предыдущий запуск прерван: [^\n]*|"
    r"(?:[^\n]*\$ )?\[Console\]::InputEncoding=\[System\.Text\.Encoding\]::UTF8;"
    r"\[Console\]::OutputEncoding=\[System\.Text\.Encoding\]::UTF8;"
    r"\$OutputEncoding=\[System\.Text\.Encoding\]::UTF8;"
    r"\$global:LASTEXITCODE=0;function global:prompt \{ '' \}"
    r")"
)


def _clean_saved_terminal_output(output: str) -> str:
    lines = []
    skip_blank = False
    for line in output.splitlines(keepends=True):
        if _LEGACY_SESSION_LINE.fullmatch(line.rstrip()):
            while lines and not lines[-1].strip():
                lines.pop()
            skip_blank = True
        elif not skip_blank or line.strip():
            lines.append(line)
            skip_blank = False
    return "".join(lines)


@designer_form
class CompletionPopup(QtWidgets.QListWidget):
    """Lightweight, animated completion popup anchored under the typed token.

    A plain child widget of the terminal screen (not a top-level window): the
    terminal panel lives inside splitters/tab widgets whose layout would resize
    a *window* and hide it immediately.
    """

    accepted = QtCore.pyqtSignal(int)
    dismissed = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("terminalCompletion")
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        # Hidden by default: QListWidget children are shown together with their
        # parent, which would paint a stray popup box over the terminal.
        self.hide()
        self._opacity = None
        self._anim = None
        self.itemClicked.connect(lambda item: self.accepted.emit(self.row(item)))

    # -- animation ---------------------------------------------------
    def _ensure_opacity(self):
        if self._opacity is None:
            self._opacity = QtWidgets.QGraphicsOpacityEffect(self)
            self._opacity.setOpacity(1.0)
            self.setGraphicsEffect(self._opacity)
        return self._opacity

    def show_items(self, items: List[Tuple[str, str]], anchor: QtCore.QPoint):
        """Show the popup; *anchor* is in parent coordinates, above the caret."""
        self.clear()
        for label, kind in items:
            icon_text = {"dir": "📁", "file": "📄", "cmd": "⚡"}.get(kind, "•")
            item = QtWidgets.QListWidgetItem(f"{icon_text}  {label}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, kind)
            self.addItem(item)
        rows = max(1, min(len(items), 8))
        row_h = max(22, self.fontMetrics().height() + 12)
        height = rows * row_h + 10
        width = min(520, max(240, max(
            (self.fontMetrics().horizontalAdvance(i[0]) for i in items), default=0) + 80))
        parent = self.parentWidget()
        pmax = parent.rect() if parent is not None else QtCore.QRect(0, 0, 800, 600)
        x = max(0, min(anchor.x(), pmax.width() - width))
        y = anchor.y()
        if y + height > pmax.height():
            y = max(0, pmax.height() - height)
        self.setGeometry(x, y, width, height)
        self.setCurrentRow(0)
        self.show()
        self.raise_()

        from widgets.animations import DURATION
        effect = self._ensure_opacity()
        effect.setOpacity(0.0)
        if self._anim is not None:
            try:
                self._anim.stop()
            except RuntimeError:
                pass
        self._anim = QtCore.QPropertyAnimation(effect, b"opacity", self)
        from widgets.animations import motion_duration
        self._anim.setDuration(motion_duration(DURATION["fast"]))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def hide_popup(self):
        if not self.isVisible():
            return
        self.hide()

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Tab):
            if self.currentItem() is not None:
                self.accepted.emit(self.currentRow())
            return
        if event.key() == QtCore.Qt.Key.Key_Escape:
            self.hide_popup()
            self.dismissed.emit()
            return
        super().keyPressEvent(event)


@designer_form
class InteractiveTerminalEdit(QtWidgets.QTextEdit):
    """Direct in-buffer interactive terminal screen.

    - Commands are typed directly at the prompt inside the terminal buffer
    - Prompt in clean, subtle Linux colours (``user@host:path$``)
    - Prior output / prompt can never be erased or edited
    - Readline-style shortcuts, history navigation and tab completion
    """

    def __init__(self, tab: 'TerminalTab', parent=None):
        super().__init__(parent)
        self.tab = tab
        self.prompt_pos = 0
        self.history: List[str] = []
        self.history_index = -1
        self.draft_text = ""
        self._history_restore_cursor = False
        self.setUndoRedoEnabled(False)
        self.setAcceptRichText(True)
        self.setLineWrapMode(QtWidgets.QTextEdit.LineWrapMode.WidgetWidth)
        self.setObjectName("terminalScreen")
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)

        self._popup = CompletionPopup(self)
        self._popup.accepted.connect(self._accept_completion)
        self._popup.dismissed.connect(self.setFocus)

        self.terminal_font_family, self.terminal_font_size = self._terminal_font_from_settings()
        self._apply_font()

    @staticmethod
    def _terminal_font_from_settings() -> tuple[str, int]:
        from app.styling import resolve_mono_font

        try:
            sm = get_settings_manager()
            size = int(sm.get_setting("terminal_font_size", sm.get_setting("ui_font_size", 12)) or 12)
            explicit = str(sm.get_setting("ui_font", "") or "").strip()
            family = explicit if explicit else resolve_mono_font()
        except Exception:
            family, size = resolve_mono_font(), 12
        return family, size

    # Rendering / font
    def _apply_font(self):
        font = self._fmt_font()
        self.setFont(font)
        self.document().setDefaultFont(font)
        self.setCurrentCharFormat(self.get_input_format())

    def _fmt_font(self) -> QtGui.QFont:
        from app.ui_scale import scale_px

        font = QtGui.QFont(self.terminal_font_family, scale_px(self.terminal_font_size))
        font.setStyleStrategy(QtGui.QFont.StyleStrategy.PreferAntialias)
        font.setStyleHint(QtGui.QFont.StyleHint.SansSerif)
        return font

    def get_input_format(self) -> QtGui.QTextCharFormat:
        fmt = QtGui.QTextCharFormat()
        fmt.setFont(self._fmt_font())
        fmt.setFontWeight(QtGui.QFont.Weight.Normal)
        fmt.setForeground(QtGui.QColor(self._theme_colors().get("output", "#C5D4E3")))
        return fmt

    def _theme_colors(self) -> dict:
        from design.themes import terminal_colors

        try:
            theme = get_settings_manager().get_setting("theme", "midnight")
        except Exception:
            theme = "midnight"
        return terminal_colors(theme)

    def _update_document_font_size(self):
        """Scale all existing text in the terminal buffer to the new font size."""
        cursor = QtGui.QTextCursor(self.document())
        cursor.select(QtGui.QTextCursor.SelectionType.Document)
        fmt = QtGui.QTextCharFormat()
        fmt.setFontFamilies([self.terminal_font_family])
        fmt.setFontPointSize(self._fmt_font().pointSizeF())
        cursor.mergeCharFormat(fmt)

    def apply_terminal_settings(self):
        self.terminal_font_family, self.terminal_font_size = self._terminal_font_from_settings()
        self._apply_font()
        self._update_document_font_size()

    # Zoom
    def wheelEvent(self, event):
        if event.modifiers() == QtCore.Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_in()
            elif delta < 0:
                self.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    def _zoom_to(self, size: int):
        self.terminal_font_size = max(8, min(32, int(size)))
        self._apply_font()
        self._update_document_font_size()

    def zoom_in(self):
        self._zoom_to(self.terminal_font_size + 1)

    def zoom_out(self):
        self._zoom_to(self.terminal_font_size - 1)

    def reset_zoom(self):
        _family, default_sz = self._terminal_font_from_settings()
        self.terminal_font_family = _family
        self._zoom_to(default_sz)

    def zoom_by_wheel_animation(self, step: int):
        """Smooth wheel zoom: animate through one size step."""
        start = self.terminal_font_size
        target = max(8, min(32, start + step))
        if target == start:
            return
        anim = QtCore.QVariantAnimation(self)
        from widgets.animations import motion_duration
        anim.setDuration(motion_duration(90))
        anim.setStartValue(start)
        anim.setEndValue(target)

        def _apply(v):
            self._zoom_to(int(v))

        anim.valueChanged.connect(_apply)
        anim.start(QtCore.QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    # Input
    def mousePressEvent(self, event):
        self._popup.hide_popup()
        super().mousePressEvent(event)
        self.setCurrentCharFormat(self.get_input_format())

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.setCurrentCharFormat(self.get_input_format())

    def event(self, event):
        if event.type() == QtCore.QEvent.Type.ShortcutOverride:
            if event.key() in _TERMINAL_SHORTCUTS.get(event.modifiers(), ()):
                event.accept()
                return True
        return super().event(event)

    def insertFromMimeData(self, source: QtCore.QMimeData):
        if not source.hasText():
            return
        text = source.text().replace("\r\n", "\n").replace("\r", "\n")
        # Multi-line paste should not execute commands — collapse to spaces.
        text = text.replace("\n", " ").replace("\t", " ").translate(_INPUT_CONTROL_CHARS)
        if not text:
            return
        cursor = self.textCursor()
        if cursor.selectionStart() < self.prompt_pos:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
            self.setTextCursor(cursor)
        cursor.insertText(text, self.get_input_format())
        self.ensureCursorVisible()

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if key in (_KEY.Key_Control, _KEY.Key_Shift, _KEY.Key_Alt, _KEY.Key_Meta):
            event.accept()
            return

        # While the shell echoes its own init line, swallow typing so the user
        # does not see their keystrokes mixed into that echo.
        if getattr(self.tab, "echo_is_pending", lambda: False)():
            if event.text() and not modifiers:
                return

        if self._popup.isVisible():
            if key in (QtCore.Qt.Key.Key_Down, QtCore.Qt.Key.Key_Up):
                if key == QtCore.Qt.Key.Key_Down:
                    self._popup.setCurrentRow(min(self._popup.currentRow() + 1, self._popup.count() - 1))
                else:
                    self._popup.setCurrentRow(max(self._popup.currentRow() - 1, 0))
                return
            if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Tab):
                self._accept_completion()
                return
            if key == QtCore.Qt.Key.Key_Escape:
                self._popup.hide_popup()
                return

        ctrl = modifiers == _CTRL
        shift = bool(modifiers & _SHIFT)
        ctrl_shift = modifiers == (_CTRL | _SHIFT)

        # Zoom shortcuts
        if (ctrl or ctrl_shift) and key in (_KEY.Key_Equal, _KEY.Key_Plus):
            self.zoom_in()
            return
        if ctrl and key == QtCore.Qt.Key.Key_Minus:
            self.zoom_out()
            return
        if ctrl and key == QtCore.Qt.Key.Key_0:
            self.reset_zoom()
            return

        # Ctrl+C: copy if selected, otherwise cancel line / interrupt
        if (ctrl or ctrl_shift) and key == _KEY.Key_C:
            if self.textCursor().hasSelection():
                self.copy()
            elif ctrl:
                self.write_signal_interrupt()
            return

        if (ctrl or ctrl_shift) and key == _KEY.Key_V:
            self.paste()
            return

        # Ctrl+L: clear screen
        if ctrl and key == QtCore.Qt.Key.Key_L:
            self.tab.clear()
            self.tab.print_prompt()
            return

        # Ctrl+U: clear current input line
        if ctrl and key == QtCore.Qt.Key.Key_U:
            self._set_input_text("")
            return

        # Ctrl+A / Home -> start of command, Ctrl+E / End -> end
        if (ctrl and key == QtCore.Qt.Key.Key_A) or (key == QtCore.Qt.Key.Key_Home and not ctrl):
            cursor = self.textCursor()
            cursor.setPosition(self.prompt_pos)
            self.setTextCursor(cursor)
            return
        if (ctrl and key == QtCore.Qt.Key.Key_E) or (key == QtCore.Qt.Key.Key_End and not ctrl):
            cursor = self.textCursor()
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
            self.setTextCursor(cursor)
            return

        # Ctrl+W: delete previous word (fallback for word-wise delete)
        if ctrl and key == QtCore.Qt.Key.Key_W:
            self._delete_previous_word()
            return

        # Up / Down: history navigation
        if key == QtCore.Qt.Key.Key_Up and not shift:
            self.history_up()
            return
        if key == QtCore.Qt.Key.Key_Down and not shift:
            self.history_down()
            return

        # Tab: completion
        if key == QtCore.Qt.Key.Key_Tab and not ctrl:
            self.autocomplete()
            return

        # Return / Enter: execute command
        if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            # If an IDE-launched program is waiting for stdin, feed the line to
            # it instead of sending a new shell command.
            if getattr(self.tab, "is_run_process_active", lambda: False)():
                line = self.get_current_command()
                self._set_input_text("")
                if getattr(self.tab, "send_run_input", lambda _t: False)(line):
                    self._insert_at_end(line + "\n")
                    self.tab.print_prompt()
                    return
            self._submit_line()
            return

        # Backspace: never delete the prompt itself
        if key == QtCore.Qt.Key.Key_Backspace:
            cursor = self.textCursor()
            if cursor.hasSelection():
                if cursor.selectionStart() < self.prompt_pos:
                    cursor.setPosition(self.prompt_pos)
                    cursor.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
                    self.setTextCursor(cursor)
            elif cursor.position() <= self.prompt_pos:
                return
            else:
                # QTextEdit's default Backspace handling can be intercepted by
                # platform input methods. Edit only the command buffer and
                # place the caret explicitly so deletion is reliable.
                offset = self._input_cursor_offset()
                command = self.get_current_command()
                if offset > 0:
                    start = offset - 1
                    # A supplementary Unicode character occupies two UTF-16
                    # code units in QTextCursor; delete it as one character.
                    if (start > 0 and start < len(command)
                            and 0xDC00 <= ord(command[start]) <= 0xDFFF
                            and 0xD800 <= ord(command[start - 1]) <= 0xDBFF):
                        start -= 1
                    updated = command[:start] + command[offset:]
                    self._set_input_text(updated)
                    cursor = self.textCursor()
                    cursor.setPosition(self.prompt_pos + len(updated[:start].encode("utf-16-le")) // 2)
                    self.setTextCursor(cursor)
                event.accept()
                return

        # Never move the caret into the prompt area
        cursor = self.textCursor()
        if key in (QtCore.Qt.Key.Key_Left, QtCore.Qt.Key.Key_Home) and cursor.position() <= self.prompt_pos:
            return
        if cursor.position() < self.prompt_pos and not cursor.hasSelection():
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
            self.setTextCursor(cursor)

        text = event.text()
        if text != text.translate(_INPUT_CONTROL_CHARS):
            event.accept()
            return
        if text:
            self.setCurrentCharFormat(self.get_input_format())

        super().keyPressEvent(event)
        # The buffer must keep the caret after the prompt.
        if self.textCursor().position() < self.prompt_pos and not self.textCursor().hasSelection():
            c = self.textCursor()
            c.movePosition(QtGui.QTextCursor.MoveOperation.End)
            self.setTextCursor(c)

    def write_signal_interrupt(self):
        """Show ``^C`` on the current input line, interrupt the shell, re-prompt."""
        self.history_index = -1
        self.draft_text = ""
        if self.tab.is_run_process_active():
            self._set_input_text("")
            self.tab.interrupt()
            return
        self.tab.interrupt()
        self._insert_at_end("^C")
        self.tab.print_prompt()

    def _insert_at_end(self, text: str):
        cursor = self.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)
        cursor.insertText(text, self.get_input_format())
        self.prompt_pos = self.textCursor().position()

    def _delete_previous_word(self):
        text = self.get_current_command()
        rel_pos = self._input_cursor_offset()
        left = text[:rel_pos].rstrip()
        cut = max(left.rfind(' '), left.rfind('/'), left.rfind('\\')) + 1
        if cut <= 0:
            new_text = text[rel_pos:].lstrip()
            new_rel = 0
        else:
            new_text = left[:cut] + text[rel_pos:]
            new_rel = cut
        self._set_input_text(new_text)
        cursor = self.textCursor()
        cursor.setPosition(self.prompt_pos + len(new_text[:new_rel].encode("utf-16-le")) // 2)
        self.setTextCursor(cursor)

    def _submit_line(self):
        command = self.get_current_command().strip()
        cursor = self.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)
        cursor.insertText("\n", self.get_input_format())
        self.prompt_pos = self.textCursor().position()
        self.history_index = -1
        self.draft_text = ""
        if command:
            if not self.history or self.history[-1] != command:
                self.history.append(command)
            # Sharing history across tabs makes a multi-tab session natural.
            store = getattr(self.tab, 'shared_history', None)
            if store is not None and store is not self.history:
                if not store or store[-1] != command:
                    store.append(command)
                self.history = store
        self.tab.execute_command(command, typed_in_buffer=True)

    # Command buffer helpers
    def get_current_command(self) -> str:
        cursor = self.textCursor()
        cursor.setPosition(self.prompt_pos)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
        return cursor.selectedText().translate(_INPUT_CONTROL_CHARS)

    def _input_cursor_offset(self) -> int:
        position = max(self.prompt_pos, self.textCursor().position())
        cursor = QtGui.QTextCursor(self.document())
        cursor.setPosition(self.prompt_pos)
        cursor.setPosition(position, QtGui.QTextCursor.MoveMode.KeepAnchor)
        return len(cursor.selectedText())

    def _set_input_text(self, text: str):
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.setPosition(self.prompt_pos)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
        fmt = self.get_input_format()
        cursor.insertText(text, fmt)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setCurrentCharFormat(fmt)
        self.ensureCursorVisible()

    def history_up(self):
        if not self.history:
            return
        if self.history_index == -1:
            self.draft_text = self.get_current_command()
            self.history_index = len(self.history) - 1
        elif self.history_index > 0:
            self.history_index -= 1
        self._set_input_text(self.history[self.history_index])

    def history_down(self):
        if not self.history or self.history_index == -1:
            return
        if self.history_index < len(self.history) - 1:
            self.history_index += 1
            self._set_input_text(self.history[self.history_index])
        else:
            self.history_index = -1
            self._set_input_text(self.draft_text)

    # Completion
    def _token_at_cursor(self) -> Tuple[str, int]:
        text = self.get_current_command()
        rel_pos = self._input_cursor_offset()
        left = text[:rel_pos]
        match = re.search(r'([^\s\'"]*)$', left)
        if not match:
            return "", rel_pos
        return match.group(1), match.start(1)

    def autocomplete(self):
        working_dir = getattr(self.tab, 'working_dir', None) or os.getcwd()
        token, token_start = self._token_at_cursor()
        is_first_word = not token or not self.get_current_command()[:token_start].strip()

        items: List[Tuple[str, str]] = []
        token_dir = os.path.dirname(token)
        token_base = os.path.basename(token)
        # Handle quoted paths like "C:\Program Files/..."
        lookup_dir = working_dir
        if token_dir:
            lookup_dir = os.path.normpath(
                os.path.join(working_dir, token_dir.replace('/', os.sep))
            )

        try:
            entries = os.listdir(lookup_dir)
        except OSError:
            entries = []

        if token_base or token_dir:
            for entry in sorted(entries, key=str.lower):
                if not entry.lower().startswith(token_base.lower()):
                    continue
                full = os.path.join(lookup_dir, entry)
                kind = "dir" if os.path.isdir(full) else "file"
                display = (token_dir.replace('\\', '/') + '/' if token_dir else '') + entry
                items.append((display, kind))
        if is_first_word:
            command_items = [(c, "cmd") for c in self.tab.available_commands()
                             if c.lower().startswith(token_base.lower())]
            items = command_items + items

        if not items:
            self._popup.hide_popup()
            return

        if len(items) == 1:
            self._apply_completion(token_start, items[0][0], items[0][1])
            return

        # Common-prefix expansion first, then show the popup.
        if len(items) > 1 and all(kind != "cmd" for _, kind in items):
            common = os.path.commonprefix([label for label, _ in items])
            if len(common) > len(token):
                self._replace_token(token_start, common)
        anchor = self.cursorRect().bottomLeft()
        self._popup_items = items
        self._popup_token = (token_start, token, [label for label, _ in items])
        self._popup.show_items(items, anchor)

    def _apply_completion(self, token_start: int, label: str, kind: str):
        pad = "" if kind == "dir" else " "
        if kind == "dir" and not label.endswith(('/', '\\')):
            pad = "/"
        self._replace_token(token_start, label + pad)
        self._popup.hide_popup()

    def _accept_completion(self):
        idx = self._popup.currentRow()
        items = getattr(self, "_popup_items", []) or []
        if not (0 <= idx < len(items)):
            self._popup.hide_popup()
            return
        label, kind = items[idx]
        token_start, _token, _labels = getattr(self, "_popup_token", (0, "", []))
        self._apply_completion(token_start, label, kind)
        self.setFocus()

    def _replace_token(self, token_start: int, replacement: str):
        text = self.get_current_command()
        rel_pos = self._input_cursor_offset()
        new_text = text[:token_start] + replacement + text[rel_pos:]
        self._set_input_text(new_text)
        cur = self.textCursor()
        cur.setPosition(self.prompt_pos + len(new_text[:token_start + len(replacement)].encode("utf-16-le")) // 2)
        self.setTextCursor(cur)

    # Context menu
    def _context_menu(self, pos: QtCore.QPoint):
        menu = QtWidgets.QMenu(self)
        act_copy = menu.addAction("Копировать")
        act_copy.setShortcut(QtGui.QKeySequence("Ctrl+Shift+C"))
        act_copy.setEnabled(bool(self.textCursor().hasSelection()))
        act_copy.triggered.connect(self.copy)
        act_paste = menu.addAction("Вставить")
        act_paste.setShortcut(QtGui.QKeySequence("Ctrl+Shift+V"))
        act_paste.triggered.connect(self.paste)
        menu.addSeparator()
        act_clear = menu.addAction("Очистить терминал")
        act_clear.triggered.connect(lambda: (self.tab.clear(), self.tab.print_prompt()))
        menu.exec(self.mapToGlobal(pos))


try:  # PyQt6 ships sip separately from the Qt bindings module itself.
    from PyQt6 import sip as _sip
except ImportError:  # pragma: no cover - binding without sip
    _sip = None


def object_alive(obj) -> bool:
    """True while the C++ counterpart of *obj* still exists.

    Deferred work (``QTimer`` callbacks, queued signals) can outlive the widget
    it was scheduled for: the Python wrapper stays referenced, but the C++
    object is already destroyed and *any* Qt call on it raises ``RuntimeError``
    (or worse, crashes inside Qt). Every callback that may run later therefore
    checks liveness first.
    """
    if obj is None:
        return False
    if _sip is not None:
        try:
            return not _sip.isdeleted(obj)
        except (TypeError, RuntimeError):
            pass
    try:
        obj.objectName()
    except RuntimeError:
        return False
    return True


@designer_form
class TerminalTab(QtWidgets.QWidget):
    """One shell session rendered inside the terminal panel."""

    finished = QtCore.pyqtSignal()
    working_dir_changed = QtCore.pyqtSignal(str)
    command_finished = QtCore.pyqtSignal(int)   # exit code of the last command
    busy_changed = QtCore.pyqtSignal(bool)

    def __init__(self, tab_id, title="Терминал", working_dir=None, parent=None, shared_history=None):
        super().__init__(parent)
        self.tab_id = tab_id
        self.title = title
        self.working_dir = working_dir or os.getcwd()
        self.process = None
        self._closing = False
        self.shell_program = None
        self.shell_args = None
        self._prompt_timer = None
        # Timers that carry deferred work for this tab. They are children of the
        # widget (so Qt cancels them on destruction) and are stopped explicitly
        # on close/dispose.
        self._deferred_timers: List[QtCore.QTimer] = []
        self._destroyed = False
        self._busy = False
        self._last_command = ""
        self._command_running = False
        self._init_echo_pending = 0
        self._command_marker = self._command_fragment = ""
        self._init_echo_deadline = 0.0
        self._init_echo_timer = None
        self._internal_sync_lines = 0
        self._internal_sync_timer = None
        self._reprompt_retries = 0
        self._output_generation = 0
        self._default_stream = TerminalStream()
        self.shared_history = shared_history if shared_history is not None else []
        self._build()
        self._start_timer = QtCore.QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.timeout.connect(self.start_shell)
        self._start_timer.start(0)

    @staticmethod
    def get_linux_user_host():
        user = (os.getenv("USER") or os.getenv("USERNAME") or "user").lower()
        try:
            host = socket.gethostname().split(".")[0].lower() or "localhost"
        except Exception:
            host = "localhost"
        return user, host

    def format_linux_path(self, raw_path: str) -> str:
        if not raw_path:
            return "~"
        try:
            path = os.path.normpath(str(raw_path))
        except Exception:
            return str(raw_path)
        home = os.path.normpath(os.path.expanduser("~"))
        if path.lower() == home.lower():
            display = "~"
        elif path.lower().startswith(home.lower() + os.sep):
            rel = os.path.relpath(path, home).replace(os.sep, "/")
            display = f"~/{rel}"
        else:
            display = path.replace(os.sep, "/")

        parts = display.split("/")
        if len(display) > 42 and len(parts) > 3:
            display = f"{parts[0]}/.../{parts[-1]}"
        return display

    def _build(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.screen = InteractiveTerminalEdit(self)
        layout.addWidget(self.screen)
        from widgets.terminal_output import TerminalOutputControls
        self.output_controls = TerminalOutputControls(self.screen, self)
        layout.addWidget(self.output_controls)

    def available_commands(self) -> List[str]:
        """Command names available for first-word completion."""
        if IS_WINDOWS:
            builtins = [
                "cd", "cls", "clear", "dir", "echo", "exit", "git", "history", "pwd",
                "python", "py", "pip", "pytest", "npm", "npx", "node", "code", "type",
                "where", "set", "start", "tasklist", "terminal",
            ]
        else:
            builtins = ["cd", "ls", "pwd", "echo", "clear", "git", "python3", "pip", "make", "grep", "cat"]
        return builtins

    # Prompt rendering
    def _fmt(self, **kwargs) -> QtGui.QTextCharFormat:
        fmt = QtGui.QTextCharFormat()
        fmt.setFont(self.screen._fmt_font())
        for key, value in kwargs.items():
            if key == "color":
                fmt.setForeground(QtGui.QColor(value))
            elif key == "bold":
                fmt.setFontWeight(QtGui.QFont.Weight.DemiBold if value else QtGui.QFont.Weight.Normal)
        return fmt

    @staticmethod
    def _prompt_path_sep() -> str:
        """Gap between ``user@host`` and the working directory in the drawn prompt."""
        return " : "

    def _theme_palette(self) -> dict:
        from design.themes import terminal_colors

        try:
            theme = get_settings_manager().get_setting("theme", "midnight")
        except Exception:
            theme = "midnight"
        return terminal_colors(theme)

    def _insert_prompt_segments(self, cursor, user, host, path):
        theme = self._theme_palette()
        cursor.insertText(f"{user}@{host}", self._fmt(color=theme["muted"]))
        cursor.insertText(self._prompt_path_sep(), self._fmt(color=theme["muted"]))
        cursor.insertText(path, self._fmt(color=theme["path"], bold=True))
        cursor.insertText("$ ", self._fmt(color=theme["accent"], bold=True))

    def print_prompt(self, initial_text: str = ""):
        if getattr(self, "_run_process", None) is not None or getattr(self, "_command_marker", ""):
            return
        with self.output_controls.append():
            self._render_prompt(initial_text)
        if self._shell_running() and hasattr(self, "_restored_scroll"):
            self.screen.verticalScrollBar().setValue(self._restored_scroll)
            del self._restored_scroll

    def _render_prompt(self, initial_text: str = ""):
        """Render the prompt at the end of the buffer exactly once.

        Nothing is drawn until the shell process is actually running, otherwise
        the user sees a prompt that then "jumps" down to a second, real one.
        """
        if self._prompt_timer:
            try:
                self._prompt_timer.stop()
            except Exception:
                pass

        if not self._shell_running():
            return
        # A REPL prints its own prompt (``>>>``); drawing ours on top of it
        # produced two prompts and looked broken.
        if self._stdin_is_interpret():
            return

        if hasattr(self, "_restored_draft"):
            initial_text = self._restored_draft
            del self._restored_draft
        user, host = self.get_linux_user_host()
        path = self.format_linux_path(self.working_dir)
        prompt_plain = f"{user}@{host}{self._prompt_path_sep()}{path}$ "

        cursor = self.screen.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        full_text = self.screen.toPlainText()

        # Buffer already ends with exactly the prompt we want to show.
        last_line_start = full_text.rfind('\n') + 1
        last_line = full_text[last_line_start:]
        if not initial_text and last_line == prompt_plain:
            self.screen.prompt_pos = cursor.position()
            self.screen.setCurrentCharFormat(self.screen.get_input_format())
            return

        # The working directory changed: replace the empty prompt that still
        # shows the old path, instead of stacking a second prompt under it.
        if not initial_text and self._replace_stale_prompt(full_text, prompt_plain):
            full_text = self.screen.toPlainText()
            cursor = self.screen.textCursor()
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)

        # Make sure output and the prompt live on separate lines.
        if full_text and not full_text.endswith('\n'):
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
            cursor.insertText("\n", self._fmt(color="#D4D4D4"))

        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        self._insert_prompt_segments(cursor, user, host, path)
        prompt_position = cursor.position()
        if initial_text:
            cursor.insertText(initial_text, self.screen.get_input_format())
        self.screen.setTextCursor(cursor)
        self.screen.setCurrentCharFormat(self.screen.get_input_format())
        self.screen.prompt_pos = prompt_position
        self.screen.ensureCursorVisible()

    def _replace_stale_prompt(self, full_text: str, prompt_plain: str) -> bool:
        """Replace an empty prompt showing a *different* path (dir changed).

        Returns True when the prompt line was removed, so print_prompt() can
        draw the current one without stacking a second prompt on top.
        """
        last_line_start = full_text.rfind('\n') + 1
        last_line = full_text[last_line_start:]
        if not last_line or last_line == prompt_plain:
            return False
        user, host = self.get_linux_user_host()
        prefix = f"{user}@{host}{self._prompt_path_sep()}"
        if not last_line.startswith(prefix) or not last_line.rstrip().endswith('$'):
            return False
        cursor = self.screen.textCursor()
        cursor.setPosition(self.screen.document().lastBlock().position())
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.screen.setTextCursor(cursor)
        self.screen.prompt_pos = cursor.position()
        return True

    # Shell process management
    @staticmethod
    def _detect_shell() -> Tuple[str, List[str]]:
        """Prefer PowerShell on Windows, keep bash/zsh on POSIX."""
        if IS_WINDOWS:
            pwsh = shutil.which("pwsh")
            if pwsh:
                return pwsh, ["-NoLogo", "-NoExit", "-NoProfile"]
            powershell = shutil.which("powershell")
            if powershell:
                return powershell, ["-NoLogo", "-NoExit", "-NoProfile"]
            git_bash = r"C:\Program Files\Git\bin\bash.exe"
            if os.path.exists(git_bash):
                return git_bash, ["--login", "-i"]
            comspec = os.environ.get("COMSPEC", "cmd.exe")
            return comspec, ["/Q", "/K"]
        shell = os.environ.get("SHELL", "/bin/bash")
        return shell, ["-i"]

    def _startup_script(self) -> str:
        """Shell-specific init that guarantees UTF-8 output and a silent prompt.

        The prompt must print nothing: PyScribe renders its own prompt, and any
        text the shell emits would be interleaved with real command output. The
        trailing here-string keeps PowerShell busy so it does not print its
        ``PS>`` continuation prompt after consuming stdin.
        """
        prog = (self.shell_program or "").lower()
        # An interpreter (python/node) understands none of the shell init code:
        # sending it there produced a SyntaxError at startup. It needs no init
        # at all, and it prints its own ``>>>`` prompt.
        if self._stdin_is_interpret():
            return ""
        if IS_WINDOWS and self._stdin_is_powershell():
            return (
                "[Console]::InputEncoding=[System.Text.Encoding]::UTF8;"
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
                "$OutputEncoding=[System.Text.Encoding]::UTF8;"
                "$global:LASTEXITCODE=0;"
                "function global:prompt { '' }"
            )
        if "bash" in prog or prog.endswith("sh.exe") or "zsh" in prog:
            return ("export PS1='' PS2='' PROMPT_COMMAND=''; "
                    "export PYTHONIOENCODING=utf-8")
        if IS_WINDOWS:
            return "chcp 65001>nul"
        # POSIX: PS1 is rendered by PyScribe itself, silence the shell prompt.
        return "export PS1='' PS2=''; export PYTHONIOENCODING=utf-8"

    def _stdin_is_interpret(self) -> bool:
        """True for REPL programs (python/node) that take no shell init."""
        prog = (self.shell_program or "").lower()
        return any(name in prog for name in ("python", "node.exe", "irb", "ruby.exe"))

    def _stdin_is_powershell(self) -> bool:
        prog = (self.shell_program or "").lower()
        return IS_WINDOWS and "cmd.exe" not in prog and ("powershell" in prog or prog.endswith("pwsh.exe"))

    def _get_encoding(self):
        return "utf-8"

    @staticmethod
    def _pipe(proc, channel):
        if not hasattr(proc, "_terminal_streams"):
            proc._terminal_streams = {}
        streams = proc._terminal_streams
        if channel not in streams:
            streams[channel] = TerminalStream()
        return streams[channel]

    def _decode(self, data, stream=None, final=False):
        return (stream or self._default_stream).decode(data, final)

    def _set_busy(self, busy: bool):
        if self._busy == busy:
            return
        self._busy = busy
        try:
            self.busy_changed.emit(busy)
        except Exception:
            pass

    def start_shell(self, shell_program=None, shell_args=None, *args, **kwargs):
        """Start or restart the background shell process without throwing exceptions."""
        if not self._alive():
            # A deferred start (timer/queued signal) outlived the tab: touching
            # the C++ object now would raise RuntimeError inside Qt's event loop.
            return
        if self._prompt_timer:
            try:
                self._prompt_timer.stop()
            except Exception:
                pass

        self._detach_shell()
        self._command_marker = self._command_fragment = ""
        if not self.is_run_process_active():
            self._command_running = False
            self._set_busy(False)

        self._closing = False
        self.process = TerminalProcess(self)
        self.process.setWorkingDirectory(
            str(self.working_dir) if os.path.isdir(self.working_dir) else os.getcwd()
        )
        self.process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.SeparateChannels)
        self.process.readyReadStandardOutput.connect(self._read_stdout)
        self.process.readyReadStandardError.connect(self._read_stderr)
        self.process.finished.connect(self._on_process_finished)
        self.process.started.connect(self._on_process_started)
        try:
            env = QtCore.QProcessEnvironment.systemEnvironment()
            if IS_WINDOWS:
                env.insert("PATH", refreshed_user_path(env.value("PATH")))
            env.insert("PYTHONIOENCODING", "utf-8")
            env.insert("PYTHONUTF8", "1")
            env.insert("PYTHONLEGACYWINDOWSSTDIO", "0")
            if IS_WINDOWS:
                env.insert("PYTHONLEGACYWINDOWSFSENCODING", "0")
            self.process.setProcessEnvironment(env)
        except Exception:
            pass
        if IS_WINDOWS and hasattr(self.process, "setCreateProcessArgumentsModifier"):
            # CREATE_NO_WINDOW prevents the child shell from opening a console window.
            self.process.setCreateProcessArgumentsModifier(
                lambda args: setattr(args, "flags", args.flags | 0x08000000)
            )

        prog = shell_program or self.shell_program
        s_args = shell_args if shell_args is not None else self.shell_args
        if prog:
            self.shell_program, self.shell_args = prog, list(s_args or [])
        else:
            self.shell_program, self.shell_args = self._detect_shell()

        if (Path(self.shell_program).stem.lower() == "bash" and "-i" in self.shell_args
                and "--noediting" not in self.shell_args):
            self.shell_args = ["--noediting", *self.shell_args]
        self.process.start(self.shell_program, self.shell_args)
        # No prompt yet: _on_process_started() draws it once the shell exists.
        self._schedule_prompt(400)

    def _shell_running(self) -> bool:
        return bool(self.process and self.process.state() == QtCore.QProcess.ProcessState.Running)

    def _alive(self) -> bool:
        """True while deferred work may still safely touch this tab."""
        return not self._destroyed and object_alive(self)

    def _defer(self, delay: int, callback, *args):
        """Run *callback* later on the GUI thread, but only if the tab is alive.

        ``QTimer.singleShot`` must not be used for that: such timers belong to
        the application, so they outlive the closed tab (and even a re-created
        ``QApplication``) and fire into a destroyed C++ object. A timer parented
        to this widget is cancelled together with it.
        """
        if not self._alive():
            return None
        timer = QtCore.QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._fire_deferred(timer, callback, args))
        timer.start(delay)
        self._deferred_timers = [item for item in self._deferred_timers if object_alive(item)]
        self._deferred_timers.append(timer)
        return timer

    def _fire_deferred(self, timer, callback, args):
        """Timer slot: drop the timer, re-check liveness, then run the work."""
        try:
            timer.deleteLater()
        except RuntimeError:
            return
        if timer in self._deferred_timers:
            self._deferred_timers.remove(timer)
        if not self._alive():
            return
        try:
            callback(*args)
        except RuntimeError:
            # The underlying C++ object disappeared between the check and the
            # call: treat the tab as disposed instead of leaking the error into
            # Qt's event loop.
            self._destroyed = True

    def _cancel_deferred(self):
        """Stop every pending deferred callback of this tab."""
        for timer in list(self._deferred_timers):
            try:
                timer.stop()
            except RuntimeError:
                pass
        self._deferred_timers = []
        prompt_timer = self._prompt_timer
        self._prompt_timer = None
        if prompt_timer is not None:
            try:
                prompt_timer.stop()
            except RuntimeError:
                pass

    def dispose(self):
        """Detach the tab so no deferred work can reach its C++ object."""
        self._destroyed = True
        self._closing = True
        try:
            self.stop_process()
        except RuntimeError:
            pass
        self._cancel_deferred()

    def _schedule_prompt(self, delay: int = 260):
        """Re-render the prompt once the shell has had time to start."""
        if not self._alive():
            return
        if self._prompt_timer is not None:
            try:
                self._prompt_timer.stop()
            except RuntimeError:
                pass
        timer = QtCore.QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._reprompt_when_ready)
        timer.start(delay)
        self._prompt_timer = timer

    def _reprompt_when_ready(self):
        if not self._alive():
            return
        if not self._shell_running():
            self._schedule_prompt(150)
            return
        # Let the shell finish consuming its init line before drawing the
        # prompt, so no stray echo/blank line can appear above it.
        if self.echo_is_pending() and self._reprompt_retries < 8:
            self._reprompt_retries += 1
            self._schedule_prompt(120)
            return
        self._reprompt_retries = 0
        self.print_prompt()

    def _on_process_started(self):
        """Run the init script as a *single* command line (mangled by the shell
        otherwise, since stdin is not a TTY)."""
        script = self._startup_script()
        if not script or self.process is None:
            return
        self._suppress_echo(script)
        try:
            self.process.write((script + self._eol()).encode("ascii", errors="replace"))
        except Exception:
            pass
        # The prompt is rendered only after the shell consumed its init line.
        self._schedule_prompt(220)

    def _suppress_echo(self, script: str):
        """Remember the exact startup command echoed by some shells."""
        if not script.strip():
            return
        self._init_echo_pending = 1
        self._init_echo_fragment = ""
        self._init_echo_text = script.strip()
        self._init_echo_deadline = time.monotonic() + 6.0
        timer = getattr(self, "_init_echo_timer", None)
        if timer is not None:
            try:
                timer.stop()
            except RuntimeError:
                pass
        timer = QtCore.QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._clear_init_echo)
        timer.start(6000)
        self._init_echo_timer = timer

    def _clear_init_echo(self):
        fragment = getattr(self, "_init_echo_fragment", "")
        self._init_echo_pending = 0
        self._init_echo_fragment = ""
        self._init_echo_timer = None
        if fragment and self.process and not self._closing:
            self._consume_shell_output(fragment, "output", self._pipe(self.process, "stdout"))

    def note_buffer_growth(self, text: str):
        """No-op hook kept for backwards compatibility."""

    def echo_is_pending(self) -> bool:
        """True while the shell still owes us the echo of its init line."""
        if self._init_echo_pending <= 0:
            return False
        if time.monotonic() > self._init_echo_deadline:
            self._clear_init_echo()
            return False
        return True

    def _on_process_finished(self, exit_code, exit_status):
        if self._closing:
            return
        # Ignore late signals from a shell that was already replaced.
        if self.sender() is not None and self.sender() is not self.process:
            return
        self._read_stdout(final=True)
        self._read_stderr(final=True)
        pending = bool(getattr(self, "_command_marker", ""))
        if self._command_fragment:
            self._append_colored(self._command_fragment, stream=self._pipe(self.process, "stdout"))
        self._command_marker = self._command_fragment = ""
        if not self.is_run_process_active():
            if pending:
                self.mark_command_finished(exit_code)
            else:
                self._command_running = False
                self._set_busy(False)
        self.finished.emit()
        process = self.process
        self._defer(150, self._restart_shell, process)

    def _restart_shell(self, process):
        if not self._closing and self.process is process:
            self.start_shell()

    # Shell I/O
    def _read_stdout(self, *, final=False):
        if self._closing or not self.process:
            return
        stream = self._pipe(self.process, "stdout")
        text = self._decode(self.process.readAllStandardOutput(), stream, final)
        text = self._drop_init_echo(text)
        if final and getattr(self, "_init_echo_fragment", ""):
            text += self._init_echo_fragment
            self._init_echo_fragment = ""
            self._clear_init_echo()
        if text:
            self._consume_shell_output(text, "output", stream)

    def _consume_shell_output(self, text, role, stream=None):
        if role == "output" and not self._stdin_is_interpret():
            text = self._strip_shell_prompt(text)
        marker = getattr(self, "_command_marker", "")
        exit_code = None
        if marker and role == "output":
            text = getattr(self, "_command_fragment", "") + text
            self._command_fragment = ""
            echo = self._command_echo
            terminator = re.compile(re.escape(marker) + r"\[(-?\d+)\]")
            # PowerShell can echo Cyrillic command text using the legacy console
            # encoding. The wrapper and the unique completion token stay ASCII.
            wrapped = echo.startswith("$global:LASTEXITCODE=")
            prefix = "$global:LASTEXITCODE=0; $__cl_status=0;"
            clean = []
            for line in text.splitlines(keepends=True):
                probe = strip_ansi(line).strip()
                if probe == echo or (wrapped and probe.startswith(prefix) and marker in probe
                                      and probe.endswith(echo[echo.index(marker):])):
                    continue
                match = terminator.search(line)
                if match:
                    clean.append(line[:match.start()])
                    tail = line[match.end():]
                    if tail.strip("\r\n"):
                        clean.append(tail)
                    exit_code = int(match.group(1))
                    continue
                if not line.endswith(("\n", "\r")) and probe and (
                    echo.startswith(probe)
                    or (wrapped and probe.startswith(prefix))
                    or marker in line
                    or any(line.endswith(marker[:i]) for i in range(1, len(marker)))
                ):
                    self._command_fragment = line
                    continue
                clean.append(line)
            text = "".join(clean)
        if text:
            self._append_colored(text, role, stream)
        if exit_code is not None:
            self._command_marker = self._command_fragment = ""
            self._read_stderr(final=True)
            if self.process is not None:
                self.process._terminal_streams = {}
            if exit_code:
                self.append_system_line(f"Код выхода {exit_code}", "error")
            self.mark_command_finished(exit_code)
            self.print_prompt()

    def _drop_init_echo(self, text: str) -> str:
        """Remove the echo of the shell init line and internal ``cd`` lines.

        Only remove a complete line matching the command sent during startup.
        """
        pending = getattr(self, "_init_echo_pending", 0) or 0
        internal = getattr(self, "_internal_sync_lines", 0) or 0
        if pending <= 0 and internal <= 0:
            return text

        if pending > 0:
            text = getattr(self, "_init_echo_fragment", "") + text
            self._init_echo_fragment = ""
        lines = text.split("\n")
        tail = lines.pop() if lines else ""  # incomplete last line
        out_lines = []
        for line in lines:
            if pending > 0 and self._strip_shell_prompt(strip_ansi(line)).strip() == self._init_echo_text:
                pending = 0
                self._clear_init_echo()
                continue
            if internal > 0 and self._is_internal_sync_line(line):
                internal -= 1
                self._internal_sync_lines = internal
                if internal <= 0:
                    self._clear_internal_sync()
                continue
            out_lines.append(line + "\n")

        if pending > 0 and tail:
            candidate = self._strip_shell_prompt(strip_ansi(tail)).strip()
            if candidate and self._init_echo_text.startswith(candidate):
                if candidate == self._init_echo_text:
                    self._clear_init_echo()
                else:
                    self._init_echo_fragment = tail
                tail = ""
        return "".join(out_lines) + tail

    def _read_stderr(self, *, final=False):
        if self._closing or not self.process:
            return
        stream = self._pipe(self.process, "stderr")
        text = self._decode(self.process.readAllStandardError(), stream, final)
        if text:
            self._append_colored(text, stream=stream)

    def _prompt_regex(self) -> re.Pattern:
        """Regex matching the prompt line we render (use with re.escape'd prefix)."""
        user, host = self.get_linux_user_host()
        prefix = re.escape(f"{user}@{host}")
        return re.compile(r"(?m)^" + prefix + r"[ \t]*:[ \t]*[^\r\n$]*\$[ \t]*")

    def _strip_shell_prompt(self, text: str) -> str:
        """Remove shell prompts that leak into the captured output."""
        # Windows PowerShell prints a bare "PS>" when its stdin is a pipe.
        # Drop the marker *and* the blank line it would otherwise leave behind.
        text = re.sub(r"(?m)^[ \t]*PS>[ \t]*\r?\n?", "", text)
        # Our own prompt echoed by the shell at a line start: "user@host:path$ ".
        text = self._prompt_regex().sub("", text)
        # Our prompt echoed *after* output on the same line (no preceding \n).
        user, host = self.get_linux_user_host()
        inline = re.compile(re.escape(f"{user}@{host}") + r"(?:\s*:\s*|:)[^\r\n$]*\$[ \t]*")
        text = inline.sub("", text)
        # PowerShell prompt emitted before we replaced it ("PS C:\dir> ").
        text = re.sub(r"(?m)^[ \t]*PS [A-Za-z]:[^\r\n>]*>[ \t]*\r?\n?", "", text)
        # cmd.exe prompt ("C:\path>") at the end of a read chunk.
        text = re.sub(r"(?m)^[A-Za-z]:(\\|/)[^\r\n>]*>[ \t]*\r?\n?", "", text)
        return text

    def write(self, text):
        if not self._alive():
            return False
        if self.process and self.process.state() == QtCore.QProcess.ProcessState.Running:
            try:
                self.process.write(text.encode(self._get_encoding()))
                return True
            except Exception:
                return False
        return False

    # Output rendering
    def _role_for_line(self, line: str) -> str:
        return line_role(strip_ansi(line))

    def _append_colored(self, text, role="output", stream=None):
        if not text:
            return
        with self.output_controls.append(text):
            start, errors = self._render_colored(text, role, stream)
            self.output_controls.fold_output(start)
        if self.output_controls.unread:
            self.output_controls.errors += errors

    def _render_colored(self, text, role="output", stream=None):
        """Show unfinished lines immediately and reclassify them when more bytes arrive."""
        stream = stream or self._default_stream
        document = self.screen.document()
        end = document.characterCount() - 1
        boundary = min(self.screen.prompt_pos, end)
        cursor = QtGui.QTextCursor(document)
        cursor.setPosition(boundary)
        # Background jobs may keep writing after the next prompt has appeared.
        # Keep both that prompt and any text already typed after it editable.
        prompt_length = cursor.positionInBlock()
        before_prompt = (not self._command_running and prompt_length
                         and self._prompt_regex().match(cursor.block().text()))
        if before_prompt:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.StartOfBlock)
        cursor.beginEditBlock()
        start = cursor.block().position()
        resume = None
        # Each pipe owns its unfinished line. A write to stderr can land
        # between two pieces of stdout, even in the middle of a log level.
        tail, stream.tail = stream.tail, None
        if tail and tail[0] == self._output_generation:
            _, anchor, length, partial, color = tail
            pos = anchor.position()
            last = pos + length
            if last == cursor.position() or (last < cursor.position()
                    and last == anchor.block().position() + anchor.block().length() - 1):
                if last < cursor.position():
                    resume = QtGui.QTextCursor(cursor)
                cursor.setPosition(pos)
                cursor.setPosition(last, QtGui.QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
                stream.color = color
                text = partial + text
        if cursor.positionInBlock() and not text.startswith("\n"):
            cursor.insertBlock()

        palette = self._theme_palette()
        formats = {}
        errors = 0

        def formatting(color):
            if color not in formats:
                formats[color] = self._fmt(color=color)
            return formats[color]

        text = text.replace("\r\n", "\n")
        lines = text.split("\n")
        for index, line in enumerate(lines):
            complete = index < len(lines) - 1
            pos = cursor.position()
            color = stream.color
            raw = line
            # A lone carriage return updates a progress line. A CR at the
            # end of a read may still be the first byte of Windows CRLF.
            if "\r" in line:
                line = line.rstrip("\r")
                if "\r" in line:
                    replaced, line = line.rsplit("\r", 1)
                    if "\x1b" in replaced:
                        _, stream.color = split_ansi(replaced, stream.color)
            if line:
                plain = strip_ansi(line)
                semantic = line_role(plain) if role in ("output", "system") else role
                if complete and semantic == "error":
                    errors += 1
                base = palette.get(semantic, palette["output"])
                if "\x1b" in line:
                    spans, stream.color = split_ansi(line, stream.color)
                    for span in spans:
                        ink, value = span if isinstance(span, tuple) else (base, span)
                        cursor.insertText(value, formatting(ink))
                else:
                    cursor.insertText(line, formatting(stream.color or base))
            if not complete and raw:
                anchor = QtGui.QTextCursor(cursor)
                anchor.setPosition(pos)
                anchor.setKeepPositionOnInsert(True)
                stream.tail = (self._output_generation, anchor, cursor.position() - pos, raw, color)
            if resume is not None:
                # An intervening line already supplied this line break.
                cursor, resume = resume, None
                if complete and cursor.positionInBlock() and index + 1 < len(lines) and lines[index + 1]:
                    cursor.insertBlock()
            elif complete:
                cursor.insertText("\n", formatting(palette["output"]))

        if before_prompt:
            if cursor.positionInBlock():
                cursor.insertBlock()
            cursor.setPosition(cursor.position() + prompt_length)
        cursor.endEditBlock()
        self.screen.prompt_pos = cursor.position()
        # Output arriving while a program waits for input belongs before the draft.
        if boundary == end:
            self.screen.setTextCursor(cursor)
            self.screen.setCurrentCharFormat(self.screen.get_input_format())
            self.screen.ensureCursorVisible()
        return start, errors

    @staticmethod
    def _split_ansi(text: str):
        return split_ansi(text)[0]

    def append_system_line(self, text, role="system"):
        """Insert IDE-owned messages above the live prompt without erasing the draft."""
        if not text or not object_alive(self.screen):
            return
        message = str(text)
        self._append_colored(message if message.endswith("\n") else message + "\n", role, TerminalStream())

    # Command execution
    def _is_cd(self, command: str) -> bool:
        low = command.strip().lower()
        return low == "cd" or low.startswith("cd ") or low.startswith("cd\\") or low.startswith("cd/")

    def _cd_target(self, command: str) -> str:
        parts = command.strip().split(maxsplit=1)
        target = parts[1].strip().strip('"').strip("'") if len(parts) > 1 else "~"
        if target.lower().startswith("/d "):
            target = target[3:].strip().strip('"').strip("'")
        return target

    def _resolve_dir(self, target: str) -> Optional[str]:
        if target in ("~", ""):
            # PowerShell uses $HOME; cmd/bash use ~ too.
            candidate = os.path.expanduser("~")
        else:
            candidate = target
            if not os.path.isabs(candidate):
                candidate = os.path.join(self.working_dir, candidate)
        candidate = os.path.normpath(candidate)
        return candidate if os.path.isdir(candidate) else None

    def execute_command(self, command: str, typed_in_buffer: bool = False):
        """Send a command to the shell.

        ``typed_in_buffer`` means the command was already echoed by the user's
        typing, so we must not echo it again.
        """
        self._output_generation += 1
        if getattr(self, "_command_marker", ""):
            self.write(command + self._eol())
            return
        cmd_stripped = command.strip()
        if not cmd_stripped:
            self.print_prompt()
            return

        lowered = cmd_stripped.lower()
        if lowered in ("clear", "cls"):
            self.clear()
            self.print_prompt()
            return
        if lowered == "pwd":
            self.append_system_line(str(self.working_dir).replace("\\", "/"))
            self.print_prompt()
            return
        if lowered == "history":
            for idx, item in enumerate(self.shared_history, 1):
                self.append_system_line(f"  {idx:4d}  {item}")
            self.print_prompt()
            return

        if self._is_cd(cmd_stripped):
            target = self._cd_target(cmd_stripped)
            new_dir = self._resolve_dir(target)
            if new_dir is None:
                self.append_system_line(f"cd: каталог не найден: {target}")
                self.print_prompt()
                return
            self.working_dir = new_dir
            self.working_dir_changed.emit(new_dir)
            if self.process and self.process.state() == QtCore.QProcess.ProcessState.Running:
                # Keep the shell in sync for relative paths in later commands.
                # The shell's echo of this internal sync line is suppressed.
                self._sync_cd(new_dir)
            self.print_prompt()
            return

        # pwd / history are handled by the real shell; this exit-code echo keeps
        # the busy indicator honest for every command.
        if not (self.process and self.process.state() == QtCore.QProcess.ProcessState.Running):
            self.append_system_line("Оболочка не запущена. Перезапуск…")
            self.start_shell()
            self._defer(400, self.write, cmd_stripped + self._eol())
            return

        from uuid import uuid4

        command = self._shell_command_text(cmd_stripped)
        if self._stdin_is_interpret():
            self.write(command + self._eol())
            return
        marker = f"__Kvelyra_done_{uuid4().hex}__"
        if self._stdin_is_powershell():
            escaped = command.replace("'", "''")
            status = "$__cl_status = if ($?) { 0 } elseif ($LASTEXITCODE) { $LASTEXITCODE } else { 1 }"
            command = (f"$global:LASTEXITCODE=0; $__cl_status=0; "
                       f"try {{ . ([scriptblock]::Create('{escaped}' + [char]10 + '{status}')) }} "
                       "catch { $__cl_status = 1; Write-Error -ErrorRecord $_ -ErrorAction Continue }; "
                       f"[Console]::WriteLine('{marker}[' + $__cl_status + ']')")
        elif (self.shell_program or "").lower().endswith("cmd.exe"):
            command = f"{command} & call echo {marker}[%^errorlevel%]"
        else:
            command = f"eval {shlex.quote(command)}; printf '{marker}[%s]\\n' \"$?\""
        self._command_marker = marker
        self._command_echo = command
        self._command_fragment = ""
        self._last_command = cmd_stripped
        self._command_running = True
        self._set_busy(True)
        if not self.write(command + self._eol()):
            self._command_marker = ""
            self.mark_command_finished(1)
            self.print_prompt()

    def _shell_command_text(self, command: str) -> str:
        """Adapt a user-typed command to the active shell.

        In PowerShell ``"C:\\path\\app.py"`` is a *string expression*, not a
        command, so IDE-injected paths must be prefixed with the call operator.
        """
        prog = (self.shell_program or "").lower()
        is_powershell = IS_WINDOWS and ("powershell" in prog or prog.endswith("pwsh.exe"))
        if not is_powershell:
            return command
        stripped = command.lstrip()
        if stripped.startswith(('"', "'")):
            return "& " + command
        return command

    def _eol(self) -> str:
        return "\r\n" if IS_WINDOWS else "\n"

    def _sync_cd(self, path):
        """Send an internal ``cd`` to the shell without echoing it to the buffer."""
        self._internal_sync_lines += 1
        timer = getattr(self, "_internal_sync_timer", None)
        if timer is not None:
            try:
                timer.stop()
            except RuntimeError:
                pass
        timer = QtCore.QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._clear_internal_sync)
        timer.start(1500)
        self._internal_sync_timer = timer
        self.write(self._shell_cd_text(path) + self._eol())

    def _clear_internal_sync(self):
        self._internal_sync_lines = 0
        self._internal_sync_timer = None

    def _is_internal_sync_line(self, line: str) -> bool:
        """Recognise a ``cd`` command that PyScribe itself injected."""
        probe = line.strip()
        if not probe:
            return False
        for marker in self._INTERNAL_CD_MARKERS:
            if marker in probe:
                return True
        return False

    _INTERNAL_CD_MARKERS = (
        "Set-Location -LiteralPath",
        "Convert]::FromBase64String",
    )

    def _shell_cd_text(self, path) -> str:
        # ``path`` may arrive as pathlib.Path from the IDE run actions.
        path = str(path)
        prog = (self.shell_program or "").lower()
        if IS_WINDOWS and ("powershell" in prog or prog.endswith("pwsh.exe")):
            # Windows PowerShell 5.1 reads piped stdin with the OEM code page,
            # which corrupts non-ASCII paths (e.g. "...\Документы\...").
            # UTF-16LE + base64 keeps the command pure ASCII on the wire.
            encoded = base64.b64encode(path.encode("utf-16-le")).decode("ascii")
            return f"Set-Location -LiteralPath ([Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('{encoded}')))"
        if IS_WINDOWS and "bash" in prog:
            return f'cd "{path.replace(chr(92), chr(92) * 2)}"'
        if IS_WINDOWS:
            return f'cd /d "{path}"'
        return f"cd {shlex.quote(path)}"

    def submit_command(self, command: str):
        if not self._alive():
            return
        """Type *command* into the live shell and press Enter.

        ``run_command`` launches a standalone process, which is right for
        "run this file" but wrong for shell syntax: builtins (``cd``, ``dir``,
        ``echo``) and compound commands (``npm test``, ``a && b``) only work
        when the shell itself interprets the line.
        """
        command = str(command).strip()
        if not command:
            return
        if not self._shell_running():
            self.start_shell()
            self._defer(500, self.submit_command, command)
            return
        screen = self.screen
        if screen.document().isEmpty():
            self.print_prompt()
        screen._set_input_text(command)
        cursor = screen.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        screen.setTextCursor(cursor)
        screen._submit_line()

    def run_command(self, command: str):
        """Run an IDE-issued command in the terminal.

        The command is started as its own child process instead of being typed
        into the interactive shell: the shell never echoes it, its stdout and
        stderr are streamed straight into the buffer as they arrive, and the
        exit code is reported. This is why "Run file" reliably shows output
        even while the program is still running.
        """
        command = str(command).strip()
        if not command:
            return
        self.start_run_process(command)

    # IDE run processes (separate channel)
    def start_run_process(self, command: str, assembly=None, *, shell=False, extra_env=None):
        """Start *command* as a dedicated child process and stream its output.

        ``extra_env`` добавляет/переопределяет переменные окружения процесса:
        используется профилями запуска из ``.kvelyra/run.json``.
        """
        record_action("run_started")
        self._last_command = command
        self._stop_run_process(kill=True)
        proc = TerminalProcess(self)
        self._run_process = proc
        with self.output_controls.append(command + "\n"):
            cursor = QtGui.QTextCursor(self.screen.document())
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
            user, host = self.get_linux_user_host()
            path = self.format_linux_path(self.working_dir)
            last_line = cursor.block().text()
            if (cursor.position() == self.screen.prompt_pos
                    and last_line.startswith(f"{user}@{host}{self._prompt_path_sep()}") and last_line.endswith("$ ")):
                cursor.movePosition(QtGui.QTextCursor.MoveOperation.StartOfBlock, QtGui.QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
            elif last_line:
                cursor.insertBlock()
            self._insert_prompt_segments(cursor, user, host, path)
            cursor.insertText(command + "\n", self.screen.get_input_format())
            self.screen.prompt_pos = cursor.position()
            self.screen.setTextCursor(cursor)
            self.screen.ensureCursorVisible()
        proc.setWorkingDirectory(
            str(self.working_dir) if os.path.isdir(str(self.working_dir)) else os.getcwd()
        )
        proc.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.SeparateChannels)
        try:
            env = QtCore.QProcessEnvironment.systemEnvironment()
            if IS_WINDOWS:
                env.insert("PATH", refreshed_user_path(env.value("PATH")))
            env.insert("PYTHONIOENCODING", "utf-8")
            env.insert("PYTHONUTF8", "1")
            env.insert("PYTHONUNBUFFERED", "1")
            env.insert("TERM", "xterm-256color")
            database_manager = getattr(self.window(), "database_manager", None)
            database_url = database_manager.runtime_url(proc.workingDirectory()) if database_manager else None
            if database_url:
                env.insert("DATABASE_URL", database_url)
            if extra_env:
                for key, value in extra_env.items():
                    if key:
                        env.insert(str(key), "" if value is None else str(value))
            proc.setProcessEnvironment(env)
        except Exception:
            pass
        if IS_WINDOWS and hasattr(proc, "setCreateProcessArgumentsModifier"):
            proc.setCreateProcessArgumentsModifier(
                lambda args: setattr(args, "flags", args.flags | 0x08000000)
            )
        proc.readyReadStandardOutput.connect(lambda p=proc: self._read_run_stdout(p))
        proc.readyReadStandardError.connect(lambda p=proc: self._read_run_stderr(p))
        proc.finished.connect(
            lambda code, status, p=proc: self._on_run_finished(p, code, status)
        )
        proc.errorOccurred.connect(lambda err, p=proc: self._on_run_error(p, err))
        # Keep stdin open so interactive programs (input()/readline) do not hit
        # EOF immediately. Inconclusive input is fed from the terminal's own
        # input line below.
        proc.setInputChannelMode(QtCore.QProcess.InputChannelMode.ManagedInputChannel)

        program, args = self._split_command(command)
        self._run_started_at = time.monotonic()
        self._command_running = True
        self._set_busy(True)
        if assembly is not None:
            proc._assembly_dir, proc._assembly_steps, include, source = assembly
            proc._assembly_source = str(source)
            proc._assembly_returns_eax = len(proc._assembly_steps) == 3
            proc._assembly_stdout = []
            environment = proc.processEnvironment()
            environment.insert("INCLUDE", str(source.parent) + ";" + include)
            proc.setProcessEnvironment(environment)
            self._start_assembly_step(proc)
            return
        outside_quotes = re.sub(r'"[^"]*"', "", command)
        needs_shell = shell or "&&" in outside_quotes or (program and program.lower().endswith((".cmd", ".bat")))
        if program and needs_shell and IS_WINDOWS:
            script = QtCore.QTemporaryFile(QtCore.QDir.tempPath() + "/pyscribe-run-XXXXXX.cmd", proc)
            if not script.open():
                self.append_system_line("Не удалось создать файл команды запуска.")
                self._stop_run_process(kill=False)
                self.mark_command_finished(1)
                self.print_prompt()
                return
            script.write(("@echo off\r\nchcp 65001>nul\r\n" + command + "\r\n").encode("utf-8"))
            script.close()
            proc._launch_script = script
            proc.start(os.environ.get("COMSPEC", "cmd.exe"), ["/d", "/c", script.fileName()])
        elif program and needs_shell:
            proc.start("/bin/sh", ["-c", command])
        elif program:
            proc.start(program, args)
        else:
            self.append_system_line("Не удалось разобрать команду запуска.")
            self._stop_run_process(kill=False)
            self.mark_command_finished(1)
            self.print_prompt()

    def _start_assembly_step(self, proc):
        program, *args = proc._assembly_steps.pop(0)
        if proc._assembly_steps:
            proc._assembly_compiling = True
            proc.setWorkingDirectory(proc._assembly_dir.path())
        else:
            proc._assembly_compiling = False
            proc.setWorkingDirectory(str(self.working_dir))
            self.append_system_line("Сборка завершена. Запуск программы…")
        proc.start(program, args)

    @staticmethod
    def _split_command(command: str):
        """Split a launch command into (program, args) honouring quotes.

        Runs directly inside a QProcess, so *every* argument is passed
        verbatim: no shell quoting is applied and quotes are only stripped.
        """
        text = command.strip()
        # Strip a leading call operator used for PowerShell paths.
        if text.startswith("& "):
            text = text[2:].strip()
        if not text:
            return None, []
        if IS_WINDOWS:
            # Windows command lines quote with "..." and never use \".
            tokens = []
            i, n = 0, len(text)
            while i < n:
                while i < n and text[i] in " \t":
                    i += 1
                if i >= n:
                    break
                if text[i] == '"':
                    i += 1
                    start = i
                    while i < n and text[i] != '"':
                        i += 1
                    tokens.append(text[start:i])
                    i += 1
                else:
                    start = i
                    while i < n and text[i] not in " \t":
                        i += 1
                    tokens.append(text[start:i])
        else:
            try:
                tokens = shlex.split(text)
            except ValueError:
                tokens = text.split()
        if not tokens:
            return None, []
        return tokens[0], tokens[1:]

    def _read_run_stdout(self, proc, *, final=False):
        if proc is not getattr(self, "_run_process", None):
            return
        stream = self._pipe(proc, "stdout")
        try:
            text = self._decode(proc.readAllStandardOutput(), stream, final)
        except RuntimeError:
            return
        if text:
            if getattr(proc, "_assembly_compiling", False):
                proc._assembly_stdout.append(text)
                return
            self._append_colored(text, stream=stream)

    def _read_run_stderr(self, proc, *, final=False):
        if proc is not getattr(self, "_run_process", None):
            return
        stream = self._pipe(proc, "stderr")
        try:
            text = self._decode(proc.readAllStandardError(), stream, final)
        except RuntimeError:
            return
        if text:
            if getattr(proc, "_assembly_compiling", False):
                text = text.replace("source.asm", proc._assembly_source)
            self._append_colored(text, stream=stream)

    def _drain_run(self, proc):
        self._read_run_stdout(proc, final=True)
        self._read_run_stderr(proc, final=True)
        proc._terminal_streams = {}

    def _on_run_error(self, proc, err):
        if proc is not self._run_process:
            return
        if err == QtCore.QProcess.ProcessError.FailedToStart:
            self.append_system_line("Ошибка запуска: программа не найдена или недоступна.")
            self._stop_run_process(kill=False)
            self.mark_command_finished(1)
            self.print_prompt()

    def _on_run_finished(self, proc, exit_code, exit_status):
        if proc is not self._run_process:
            return
        # Flush whatever is still buffered in the pipe (the process object may
        # already be gone when this slot runs, so never let it raise).
        self._drain_run(proc)
        compiling = getattr(proc, "_assembly_compiling", False)
        if compiling:
            output = "".join(proc._assembly_stdout)
            proc._assembly_stdout.clear()
            if exit_status == QtCore.QProcess.ExitStatus.NormalExit and exit_code == 0:
                output = re.sub(r"(?mi)^flat assembler[ \t]+version[ \t]+[^\r\n]*\r?\n", "", output)
                output = re.sub(r"(?mi)^\d+ pass(?:es)?, \d+ bytes\.\s*$", "", output)
            if output.strip():
                self._append_colored(output.replace("source.asm", proc._assembly_source), "output")
        if (exit_status == QtCore.QProcess.ExitStatus.NormalExit and exit_code == 0
                and getattr(proc, "_assembly_steps", None)):
            self._start_assembly_step(proc)
            return
        elapsed = max(0.0, time.monotonic() - getattr(self, "_run_started_at", time.monotonic()))
        crashed = exit_status != QtCore.QProcess.ExitStatus.NormalExit
        code = -1 if crashed else int(exit_code)
        if compiling:
            label = f"Ошибка сборки · код {code}"
        elif getattr(proc, "_assembly_returns_eax", False) and crashed:
            label = "Программа завершилась аварийно"
        elif getattr(proc, "_assembly_returns_eax", False) and not crashed:
            label = f"Результат программы (EAX) = {code & 0xFFFFFFFF}"
        elif crashed:
            label = f"Программа завершилась аварийно · {elapsed:.1f} с"
        elif code == 0:
            label = f"Завершено за {elapsed:.1f} с"
        else:
            label = f"Код выхода {code} · {elapsed:.1f} с"
        success = not crashed and (code == 0 or getattr(proc, "_assembly_returns_eax", False) and not compiling)
        self.append_system_line(label, "success" if success else "error")
        self._run_process = None
        try:
            proc.deleteLater()
        except RuntimeError:
            pass
        self.mark_command_finished(code)
        self.print_prompt()

    def _stop_run_process(self, kill: bool = True):
        proc = getattr(self, "_run_process", None)
        if proc is None:
            return
        self._drain_run(proc)
        self._run_process = None
        try:
            for signal in (proc.readyReadStandardOutput, proc.readyReadStandardError, proc.errorOccurred):
                try:
                    signal.disconnect()
                except Exception:
                    pass
            self._dispose_process(proc, kill=kill)
        except RuntimeError:
            pass

    @staticmethod
    def _dispose_process(process, *, kill=True):
        if process.state() == QtCore.QProcess.ProcessState.NotRunning:
            process.deleteLater()
            return
        # The tab may be deleted before the OS reports process exit.
        process.setParent(QtCore.QCoreApplication.instance())
        process.finished.connect(process.deleteLater)
        process.errorOccurred.connect(lambda error: process.deleteLater()
                                      if error == QtCore.QProcess.ProcessError.FailedToStart else None)
        if kill:
            process.terminate_tree()

    def is_run_process_active(self) -> bool:
        proc = getattr(self, "_run_process", None)
        return bool(proc is not None and proc.state() != QtCore.QProcess.ProcessState.NotRunning)

    def send_run_input(self, text: str) -> bool:
        """Feed a line of user input to the running IDE process (stdin)."""
        proc = getattr(self, "_run_process", None)
        if proc is None or proc.state() == QtCore.QProcess.ProcessState.NotRunning:
            return False
        try:
            proc.write((text + ("\r\n" if IS_WINDOWS else "\n")).encode("utf-8"))
            proc.waitForBytesWritten(50)
            self._output_generation += 1
            return True
        except Exception:
            return False

    def mark_command_finished(self, exit_code: int = 0):
        self._command_running = False
        self._set_busy(False)
        try:
            self.command_finished.emit(int(exit_code))
        except Exception:
            pass

    def clear(self):
        self._output_generation += 1
        self._default_stream = TerminalStream()
        self.output_controls.reset()
        self.screen.clear()
        self.screen.prompt_pos = 0

    def interrupt(self):
        """Ctrl+C: stop a running IDE process, otherwise signal the shell."""
        if self.is_run_process_active():
            self._stop_run_process(kill=True)
            self.append_system_line("^C Процесс прерван пользователем.", "warning")
            self.mark_command_finished(130)
            self.print_prompt()
            return
        # QProcess uses a pipe. ETX sent to it becomes part of the next command.
        if self._command_running and self.process and self.process.state() == QtCore.QProcess.ProcessState.Running:
            self._command_running = False
            # Leave pending bytes and marker fragments for _on_process_finished.
            terminate = getattr(self.process, "terminate_tree", None) or self.process.kill
            terminate()

    def stop_process(self):
        self._start_timer.stop()
        self._stop_run_process(kill=True)
        self._closing = True
        self._cancel_deferred()
        self._detach_shell()

    def _detach_shell(self):
        process = self.process
        if process is None:
            return
        self.process = None
        for signal, callback in ((process.readyReadStandardOutput, self._read_stdout),
                                 (process.readyReadStandardError, self._read_stderr),
                                 (process.finished, self._on_process_finished),
                                 (process.started, self._on_process_started)):
            try:
                signal.disconnect(callback)
            except (TypeError, RuntimeError):
                pass
        try:
            self._dispose_process(process)
        except RuntimeError:
            pass

    def kill(self):
        self.stop_process()

    def closeEvent(self, event):
        self.stop_process()
        super().closeEvent(event)


@designer_form
class TerminalWidget(QtWidgets.QWidget):
    """VS Code / Linux-style integrated terminal panel with in-buffer typing."""

    directory_changed = QtCore.pyqtSignal(str)
    busy_changed = QtCore.pyqtSignal(bool)
    tab_count_changed = QtCore.pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabs = {}
        self.next_tab_id = 1
        self.current_tab = None
        self._history: List[str] = []
        self._build()
        self._session_key = None
        self.restore_session()
        self._session_timer = QtCore.QTimer(self)
        self._session_timer.setInterval(10000)
        self._session_timer.timeout.connect(self.save_session)
        self._session_timer.start()

    def _session_path(self):
        from core.project_state import project_state_file
        from utils.programs import _project_session_file, _state_file
        if self._session_key:
            path = _project_session_file(self._session_key)
            return project_state_file(self._session_key, "terminal.json",
                                      legacy=path.with_name(path.stem + "_terminals.json"),
                                      default={"tabs": [], "active": 0, "history": []})
        return _state_file("session_standalone_terminals.json")

    def save_session(self):
        import json
        records = []
        for index in range(self.tab_widget.count()):
            tab = self.tab_widget.widget(index)
            document = tab.screen.document()
            end = document.characterCount() - 1
            boundary = max(0, min(tab.screen.prompt_pos, end))
            cursor = QtGui.QTextCursor(document)
            cursor.setPosition(max(0, boundary - 500000))
            cursor.setPosition(boundary, QtGui.QTextCursor.MoveMode.KeepAnchor)
            output = cursor.selection().toPlainText()
            draft = getattr(tab, "_restored_draft", "")
            if not tab._busy and boundary < end:
                cursor.setPosition(boundary)
                cursor.movePosition(QtGui.QTextCursor.MoveOperation.End, QtGui.QTextCursor.MoveMode.KeepAnchor)
                draft = cursor.selection().toPlainText()
            if not tab._busy and tab._prompt_regex().fullmatch(output.rsplit("\n", 1)[-1]):
                output = output[:output.rfind("\n") + 1]
            scroll = tab.screen.verticalScrollBar()
            saved_scroll = getattr(tab, "_restored_scroll", None)
            if saved_scroll is None and scroll.value() < scroll.maximum():
                saved_scroll = scroll.value()
            directory = Path(tab.working_dir)
            if self._session_key and directory.is_relative_to(self._session_key):
                directory = directory.relative_to(self._session_key)
            records.append({
                "title": self.tab_widget.tabText(index),
                "directory": str(directory),
                "output": output,
                "draft": draft,
                "last_command": tab._last_command,
                "scroll": saved_scroll,
                "shell": tab.shell_program,
                "shell_args": tab.shell_args,
            })
        payload = {"tabs": records, "active": self.tab_widget.currentIndex(),
                   "history": self._history[-500:]}
        target = QtCore.QSaveFile(str(self._session_path()))
        if target.open(QtCore.QIODevice.OpenModeFlag.WriteOnly):
            target.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            target.commit()

    def restore_session(self):
        import json
        try:
            payload = json.loads(self._session_path().read_text(encoding="utf-8"))
            records = payload.get("tabs", [])
            if not isinstance(records, list):
                records = []
            self._history[:] = [x for x in payload.get("history", []) if isinstance(x, str)][-500:]
        except (OSError, ValueError, AttributeError, TypeError):
            payload, records = {}, []
        for record in records[:20]:
            if not isinstance(record, dict):
                continue
            directory = record.get("directory")
            if self._session_key and isinstance(directory, str):
                directory = str(Path(self._session_key) / directory)
            self.create_new_tab(directory if isinstance(directory, str) and os.path.isdir(directory)
                                else self._session_key or os.getcwd())
            tab = self._current()
            saved_output = str(record.get("output", ""))[-500000:]
            output = _clean_saved_terminal_output(saved_output)
            last_line = output.rstrip("\n").rsplit("\n", 1)[-1]
            if tab._prompt_regex().fullmatch(last_line):
                output = output.rstrip("\n")[:output.rstrip("\n").rfind("\n") + 1]
            tab._append_colored(output)
            tab.screen.prompt_pos = tab.screen.document().characterCount() - 1
            tab.screen.history = self._history
            tab._restored_draft = str(record.get("draft", ""))
            scroll = record.get("scroll")
            if isinstance(scroll, int) and output == saved_output:
                tab._restored_scroll = scroll
            program, args = record.get("shell"), record.get("shell_args")
            if isinstance(program, str) and isinstance(args, list) and all(isinstance(x, str) for x in args):
                tab.shell_program, tab.shell_args = program, args
            tab._last_command = str(record.get("last_command", ""))
            self.tab_widget.setTabText(self.tab_widget.currentIndex(), str(record.get("title", tab.title)))
        if not self.tabs:
            self.create_new_tab(self._session_key)
        active = payload.get("active", 0)
        if isinstance(active, int):
            self.tab_widget.setCurrentIndex(max(0, min(active, self.tab_widget.count() - 1)))

    def switch_session(self, project_path=None):
        key = os.path.normcase(os.path.abspath(str(project_path))) if project_path else None
        if key == self._session_key:
            return
        self.save_session()
        for tab in list(self.tabs.values()):
            tab.dispose()
            tab.deleteLater()
        self.tab_widget.clear()
        self.tabs.clear()
        self._history.clear()
        self._session_key = key
        self.restore_session()

    def show_startup_banner(self):
        """Retained for API compatibility — intentionally does nothing.

        A newly opened terminal shows only the prompt (``dmitr@host:~/path$``):
        no welcome/help banner, and no extra prompt. Previously this method also
        forced a second ``print_prompt()`` which could duplicate the prompt line.
        """
        return

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.shell_button = QtWidgets.QToolButton()
        self.shell_button.setObjectName("terminalShellButton")
        self.shell_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.shell_button.setToolTip("Выбор оболочки (PowerShell / CMD / Git Bash)")
        menu = QtWidgets.QMenu(self.shell_button)
        menu.setObjectName("terminalShellMenu")

        self.available_shells = []
        if IS_WINDOWS:
            pwsh = shutil.which("pwsh") or shutil.which("powershell")
            if pwsh:
                self.available_shells.append(("powershell", pwsh, ["-NoLogo", "-NoExit", "-NoProfile"]))
            git_bash = r"C:\Program Files\Git\bin\bash.exe"
            if os.path.exists(git_bash):
                self.available_shells.append(("bash", git_bash, ["--login", "-i"]))
            self.available_shells.append(("cmd", os.environ.get("COMSPEC", "cmd.exe"), ["/Q", "/K"]))
        else:
            self.available_shells.append(("bash", os.environ.get("SHELL", "/bin/bash"), ["-i"]))

        default_name = self.available_shells[0][0] if self.available_shells else "shell"
        self._set_shell_label(default_name)
        set_line_icon(self.shell_button, "terminal", 15)

        for shell_name, shell_prog, shell_args in self.available_shells:
            action = menu.addAction(shell_name)
            action.triggered.connect(
                lambda checked=False, s=(shell_name, shell_prog, shell_args): self.change_shell(*s)
            )
        self.shell_button.setMenu(menu)

        self.tab_widget = QtWidgets.QTabWidget()
        self.tab_widget.setObjectName("terminalTabs")
        self.tab_widget.setTabsClosable(True)
        self.tab_widget.setDocumentMode(True)
        self.tab_widget.tabCloseRequested.connect(self.close_tab)
        self.tab_widget.currentChanged.connect(self.tab_changed)

        # The shell selector lives on the left of the strip. New/stop/clear
        # actions are provided once by the panel toolbar (ConsoleWidget) so the
        # same buttons are not duplicated in two places.
        left_corner = QtWidgets.QWidget()
        left_corner.setObjectName("terminalCorner")
        left_l = QtWidgets.QHBoxLayout(left_corner)
        left_l.setContentsMargins(8, 0, 8, 0)
        left_l.setSpacing(8)
        left_l.addWidget(self.shell_button)
        self.tab_widget.setCornerWidget(left_corner, QtCore.Qt.Corner.TopLeftCorner)

        root.addWidget(self.tab_widget, 1)
        self.setObjectName("terminalWidget")

        # Single-terminal sessions hide the tab strip entirely (VS Code only
        # shows one when the panel is split into several terminals).
        self.tab_widget.setTabBarAutoHide(True)

        self._terminal_shortcuts = []
        for sequence, handler in (("Ctrl+Shift+`", self.create_new_tab),
                                  ("Ctrl+L", self.clear_current)):
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(sequence), self)
            shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
            self._terminal_shortcuts.append(shortcut)

    def _set_shell_label(self, name):
        label = {"powershell": "PowerShell", "pwsh": "PowerShell", "cmd": "CMD",
                 "git bash": "Git Bash"}.get(name.lower(), name)
        self.shell_button.setText(label)
        self.shell_button.setAccessibleName(f"Оболочка терминала · {label}")

    def change_shell(self, shell_name, shell_prog, shell_args):
        self._set_shell_label(shell_name)
        tab = self._current()
        if tab:
            tab.start_shell(shell_prog, shell_args)

    def create_new_tab(self, working_dir=None, *_args):
        tab_id = self.next_tab_id
        self.next_tab_id += 1
        tab = TerminalTab(
            tab_id, f"Терминал {tab_id}", working_dir or os.getcwd(), self,
            shared_history=self._history,
        )
        tab.working_dir_changed.connect(self.directory_changed.emit)
        tab.busy_changed.connect(self._on_tab_busy)
        self.tabs[tab_id] = tab
        index = self.tab_widget.addTab(tab, f"Терминал {tab_id}")
        self.tab_widget.setCurrentIndex(index)
        self.current_tab = tab_id
        self._animate_tab(index)
        self.tab_count_changed.emit(self.tab_widget.count())
        if tab.isVisible():
            tab.screen.setFocus()

    def _animate_tab(self, index: int):
        """Fade in a freshly created terminal tab."""
        try:
            from widgets.animations import fade_in
            tab = self.tab_widget.widget(index)
            if tab is not None:
                fade_in(tab, duration=180)
        except Exception:
            pass

    def _on_tab_busy(self, busy: bool):
        sender = self.sender()
        if sender is self._current():
            self.busy_changed.emit(bool(busy))

    def close_tab(self, index):
        if index < 0 or index >= self.tab_widget.count():
            return
        tab = self.tab_widget.widget(index)
        for tab_id, candidate in list(self.tabs.items()):
            if candidate is tab:
                candidate.dispose()
                del self.tabs[tab_id]
                break
        self.tab_widget.removeTab(index)
        tab.deleteLater()
        if self.tab_widget.count() == 0:
            self.create_new_tab()
        self.tab_count_changed.emit(self.tab_widget.count())

    def close_current_tab(self):
        self.close_tab(self.tab_widget.currentIndex())

    def tab_changed(self, index):
        widget = self.tab_widget.widget(index)
        for tab_id, tab in self.tabs.items():
            if tab is widget:
                focus = QtWidgets.QApplication.focusWidget()
                self.current_tab = tab_id
                self.busy_changed.emit(bool(getattr(tab, "_busy", False)))
                if focus is not None and self.isAncestorOf(focus):
                    tab.screen.setFocus()
                break

    def _current(self) -> Optional[TerminalTab]:
        return self.tabs.get(self.current_tab)

    def append_system_line(self, text, role="system"):
        """Route messages from build and launch actions to the active terminal."""
        tab = self._current()
        if tab is not None:
            tab.append_system_line(text, role)

    def focus_current(self):
        tab = self._current()
        if tab:
            tab.screen.setFocus()

    def clear_current(self):
        tab = self._current()
        if tab:
            tab.clear()
            tab.print_prompt()
            tab.screen.setFocus()

    def kill_current(self):
        tab = self._current()
        if tab:
            tab.append_system_line("Завершение процесса…")
            tab.kill()
            tab._defer(120, tab.start_shell)
            tab.screen.setFocus()

    def interrupt_current(self):
        tab = self._current()
        if tab:
            tab.interrupt()
            tab.screen.setFocus()

    def run_code(self, file_path, args="", working_dir=None):
        from core.assembly import EXTENSIONS
        if Path(file_path).suffix.lower() in EXTENSIONS:
            self.run_assembly(file_path, args, working_dir)
            return
        if working_dir:
            self.set_working_directory(working_dir)
        tab = self._current()
        if not tab:
            self.create_new_tab(working_dir)
            tab = self._current()
        path = os.path.abspath(str(file_path))

        custom_toolchains = {}
        try:
            from utils.settings_manager import get_settings_manager
            custom_toolchains = get_settings_manager().get_setting("toolchains", {}) or {}
        except Exception:
            pass

        command = None
        try:
            from utils.toolchain_detector import build_run_command_for_file
            command, _ = build_run_command_for_file(path, args, custom_toolchains)
        except Exception:
            pass

        if not command:
            suffix = os.path.splitext(path)[1].lower()
            quoted = f'"{path}"' if IS_WINDOWS else shlex.quote(path)
            if suffix == ".py":
                from utils.toolchain_detector import python_interpreter

                try:
                    python = python_interpreter()
                except RuntimeError as exc:
                    if tab:
                        tab.append_system_line(str(exc))
                    return
                command = f'"{python}" {quoted} {args}'.strip()
            elif suffix == ".js":
                command = f'node {quoted} {args}'.strip()
            elif suffix in {".sh", ".bash"}:
                command = f'bash {quoted} {args}'.strip()
            elif suffix in {".bat", ".cmd"}:
                command = f'call {quoted} {args}'.strip()
            else:
                command = f'{quoted} {args}'.strip()

        if tab:
            tab.run_command(command)
            tab.screen.setFocus()

    def run_command(self, command, working_dir=None):
        """Run an arbitrary command in the integrated terminal.

        Shell syntax (builtins, ``&&``, ``pip install``) is interpreted by the
        live shell; use :meth:`run_file` when a standalone process with a
        streamed exit code is needed.
        """
        if working_dir:
            self.set_working_directory(working_dir)
        tab = self._current()
        if not tab:
            self.create_new_tab(working_dir)
            tab = self._current()
        if tab:
            tab.submit_command(str(command))
            tab.screen.setFocus()

    def run_profile_command(self, command, working_dir=None, env=None):
        """Запустить команду профиля (``.kvelyra/run.json``) с её окружением.

        В отличие от :meth:`run_command` команда выполняется отдельным
        процессом с дополнительными переменными окружения профиля.
        """
        if working_dir:
            self.set_working_directory(working_dir)
        tab = self._current()
        if not tab:
            self.create_new_tab(working_dir)
            tab = self._current()
        if tab:
            tab.start_run_process(str(command), shell=True, extra_env=env or {})
            tab.screen.setFocus()
            return True
        return False

    def run_assembly(self, file_path, args="", working_dir=None):
        from core.assembly import windows_build

        source = Path(file_path).resolve()
        self.set_working_directory(working_dir or source.parent)
        tab = self._current()
        if tab is None:
            self.create_new_tab(working_dir or source.parent)
            tab = self._current()
        scratch = QtCore.QTemporaryDir(QtCore.QDir.tempPath() + "/pyscribe-asm-XXXXXX")
        try:
            if not scratch.isValid():
                raise OSError("Не удалось создать временную папку сборки.")
            _, arguments = tab._split_command("program " + args)
            steps, include = windows_build(source, Path(scratch.path()), arguments)
        except (OSError, ValueError) as exc:
            tab.append_system_line(f"Ошибка запуска ассемблера: {exc}")
            return
        assembler = "NASM" if len(steps) == 3 else "FASM"
        tab.start_run_process(f"Сборка {source.name} · {assembler}", (scratch, steps, include, source))
        tab.screen.setFocus()

    def run_file(self, command, working_dir=None, *, shell=False):
        """Run *command* as its own process and stream its output."""
        if working_dir:
            self.set_working_directory(working_dir)
        tab = self._current()
        if not tab:
            self.create_new_tab(working_dir)
            tab = self._current()
        if tab:
            if shell:
                tab.start_run_process(str(command), shell=True)
            else:
                tab.run_command(str(command))
            tab.screen.setFocus()

    def set_working_directory(self, path):
        """Switch the working directory (accepts ``str`` or ``pathlib.Path``)."""
        path = str(path) if path is not None else os.getcwd()
        if not os.path.isdir(path):
            return
        tab = self._current()
        if tab and os.path.normpath(tab.working_dir) != os.path.normpath(path):
            tab.working_dir = path
            tab.working_dir_changed.emit(path)
            if tab.process and tab.process.state() != QtCore.QProcess.ProcessState.NotRunning:
                # Same internal-cd path as the typed ``cd`` command so the
                # echoed sync line is filtered out of the buffer.
                tab._sync_cd(path)
                tab.print_prompt()
            else:
                tab.start_shell()

    def apply_terminal_settings(self):
        for tab in self.tabs.values():
            if hasattr(tab, 'screen') and hasattr(tab.screen, 'apply_terminal_settings'):
                tab.screen.apply_terminal_settings()

    def shutdown(self):
        if self.tabs:
            self.save_session()
        self._session_timer.stop()
        for tab in list(self.tabs.values()):
            try:
                tab.dispose()
            except Exception:
                pass
        self.tabs.clear()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)
