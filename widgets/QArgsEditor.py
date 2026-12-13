"""PyScribe launch arguments editor widget."""
from ui.designer import designer_form
from os import path
from json import dumps, load
from pathlib import Path
from PyQt6 import QtCore, QtWidgets


@designer_form
class ArgsWindow(QtWidgets.QWidget):
    def __init__(self, filename: str, scriptDir: str, filepath: str, lang: str):
        super().__init__()
        self.filename = filename
        self.scriptDir = scriptDir
        self.filepath = filepath
        self.lang = lang
        self.config_path = str(Path(self.scriptDir) / "config" / "launchArgs.json")
        self.exist_args = self.load_args(self.config_path, self.filepath)
        self.setupUi()

    def setupUi(self):
        self.setObjectName("ArgsWindow")
        self.setWindowTitle("Параметры запуска файла")
        self.setMinimumSize(580, 210)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        heading = QtWidgets.QLabel("Параметры запуска")
        heading.setObjectName("dialogTitle")
        layout.addWidget(heading)
        layout.addLayout(self._create_header_info())
        layout.addLayout(self._create_args_input())
        layout.addLayout(self._create_button_row())

    def _create_header_info(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(16)

        f_lbl = QtWidgets.QLabel("Файл:")
        f_lbl.setObjectName("dialogHint")
        self.file_label = QtWidgets.QLabel(self.filename)
        self.file_label.setObjectName("dialogSectionTitle")
        row.addWidget(f_lbl)
        row.addWidget(self.file_label)
        row.addSpacing(20)

        l_lbl = QtWidgets.QLabel("Язык:")
        l_lbl.setObjectName("dialogHint")
        self.language_label = QtWidgets.QLabel(self.lang.capitalize())
        self.language_label.setObjectName("dialogSectionTitle")
        row.addWidget(l_lbl)
        row.addWidget(self.language_label)
        row.addStretch()
        return row

    def _create_args_input(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(10)

        label = QtWidgets.QLabel("Аргументы:")
        label.setObjectName("dialogHint")
        self.args_edit = QtWidgets.QLineEdit()
        self.args_edit.setPlaceholderText("Например: --debug --port 8080 -v")
        self.args_edit.setText(self.exist_args)
        row.addWidget(label)
        row.addWidget(self.args_edit, 1)
        return row

    def _create_button_row(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        row.addStretch()

        self.pushButton = QtWidgets.QPushButton("Сохранить")
        self.pushButton.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.pushButton.clicked.connect(self.saveSettings)
        self.pushButton.setObjectName("primary")

        cancel_btn = QtWidgets.QPushButton("Отмена")
        cancel_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.close)
        row.addWidget(cancel_btn)
        row.addWidget(self.pushButton)
        return row

    def saveSettings(self):
        flags = self.args_edit.text()
        if not self.exist_config(self.config_path) or self.clear_file(self.config_path):
            self.create_config(self.config_path)
        self.dump_args(self.config_path, self.filepath, flags)
        self.close()

    def exist_config(self, config):
        return path.exists(config)

    def create_config(self, config):
        Path(config).parent.mkdir(parents=True, exist_ok=True)
        Path(config).write_text("{\n\n}", encoding="utf-8")

    def clear_file(self, config):
        try:
            return Path(config).read_text(encoding="utf-8").strip() == ""
        except Exception:
            return True

    def dump_args(self, config, filepath, args):
        try:
            p = Path(config)
            p.parent.mkdir(parents=True, exist_ok=True)
            data = load(open(config, "r", encoding="utf-8")) if p.exists() else {}
        except Exception:
            data = {}
        data[filepath] = args
        Path(config).write_text(dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def load_args(self, config, filepath) -> str:
        try:
            p = Path(config)
            if not p.exists():
                return ""
            data = load(open(config, "r", encoding="utf-8"))
            return str(data.get(filepath, ""))
        except Exception:
            return ""

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            self.saveSettings()
        else:
            super().keyPressEvent(event)
