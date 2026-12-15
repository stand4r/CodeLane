from ui.designer import designer_form, designer_fragment
from core.activity_log import record_action
from design.icons import line_icon, set_line_icon
import os
from PyQt6 import QtWidgets, QtCore, QtGui
from utils.settings_manager import get_settings_manager


from utils.settings_manager import DEFAULT_SETTINGS
from design.themes import THEMES, THEME_NAMES
from services.ai_service import REASONING_EFFORTS, REASONING_HINTS, REASONING_LABELS, TEACH_STRICTNESS_HINTS
from services.background import run_async

DEFAULTS = DEFAULT_SETTINGS

MCP_EXAMPLE = (
    '[{"name": "files", "transport": "stdio", "command": "npx",\n'
    '  "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]},\n'
    ' {"name": "git", "transport": "stdio", "command": "uvx",\n'
    '  "args": ["mcp-server-git", "--repository", "."]},\n'
    ' {"name": "remote", "transport": "http", "url": "http://localhost:3001/mcp",\n'
    '  "headers": {"Authorization": "Bearer your-token"}}]'
)


class _MCPProgressBridge(QtCore.QObject):
    """Relays per-server progress lines from the worker thread to the GUI."""

    progress = QtCore.pyqtSignal(str)


def check_mcp_servers(servers, report):
    """Probe MCP servers (runs on the shared Python pool, never on a Qt thread)."""
    from services.mcp_client import MCPClient

    lines = []
    for config in servers:
        if not config.enabled:
            lines.append(f"– {config.label}: отключён")
            continue
        report(f"Проверяется {config.label}…")
        client = MCPClient(config, timeout=8)
        try:
            tools = client.connect()
            names = ", ".join(tool.name for tool in tools[:6])
            suffix = f" · {names}" if names else ""
            if len(tools) > 6:
                suffix += f" · +{len(tools) - 6}"
            server = client.server_info.get("name") or config.label
            lines.append(f"✓ {server}: {len(tools)} инструментов{suffix}")
        except Exception as exc:  # noqa: BLE001 - show per-server failures
            lines.append(f"✗ {config.label}: {exc}")
        finally:
            client.close()
    return lines

