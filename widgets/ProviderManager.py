"""Reusable connection editor for the model menu and the AI settings page."""
from __future__ import annotations

from uuid import uuid4

from PyQt6 import QtCore as C, QtGui as G, QtWidgets as W

from services.ai_connections import Connections, clean_key, endpoint, is_local, service_config, url_problem
from services.ai_service import AIService
from services.background import run_async


def _button(text, slot=None):
    button = W.QPushButton(text)
    button.setAutoDefault(False)
    if slot:
        button.clicked.connect(slot)
    return button


def _secret(text=""):
    edit = W.QLineEdit(text)
    edit.setEchoMode(W.QLineEdit.EchoMode.Password)
    edit.setPlaceholderText("Вставьте API-ключ")
    return edit


def _combo():
    combo = W.QComboBox()
    combo.setMinimumContentsLength(8)
    combo.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
    combo.setMaxVisibleItems(13)
    return combo


def _row(*items):
    row = W.QHBoxLayout()
    row.setSpacing(7)
    for item in items:
        if item is None:
            row.addStretch()
        else:
            row.addWidget(item)
    return row


def _label(text, name="providerHint"):
    label = W.QLabel(text)
    label.setTextFormat(C.Qt.TextFormat.PlainText)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


class _Editor(W.QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(490, 200)
        self.form = W.QFormLayout(self)
        self.form.setContentsMargins(20, 18, 20, 18)
        self.form.setSpacing(12)
        self.form.setFieldGrowthPolicy(W.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

    def submit(self, validate, caption="Сохранить"):
        error = _label("")
        error.hide()
        self.form.addRow(error)
        cancel = _button("Отмена", self.reject)
        accept = self.accept_button = _button(caption)
        accept.setObjectName("providerPrimary")
        accept.setDefault(True)

        def check():
            message = validate()
            if message:
                error.setText(message)
                error.show()
            else:
                self.accept()

        accept.clicked.connect(check)
        self.form.addRow(_row(None, cancel, accept))
        accepted = self.exec() == W.QDialog.DialogCode.Accepted
        self.deleteLater()
        return accepted


class ProviderManager(W.QFrame):
    connectionEdited = C.pyqtSignal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setObjectName("providerCard")
        self.draft = Connections(settings)
        self.profiles = lambda: settings.get("ai_profiles") or []
        self.tls_options = lambda: {k: settings[k] for k in ("ai_tls_verify", "ai_tls_ca_bundle")
                                    if k in settings}
        self._generation = 0
        self.dirty = False
        self._catalogs = {}
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        self.badge = _label("", "providerBadge")
        layout.addLayout(_row(_label("Подключение", "providerTitle"), None, self.badge))
        self.profile_hint = _label("")
        self.profile_hint.hide()
        layout.addWidget(self.profile_hint)
        self.provider = _combo()
        self.add_btn = _button("+ Провайдер", self.add_provider)
        self.add_local = _button("+ GGUF", self.add_llama)
        self.add_local.setToolTip("Локальная модель llama.cpp с диска или Hugging Face")
        self.add_local.setAccessibleName("Добавить локальную модель llama.cpp")
        self.manage = _button("•••")
        self.manage.setAccessibleName("Действия с провайдером")
        menu = W.QMenu(self.manage)
        self.edit_action = menu.addAction("Изменить провайдера…", self.edit_provider)
        self.delete_action = menu.addAction("Удалить провайдера…", self.delete_provider)
        self.manage.setMenu(menu)
        layout.addLayout(_row(self.provider, self.add_btn, self.add_local, self.manage))
        self.url = W.QLineEdit()
        self.url.setReadOnly(True)
        self.url.setObjectName("providerUrl")
        self.url.setToolTip("Базовый URL можно изменить в меню провайдера")
        layout.addWidget(self.url)
        layout.addSpacing(3)
        self.key_box = W.QWidget()
        self.key_box.setObjectName("providerCredentials")
        keys = W.QVBoxLayout(self.key_box)
        keys.setContentsMargins(0, 0, 0, 0)
        keys.setSpacing(8)
        layout.addWidget(self.key_box)
        self.obtain = _button("Получить ключ ↗", self.open_key_page)
        self.obtain.setObjectName("providerLink")
        keys.addLayout(_row(_label("API-ключ", "providerField"), None, self.obtain))
        self.account = _combo()
        self.add_account = _button("+ Ключ", self.add_key)
        self.rename = _button("Переименовать", self.rename_key)
        self.remove = _button("Удалить", self.delete_key)
        keys.addLayout(_row(self.account, self.add_account, self.rename, self.remove))
        self.key_edit = _secret()
        self.key_edit.setAccessibleName("API-ключ")
        self.key_edit.setToolTip("Для замены вставьте новый ключ. Для второго ключа нажмите «+ Ключ».")
        self.account.setAccessibleName("Активный ключ")
        self.provider.setAccessibleName("Провайдер")
        self.reveal = _button("Показать")
        self.reveal.setCheckable(True)
        self.reveal.toggled.connect(self._reveal)
        keys.addLayout(_row(self.key_edit, self.reveal))
        self.key_hint = _label("")
        keys.addWidget(self.key_hint)
        self.local_info = _label("")
        layout.addWidget(self.local_info)
        layout.addSpacing(4)
        layout.addWidget(_label("Модель", "providerField"))
        self.model = _combo()
        self.model.setEditable(True)
        self.model.setAccessibleName("ID модели")
        self.model.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
        self.model.lineEdit().setPlaceholderText("Выберите или введите ID модели")
        self.model.completer().setFilterMode(C.Qt.MatchFlag.MatchContains)
        self.load = _button("Загрузить список", lambda: self.request("models"))
        self.load.setToolTip("Запросить доступные модели у выбранного провайдера")
        layout.addLayout(_row(self.model, self.load))
        self.status = _label("")
        self.status.setTextInteractionFlags(C.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.test = _button("Проверить API", lambda: self.request("test"))
        self.test.setToolTip("Отправить короткий запрос модели. Провайдер может списать токены.")
        self.test.setObjectName("providerPrimary")
        self.balance = _button("Баланс", lambda: self.request("balance"))
        self.unload = _button("Выгрузить из памяти", self._unload)
        layout.addLayout(_row(self.test, self.balance, self.unload, None))
        self.provider.currentIndexChanged.connect(self._switch)
        self.account.currentIndexChanged.connect(self._select_key)
        self.key_edit.textChanged.connect(self._edited)
        self.model.currentTextChanged.connect(self._edited)
        self._populate()

    @property
    def group(self):
        return self.draft.active.credential_key

    def _populate(self):
        with C.QSignalBlocker(self.provider):
            self.provider.clear()
            specs = sorted(self.draft.available(), key=lambda s: not (
                s.local or self.draft.keys.get(s.credential_key)))
            for spec in specs:
                self.provider.addItem(spec.label, spec.key)
                idx = self.provider.count() - 1
                self.provider.setItemData(idx, spec.base_url, C.Qt.ItemDataRole.ToolTipRole)
                self.provider.setItemData(idx, spec.credential_key, C.Qt.ItemDataRole.UserRole + 1)
                self.provider.setItemData(idx, spec.label, C.Qt.ItemDataRole.UserRole + 2)
                self._provider_label(idx, bool(self.draft.keys.get(spec.credential_key)))
            self.provider.setCurrentIndex(self.provider.findData(self.draft.active.key))
        self._load()

    def _load(self):
        spec = self.draft.active
        local = spec.llama is not None
        self.key_box.setVisible(not local)
        self.local_info.setVisible(local)
        self.url.setVisible(not local)
        self.load.setVisible(not local)
        self.unload.setVisible(local)
        self.model.lineEdit().setReadOnly(local)
        self.test.setText("Запустить и проверить" if local else "Проверить API")
        self.test.setToolTip("Запустить llama.cpp и проверить ответ без обращения к облаку" if local
                             else "Отправить короткий запрос модели. Провайдер может списать токены.")
        self.url.setText(self.draft.url(spec))
        self.url.setCursorPosition(0)
        self.url.setPlaceholderText("Укажите адрес через меню провайдера")
        self.badge.setText({"openai": "OpenAI API", "anthropic": "Anthropic API",
                            "cursor": "Cursor API"}.get(spec.kind, spec.kind))
        self.delete_action.setVisible(spec.key.startswith("custom:"))
        self.edit_action.setText("Изменить провайдера…" if spec.key.startswith("custom:")
                                 else "Изменить адрес API…")
        if local:
            from pathlib import Path
            config = spec.llama
            self.badge.setText("llama.cpp · офлайн")
            self.edit_action.setText("Настроить локальную модель…")
            path = Path(config.get("file", ""))
            self.local_info.setText(f"{path.name}  ·  контекст {config.get('context', 16384)}")
            self.local_info.setToolTip(str(path))
        self.obtain.setVisible(bool(spec.key_url))
        self.balance.setVisible(self.group == "tokenator")
        self._models(self.draft.model(spec))
        self._load_key()
        self._invalidate()
        if not self.url.text():
            self.status.setText("Задайте базовый URL через меню ••• или нажмите «+ Провайдер».")

    def _models(self, selected):
        spec = self.draft.active
        models = self._catalogs.get(spec.key, [m.id for m in spec.models])
        with C.QSignalBlocker(self.model):
            self.model.clear()
            self.model.addItems(models)
            if selected and selected not in models:
                self.model.insertItem(0, selected)
            self.model.setCurrentText(selected or (models[0] if models else ""))

    def _load_key(self):
        group = self.group
        self.reveal.setChecked(False)
        with C.QSignalBlocker(self.account), C.QSignalBlocker(self.key_edit):
            self.account.clear()
            self.account.addItem(self.draft.name(group))
            for entry in self.draft.extra.get(group, []):
                self.account.addItem(entry["name"])
            self.key_edit.setText(self.draft.keys.get(group, ""))
        self._key_state()

    def _provider_label(self, index, has_key):
        label = self.provider.itemData(index, C.Qt.ItemDataRole.UserRole + 2)
        group = self.provider.itemData(index, C.Qt.ItemDataRole.UserRole + 1)
        count = int(has_key) + len(self.draft.extra.get(group, []))
        suffix = ""
        if count:
            last = count % 10 if not 11 <= count % 100 <= 14 else 0
            unit = "ключ" if last == 1 else "ключа" if 2 <= last <= 4 else "ключей"
            suffix = f"  ·  {count} {unit}"
        self.provider.setItemText(index, label + suffix)

    def _key_state(self):
        has_key = bool(clean_key(self.key_edit.text()))
        state = (self.group, has_key, self.account.count())
        if state != getattr(self, "_key_state_cache", None):
            self._key_state_cache = state
            with C.QSignalBlocker(self.provider):
                for i in range(self.provider.count()):
                    if self.provider.itemData(i, C.Qt.ItemDataRole.UserRole + 1) == self.group:
                        self._provider_label(i, has_key)
        self.remove.setEnabled(has_key or self.account.count() > 1)
        self.account.setEnabled(self.account.count() > 1)
        self.reveal.setEnabled(has_key)
        if not has_key:
            self.reveal.setChecked(False)
        if self.group == "tokenator":
            hint = "Один набор ключей для всех маршрутов Tokenator."
        elif is_local(self.url.text()):
            hint = "Для локального сервера ключ необязателен."
        elif self.account.count() > 1:
            hint = "Агент использует только выбранный ключ."
        else:
            hint = ""
        self.key_hint.setText(hint)
        self.key_hint.setVisible(bool(hint))

    def _reveal(self, checked):
        self.key_edit.setEchoMode(W.QLineEdit.EchoMode.Normal if checked else W.QLineEdit.EchoMode.Password)
        self.reveal.setText("Скрыть" if checked else "Показать")

    def hideEvent(self, event):
        self.reveal.setChecked(False)
        super().hideEvent(event)

    def _invalidate(self):
        self._generation += 1
        for button in (self.test, self.load, self.balance):
            button.setEnabled(True)
        if self.draft.active.llama is not None:
            from services.llama_runtime import runtime
            running = runtime.running(self.draft.active.llama)
            self.unload.setEnabled(running)
            self.status.setText("Модель загружена в память." if running else
                                "Запустится при первом запросе. API-ключ и интернет не требуются.")
        else:
            self.status.setText("Проверка отправит короткий запрос выбранной модели.")

    def _edited(self):
        self.dirty = True
        self._key_state()
        self._invalidate()
        self.connectionEdited.emit()

    def _sync(self):
        spec = self.draft.active
        self.draft.remember(spec, self.url.text(), self.model.currentText())
        self.draft.set_key(self.group, self.key_edit.text())

    def _switch(self):
        spec = self.draft.find(self.provider.currentData())
        if not spec:
            return
        self._sync()
        self.draft.active = spec
        self._edited()
        self._load()

    def values(self):
        self._sync()
        return self.draft.values()

    def problem(self, require_model=True):
        error = url_problem(self.url.text())
        if error:
            return error
        if require_model and not self.model.currentText().strip():
            return "Выберите модель или введите её ID."
        secret = clean_key(self.key_edit.text())
        if any(c.isspace() for c in secret):
            return "В API-ключе есть пробелы или переносы строк."
        if secret and any(secret == entry["key"] for entry in self.draft.extra.get(self.group, [])):
            return "Такой ключ уже добавлен. Выберите его из списка."
        return ""

    def _select_key(self, index):
        if index < 1:
            return
        self._sync()
        self.draft.use_key(self.group, index - 1)
        self._load_key()
        self._edited()

    def add_key(self):
        self._sync()
        dialog = _Editor(self, "Новый API-ключ")
        name = W.QLineEdit()
        name.setPlaceholderText("Например, Рабочий")
        secret = _secret()
        dialog.form.addRow("Имя", name)
        dialog.form.addRow("API-ключ", secret)
        dialog.form.addRow(_label("Новый ключ станет активным. Другие ключи останутся в списке."))

        def validate():
            try:
                self.draft.add_key(self.group, name.text(), secret.text())
            except ValueError as exc:
                return str(exc)

        if dialog.submit(validate, "Добавить"):
            self._load_key()
            self._edited()

    def rename_key(self):
        dialog = _Editor(self, "Имя ключа")
        name = W.QLineEdit(self.draft.name(self.group))
        name.selectAll()
        dialog.form.addRow("Имя", name)

        def validate():
            value = name.text().strip().casefold()
            if not value:
                return "Введите имя."
            if any(value == item["name"].casefold() for item in self.draft.extra.get(self.group, [])):
                return "Ключ с таким именем уже есть."

        if dialog.submit(validate):
            self._sync()
            self.draft.names[self.group] = name.text().strip()
            self._load_key()
            self._edited()

    def delete_key(self):
        extra = self.draft.extra.get(self.group)
        message = f"Удалить ключ «{self.draft.name(self.group)}» из Kvelyra?"
        if extra:
            message += f"\nАктивным станет «{extra[0]['name']}»."
        if self.group == "tokenator":
            message += "\nИзменение затронет все маршруты Tokenator."
        if self._confirm(message):
            self.draft.remove_key(self.group)
            self._load_key()
            self._edited()

    def _confirm(self, message):
        buttons = W.QMessageBox.StandardButton
        return W.QMessageBox.question(self, "Подключения", message, buttons.Yes | buttons.No,
                                      buttons.No) == buttons.Yes

    def open_key_page(self):
        url = self.draft.active.key_url
        if url:
            G.QDesktopServices.openUrl(C.QUrl(url))

    def add_provider(self):
        self._provider_editor(None)

    def edit_provider(self):
        if self.draft.active.llama is not None:
            self.add_llama(edit=True)
        else:
            self._provider_editor(self.draft.active)

    def add_llama(self, checked=False, *, edit=False):
        from widgets.LlamaModelDialog import LlamaModelDialog
        self._sync()
        previous = None
        if edit:
            previous = next(row for row in self.draft.custom if f"custom:{row['id']}" == self.draft.active.key)
        result = LlamaModelDialog(self, previous).edit()
        if not result:
            return
        if previous:
            previous.update(result)
        else:
            self.draft.custom.append(result)
        spec = self.draft.find("custom:" + result["id"])
        self.draft.active = spec
        self.draft.remember(spec, spec.base_url, spec.default_model)
        self._populate()
        self._edited()

    @staticmethod
    def release_unused(store):
        from services.llama_runtime import runtime
        saved = store.get_setting("ai_custom_providers", []) or []
        run_async(lambda: runtime.release_unused(saved))

    def _unload(self):
        from services.llama_runtime import runtime
        config = self.draft.active.llama
        if config is not None:
            self._invalidate()
            ticket = self._generation
            self.unload.setEnabled(False)
            self.status.setText("Выгружаю модель…")

            def done(_):
                if ticket == self._generation:
                    self._invalidate()
            run_async(lambda: runtime.stop(config), on_done=done)

    def _provider_editor(self, spec):
        self._sync()
        custom = not spec or spec.key.startswith("custom:")
        dialog = _Editor(self, "Изменить подключение" if spec else "Новый провайдер")
        name = W.QLineEdit(spec.label if spec else "")
        name.setPlaceholderText("Название в меню моделей")
        kind = _combo()
        kind.addItem("OpenAI Chat Completions", "openai")
        kind.addItem("Anthropic Messages", "anthropic")
        if spec:
            kind.setCurrentIndex(max(0, kind.findData(spec.kind)))
        url = W.QLineEdit(self.draft.url(spec) if spec else "")
        url.setPlaceholderText("https://host/v1 или http://localhost:11434/v1")
        models = W.QPlainTextEdit()
        models.setFixedHeight(78)
        models.setPlaceholderText("ID через запятую или по одному на строку")
        if spec:
            models.setPlainText("\n".join(m.id for m in spec.models))
        key = _secret()
        if custom:
            dialog.form.addRow("Название", name)
            dialog.form.addRow("Протокол", kind)
        dialog.form.addRow("Базовый URL", url)
        if custom:
            dialog.form.addRow("Модели", models)
            dialog.form.addRow(_label("Модели можно загрузить после добавления провайдера."))
        else:
            dialog.form.addRow(_button("Вернуть стандартный URL", lambda: url.setText(spec.base_url)))
        if not spec:
            dialog.form.addRow("API-ключ", key)
            key.setPlaceholderText("Можно добавить позже")

        def validate():
            if not name.text().strip():
                return "Введите название провайдера."
            if any(item.label.casefold() == name.text().strip().casefold() and
                   (not spec or spec.key != item.key) for item in self.draft.available()):
                return "Провайдер с таким названием уже есть."
            if any(c.isspace() for c in clean_key(key.text())):
                return "Проверьте пробелы в API-ключе."
            return url_problem(url.text())

        if not dialog.submit(validate, "Сохранить" if spec else "Добавить"):
            return
        base = endpoint(url.text())
        if spec and base != self.draft.url(spec) and (
                self.draft.keys.get(self.group) or self.draft.extra.get(self.group)
                or any(p.get("provider") == spec.key and p.get("api_key") and not p.get("base_url")
                       for p in self.profiles() if isinstance(p, dict))):
            if not self._confirm(f"Разрешить использование ключей «{spec.label}» по новому адресу?\n{base}"):
                return
        if custom:
            ident = spec.key.split(":", 1)[1] if spec else uuid4().hex
            ids = list(dict.fromkeys(s.strip() for s in models.toPlainText().replace(",", "\n").splitlines()
                                     if s.strip()))
            entry = dict(id=ident, name=name.text().strip(), base_url=base,
                         kind=kind.currentData(), models=ids)
            if spec:
                item = next(row for row in self.draft.custom if row["id"] == ident)
                item.update(entry)
            else:
                self.draft.custom.append(entry)
            old = self.draft.model(spec) if spec else ""
            spec = self.draft.find("custom:" + ident)
            if key.text():
                self.draft.set_key(spec.credential_key, key.text())
            model = old if old in ids or not ids else spec.default_model
        else:
            model = self.draft.model(spec)
        self._catalogs.pop(spec.key, None)
        self.draft.remember(spec, base, model)
        self.draft.active = spec
        self._populate()
        self._edited()

    def delete_provider(self):
        spec = self.draft.active
        if any(p.get("provider") == spec.key for p in self.profiles() if isinstance(p, dict)):
            self.status.setText("Сначала смените провайдера в связанных профилях.")
            return
        message = (f"Убрать «{spec.label}» из Kvelyra? Файл GGUF останется на диске."
                   if spec.llama is not None else f"Удалить «{spec.label}» и все его ключи из Kvelyra?")
        if self._confirm(message):
            self.draft.remove_provider(spec)
            self._catalogs.pop(spec.key, None)
            self._populate()
            self._edited()

    def request(self, action):
        error = self.problem(require_model=action == "test")
        if error:
            self.status.setText(error)
            return
        config = {**self.values(), **self.tls_options(), "ai_enabled": True}
        service = AIService(config=service_config(config), timeout=20)
        secret = service.api_key
        if service.requires_api_key() and not secret:
            self.status.setText("Добавьте API-ключ для этого провайдера.")
            return
        problem = service.key_format_problem()
        if problem:
            self.status.setText(problem)
            return
        self._generation += 1
        ticket = self._generation
        for button in (self.test, self.load, self.balance):
            button.setEnabled(False)
        self.status.setText({"test": "Проверяю подключение…", "models": "Загружаю модели…",
                             "balance": "Запрашиваю баланс…"}[action])

        if service.provider.llama is not None:
            self.unload.setEnabled(True)
            self.status.setText("Загружаю модель и проверяю ответ llama.cpp…")

        def work():
            if action == "models":
                return service.list_models()
            if action == "balance":
                from services.tokenator_api import fetch_balance
                return fetch_balance(service.base_url, secret, verify=service.tls_verify,
                                     ca_bundle=service.tls_ca_bundle)
            return service.test_connection()

        def finish(result, failed=False):
            from PyQt6 import sip
            if sip.isdeleted(self) or self._generation != ticket:
                return
            self._invalidate()
            if failed:
                message = str(result)
            elif action == "models":
                ids = list(dict.fromkeys(m.strip() for m in result if isinstance(m, str) and m.strip()
                                         and (not secret or secret not in m)))
                if ids:
                    spec = self.draft.active
                    self._catalogs[spec.key] = ids
                    if spec.key.startswith("custom:"):
                        entry = next(item for item in self.draft.custom if f"custom:{item['id']}" == spec.key)
                        entry["models"] = list(dict.fromkeys([*(m.id for m in spec.models), *ids]))
                        self.draft.active = self.draft.find(spec.key)
                    old = self.model.currentText()
                    self._models(old if old in ids else ids[0])
                    if old != self.model.currentText():
                        self._edited()
                message = f"Доступно моделей — {len(ids)}." if ids else "Список пуст. Введите ID модели вручную."
            elif action == "test":
                ok, text = result
                message = ("✓ " if ok else "Ошибка · ") + str(text)
            else:
                message = str(result)
            if secret:
                message = message.replace(secret, "••••")
            self.status.setText(message[:500])

        run_async(work, on_done=finish, on_error=lambda msg: finish(msg, True))

    def edit_profile(self, profile=None):
        self._sync()
        profile = profile or {}
        dialog = _Editor(self, "Профиль модели")
        name = W.QLineEdit(str(profile.get("name") or ""))
        name.setPlaceholderText("Название профиля в меню")
        provider = _combo()
        provider.addItem("Отдельное подключение", "")
        for spec in self.draft.available():
            provider.addItem(spec.label, spec.key)
        selected = self.draft.find(profile.get("provider") if profile else self.draft.active.key)
        old_url = endpoint(profile.get("base_url"))
        standalone = not selected or (old_url and old_url != self.draft.url(selected))
        provider.setCurrentIndex(0 if standalone else provider.findData(selected.key))
        url = W.QLineEdit(old_url)
        protocol = _combo()
        protocol.addItem("OpenAI Chat Completions", "openai")
        protocol.addItem("Anthropic Messages", "anthropic")
        protocol.setCurrentIndex(1 if profile.get("protocol") == "anthropic" else 0)
        key = _secret(str(profile.get("api_key") or ""))
        model = _combo()
        model.setEditable(True)
        model.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
        prompt = W.QPlainTextEdit(str(profile.get("system_prompt") or ""))
        prompt.setFixedHeight(72)
        prompt.setPlaceholderText("Дополнительные инструкции для профиля")
        for label, field in (("Название", name), ("Провайдер", provider), ("Протокол", protocol),
                             ("URL API", url), ("API-ключ", key), ("ID модели", model),
                             ("Инструкции", prompt)):
            dialog.form.addRow(label, field)

        def refresh(initial=False):
            spec = self.draft.find(provider.currentData())
            if not initial:
                key.clear()
            model.clear()
            local = spec is not None and spec.llama is not None
            url.setReadOnly(bool(spec))
            dialog.form.setRowVisible(protocol, not spec)
            dialog.form.setRowVisible(key, not local)
            dialog.form.setRowVisible(url, not local)
            model.lineEdit().setReadOnly(local)
            key.setPlaceholderText("Использовать ключ провайдера" if spec else "Отдельный API-ключ")
            if spec:
                url.setText(self.draft.url(spec))
                model.addItems([m.id for m in spec.models])
                model.setCurrentText(self.draft.model(spec))
            elif not initial:
                url.clear()
            if initial and profile.get("model"):
                model.setCurrentText(str(profile["model"]))

        refresh(True)
        provider.currentIndexChanged.connect(lambda: refresh())
        url.textEdited.connect(lambda: key.clear())

        def validate():
            if not name.text().strip() or not model.currentText().strip():
                return "Заполните название и ID модели."
            return url_problem(url.text())

        if dialog.submit(validate):
            linked = provider.currentData()
            return {**profile, "id": profile.get("id") or uuid4().hex, "name": name.text().strip(),
                    "provider": linked or "custom", "base_url": "" if linked else endpoint(url.text()),
                    "protocol": "" if linked else protocol.currentData(), "api_key": clean_key(key.text()),
                    "model": model.currentText().strip(), "system_prompt": prompt.toPlainText().strip()}


def edit_connections(parent, store):
    dialog = _Editor(parent, "Провайдеры и ключи")
    dialog.resize(560, 460)
    manager = ProviderManager(store.get_all_settings(), dialog)
    dialog.form.addRow(manager)
    use_main = W.QCheckBox("Использовать это подключение вместо активного профиля")
    use_main.setChecked(True)
    use_main.setVisible(bool(store.get_setting("ai_active_profile")))
    dialog.form.addRow(use_main)

    def save():
        error = manager.problem()
        if error:
            return error
        values = manager.values()
        if use_main.isChecked():
            values["ai_active_profile"] = ""
        old = store.settings.copy()
        store.settings.update(values)
        if not store.save_settings():
            store.settings = old
            return getattr(store, "storage_error", "") or "Не удалось записать настройки подключения."

    accepted = dialog.submit(save)
    manager.release_unused(store)
    return accepted
