from ui.designer import designer_form
from widgets.launcher import Launcher
from design.file_icons import file_icon
from pathlib import Path
from PyQt6 import QtCore, QtWidgets


@designer_form
class QuickOpenDialog(QtWidgets.QDialog):
    file_selected = QtCore.pyqtSignal(str)

    def __init__(self, root: Path | None, recent_files=None, parent=None):
        super().__init__(parent)
        self.root = Path(root).resolve() if root else None
        self.setObjectName("quickOpenDialog")
        self.launcher = Launcher(self, "Быстрое открытие файлов", "Найти файл по имени или пути…", "search")
        self.query = self.launcher.query
        self.list = self.launcher.results
        self.list.setIconSize(QtCore.QSize(16, 16))
        self.list.setObjectName("quickOpenList")
        self.paths = []
        self.query.textChanged.connect(self._filter)
        self.list.itemActivated.connect(self._open_current)
        self.query.returnPressed.connect(self._open_current)
        self._build_paths(recent_files or [])
        self._filter("")
        self.query.setFocus()

    def showEvent(self, event):
        super().showEvent(event)
        self._anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        from widgets.animations import motion_duration
        self._anim.setDuration(motion_duration(160))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._anim.start()

    def _build_paths(self, recent):
        seen = set()
        for value in recent:
            p = Path(value)
            if p.is_file():
                resolved = p.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    self.paths.append((resolved, "Недавние"))
        if self.root and self.root.exists():
            from core.ignore_rules import walk_files
            # Pruned walk: rglob used to descend into node_modules/.git before
            # the filter ran, which made quick open crawl on large projects.
            scan = walk_files(self.root, extensions=None, max_files=3000,
                              max_bytes=4 * 1024 * 1024)
            for p in scan.files:
                resolved = p.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                try:
                    group = str(p.parent.relative_to(self.root))
                except ValueError:
                    group = ""
                self.paths.append((resolved, group))
                if len(self.paths) >= 3000:
                    break

    def _filter(self, text):
        query = text.strip().lower()
        self.list.clear()
        for path, group in self.paths:
            hay = f"{path.name} {path}".lower()
            if not query or query in hay:
                label = path.name if group in ("", ".") else f"{path.name}     ·     {group}"
                item = QtWidgets.QListWidgetItem(file_icon(path), label)
                item.setToolTip(str(path))
                item.setData(QtCore.Qt.ItemDataRole.UserRole, str(path))
                if group:
                    item.setStatusTip(group)
                self.list.addItem(item)
                if self.list.count() >= 100:
                    break
        self.launcher.update_results()

    def _open_current(self):
        item = self.list.currentItem()
        if not item:
            return
        self.file_selected.emit(item.data(QtCore.Qt.ItemDataRole.UserRole))
        self.accept()
