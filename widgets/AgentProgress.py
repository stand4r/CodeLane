"""A single bounded progress row for one assistant turn."""
import html
import json
import re

from PyQt6 import QtCore, QtWidgets

from widgets.ChatMessage import _text_accent


def _short(value, size=160):
    text = " ".join(str(value or "").split())
    return text if len(text) <= size else text[:size - 1] + "…"


def _count(value, one, few, many):
    last = value % 10
    if 11 <= value % 100 <= 14:
        last = 0
    word = one if last == 1 else few if 2 <= last <= 4 else many
    return f"{value} {word}"


def _state(output):
    try:
        state = json.loads(output)
    except (TypeError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


class AgentProgress(QtWidgets.QLabel):
    """Count actual tool outcomes, keeping the raw output out of the transcript."""

    def __init__(self):
        super().__init__()
        self.setObjectName("agentTrace")
        self.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setWordWrap(True)
        self.files = set()
        self.edits = {}
        self.searches = self.commands = self.errors = self.steps = 0
        self.plan = self.note = self.detail = ""

    def report(self, run):
        if run.repeated:
            return
        args = run.arguments if isinstance(run.arguments, dict) else {}
        name, output = run.name, str(run.output or "")
        target = str(args.get("path") or "")
        ok = bool(run.ok)
        state = _state(output) if name in {"exec_command", "write_stdin", "apply_patch"} else {}
        self.steps += 1
        if name == "apply_patch":
            # A multi-file operation can report partial changes on failure.
            changes = state.get("changes")
            for change in changes if isinstance(changes, list) else ():
                if isinstance(change, dict) and change.get("path"):
                    self.edits[str(change["path"])] = bool(change.get("unsaved"))
        if not ok:
            self.errors += 1
            self.detail = f"Ошибка · {name} · " + _short(target or state.get("error") or output, 100)
        elif name in {"exec_command", "write_stdin"}:
            if state.get("completed") and not state.get("has_more_output"):
                self._command(state.get("exit_code"))
            else:
                self.detail = "Команда выполняется…" if not state.get("completed") else "Читаю вывод команды…"
        elif name in {"run_terminal_command", "python", "pytest", "pip", "git"}:
            code = re.match(r"Код возврата:\s*(-?\d+)", output)
            if code:
                self._command(int(code[1]))
            else:
                self.detail = f"Получен результат · {name}"
        elif name == "update_plan" and isinstance(args.get("plan"), list):
            plan = [item for item in args.get("plan", []) if isinstance(item, dict)]
            done = [item for item in plan if item.get("status") == "completed"]
            self.plan = f"план {len(done)}/{len(plan)}"
            self.detail = "Выполнено · " + _short(done[-1].get("step")) if done else "План составлен"
        elif name in {"write_file", "edit_file"} and target:
            if output.startswith("Файл уже содержит"):
                self.detail = "Без изменений · " + _short(target)
            else:
                self.edits[target] = output.startswith(("Правка применена во вкладке", "Открытая вкладка"))
                self.detail = ("Создан · " if output.startswith("Создан") else "Изменён · ") + _short(target)
                if self.edits[target]:
                    self.detail += " (в редакторе)"
        elif name == "apply_patch" and self.edits:
            self.detail = self._changes()
        elif name in {"read_file", "read_document", "view_document_pages", "view_image"} and target:
            self.files.add(target)
            self.detail = "Просмотрен · " + _short(target)
        elif name in {"search_in_project", "find_files"}:
            self.searches += 1
            self.detail = "Поиск завершён · " + _short(args.get("query") or args.get("pattern") or "проект", 80)
        elif name == "lookup_tools":
            self.detail = "Подобраны инструменты" + (" · " + _short(args["query"], 60) if args.get("query") else "")
        elif "__" in name:
            server, tool = name.split("__", 1)
            self.detail = f"MCP · {server} · {tool} выполнен"
        elif name == "delegate_task":
            self.detail = "Получен отчёт по подзадаче"
        else:
            self.detail = f"Получен результат · {name}"
        self.refresh()

    def _command(self, code):
        self.commands += 1
        if code is None:
            self.detail = "Команда завершена без кода возврата"
        elif code == 0:
            self.detail = "Команда выполнена успешно"
        else:
            self.errors += 1
            self.detail = f"Команда завершилась с ошибкой · код {code}"

    def _changes(self):
        recent = list(self.edits)[-2:]
        return "Изменения · " + ", ".join(
            _short(path, 56) + (" (в редакторе)" if self.edits[path] else "") for path in recent)

    def refresh(self, *, finished=False):
        facts = [self.plan] if self.plan else []
        for count, forms in (
            (len(self.files), ("просмотренный файл", "просмотренных файла", "просмотренных файлов")),
            (self.searches, ("поиск", "поиска", "поисков")),
            (len(self.edits), ("изменённый файл", "изменённых файла", "изменённых файлов")),
            (self.commands, ("команда", "команды", "команд")),
            (self.errors, ("ошибка", "ошибки", "ошибок")),
        ):
            if count:
                facts.append(_count(count, *forms))
        if not facts and self.steps:
            facts.append(_count(self.steps, "действие", "действия", "действий"))
        heading = "Итоги работы" if finished else "Промежуточные итоги"
        lines = [f'<b style="color:{_text_accent()}">{heading}</b>']
        if facts:
            lines[0] += " &nbsp;·&nbsp; " + " &nbsp;·&nbsp; ".join(facts)
        if not finished:
            if self.note:
                lines.append(html.escape(_short(self.note, 220)))
            if self.detail:
                lines.append(html.escape(self.detail))
        self.setText("<br>".join(lines))
        self.setToolTip(html.escape(_short(self.detail, 180)))


class TaskCard(QtWidgets.QFrame):
    """A local progress report and a deliberate way to continue interrupted work."""

    resume_requested = QtCore.pyqtSignal()

    def __init__(self, record, *, expanded=False):
        super().__init__()
        self.setObjectName("agentTaskCard")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(7)

        def label(text, name="agentTaskText"):
            item = QtWidgets.QLabel()
            item.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            item.setText(text)
            item.setObjectName(name)
            item.setWordWrap(True)
            item.setMinimumWidth(0)
            item.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            item.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(item)
            return item

        title = {"running": "В работе", "completed": "Итоги задачи", "failed": "Запрос прерван",
                 "stalled": "Нужен следующий шаг", "incomplete": "Задача не завершена",
                 "stopped": "Задача приостановлена"}.get(record.phase, "Итоги задачи")
        label(title, "agentTaskTitle")
        label(_short(record.goal, 160))
        stats = [f"{record.seconds // 60}:{record.seconds % 60:02d}",
                 _count(record.rounds, "запрос", "запроса", "запросов"),
                 _count(record.steps, "действие", "действия", "действий")]
        if record.plan:
            done = sum(p["status"] == "completed" for p in record.plan)
            stats.append(f"план {done}/{len(record.plan)}")
        label("  ·  ".join(stats), "agentTaskMeta")
        next_step = next((p for state in ("in_progress", "pending") for p in record.plan
                          if p["status"] == state), None)
        if next_step:
            label("Далее · " + _short(next_step["step"]))
        notes = [record.reason, record.checks]
        if record.buffers:
            notes.append("В буфере редактора · " + _short(", ".join(record.buffers), 100))
        if record.attachments and record.resumable:
            notes.append("Для продолжения приложите нужные файлы снова.")
        if any(notes):
            label("\n".join(note for note in notes if note), "agentTaskMeta")

        lines = []
        if record.plan:
            marks = {"completed": "✓", "pending": "○", "in_progress": "›"}
            lines.append("План")
            lines.extend(marks[p["status"]] + "  " + p["step"] for p in record.plan)
        if record.files:
            lines.append("\nИзменённые файлы")
            lines.extend(record.files)
        if record.trail:
            lines.append("\nПоследние действия")
            lines.extend(record.trail)
        details = label("\n".join(lines).strip(), "agentTaskMeta")
        details.setVisible(expanded and bool(lines))
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(6)
        layout.addLayout(actions)
        if record.resumable and record.phase != "running":
            button = QtWidgets.QPushButton("Продолжить")
            button.setObjectName("agentResumeButton")
            button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(self.resume_requested)
            actions.addWidget(button)
        if lines:
            toggle = QtWidgets.QPushButton("Свернуть" if expanded else "Подробнее")
            toggle.setObjectName("agentTaskToggle")
            toggle.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            toggle.setCheckable(True)
            toggle.setChecked(expanded)
            toggle.toggled.connect(details.setVisible)
            toggle.toggled.connect(lambda opened: toggle.setText("Свернуть" if opened else "Подробнее"))
            actions.addWidget(toggle)
        actions.addStretch()
