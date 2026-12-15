"""Add a GGUF from disk or Hugging Face to the connection draft."""
from __future__ import annotations

import os
from pathlib import Path
import re
from threading import Event
from uuid import uuid4

from PyQt6 import QtCore as C, QtWidgets as W, sip

from services import llama_models as models
from services.background import run_async
from services.llama_runtime import validate
from widgets.ProviderManager import _Editor, _button, _combo, _label, _row


def _size(n):
    return f"{n / 1e9:.2f} ГБ" if n >= 1e9 else f"{n / 1e6:.1f} МБ"


class LlamaModelDialog(_Editor):
    def __init__(self, parent, entry=None):
        super().__init__(parent, "Локальная модель · llama.cpp")
        self.resize(640, 490)
        self.entry = entry or {}
        config = self.entry.get("llama") or {}
        self._job = None
        self._progress = (0, 0)
        self._timer = C.QTimer(self)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._tick)
        self.form.setSpacing(9)
        installed = next((s.llama["server"] for s in parent.draft.available()
                          if s.llama and s.llama.get("server") and Path(s.llama["server"]).is_file()), "")
        self.server = W.QLineEdit(config.get("server") or installed or models.find_server())
        self.server.setPlaceholderText("Путь к llama-server")
        browse = _button("Обзор…", self._select_server)
        self.install = _button("Установить")
        self.install.setVisible(os.name == "nt")
        menu = W.QMenu(self.install)
        menu.addAction("Windows · CPU", lambda: self._install("cpu"))
        menu.addAction("Windows · Vulkan (GPU)", lambda: self._install("vulkan"))
        self.install.setMenu(menu)
        self.install.setToolTip("Скачать проверенную по SHA-256 сборку из релизов ggml-org/llama.cpp")
        self.form.addRow("Движок", _row(self.server, browse, self.install))
        self.file = W.QLineEdit(config.get("file", ""))
        self.file.setPlaceholderText("Выберите файл на диске или скачайте ниже")
        pick = _button("Обзор…", self._select_file)
        self.form.addRow("Файл GGUF", _row(self.file, pick))
        self.name = W.QLineEdit(self.entry.get("name", ""))
        self.name.setPlaceholderText("Имя в меню моделей")
        self.form.addRow("Название", self.name)

        self.source = W.QGroupBox("Загрузить с Hugging Face")
        box = W.QVBoxLayout(self.source)
        box.setSpacing(8)
        self.link = W.QLineEdit()
        self.link.setPlaceholderText("Ссылка на репозиторий, файл GGUF или автор/модель")
        self.search = _button("Найти GGUF", self._search)
        box.addLayout(_row(self.link, self.search))
        self.variants = _combo()
        self.variants.setPlaceholderText("Вариант модели и размер")
        self.download = _button("Скачать", self._download)
        self.download.setObjectName("providerPrimary")
        self.download.setEnabled(False)
        box.addLayout(_row(self.variants, self.download))
        self.folder = W.QLineEdit(str(models.data_root() / "models"))
        self.folder.setToolTip("Папка для моделей. Незавершённые загрузки можно продолжить здесь же.")
        directory = _button("Папка…", self._folder)
        box.addLayout(_row(self.folder, directory))
        self.link.textChanged.connect(self._reset)
        self.link.returnPressed.connect(self._search)
        self.form.addRow(self.source)

        self.ctx = W.QSpinBox()
        self.ctx.setRange(512, 262144)
        self.ctx.setSingleStep(1024)
        self.ctx.setValue(int(config.get("context", 16384)))
        self.gpu = W.QSpinBox()
        self.gpu.setRange(-1, 999)
        self.gpu.setSpecialValueText("Авто")
        self.gpu.setValue(int(config.get("gpu_layers", -1)))
        self.gpu.setToolTip("0 — только процессор. Для видеокарты нужна сборка с поддержкой GPU.")
        self.form.addRow("Контекст", _row(self.ctx, W.QLabel("токенов"), None, W.QLabel("Слоёв на GPU"), self.gpu))
        self.status = _label("Модель запускается при первом запросе. Для работы нужны свободная память "
                             "под веса и контекст. API-ключ не требуется.")
        self.form.addRow(self.status)
        self.progress = W.QProgressBar()
        self.cancel = _button("Остановить", self._cancel)
        self.form.addRow(_row(self.progress, self.cancel))
        self.progress.hide()
        self.cancel.hide()
        self._controls = (self.source, self.server, browse, self.install, pick, self.file)
        self.finished.connect(self._cancel)

    def _cancel(self):
        if self._job:
            self._job.set()
            self.cancel.setEnabled(False)
            self.status.setText("Останавливаю загрузку…")

    def _tick(self):
        done, total = self._progress
        if total:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(1000 * done / total))
            self.progress.setFormat(f"{_size(done)} из {_size(total)}  ·  %p%")

    def _run(self, message, job, complete):
        if self._job:
            return
        stop = self._job = Event()
        self._progress = (0, 0)
        self.status.setText(message)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.cancel.setEnabled(True)
        self.cancel.show()
        self.accept_button.setEnabled(False)
        for control in self._controls:
            control.setEnabled(False)
        self._timer.start()

        def report(done, total):
            self._progress = (done, total)

        def finish(value, failed=False):
            if sip.isdeleted(self) or self._job is not stop:
                return
            self._job = None
            self._timer.stop()
            self.progress.hide()
            self.cancel.hide()
            self.accept_button.setEnabled(True)
            for control in self._controls:
                control.setEnabled(True)
            if stop.is_set():
                self.status.setText("Остановлено. Повторная загрузка продолжится с сохранённой части.")
            elif failed:
                self.status.setText(str(value)[:280])
            else:
                complete(value)

        run_async(lambda: job(stop, report), on_done=finish, on_error=lambda msg: finish(msg, True))

    def _reset(self):
        self.variants.clear()
        self.download.setEnabled(False)

    def _search(self):
        link = self.link.text().strip()
        if not link or self._job:
            return
        self._reset()

        def done(items):
            for item in items:
                parts = f"  ·  {len(item.files)} ч." if len(item.files) > 1 else ""
                self.variants.addItem(f"{item.label}  ·  {_size(item.size)}{parts}", item)
                self.variants.setItemData(self.variants.count() - 1, item.files[0].filename,
                                          C.Qt.ItemDataRole.ToolTipRole)
            default = next((i for i, m in enumerate(items) if m.label.upper() in
                            ("Q4_K_M", "UD-Q4_K_XL")), 0)
            self.variants.setCurrentIndex(default)
            self.download.setEnabled(True)
            self.status.setText(f"Вариантов модели — {len(items)}. Размер на диске указан без учёта памяти "
                                "для контекста. Выберите вариант и нажмите «Скачать».")

        self._run("Запрашиваю список файлов…", lambda stop, report: models.catalog(link), done)

    def _folder(self):
        value = W.QFileDialog.getExistingDirectory(self, "Папка для моделей", self.folder.text())
        if value:
            self.folder.setText(value)

    def _download(self):
        item = self.variants.currentData()
        folder = self.folder.text().strip()
        if not item or not folder or not Path(folder).is_absolute():
            self.status.setText("Выберите вариант модели и папку для установки.")
            return

        def done(file):
            self._set_file(file)
            self.status.setText("SHA-256 проверен. Нажмите «Добавить» или сохраните изменения.")

        self._run("Загружаю и проверяю GGUF…",
                  lambda stop, report: models.download(item, folder, stop, report), done)

    def _install(self, backend):
        def done(file):
            self.server.setText(str(file))
            self.status.setText("llama.cpp установлен. Выберите модель или скачайте её с Hugging Face.")

        self._run("Устанавливаю llama.cpp из официального релиза…",
                  lambda stop, report: models.install_runtime(backend, stop, report), done)

    def _select_server(self):
        file, _ = W.QFileDialog.getOpenFileName(self, "Исполняемый файл llama.cpp", "",
                                               "llama.cpp (llama-server.exe llama-server llama.exe llama)")
        if file:
            self.server.setText(file)

    def _select_file(self):
        file, _ = W.QFileDialog.getOpenFileName(self, "Модель llama.cpp", self.folder.text(), "GGUF (*.gguf)")
        if file:
            self._set_file(Path(file))

    def _set_file(self, path):
        self.file.setText(str(path))
        self.file.setCursorPosition(len(str(path)))
        if not self.name.text().strip() or self.name.text() == getattr(self, "_suggested", None):
            self._suggested = re.sub(r"-\d{5}-of-\d{5}$", "", path.stem)
            self.name.setText(self._suggested)

    def edit(self):
        result = {}

        def check():
            if self._job:
                return "Дождитесь завершения загрузки или остановите её."
            cfg = {"file": self.file.text().strip().strip('"'), "server": self.server.text().strip().strip('"'),
                   "context": self.ctx.value(), "gpu_layers": self.gpu.value()}
            try:
                validate(cfg)
                first = models.local_files(cfg["file"])[0]
            except (OSError, ValueError) as exc:
                return str(exc)
            cfg["file"] = str(first)
            name = self.name.text().strip() or first.stem
            ident = self.entry.get("id") or uuid4().hex
            if any(s.label.casefold() == name.casefold() and s.key != f"custom:{ident}"
                   for s in self.parent().draft.available()):
                return "Это название уже занято."
            alias = re.sub(r"[^\w.-]+", "-", name).strip("-") or "gguf-" + ident[:8]
            result.update(id=ident, name=name, kind="openai", base_url="http://127.0.0.1/v1",
                          models=[alias], llama=cfg)

        if self.submit(check, "Сохранить" if self.entry else "Добавить"):
            return result