@designer_form
class SettingsWidget(QtWidgets.QWidget):
    """Full Kvelyra workbench settings editor.

    Settings are saved and applied from the footer.
    """
    def __init__(self, settings=None, pathSettings=None, parent=None):
        super().__init__(parent)
        # A plain QWidget ignores a stylesheet background unless this is set,
        # so the title and the margins showed the window colour instead of the tab.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.path_settings = pathSettings
        self.settings_manager = get_settings_manager()
        self.main_window = parent
        self.controls = {}
        self._mcp_test_worker = None
        self._building = True
        self._build()
        self._building = False

    def _value(self, key):
        return self.settings_manager.get_setting(key, DEFAULTS[key])

    def _build(self):
        self.setObjectName("settingsWorkbench")
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 10)
        root.setSpacing(8)

        title = QtWidgets.QLabel("Настройки")
        title.setObjectName("settingsTitle")
        heading_row = QtWidgets.QHBoxLayout()
        heading_row.addWidget(title)
        heading_row.addStretch()
        self.search = QtWidgets.QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.addAction(line_icon("search"), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self.search.setPlaceholderText("Найти настройку")
        self.search.setMaximumWidth(280)
        self.search.textChanged.connect(self._search_page)
        heading_row.addWidget(self.search)
        self.close_button = QtWidgets.QToolButton()
        set_line_icon(self.close_button, "close")
        self.close_button.setToolTip("Закрыть")
        self.close_button.hide()
        heading_row.addWidget(self.close_button)
        root.addLayout(heading_row)
        self._compact_navigation = QtWidgets.QComboBox()
        self._compact_navigation.setObjectName("settingsCompactNavigation")
        self._compact_navigation.setAccessibleName("Раздел настроек")
        self._compact_navigation.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        root.addWidget(self._compact_navigation)
        self._compact_navigation.hide()

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)
        root.addLayout(body, 1)
        self._navigation = QtWidgets.QListWidget()
        self._navigation.setObjectName("settingsNavigation")
        self._navigation.setAccessibleName("Разделы настроек")
        self._navigation.setFixedWidth(218)
        self._navigation.setIconSize(QtCore.QSize(17, 17))
        self._navigation.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body.addWidget(self._navigation)
        self._pages = QtWidgets.QStackedWidget()
        self._pages.setObjectName("settingsPages")
        body.addWidget(self._pages, 1)

        groups = (
            ("Рабочая среда", (
                ("Оформление", "Тема, масштаб, шрифты и размеры панелей.", self._appearance_page),
                ("Редактор", "Текст, подсветка и автосохранение.", self._editor_page),
                ("Терминал", "Размер панели и текста терминала.", self._terminal_page),
            )),
            ("Проекты и запуск", (
                ("Проекты и сеанс", "Недавние проекты и восстановление работы после запуска.", self._projects_page),
                ("Компиляторы", "Компиляторы, интерпретаторы и локальные СУБД.", self._toolchains_page),
            )),
            ("Инструменты", (
                ("ИИ-агент", "Подключение модели, ответы и разрешения.", self._ai_page),
                ("Расширения", "Дополнительные инструменты Kvelyra.", self._extensions_page),
            )),
            ("Приложение", (
                ("Система",
                 "Версия, обновления и интеграция с проводником." if os.name == "nt"
                 else "Версия, обновления и интеграция с рабочим столом.",
                 self._system_page),
            )),
        )
        section_icons = {
            "Оформление": "sliders", "Редактор": "code", "Терминал": "terminal",
            "Проекты и сеанс": "folder", "Компиляторы": "checklist", "ИИ-агент": "spark",
            "Расширения": "extensions", "Система": "info",
        }
        self._nav_items = []
        self._page_builders = {}
        for group, sections in groups:
            for label, description, build in sections:
                index = self._pages.count()
                item = QtWidgets.QListWidgetItem(line_icon(section_icons[label]), label)
                item.setData(QtCore.Qt.ItemDataRole.UserRole, index)
                self._nav_items.append(item)
                self._navigation.addItem(item)
                self._compact_navigation.addItem(label, index)
                self._page_builders[index] = (label, description, build)
                self._pages.addWidget(QtWidgets.QWidget())
        self._navigation.currentItemChanged.connect(
            lambda item, _: self._select_page(item.data(QtCore.Qt.ItemDataRole.UserRole)) if item else None
        )
        self._compact_navigation.currentIndexChanged.connect(self._select_page)
        self._select_page(0)

        self.footer = QtWidgets.QFrame()
        self.footer.setObjectName("settingsFooter")
        buttons = QtWidgets.QHBoxLayout(self.footer)
        buttons.setContentsMargins(12, 8, 10, 8)
        reset = QtWidgets.QPushButton("Сбросить оформление")
        reset.setFlat(True)
        reset.setToolTip("Восстановить стандартные цвета и масштаб после применения")
        reset.clicked.connect(self._reset_appearance)
        buttons.addWidget(reset)
        self._apply_status = QtWidgets.QLabel("")
        self._apply_status.setObjectName("settingsHint")
        self._apply_status.setWordWrap(True)
        buttons.addWidget(self._apply_status, 1)
        self.cancel_button = QtWidgets.QPushButton("Отмена")
        self.cancel_button.hide()
        buttons.addWidget(self.cancel_button)
        self.apply_button = QtWidgets.QPushButton("Применить")
        self.apply_button.setObjectName("primary")
        self.apply_button.clicked.connect(lambda: self.apply_settings(save_file=True))
        buttons.addWidget(self.apply_button)
        root.addWidget(self.footer)

    def _reset_appearance(self):
        self._select_page(0)
        combo = self.controls["theme"]
        combo.setCurrentIndex(combo.findData(DEFAULTS["theme"]))
        self._theme_changed(combo.currentIndex())
        self.controls["ui_scale_percent"].setValue(DEFAULTS["ui_scale_percent"])

    def _search_page(self, text):
        # Keep lazy pages lazy. Never index text entered in a field.
        words = ("тема цвета масштаб шрифт номера строк размер интерфейс ширина вкладки",
                 "подсветка синтаксис перенос сохранение форматировать",
                 "терминал высота шрифт", "сеанс недавние восстановление",
                 "запуск интерпретаторы базы данных python", "модель api mcp провайдер",
                 "git анализ задачи", "версия обновления интеграция")
        query = text.casefold().strip()
        matches = []
        for n, item in enumerate(self._nav_items):
            found = query in (item.text() + " " + words[n]).casefold()
            item.setHidden(not found)
            if found:
                matches.append(n)
        if query and matches:
            self._select_page(matches[0])
        self._apply_status.setText("" if matches else "Нет совпадений")

    def _scroll_page(self, label, description, page):
        for combo in page.findChildren(QtWidgets.QComboBox):
            combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName("settingsPageScroll")
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.viewport().setObjectName("settingsSurface")
        content = QtWidgets.QWidget()
        content.setObjectName("settingsPageContent")
        layout = QtWidgets.QVBoxLayout(content)
        layout.setContentsMargins(14, 10, 14, 14)
        layout.setSpacing(8)
        heading = QtWidgets.QLabel(label)
        heading.setObjectName("settingsPageTitle")
        if label == "Оформление":
            heading.setText("Цветовая тема")
        layout.addWidget(heading)
        hint = QtWidgets.QLabel(description)
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        if label != "Оформление":
            layout.addWidget(hint)
        layout.addWidget(page)
        layout.addStretch(1)
        scroll.setWidget(content)
        return scroll

    def _select_page(self, index):
        if index is None or not 0 <= index < self._pages.count():
            return
        with QtCore.QSignalBlocker(self._navigation), QtCore.QSignalBlocker(self._compact_navigation):
            spec = self._page_builders.get(index)
            if spec is not None:
                label, description, build = spec
                page = self._scroll_page(label, description, build())
                placeholder = self._pages.widget(index)
                self._pages.removeWidget(placeholder)
                placeholder.deleteLater()
                self._pages.insertWidget(index, page)
                del self._page_builders[index]
            self._pages.setCurrentIndex(index)
            self._navigation.setCurrentItem(self._nav_items[index])
            self._compact_navigation.setCurrentIndex(index)
        if self.isVisible():
            from widgets.animations import fade_in, DURATION
            fade_in(self._pages.currentWidget(), duration=DURATION["fast"])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().width() < 720
        self._navigation.setVisible(not compact)
        self._compact_navigation.setVisible(compact)

    @staticmethod
    def _section(layout, title):
        heading = QtWidgets.QLabel(title)
        heading.setObjectName("settingsSectionTitle")
        layout.addRow(heading)

    def _page(self):
        page = QtWidgets.QWidget()
        page.setObjectName("settingsSurface")
        layout = QtWidgets.QFormLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(9)
        layout.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return page, layout

    def _combo(self, key, values):
        w = QtWidgets.QComboBox()
        for v in values: w.addItem(v)
        w.setCurrentText(str(self._value(key)))
        self.controls[key] = w
        w.currentTextChanged.connect(self._live_apply)
        return w

    def _spin(self, key, lo, hi):
        w = QtWidgets.QSpinBox(); w.setRange(lo, hi); w.setValue(int(self._value(key)))
        self.controls[key] = w
        w.valueChanged.connect(self._live_apply)
        return w

    def _check(self, key, text):
        w = QtWidgets.QCheckBox(text); w.setChecked(bool(self._value(key)))
        self.controls[key] = w
        w.stateChanged.connect(self._live_apply)
        return w

    def _color(self, key):
        row = QtWidgets.QWidget()
        row.setObjectName("settingsSurface")
        lay = QtWidgets.QHBoxLayout(row); lay.setContentsMargins(0,0,0,0)
        edit = QtWidgets.QLineEdit(str(self._value(key)))
        pick = QtWidgets.QPushButton('Выбрать')
        pick.setFixedWidth(82)
        pick.clicked.connect(lambda: self._pick(edit))
        lay.addWidget(edit, 1); lay.addWidget(pick)
        self.controls[key] = edit
        return row

    def _pick(self, edit):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(edit.text()), self, 'Выбор цвета')
        if c.isValid(): edit.setText(c.name())

    def _theme_combo(self):
        w = QtWidgets.QComboBox()
        for key, label in THEME_NAMES.items():
            w.addItem(label, key)
        current = str(self._value('theme'))
        index = max(0, w.findData(current))
        w.setCurrentIndex(index)
        self.controls['theme'] = w
        w.currentIndexChanged.connect(self._theme_changed)
        return w

    def _theme_changed(self, index):
        key = self.controls['theme'].itemData(index)
        preset = THEMES.get(key)
        if not preset:
            return
        for name, value in preset.items():
            control = self.controls.get(name)
            if isinstance(control, QtWidgets.QLineEdit):
                control.setText(value)

    @designer_fragment
    def _appearance_page(self):
        page, l = self._page()
        combo = self._theme_combo()
        previews = QtWidgets.QHBoxLayout()
        previews.setSpacing(12)
        for key in ("graphite", "dark", "light"):
            card = ThemeSample(key)
            card.clicked.connect(lambda checked=False, k=key: combo.setCurrentIndex(combo.findData(k)))
            combo.currentIndexChanged.connect(lambda _, c=card, k=key: c.setChecked(combo.currentData() == k))
            card.setChecked(combo.currentData() == key)
            previews.addWidget(card)
        l.addRow(previews)
        l.addRow("Тема", combo)
        # Accessibility: scales the entire workbench (icons, rows, menus, text),
        # not just the font — useful for users with low vision.
        l.addRow('Масштаб интерфейса', self._scale_row())
        from app.styling import editor_font_families
        families = editor_font_families()
        current = str(self._value('editor_font') or '')
        if current and current not in families:
            families.insert(0, current)
        font_combo = QtWidgets.QComboBox()
        for name in families:
            label = f"{name}" if name == "Segoe UI" else name
            font_combo.addItem(label, name)
        font_combo.setCurrentIndex(max(0, font_combo.findData(current)))
        font_combo.setToolTip(
            'Шрифты, установленные в системе. Segoe UI')
        self.controls['editor_font'] = font_combo
        font_combo.currentTextChanged.connect(self._live_apply)
        l.addRow('Шрифт кода', font_combo)
        l.addRow('Размер шрифта', self._spin('editor_font_size', 9, 24))
        l.addRow('', self._check('show_line_numbers','Показывать номера строк'))
        speed = QtWidgets.QComboBox()
        for value, label in (("fast", "Быстро"), ("medium", "Средне"), ("slow", "Медленно")):
            speed.addItem(label, value)
        speed.setCurrentIndex(max(0, speed.findData(str(self._value("animation_speed")))))
        speed.setToolTip("Скорость переходов панелей, вкладок и других виджетов")
        self.controls["animation_speed"] = speed
        l.addRow("Скорость анимаций", speed)
        self._section(l, "Шрифт")
        # Installed families only: a name the system does not have would
        # silently fall back to the Qt default and look like a broken setting.
        from app.styling import is_font_available, resolve_ui_font, UI_FONT_CANDIDATES
        font_choices = [('', f'По умолчанию ({resolve_ui_font()})')]
        for family in UI_FONT_CANDIDATES:
            if is_font_available(family):
                font_choices.append((family, family))
        current_font = str(self._value('ui_font') or '')
        if current_font and current_font not in [c[0] for c in font_choices]:
            font_choices.append((current_font, current_font))
        font_combo = QtWidgets.QComboBox()
        for value, label in font_choices:
            font_combo.addItem(label, value)
        idx = font_combo.findData(current_font)
        font_combo.setCurrentIndex(max(0, idx))
        font_combo.setToolTip('Шрифт всего интерфейса. «По умолчанию» выбирает '
                              'наиболее подходящий установленный шрифт.')
        self.controls['ui_font'] = font_combo
        l.addRow('Шрифт интерфейса', font_combo)
        l.addRow('Размер текста интерфейса', self._spin('ui_font_size', 12, 15))
        self._section(l, 'Размеры')
        l.addRow('Ширина боковой панели', self._spin('sidebar_width', 220, 500))
        l.addRow('Высота вкладок', self._spin('tab_height', 28, 48))
        self._section(l, "Цвета темы")
        for key, label in [
            ('accent_color','Акцент'), ('app_background','Фон приложения'),
            ('editor_background','Фон редактора'), ('sidebar_background','Фон боковой панели'),
            ('panel_background','Фон нижней панели'), ('input_background','Фон полей'),
            ('hover_background','При наведении'), ('text_primary','Основной текст'), ('text_secondary','Вторичный текст')]:
            l.addRow(label, self._color(key))
        return page

    def _scale_row(self):
        """Edit the pending interface scale."""
        from app.ui_scale import normalize_scale
        row = QtWidgets.QWidget()
        row.setObjectName("settingsSurface")
        lay = QtWidgets.QVBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        line = QtWidgets.QHBoxLayout()
        slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        slider.setRange(75, 200)
        slider.setSingleStep(5)
        slider.setPageStep(10)
        slider.setTickInterval(25)
        slider.setTickPosition(QtWidgets.QSlider.TickPosition.TicksBelow)
        value = normalize_scale(self._value('ui_scale_percent'))
        slider.setValue(value)
        label = QtWidgets.QLabel(f'{value}%')
        label.setMinimumWidth(48)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(slider, 1)
        line.addWidget(label)
        lay.addLayout(line)

        hint = QtWidgets.QLabel(
            '100% — базовый масштаб для текущего монитора. Новый масштаб применяется после сохранения. '
            'Горячие клавиши: Ctrl+Alt+= / Ctrl+Alt+− / Ctrl+Alt+0.'
        )
        hint.setWordWrap(True)
        hint.setObjectName('settingsHint')
        slider.setToolTip(hint.text())

        slider.valueChanged.connect(lambda value: label.setText(f'{value}%'))
        self.controls['ui_scale_percent'] = slider
        return row

    @designer_fragment
    def _editor_page(self):
        page, l = self._page()
        l.addRow('', self._check('syntax_highlighting','Подсветка синтаксиса'))
        l.addRow('', self._check('word_wrap','Перенос строк'))
        self._section(l, 'Автодополнение')
        l.addRow('', self._check('auto_completion', 'Показывать подсказки при вводе'))
        l.addRow('', self._check('completion_parentheses', 'Добавлять скобки при выборе функции'))
        l.addRow('', self._check('completion_signatures', 'Показывать параметры функций Python'))
        self._section(l, 'Сохранение')
        l.addRow('Автосохранение, сек.', self._spin('auto_save_interval', 0, 3600))
        l.addRow('', self._check('format_on_save', 'Форматировать Python при сохранении'))
        return page

    @designer_fragment
    def _terminal_page(self):
        page, l = self._page()
        l.addRow('Размер шрифта терминала', self._spin('terminal_font_size', 8, 32))
        l.addRow('Высота панели терминала', self._spin('terminal_panel_height', 120, 800))
        return page

    @designer_fragment
    def _toolchains_page(self):
        page, l = self._page()
        hint = QtWidgets.QLabel('')
        hint.setWordWrap(True)
        hint.setObjectName('settingsHint')
        l.addRow(hint)
        languages = [
            ('python', 'Python', 'python'), ('javascript', 'JavaScript', 'node'), ('typescript', 'TypeScript', 'tsc'),
            ('go', 'Go', 'go'), ('rust', 'Rust', 'rustc'), ('c', 'C', 'gcc'), ('cpp', 'C++', 'g++'),
            ('java', 'Java', 'javac'), ('csharp', 'C#', 'dotnet'), ('php', 'PHP', 'php'), ('ruby', 'Ruby', 'ruby'),
            ('lua', 'Lua', 'lua'), ('shell', 'Shell', 'bash')
        ]
        toolchains = self.settings_manager.get_setting('toolchains', {}) or {}
        for key, label, placeholder in languages:
            edit = QtWidgets.QLineEdit(str((toolchains.get(key) or {}).get('command', '')))
            edit.setPlaceholderText(f'Например: {placeholder}')
            self.controls[f'toolchain_{key}'] = edit
            l.addRow(label, edit)

        detect_btn = QtWidgets.QPushButton('Автопоиск инструментов в системе')
        set_line_icon(detect_btn, 'search')
        status_lbl = QtWidgets.QLabel('')
        status_lbl.setWordWrap(True)
        status_lbl.setObjectName('settingsHint')

        def _do_detect():
            from utils.toolchain_detector import detect_all_toolchains
            results = detect_all_toolchains()
            found_names = []
            for k, meta in results.items():
                if meta['found'] and meta['path']:
                    ctrl = self.controls.get(f'toolchain_{k}')
                    if ctrl:
                        ctrl.setText(meta['path'])
                        found_names.append(meta['name'].split()[0])
            count = len(found_names)
            msg = f'✓ Обнаружено инструментов: {count} ({", ".join(found_names)})' if count else 'Инструменты не найдены в стандартных путях'
            status_lbl.setText(msg)
            self._live_apply()

        detect_btn.clicked.connect(_do_detect)
        l.addRow('', detect_btn)
        l.addRow('', status_lbl)
        from core.code_analysis.registry import get_language_registry

        self._section(l, "Языковые серверы (LSP)")
        languages = QtWidgets.QComboBox()
        paths = QtWidgets.QStackedWidget()
        specs = sorted(get_language_registry().all_specs(), key=lambda spec: spec.display_name.casefold())
        for spec in specs:
            if not spec.lsp_candidates:
                continue
            key = f"lsp_{spec.id}_path"
            field = QtWidgets.QLineEdit(str(self.settings_manager.get_setting(key, "") or ""))
            field.setPlaceholderText(f"Автопоиск: {spec.lsp_candidates[0]}")
            field.setToolTip(spec.install_hint)
            field.textEdited.connect(self._live_apply)
            self.controls[key] = field
            languages.addItem(spec.display_name)
            paths.addWidget(field)
        languages.currentIndexChanged.connect(paths.setCurrentIndex)
        l.addRow("Язык", languages)
        l.addRow("Сервер", paths)
        database = getattr(self.main_window, "database_manager", None)
        if database is not None:
            self._section(l, "Локальные СУБД")
            self.database_installations = QtWidgets.QLabel()
            self.database_installations.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            self.database_installations.setWordWrap(True)
            l.addRow(self.database_installations)
            self.database_scan = QtWidgets.QPushButton("Обновить список СУБД")
            self.database_scan.clicked.connect(database.discover_local_installations)
            l.addRow("", self.database_scan)
            database.local_installations_changed.connect(self._show_database_installations)
            self._show_database_installations()
        return page

    @QtCore.pyqtSlot()
    def _show_database_installations(self):
        from core.database_workspace import ENGINES

        database = self.main_window.database_manager
        entries = []
        for profile in database.local_installations.values():
            endpoint = f"{profile.host}:{profile.port}" if profile.port else profile.host
            entries.append(f"{ENGINES[profile.kind][0]} · {profile.name} · {endpoint}")
        if database.local_scan_running:
            entries.append("Поиск…")
        elif database.local_scan_error:
            entries.append(database.local_scan_error)
        self.database_installations.setText("\n".join(entries) or "Локальные СУБД не найдены")
        self.database_scan.setEnabled(not database.local_scan_running)


    @designer_fragment
    def _projects_page(self):
        page, l = self._page()
        self._section(l, "Проекты")
        self._section(l, 'Сеанс приложения')
        l.addRow('', self._check('restore_session', 'Восстанавливать открытые файлы при запуске'))
        l.addRow('', self._check('show_welcome', 'Показывать стартовую страницу'))
        return page

    def _line(self, key, placeholder):
        w = QtWidgets.QLineEdit(str(self._value(key)))
        w.setPlaceholderText(placeholder)
        self.controls[key] = w
        w.textChanged.connect(self._live_apply)
        return w

    @designer_fragment
    def _extensions_page(self):
        from utils.settings_manager import BUILTIN_EXTENSIONS
        from widgets.ExtensionsWidget import ExtensionsWidget

        page, layout = self._page()
        self._section(layout, "Встроенные расширения")
        for key, (name, description) in BUILTIN_EXTENSIONS.items():
            toggle = self._check(f"extension_{key}", name)
            toggle.setToolTip(description)
            layout.addRow(toggle)
            hint = QtWidgets.QLabel(description)
            hint.setWordWrap(True)
            hint.setObjectName("settingsHint")
            layout.addRow(hint)

        if self.main_window is not None and hasattr(self.main_window, "extension_manager"):
            self._section(layout, "Установленные расширения")
            manager = ExtensionsWidget(self.main_window.extension_manager, page)
            self.installed_extensions = manager
            manager.setMinimumHeight(260)
            layout.addRow(manager)
        return page

    def open_ai_page(self):
        self._select_page(self._compact_navigation.findText("ИИ-агент"))

    def open_extensions_page(self):
        for item in self._nav_items:
            if item.text() == "Расширения":
                self._select_page(item.data(QtCore.Qt.ItemDataRole.UserRole))
                break

    @designer_fragment
    def _system_page(self):
        """Updates from GitHub releases and Windows Explorer integration."""
        from core import shell_integration
        from core.app_version import current_version
        from services.updater import GITHUB_REPOS

        page = QtWidgets.QWidget()
        page.setObjectName("settingsSurface")
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        title = QtWidgets.QLabel('Обновления Kvelyra')
        title.setObjectName('settingsSectionTitle')
        layout.addWidget(title)
        version = QtWidgets.QLabel(
            f'Установленная версия: v{current_version()} · '
            + ' · '.join(f'github.com/{repo}' for repo in GITHUB_REPOS))
        version.setObjectName('settingsHint')
        layout.addWidget(version)
        layout.addWidget(self._check(
            'update_auto_check', 'Проверять обновления автоматически при запуске'))
        check_now = QtWidgets.QPushButton('Проверить обновления…')
        check_now.clicked.connect(
            lambda: self.main_window.action_check_updates() if self.main_window else None)
        layout.addWidget(check_now, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        updates_hint = QtWidgets.QLabel(
            'Обновления проверяются на GitHub в stand4r/CodeLane и stand4r/Kvelyra '
            '(берётся более новый релиз). '
            'Для установленной версии скачивается установщик, для запуска из '
            'исходников — git pull, после чего Kvelyra перезапускается.')
        updates_hint.setWordWrap(True)
        updates_hint.setObjectName('settingsHint')
        layout.addWidget(updates_hint)

        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        layout.addWidget(line)

        copy = shell_integration.ui_copy()
        self._shell_copy = copy
        explorer_title = QtWidgets.QLabel(copy['settings_title'])
        explorer_title.setObjectName('settingsSectionTitle')
        layout.addWidget(explorer_title)
        self._shell_box = QtWidgets.QCheckBox(copy['settings_checkbox'])
        self._shell_box.setChecked(shell_integration.is_registered())
        self._shell_box.toggled.connect(self._toggle_shell_integration)
        layout.addWidget(self._shell_box)
        self._shell_status = QtWidgets.QLabel(
            copy['status_on'] if shell_integration.is_registered() else copy['status_off'])
        self._shell_status.setObjectName('settingsHint')
        layout.addWidget(self._shell_status)
        explorer_hint = QtWidgets.QLabel(copy['settings_hint'])
        explorer_hint.setWordWrap(True)
        explorer_hint.setObjectName('settingsHint')
        layout.addWidget(explorer_hint)
        layout.addStretch()
        return page

    def _toggle_shell_integration(self, checked: bool):
        from core import shell_integration
        if checked:
            ok, errors = shell_integration.register()
            self._shell_status.setText(
                self._shell_copy['settings_added'] if ok
                else self._shell_copy['add_failed'] + ' ' + '; '.join(errors[:2]))
        else:
            ok, errors = shell_integration.unregister()
            self._shell_status.setText(
                self._shell_copy['removed'] if ok
                else self._shell_copy['remove_failed'] + ' ' + '; '.join(errors[:2]))
        if not ok:
            self._shell_box.blockSignals(True)
            self._shell_box.setChecked(not checked)
            self._shell_box.blockSignals(False)

    def _live_apply(self, *args):
        # Ordinary controls are edited locally and committed only by Apply/Save.
        # This prevents opening Settings and touching a control from causing a
        # cascade of unrelated persistence changes.
        return

    @designer_fragment
    def _ai_page(self):
        """AI assistant configuration (OpenAI-compatible chat completions API)."""
        page = QtWidgets.QWidget()
        page.setObjectName("settingsSurface")
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        from widgets.ProviderManager import ProviderManager

        enabled = QtWidgets.QCheckBox('Включить ИИ-агента')
        enabled.setChecked(bool(self._value('ai_enabled')))
        layout.addWidget(enabled)
        manager = ProviderManager(self.settings_manager.get_all_settings(), page)
        self.provider_manager = manager
        self.ai_status_label = manager.status
        self.controls.update(ai_enabled=enabled, ai_provider=manager.provider,
                             ai_api_key=manager.key_edit, ai_model=manager.model,
                             ai_provider_keys=manager.draft.keys, ai_base_url=manager.url)
        layout.addWidget(manager)
        if self.settings_manager.storage_error:
            manager.status.setText(self.settings_manager.storage_error)
        form = QtWidgets.QFormLayout()
        form.setSpacing(8)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        self._section(form, "Сеть и параметры модели")
        tls_verify = QtWidgets.QCheckBox('Проверять TLS-сертификат (рекомендуется)')
        stored_verify = self._value('ai_tls_verify')
        tls_verify.setChecked(stored_verify not in (False, 'False', 'false', 0, '0'))
        tls_verify.setToolTip(
            'Снимайте только в крайнем случае: без проверки сертификата трафик можно '
            'перехватить и прочитать. Для прокси/антивируса лучше указать его корневой '
            'сертификат в поле ниже.')
        self.controls['ai_tls_verify'] = tls_verify
        form.addRow('', tls_verify)

        ca_bundle = QtWidgets.QLineEdit(str(self._value('ai_tls_ca_bundle') or ''))
        ca_bundle.setPlaceholderText('Необязательно: PEM- или DER-файл корневого сертификата')
        ca_bundle.setToolTip(
            'Корневой сертификат, которому нужно доверять дополнительно к системному '
            'хранилищу и набору Mozilla. Помогает при ошибке «unable to get local issuer '
            'certificate» и при перехвате HTTPS корпоративным прокси.')
        self.controls['ai_tls_ca_bundle'] = ca_bundle
        ca_row = QtWidgets.QWidget()
        ca_row.setObjectName("settingsSurface")
        ca_lay = QtWidgets.QHBoxLayout(ca_row)
        ca_lay.setContentsMargins(0, 0, 0, 0)
        browse_ca = QtWidgets.QPushButton('Обзор…')
        browse_ca.setToolTip('Выбрать файл сертификата CA (PEM или DER)')

        def _pick_ca_bundle():
            path, _selected = QtWidgets.QFileDialog.getOpenFileName(
                self, 'Выбрать корневой сертификат', ca_bundle.text().strip(),
                'Сертификаты (*.pem *.crt *.cer *.der);;Все файлы (*)')
            if path:
                ca_bundle.setText(path)

        browse_ca.clicked.connect(_pick_ca_bundle)
        ca_lay.addWidget(ca_bundle, 1)
        ca_lay.addWidget(browse_ca)
        form.addRow('Сертификат CA', ca_row)

        ca_hint = QtWidgets.QLabel(
            'Kvelyra доверяет системному хранилищу и полному набору корневых '
            'сертификатов Mozilla (certifi). Если сеть перехватывает HTTPS, укажите '
            'корневой сертификат прокси или антивируса в этом поле.')
        ca_hint.setWordWrap(True)
        ca_hint.setObjectName('settingsHint')
        form.addRow('', ca_hint)

        def _sync_tls_fields():
            ca_bundle.setEnabled(tls_verify.isChecked())
            browse_ca.setEnabled(tls_verify.isChecked())

        tls_verify.toggled.connect(lambda _checked: _sync_tls_fields())
        _sync_tls_fields()

        manager.tls_options = lambda: {"ai_tls_verify": tls_verify.isChecked(),
                                       "ai_tls_ca_bundle": ca_bundle.text().strip()}
        tls_verify.toggled.connect(manager._invalidate)
        ca_bundle.textChanged.connect(manager._invalidate)

        temp = QtWidgets.QDoubleSpinBox()
        temp.setRange(0.0, 2.0)
        temp.setSingleStep(0.1)
        temp.setDecimals(1)
        temp.setValue(max(0.0, min(2.0, float(self._value('ai_temperature')) / 10.0)))
        self.controls['_ai_temperature_float'] = temp
        self._section(form, 'Настройка ответов')
        form.addRow('Температура', temp)

        tokens = QtWidgets.QSpinBox()
        tokens.setRange(0, 393216)
        tokens.setSingleStep(1024)
        tokens.setSuffix(' токенов')
        tokens.setSpecialValueText('по умолчанию')
        tokens.setToolTip('По умолчанию применяется лимит провайдера. '
                          'Значение выше 8192 задаёт пользовательский предел вывода.')
        stored_tokens = int(self._value('ai_max_tokens') or 0)
        # Values at or below the old 8192 default were a limit, not a user choice.
        tokens.setValue(0 if stored_tokens <= 8192 else stored_tokens)
        self.controls['ai_max_tokens'] = tokens
        form.addRow('Лимит токенов ответа', tokens)

        reasoning = QtWidgets.QComboBox()
        for key in REASONING_EFFORTS:
            reasoning.addItem(f"{REASONING_LABELS[key]} — {REASONING_HINTS[key]}", key)
        idx = reasoning.findData(str(self._value('ai_reasoning_effort') or 'auto'))
        reasoning.setCurrentIndex(max(0, idx))
        reasoning.setToolTip('Сколько «думать» перед ответом. Для моделей, которые не '
                             'поддерживают параметр, Kvelyra один раз повторит запрос без него.')
        self.controls['ai_reasoning_effort'] = reasoning
        form.addRow('Уровень размышлений', reasoning)

        prompt = QtWidgets.QLineEdit(str(self._value('ai_system_prompt')))
        prompt.setPlaceholderText('Дополнительные инструкции для агента (необязательно)')
        self.controls['ai_system_prompt'] = prompt
        form.addRow('Системная подсказка', prompt)

        # Context scope: project / open files / file / none.
        scope = QtWidgets.QComboBox()
        for key, label in (("none", "Без контекста (независимый запрос)"),
                           ("file", "Текущий файл"),
                           ("open_files", "Открытые файлы (включая несохранённые правки)"),
                           ("project", "Проект целиком")):
            scope.addItem(label, key)
        idx = scope.findData(str(self._value('ai_context_scope')))
        scope.setCurrentIndex(max(0, idx))
        self.controls['ai_context_scope'] = scope
        self._section(form, 'Контекст и поведение')
        form.addRow('Контекст запроса', scope)

        show_reasoning = QtWidgets.QCheckBox('Показывать, сколько модель размышляет')
        show_reasoning.setChecked(bool(self._value('ai_show_reasoning')))
        show_reasoning.setToolTip(
            'Счётчик размышлений виден только во время ответа и удаляется после него')
        self.controls['ai_show_reasoning'] = show_reasoning
        form.addRow('', show_reasoning)

        # Agent behaviour: full answers vs. Socratic tutoring.
        mode = QtWidgets.QComboBox()
        for key, label in (("solve", "Решение — агент даёт готовые ответы"),
                           ("teach", "Наставник — ведёт вопросами и не решает")):
            mode.addItem(label, key)
        idx = mode.findData(str(self._value('ai_mode') or 'solve'))
        mode.setCurrentIndex(max(0, idx))
        mode.setToolTip('В режиме «Наставник» агент не выдаёт готовый код, '
                        'а задаёт наводящие вопросы')
        self.controls['ai_mode'] = mode
        form.addRow('Режим агента', mode)

        strictness = QtWidgets.QComboBox()
        for key, label, hint in (
                ("soft", "Мягкий — примеры до 5 строк", TEACH_STRICTNESS_HINTS['soft']),
                ("normal", "Обычный — примеры до 3 строк", TEACH_STRICTNESS_HINTS['normal']),
                ("strict", "Строгий — код запрещён", TEACH_STRICTNESS_HINTS['strict'])):
            strictness.addItem(label, key)
        idx = strictness.findData(str(self._value('ai_teach_strictness') or 'normal'))
        strictness.setCurrentIndex(max(0, idx))
        strictness.setToolTip('Насколько строго наставник скрывает готовый код. '
                              'Действует только в режиме «Наставник».')
        self.controls['ai_teach_strictness'] = strictness
        form.addRow('Строгость наставника', strictness)

        def _sync_strictness_state():
            strictness.setEnabled(mode.currentData() == 'teach')

        mode.currentIndexChanged.connect(lambda _idx: _sync_strictness_state())
        _sync_strictness_state()

        layout.addLayout(form)

        profiles_box = QtWidgets.QGroupBox("Пользовательские профили агента")
        profiles_layout = QtWidgets.QVBoxLayout(profiles_box)
        profile_list = QtWidgets.QListWidget()
        profile_list.setMinimumHeight(96)
        profiles = self.settings_manager.get_setting("ai_profiles", [])
        self._ai_profiles = [item for item in profiles if isinstance(item, dict)] if isinstance(profiles, list) else []
        active_profile = QtWidgets.QComboBox()
        self.controls["ai_active_profile"] = active_profile

        def profile_notice():
            manager.profile_hint.setText(f"Активен профиль «{active_profile.currentText()}». "
                                         "При изменении полей чат вернётся к основному подключению.")
            manager.profile_hint.setVisible(bool(active_profile.currentData()))

        def refresh_profiles(selected_id=None):
            if selected_id is None:
                selected_id = (active_profile.currentData() if active_profile.count() else self._value("ai_active_profile")) or ""
            profile_list.clear()
            active_profile.blockSignals(True)
            active_profile.clear()
            active_profile.addItem("Основное подключение", "")
            for item in self._ai_profiles:
                name = str(item.get("name") or "Профиль")
                model_id = str(item.get("model") or "")
                active_profile.addItem(name, str(item.get("id") or ""))
                row = QtWidgets.QListWidgetItem(f"{name}  ·  {model_id}")
                row.setData(QtCore.Qt.ItemDataRole.UserRole, str(item.get("id") or ""))
                profile_list.addItem(row)
            index = active_profile.findData(selected_id)
            active_profile.setCurrentIndex(index if index >= 0 else 0)
            active_profile.blockSignals(False)
            profile_notice()

        self._ai_profiles_list = profile_list
        profiles_layout.addWidget(profile_list)
        profiles_layout.addWidget(QtWidgets.QLabel("Профиль, который использует ИИ-агент"))
        profiles_layout.addWidget(active_profile)
        profile_buttons = QtWidgets.QHBoxLayout()
        add_profile = QtWidgets.QPushButton("Добавить")
        self.add_profile_button = add_profile
        edit_profile = QtWidgets.QPushButton("Изменить")
        remove_profile = QtWidgets.QPushButton("Удалить")
        profile_buttons.addWidget(add_profile)
        profile_buttons.addWidget(edit_profile)
        profile_buttons.addWidget(remove_profile)
        profile_buttons.addStretch(1)
        profiles_layout.addLayout(profile_buttons)

        def selected_profile():
            item = profile_list.currentItem()
            key = item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None
            return next((p for p in self._ai_profiles if str(p.get("id")) == str(key)), None)

        def add_or_edit(profile=None):
            result = self._edit_ai_profile(profile)
            if result is None:
                return
            entries = [p for p in self._ai_profiles if p.get("id") != result["id"]]
            if len(entries) >= 40:
                QtWidgets.QMessageBox.information(self, "Профили ИИ", "Доступно до 40 профилей.")
                return
            self._ai_profiles = [*entries, result]
            refresh_profiles(result["id"])

        add_profile.clicked.connect(lambda: add_or_edit())
        edit_profile.clicked.connect(lambda: add_or_edit(selected_profile()) if selected_profile() else None)
        remove_profile.clicked.connect(lambda: self._remove_ai_profile(selected_profile(), refresh_profiles)
                                       if selected_profile() else None)
        profile_list.itemDoubleClicked.connect(lambda _item: add_or_edit(selected_profile()))
        manager.profiles = lambda: self._ai_profiles
        manager.connectionEdited.connect(lambda: active_profile.setCurrentIndex(0))
        active_profile.currentIndexChanged.connect(profile_notice)
        refresh_profiles()
        layout.addWidget(profiles_box)

        tools_box = QtWidgets.QGroupBox('Разрешения и инструменты')
        tools_layout = QtWidgets.QVBoxLayout(tools_box)
        tools_layout.setSpacing(6)
        from services.agent_tools import ACCESS_MODES, normalize_access_mode
        access = QtWidgets.QComboBox()
        for key, label in ACCESS_MODES.items():
            access.addItem(label, key)
        access.setCurrentIndex(access.findData(normalize_access_mode(self._value('ai_access_mode'))))
        access.setToolTip(
            'Только чтение: просмотр и поиск в проекте. Только запись: создание файлов проекта с подтверждением. '
            + ('Полный доступ: файлы всего компьютера, CMD, PowerShell и приложения без подтверждений Kvelyra. '
               'Повышение прав всё ещё требует согласия Windows UAC. Применяется со следующего запроса.'
               if os.name == 'nt' else
               'Полный доступ: файлы всего компьютера, bash и приложения без подтверждений Kvelyra. '
               'Применяется со следующего запроса.'))
        self.controls['ai_access_mode'] = access
        tools_layout.addWidget(QtWidgets.QLabel('Разрешения агента'))
        tools_layout.addWidget(access)
        allow_edits = QtWidgets.QCheckBox('Разрешить агенту изменять файлы')
        allow_edits.setChecked(bool(self._value('ai_allow_file_edits')))
        allow_edits.setToolTip('В полном режиме доступны файлы всего компьютера без отдельных подтверждений Kvelyra')
        self.controls['ai_allow_file_edits'] = allow_edits
        tools_layout.addWidget(allow_edits)
        allow_cmds = QtWidgets.QCheckBox('Разрешить команды в терминале и запуск приложений')
        allow_cmds.setChecked(bool(self._value('ai_allow_commands')))
        allow_cmds.setToolTip('В полном режиме команды CMD и PowerShell выполняются без отдельных подтверждений Kvelyra')
        self.controls['ai_allow_commands'] = allow_cmds
        tools_layout.addWidget(allow_cmds)
        layout.addWidget(tools_box)

        # MCP servers
        mcp_box = QtWidgets.QGroupBox('MCP-серверы (Model Context Protocol)')
        mcp_layout = QtWidgets.QVBoxLayout(mcp_box)
        mcp_layout.setSpacing(6)
        mcp_enabled = QtWidgets.QCheckBox('Использовать MCP-инструменты в чате')
        mcp_enabled.setChecked(bool(self._value('ai_mcp_enabled')))
        self.controls['ai_mcp_enabled'] = mcp_enabled
        mcp_layout.addWidget(mcp_enabled)
        builtin = QtWidgets.QLabel(
            'Уже встроены: web читает текст страницы по адресу http или https, '
            'memory хранит заметки проекта между запросами. '
            'Поле ниже — дополнительные серверы. Им передаётся папка открытого проекта, '
            'а их шаблоны агент читает сам.'
        )
        builtin.setWordWrap(True)
        builtin.setObjectName('settingsHint')
        mcp_layout.addWidget(builtin)

        self.mcp_edit = QtWidgets.QPlainTextEdit()
        self.mcp_edit.setPlaceholderText(MCP_EXAMPLE)
        self.mcp_edit.setPlainText(str(self._value('ai_mcp_servers') or ''))
        self.mcp_edit.setFixedHeight(110)
        self.controls['ai_mcp_servers'] = self.mcp_edit
        mcp_layout.addWidget(self.mcp_edit)

        mcp_row = QtWidgets.QHBoxLayout()
        mcp_test = QtWidgets.QPushButton('Проверить MCP')
        self._mcp_test_button = mcp_test
        mcp_test.clicked.connect(self._test_mcp)
        mcp_example_btn = QtWidgets.QPushButton('Вставить пример')
        mcp_example_btn.clicked.connect(lambda: self.mcp_edit.setPlainText(MCP_EXAMPLE))
        mcp_row.addWidget(mcp_test)
        mcp_row.addWidget(mcp_example_btn)
        mcp_row.addStretch()
        mcp_layout.addLayout(mcp_row)
        self.mcp_status_label = QtWidgets.QLabel('')
        self.mcp_status_label.setWordWrap(True)
        self.mcp_status_label.setObjectName('settingsHint')
        mcp_layout.addWidget(self.mcp_status_label)
        layout.addWidget(mcp_box)

        open_agent = QtWidgets.QPushButton('Сохранить и открыть агента')
        open_agent.clicked.connect(self._open_ai_agent)
        layout.addWidget(open_agent, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        layout.addStretch()
        return page

    def _test_mcp(self):
        """Connect to configured MCP servers on the shared Python pool."""
        from services.mcp_client import parse_servers
        if self._mcp_test_worker is not None:
            return
        try:
            servers = parse_servers(self.mcp_edit.toPlainText())
        except Exception as exc:  # noqa: BLE001
            self.mcp_status_label.setText(f'✗ {exc}')
            return
        if not servers:
            self.mcp_status_label.setText('Список MCP-серверов пуст.')
            return
        self._mcp_test_button.setEnabled(False)
        bridge = _MCPProgressBridge(self)
        bridge.progress.connect(self.mcp_status_label.setText)
        job = run_async(
            lambda: check_mcp_servers(servers, bridge.progress.emit),
            parent=self,
            on_done=self._mcp_test_done,
            on_error=self._mcp_test_failed)
        self._mcp_test_worker = job

    def _mcp_test_done(self, lines):
        try:
            self._show_mcp_test_results(lines)
        finally:
            self._mcp_test_finished()

    def _mcp_test_failed(self, message):
        try:
            self.mcp_status_label.setText(f'✗ {message}')
        finally:
            self._mcp_test_finished()

    def _show_mcp_test_results(self, lines):
        self.mcp_status_label.setText('\n'.join(lines) or 'Нет активных MCP-серверов.')

    def _mcp_test_finished(self):
        self._mcp_test_worker = None
        self._mcp_test_button.setEnabled(True)

    def _edit_ai_profile(self, profile=None):
        return self.provider_manager.edit_profile(profile)

    def _remove_ai_profile(self, profile, refresh):
        if profile is None:
            return
        profile_id = str(profile.get("id") or "")
        self._ai_profiles = [item for item in self._ai_profiles
                             if str(item.get("id") or "") != profile_id]
        active = self.controls.get("ai_active_profile")
        if active is not None and str(active.currentData() or "") == profile_id:
            refresh("")
        else:
            refresh()

    def _collect_ai_settings(self):
        """Read the AI controls into a plain dict (without touching the store)."""
        def text(key, default=''):
            w = self.controls.get(key)
            if isinstance(w, QtWidgets.QLineEdit):
                return w.text().strip()
            if isinstance(w, QtWidgets.QComboBox):
                return w.currentText().strip() or default
            return default

        temp_widget = self.controls.get('_ai_temperature_float')
        try:
            temperature = int(round(temp_widget.value() * 10)) if temp_widget else 3
        except Exception:
            temperature = 3
        return {
            **self.provider_manager.values(),
            'ai_enabled': bool(self.controls['ai_enabled'].isChecked()),
            'ai_context_scope': self.controls['ai_context_scope'].currentData(),
            'ai_allow_file_edits': self.controls['ai_allow_file_edits'].isChecked(),
            'ai_allow_commands': self.controls['ai_allow_commands'].isChecked(),
            'ai_mcp_enabled': self.controls['ai_mcp_enabled'].isChecked(),
            'ai_mcp_servers': self.mcp_edit.toPlainText(),
            'ai_tls_verify': bool(self.controls['ai_tls_verify'].isChecked()),
            'ai_tls_ca_bundle': text('ai_tls_ca_bundle'),
            'ai_show_reasoning': bool(self.controls['ai_show_reasoning'].isChecked()),
            'ai_mode': self.controls['ai_mode'].currentData() or 'solve',
            'ai_access_mode': self.controls['ai_access_mode'].currentData(),
            'ai_teach_strictness': (self.controls['ai_teach_strictness'].currentData()
                                    or 'normal'),
            'ai_temperature': temperature,
            'ai_max_tokens': int(self.controls['ai_max_tokens'].value()),
            'ai_profiles': list(getattr(self, '_ai_profiles', [])),
            'ai_active_profile': str(self.controls['ai_active_profile'].currentData() or ''),
            'ai_reasoning_effort': str(self.controls['ai_reasoning_effort'].currentData()
                                       or 'auto'),
            'ai_system_prompt': text('ai_system_prompt'),
        }

    def _persist_ai_settings(self) -> dict:
        values = self._collect_ai_settings()
        self.settings_manager.settings.update(values)
        return values

    def _test_ai_connection(self):
        self.provider_manager.request("test")

    def _valid_ai_settings(self):
        if 'ai_enabled' not in self.controls:
            return True
        manager = self.provider_manager
        error = manager.problem() if manager.dirty and self.controls['ai_enabled'].isChecked() else ""
        if error:
            manager.status.setText(error)
            self._apply_status.setText(error)
            return False
        return True

    def _open_ai_agent(self):
        if not self._valid_ai_settings():
            return
        previous = self.settings_manager.settings.copy()
        self._persist_ai_settings()
        if not self.settings_manager.save_settings():
            self.settings_manager.settings = previous
            self._apply_status.setText(self.settings_manager.storage_error or "Не удалось сохранить настройки")
            return
        window = self.main_window
        panel = getattr(window, "ai_panel", None) if window is not None else None
        if panel is not None:
            panel._refresh_menus()
            panel.refresh_status()
        if window is not None and hasattr(window, 'show_ai_agent'):
            if isinstance(self.window(), SettingsDialog):
                self.window().accept()
            window.show_ai_agent()

    def apply_settings(self, save_file=True):
        if not self._valid_ai_settings():
            return
        previous = self.settings_manager.settings.copy()
        record_action("settings_apply_requested")
        toolchains = dict(self.settings_manager.get_setting('toolchains', {}) or {})
        theme = self.controls.get('theme')
        if theme is not None and theme.currentData() != self.settings_manager.get_setting('theme'):
            self.settings_manager.settings.update(THEMES.get(theme.currentData(), {}))
        for key, widget in self.controls.items():
            if key.startswith('_ai_temperature'):
                continue
            if key.startswith('ai_'):
                continue
            if key.startswith('toolchain_'):
                ext = key.split('_', 1)[1]
                current = dict(toolchains.get(ext, {}))
                current['command'] = widget.text().strip()
                toolchains[ext] = current
                continue
            if isinstance(widget, QtWidgets.QCheckBox):
                value = widget.isChecked()
            elif isinstance(widget, QtWidgets.QSpinBox):
                value = widget.value()
            elif isinstance(widget, QtWidgets.QSlider):
                value = int(widget.value())
            elif isinstance(widget, QtWidgets.QComboBox):
                value = widget.currentData() if widget.currentData() is not None else widget.currentText()
            else:
                value = widget.text()
            self.settings_manager.settings[key] = value
        if 'ai_enabled' in self.controls:
            self._persist_ai_settings()
        self.settings_manager.settings['toolchains'] = toolchains

        sm = self.settings_manager
        sm.settings['main_color'] = sm.get_setting('accent_color', DEFAULTS['accent_color'])
        sm.settings['text_color'] = sm.get_setting('text_primary', DEFAULTS['text_primary'])
        sm.settings['first_color'] = sm.get_setting('app_background', DEFAULTS['app_background'])
        sm.settings['second_color'] = sm.get_setting('editor_background', DEFAULTS['editor_background'])
        sm.settings['tab_color'] = sm.get_setting('accent_color', DEFAULTS['accent_color'])
        sm.settings['fontsize'] = str(sm.get_setting('editor_font_size', 13))
        sm.settings['font_size_tab'] = str(sm.get_setting('ui_font_size', 13))
        legacy = dict(sm.get_setting('settings', {}))
        legacy.update({'main_color': sm.get_setting('accent_color', DEFAULTS['accent_color']),
                       'text_color': sm.get_setting('text_primary', DEFAULTS['text_primary']),
                       'first_color': sm.get_setting('app_background', DEFAULTS['app_background']),
                       'second_color': sm.get_setting('editor_background', DEFAULTS['editor_background']),
                       'tab_color': sm.get_setting('accent_color', DEFAULTS['accent_color']),
                       'fontsize': str(sm.get_setting('editor_font_size', 13)),
                       'font_size_tab': str(sm.get_setting('ui_font_size', 13))})
        sm.settings['settings'] = legacy
        if save_file and not sm.save_settings():
            sm.settings = previous
            self._apply_status.setText(sm.storage_error or "Не удалось сохранить настройки")
            return
        self._apply_status.setText("Настройки применены" if not save_file else "Настройки сохранены")

        if self.main_window:
            if hasattr(self.main_window, 'app_manager'):
                self.main_window.app_manager.settings = sm.get_all_settings()
            panel = getattr(self.main_window, 'ai_panel', None)
            if panel is not None:
                panel._refresh_menus()
                panel.refresh_status()
        if self.main_window and hasattr(self.main_window, 'app_manager'):
            if hasattr(self.main_window, 'auto_save_timer') and self.main_window.auto_save_timer:
                interval = int(sm.get_setting('auto_save_interval', 30)) * 1000
                self.main_window.auto_save_timer.start(interval) if interval else self.main_window.auto_save_timer.stop()
            if hasattr(self.main_window, 'apply_application_theme'):
                self.main_window.apply_application_theme()
            elif hasattr(self.main_window, 'apply_interface_settings'):
                self.main_window.apply_interface_settings()
            self.main_window.status_bar.showMessage('Настройки применены')
        if save_file and isinstance(self.window(), SettingsDialog):
            self.window().accept()

    def save_settings(self):
        self.apply_settings()


class ThemeSample(QtWidgets.QAbstractButton):
    """Miniature syntax sample with keyboard and screen reader support."""

    def __init__(self, key):
        super().__init__()
        self.key = key
        self.setText(THEME_NAMES[key])
        self.setAccessibleName(self.text())
        self.setCheckable(True)
        self.setMinimumHeight(90)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    def nextCheckState(self):
        self.setChecked(True)

    def paintEvent(self, event):
        from design.colors import workbench_accent
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        palette = THEMES[self.key]
        accent = QtGui.QColor(workbench_accent())
        selected = self.isChecked() or self.hasFocus()
        painter.setPen(QtGui.QPen(accent if selected else QtGui.QColor("#76716B"), 2 if selected else 1))
        painter.setBrush(QtGui.QColor(palette["editor_background"]))
        painter.drawRoundedRect(2, 2, self.width()-4, self.height()-30, 6, 6)
        for j, (x, length, shade) in enumerate(((.1,.32,"#D38161"),(.18,.49,"#A989C1"),
                                              (.18,.25,"#6790B3"),(.24,.40,"#7DA670"))):
            painter.setPen(QtGui.QPen(QtGui.QColor(shade), 4, cap=QtCore.Qt.PenCapStyle.RoundCap))
            painter.drawLine(int(x*self.width()), 15+j*11, int((x+length)*self.width()), 15+j*11)
        if self.isChecked():
            painter.setPen(accent)
            painter.drawText(self.width()-24, 20, "✓")
        painter.setPen(self.palette().windowText().color())
        painter.drawText(0, self.height()-25, self.width(), 24, QtCore.Qt.AlignmentFlag.AlignCenter, self.text())


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, window):
        super().__init__(window, QtCore.Qt.WindowType.Dialog | QtCore.Qt.WindowType.FramelessWindowHint)
        self.setObjectName("focusSettingsDialog")
        self.setWindowTitle("Настройки")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setSizeGripEnabled(True)
        self.settings = SettingsWidget(window.app_manager.settings, str(window.app_manager.base_path), window)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.addWidget(self.settings)
        for b in (self.settings.close_button, self.settings.cancel_button):
            b.show()
            b.clicked.connect(self.reject)
        self.resize(min(1020, max(670, round(window.width() * .72))),
                    min(770, max(460, round(window.height() * .76))))
        self.resize(self.size().boundedTo(window.screen().availableGeometry().size()))
        self.move(window.geometry().center() - self.rect().center())
        for button in self.findChildren(QtWidgets.QPushButton):
            button.setAutoDefault(False)

    def mousePressEvent(self, event):
        if (event.button() == QtCore.Qt.MouseButton.LeftButton
                and event.position().y() < self.settings.close_button.mapTo(self, QtCore.QPoint()).y()
                + self.settings.close_button.height() and self.windowHandle().startSystemMove()):
            event.accept()
            return
        super().mousePressEvent(event)

    def done(self, result):
        if self.settings._mcp_test_worker is not None:
            self.settings._apply_status.setText("Дождитесь завершения проверки MCP")
            return
        if hasattr(self.settings, "provider_manager"):
            self.settings.provider_manager.release_unused(self.settings.settings_manager)
        super().done(result)
