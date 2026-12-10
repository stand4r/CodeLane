"""Простой редактор профилей запуска (.kvelyra/run.json)."""

from __future__ import annotations
from ui.designer import designer_form

from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from core.run_profiles import (
    FILE_PLACEHOLDER,
    PYTHON_PLACEHOLDER,
    WORKSPACE_PLACEHOLDER,
    RunProfile,
    RunProfileError,
    RunProfiles,
    load_profiles,
    run_file_path,
    save_profiles,
)


def _env_lines(env: dict[str, str]) -> str:
    return "\n".join(f"{key}={value}" for key, value in env.items())


def _env_from_lines(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            result[key] = value.strip()
    return result


def _lines_from_steps(steps: tuple[str, ...]) -> str:
    return "\n".join(steps)


def _steps_from_lines(text: str) -> tuple[str, ...]:
    return tuple(line.strip() for line in text.splitlines() if line.strip())


def _command_display(profile: RunProfile) -> str:
    parts = [profile.command.strip()]
    if profile.args:
        parts.append(" ".join(profile.args))
    return " ".join(part for part in parts if part).strip()


@designer_form
class RunProfilesEditor(QtWidgets.QWidget):
    profiles_saved = QtCore.pyqtSignal()
    open_json_requested = QtCore.pyqtSignal()

    _TEMPLATES: tuple[tuple[str, str], ...] = (
        ("entry", "Скрипт проекта"),
        ("active", "Текущий файл в редакторе"),
        ("pytest", "Тесты (pytest)"),
        ("debug", "Отладка текущего файла"),
        ("custom", "Своя команда"),
    )

    def __init__(self, root, project_name: str = "", entry_point: str = "main.py", parent=None):
        # Родителем может оказаться не виджет (например, заглушка окна в тестах).
        if parent is not None and not isinstance(parent, QtWidgets.QWidget):
            parent = None
        super().__init__(parent)
        self.root = Path(str(root))
        self.project_name = project_name or self.root.name
        self.entry_point = (entry_point or "main.py").strip() or "main.py"
        self.setObjectName("runProfilesEditor")
        self.setProperty("pyscribeSpecial", "projectRunProfiles")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self._profiles = RunProfiles()
        self._loading = False
        self._build_ui()
        self.reload()

    def _label(self, text: str, role: str, layout) -> QtWidgets.QLabel:
        label = QtWidgets.QLabel(text)
        label.setObjectName(role)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    def _field_row(self, title: str, field: QtWidgets.QWidget, layout) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(10)
        caption = QtWidgets.QLabel(title)
        caption.setObjectName("runFieldLabel")
        caption.setMinimumWidth(88)
        row.addWidget(caption)
        row.addWidget(field, 1)
        layout.addLayout(row)
        return row

    def _transparent_host(self, layout) -> QtWidgets.QWidget:
        host = QtWidgets.QWidget()
        host.setObjectName("runFormHost")
        host.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        host.setLayout(layout)
        return host

    def _build_ui(self):
        root_layout = QtWidgets.QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName("runProfilesEditorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root_layout.addWidget(scroll)

        page = QtWidgets.QWidget()
        page.setObjectName("analysisProfilePage")
        scroll.setWidget(page)
        page_layout = QtWidgets.QVBoxLayout(page)
        page_layout.setContentsMargins(20, 22, 20, 22)

        content = QtWidgets.QWidget()
        content.setObjectName("analysisProfileContent")
        content.setMaximumWidth(960)
        centered = QtWidgets.QHBoxLayout()
        centered.addStretch()
        centered.addWidget(content, 40)
        centered.addStretch()
        page_layout.addLayout(centered)
        page_layout.addStretch()

        layout = QtWidgets.QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._label("Запуск проекта", "analysisChooserTitle", layout)
        self._label(
            f"{self.project_name} · профили для F5 и кнопки «Запустить»",
            "analysisChooserHint",
            layout,
        )
        layout.addSpacing(8)

        panel = QtWidgets.QFrame()
        panel.setObjectName("analysisChecksPanel")
        layout.addWidget(panel)
        panel_layout = QtWidgets.QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(12)

        split = QtWidgets.QHBoxLayout()
        split.setSpacing(14)

        left = QtWidgets.QVBoxLayout()
        left.setSpacing(8)
        self._label("Профили", "analysisChecksTitle", left)
        self.profile_list = QtWidgets.QListWidget()
        self.profile_list.setObjectName("runProfileList")
        self.profile_list.setMinimumWidth(200)
        self.profile_list.setMaximumWidth(260)
        self.profile_list.currentRowChanged.connect(self._profile_selected)
        left.addWidget(self.profile_list, 1)

        list_buttons = QtWidgets.QHBoxLayout()
        add_btn = QtWidgets.QPushButton("Добавить")
        add_btn.setObjectName("secondaryAction")
        add_btn.clicked.connect(self._add_profile)
        remove_btn = QtWidgets.QPushButton("Удалить")
        remove_btn.setObjectName("secondaryAction")
        remove_btn.clicked.connect(self._remove_profile)
        list_buttons.addWidget(add_btn)
        list_buttons.addWidget(remove_btn)
        left.addLayout(list_buttons)
        split.addLayout(left)

        divider = QtWidgets.QFrame()
        divider.setObjectName("analysisGroupDivider")
        divider.setFixedWidth(1)
        split.addWidget(divider)

        form = QtWidgets.QVBoxLayout()
        form.setSpacing(10)
        self._label("Настройки профиля", "analysisChecksTitle", form)

        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setPlaceholderText("Например: Запуск приложения")
        self.name_edit.textChanged.connect(self._mark_dirty_profile_name)
        self._field_row("Название", self.name_edit, form)

        self.template_combo = QtWidgets.QComboBox()
        self.template_combo.setObjectName("analysisProfilePicker")
        for key, title in self._TEMPLATES:
            self.template_combo.addItem(title, key)
        self.template_combo.currentIndexChanged.connect(self._template_applied)
        self._field_row("Тип", self.template_combo, form)

        script_layout = QtWidgets.QHBoxLayout()
        self.script_edit = QtWidgets.QLineEdit()
        self.script_edit.setPlaceholderText("main.py")
        self.script_edit.textChanged.connect(self._apply_script_template)
        script_layout.setSpacing(10)
        script_caption = QtWidgets.QLabel("Файл")
        script_caption.setObjectName("runFieldLabel")
        script_caption.setMinimumWidth(88)
        script_layout.addWidget(script_caption)
        script_layout.addWidget(self.script_edit, 1)
        self.script_row_widget = self._transparent_host(script_layout)
        form.addWidget(self.script_row_widget)

        self.command_preview = self._label("", "analysisChooserHint", form)

        command_row = QtWidgets.QHBoxLayout()
        command_row.setSpacing(10)
        command_caption = QtWidgets.QLabel("Команда")
        command_caption.setObjectName("runFieldLabel")
        command_caption.setMinimumWidth(88)
        command_row.addWidget(command_caption)
        self.command_edit = QtWidgets.QLineEdit()
        self.command_edit.setPlaceholderText(f"{PYTHON_PLACEHOLDER} manage.py runserver")
        self.command_edit.textChanged.connect(self._sync_profile_from_form)
        command_row.addWidget(self.command_edit, 1)
        self.command_row_widget = self._transparent_host(command_row)
        form.addWidget(self.command_row_widget)

        chips = QtWidgets.QHBoxLayout()
        chips.setSpacing(6)
        chips.addSpacing(98)
        for label, text in (
            ("Python", PYTHON_PLACEHOLDER),
            ("Файл", FILE_PLACEHOLDER),
            ("Проект", WORKSPACE_PLACEHOLDER),
        ):
            btn = QtWidgets.QPushButton(f"+ {label}")
            btn.setObjectName("secondaryAction")
            btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, token=text: self.command_edit.insert(token))
            chips.addWidget(btn)
        chips.addStretch()
        self.chips_widget = self._transparent_host(chips)
        form.addWidget(self.chips_widget)

        self.default_check = QtWidgets.QCheckBox("Профиль по умолчанию (F5)")
        self.default_check.toggled.connect(self._sync_profile_from_form)
        form.addWidget(self.default_check)

        advanced = QtWidgets.QToolButton()
        advanced.setObjectName("runAdvancedToggle")
        advanced.setText("Дополнительно")
        advanced.setCheckable(True)
        advanced.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        advanced.setArrowType(QtCore.Qt.ArrowType.RightArrow)
        advanced.toggled.connect(self._toggle_advanced)
        form.addWidget(advanced)
        self.advanced_button = advanced

        advanced_layout = QtWidgets.QVBoxLayout()
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(8)

        self.cwd_edit = QtWidgets.QLineEdit()
        self.cwd_edit.setPlaceholderText("Пусто = корень проекта")
        self.cwd_edit.textChanged.connect(self._sync_profile_from_form)
        self._field_row("Папка", self.cwd_edit, advanced_layout)

        self.debug_edit = QtWidgets.QLineEdit()
        self.debug_edit.setPlaceholderText("Отдельная команда для Shift+F5 (необязательно)")
        self.debug_edit.textChanged.connect(self._sync_profile_from_form)
        self._field_row("Отладка", self.debug_edit, advanced_layout)

        self._label("Перед запуском — одна команда на строку", "analysisChooserHint", advanced_layout)
        self.prelaunch_edit = QtWidgets.QPlainTextEdit()
        self.prelaunch_edit.setObjectName("runMultilineField")
        self.prelaunch_edit.setPlaceholderText(f"{PYTHON_PLACEHOLDER} -m compileall -q .")
        self.prelaunch_edit.setFixedHeight(64)
        self.prelaunch_edit.textChanged.connect(self._sync_profile_from_form)
        advanced_layout.addWidget(self.prelaunch_edit)

        self._label("Переменные окружения KEY=VALUE", "analysisChooserHint", advanced_layout)
        self.env_edit = QtWidgets.QPlainTextEdit()
        self.env_edit.setObjectName("runMultilineField")
        self.env_edit.setPlaceholderText("APP_MODE=dev")
        self.env_edit.setFixedHeight(64)
        self.env_edit.textChanged.connect(self._sync_profile_from_form)
        advanced_layout.addWidget(self.env_edit)

        self.advanced_box = self._transparent_host(advanced_layout)
        self.advanced_box.setVisible(False)
        form.addWidget(self.advanced_box)
        form.addStretch()
        split.addLayout(form, 1)
        panel_layout.addLayout(split)

        self.status_label = self._label("", "analysisChooserHint", panel_layout)

        actions = QtWidgets.QHBoxLayout()
        json_btn = QtWidgets.QPushButton("run.json")
        json_btn.setObjectName("secondaryAction")
        json_btn.setToolTip("Открыть файл настроек в редакторе")
        json_btn.clicked.connect(self.open_json_requested.emit)
        save_btn = QtWidgets.QPushButton("Сохранить")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self.save)
        actions.addWidget(json_btn)
        actions.addStretch()
        actions.addWidget(save_btn)
        panel_layout.addLayout(actions)

    def reload(self):
        try:
            self._profiles = load_profiles(self.root)
        except RunProfileError as exc:
            self._profiles = RunProfiles()
            self.status_label.setText(str(exc))
        if not self._profiles.profiles:
            self._profiles = RunProfiles(
                profiles=(
                    RunProfile(
                        name="Запуск приложения",
                        command=f"{PYTHON_PLACEHOLDER} {self.entry_point}",
                    ),
                ),
                last="Запуск приложения",
            )
        self._refresh_list(select=0)

    def save(self):
        try:
            self._collect_current_row()
            profiles = list(self._profiles.profiles)
            if not profiles:
                self.status_label.setText("Добавьте хотя бы один профиль.")
                return
            names = [profile.name.strip() for profile in profiles]
            if any(not name for name in names):
                self.status_label.setText("У каждого профиля должно быть название.")
                return
            if len(set(names)) != len(names):
                self.status_label.setText("Названия профилей не должны повторяться.")
                return
            for profile in profiles:
                if not profile.command.strip() and not profile.debug_command.strip():
                    self.status_label.setText(f"У профиля «{profile.name}» нет команды запуска.")
                    return
            default_name = names[self.profile_list.currentRow()] if self.profile_list.currentRow() >= 0 else ""
            last = default_name if self.default_check.isChecked() else self._profiles.last
            if last and last not in names:
                last = names[0]
            if not last:
                last = names[0]
            payload = RunProfiles(profiles=tuple(profiles), last=last)
            save_profiles(self.root, payload)
            self._profiles = payload
            self.status_label.setText("Настройки запуска сохранены.")
            self.profiles_saved.emit()
        except (OSError, RunProfileError) as exc:
            self.status_label.setText(str(exc))

    def _refresh_list(self, select: int = 0):
        self._loading = True
        self.profile_list.clear()
        for profile in self._profiles.profiles:
            item = QtWidgets.QListWidgetItem(profile.name)
            if profile.name == self._profiles.last:
                item.setToolTip("Профиль по умолчанию")
            self.profile_list.addItem(item)
        if self.profile_list.count():
            row = max(0, min(select, self.profile_list.count() - 1))
            self.profile_list.setCurrentRow(row)
        else:
            self._clear_form()
        self._loading = False
        if self.profile_list.currentRow() >= 0:
            self._load_form(self._current_profile())

    def _current_profile(self) -> RunProfile | None:
        row = self.profile_list.currentRow()
        if row < 0 or row >= len(self._profiles.profiles):
            return None
        return self._profiles.profiles[row]

    def _profile_selected(self, row: int):
        if self._loading or row < 0:
            return
        self._load_form(self._profiles.profiles[row])

    def _collect_current_row(self):
        row = self.profile_list.currentRow()
        if row < 0:
            return
        profiles = list(self._profiles.profiles)
        profiles[row] = self._profile_from_form(self.name_edit.text() or profiles[row].name)
        last = self._profiles.last
        if self.default_check.isChecked():
            last = profiles[row].name
        self._profiles = RunProfiles(profiles=tuple(profiles), last=last)

    def _profile_from_form(self, name: str) -> RunProfile:
        key = self.template_combo.currentData()
        if key == "custom":
            command = self.command_edit.text().strip()
        else:
            command = self._command_for_template(key)
        return RunProfile(
            name=name.strip() or "Профиль",
            command=command,
            args=(),
            env=_env_from_lines(self.env_edit.toPlainText()),
            cwd=self.cwd_edit.text().strip(),
            pre_launch=_steps_from_lines(self.prelaunch_edit.toPlainText()),
            debug_command=self.debug_edit.text().strip(),
        )

    def _load_form(self, profile: RunProfile):
        self._loading = True
        self.name_edit.setText(profile.name)
        merged = _command_display(profile)
        self.command_edit.setText(merged)
        self.cwd_edit.setText(profile.cwd)
        self.debug_edit.setText(profile.debug_command)
        self.prelaunch_edit.setPlainText(_lines_from_steps(profile.pre_launch))
        self.env_edit.setPlainText(_env_lines(profile.env))
        self.default_check.setChecked(profile.name == self._profiles.last)
        if profile.pre_launch or profile.env or profile.cwd or profile.debug_command:
            self.advanced_button.setChecked(True)
            self.advanced_box.setVisible(True)
            self.advanced_button.setArrowType(QtCore.Qt.ArrowType.DownArrow)
        self._sync_template_ui(profile)
        self._loading = False

    def _clear_form(self):
        self._loading = True
        self.name_edit.clear()
        self.command_edit.clear()
        self.cwd_edit.clear()
        self.debug_edit.clear()
        self.prelaunch_edit.clear()
        self.env_edit.clear()
        self.default_check.setChecked(False)
        self._loading = False

    def _sync_profile_from_form(self):
        if self._loading:
            return
        row = self.profile_list.currentRow()
        if row < 0:
            return
        profiles = list(self._profiles.profiles)
        profiles[row] = self._profile_from_form(self.name_edit.text() or profiles[row].name)
        self._profiles = RunProfiles(profiles=tuple(profiles), last=self._profiles.last)
        item = self.profile_list.item(row)
        if item is not None:
            item.setText(profiles[row].name)
        self._update_form_mode()

    def _mark_dirty_profile_name(self, text: str):
        if self._loading:
            return
        row = self.profile_list.currentRow()
        if row < 0:
            return
        item = self.profile_list.item(row)
        if item is not None:
            item.setText(text.strip() or "Без названия")

    def _add_profile(self):
        self._collect_current_row()
        index = len(self._profiles.profiles) + 1
        profile = RunProfile(
            name=f"Профиль {index}",
            command=f"{PYTHON_PLACEHOLDER} {self.entry_point}",
        )
        self._profiles = RunProfiles(
            profiles=(*self._profiles.profiles, profile),
            last=self._profiles.last,
        )
        self._refresh_list(select=len(self._profiles.profiles) - 1)
        self.template_combo.setCurrentIndex(self.template_combo.findData("entry"))

    def _remove_profile(self):
        row = self.profile_list.currentRow()
        if row < 0:
            return
        profiles = list(self._profiles.profiles)
        removed = profiles.pop(row)
        last = self._profiles.last
        if last == removed.name:
            last = profiles[0].name if profiles else ""
        self._profiles = RunProfiles(profiles=tuple(profiles), last=last)
        self._refresh_list(select=max(0, row - 1))
        if not profiles:
            self.status_label.setText("Список профилей пуст — добавьте новый.")

    def _toggle_advanced(self, open: bool):
        self.advanced_button.setArrowType(
            QtCore.Qt.ArrowType.DownArrow if open else QtCore.Qt.ArrowType.RightArrow
        )
        self.advanced_box.setVisible(open)

    def _template_applied(self):
        if self._loading:
            return
        key = self.template_combo.currentData()
        if key != "custom":
            command = self._command_for_template(key)
            if command:
                self.command_edit.setText(command)
            if key == "debug" and not self.debug_edit.text().strip():
                self.debug_edit.setText(f"{PYTHON_PLACEHOLDER} -m pdb {FILE_PLACEHOLDER}")
        self._update_form_mode()
        self._sync_profile_from_form()

    def _apply_script_template(self):
        if self._loading or self.template_combo.currentData() != "entry":
            return
        script = self.script_edit.text().strip() or self.entry_point
        self.command_edit.setText(f"{PYTHON_PLACEHOLDER} {script}")
        self._sync_profile_from_form()

    def _update_form_mode(self):
        key = self.template_combo.currentData()
        is_entry = key == "entry"
        is_custom = key == "custom"
        self.script_row_widget.setVisible(is_entry)
        self.command_row_widget.setVisible(is_custom)
        self.chips_widget.setVisible(is_custom)
        if is_custom:
            self.command_preview.hide()
        else:
            preview = self._command_for_template(key)
            self.command_preview.setText(f"Будет выполнено: {preview}" if preview else "")
            self.command_preview.setVisible(bool(preview))

    def _command_for_template(self, key: str) -> str:
        if key == "entry":
            script = self.script_edit.text().strip() or self.entry_point
            return f"{PYTHON_PLACEHOLDER} {script}"
        if key == "active":
            return f"{PYTHON_PLACEHOLDER} {FILE_PLACEHOLDER}"
        if key == "debug":
            return f"{PYTHON_PLACEHOLDER} -m pdb {FILE_PLACEHOLDER}"
        if key == "pytest":
            return f"{PYTHON_PLACEHOLDER} -m pytest -q"
        return self.command_edit.text().strip()

    def _sync_template_ui(self, profile: RunProfile):
        command = _command_display(profile)
        debug = profile.debug_command.strip()
        script = self.entry_point
        base = profile.command.strip()
        if base.startswith(f"{PYTHON_PLACEHOLDER} "):
            tail = base[len(PYTHON_PLACEHOLDER) + 1 :].strip()
            if tail and tail != FILE_PLACEHOLDER and "pytest" not in tail and "pdb" not in tail:
                script = tail.split()[0]
        self.script_edit.setText(script)
        if command == f"{PYTHON_PLACEHOLDER} {FILE_PLACEHOLDER}":
            key = "active"
        elif "pytest" in command:
            key = "pytest"
        elif "pdb" in command or debug:
            key = "debug"
        elif base.startswith(f"{PYTHON_PLACEHOLDER} "):
            key = "entry"
        else:
            key = "custom"
        index = self.template_combo.findData(key)
        self.template_combo.setCurrentIndex(index if index >= 0 else self.template_combo.findData("custom"))
        self._update_form_mode()