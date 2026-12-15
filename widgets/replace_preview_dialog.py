"""Preview dialog for project-wide replacement (search & replace)."""
from ui.designer import designer_form
from PyQt6 import QtCore, QtGui, QtWidgets

from core.regex_replace import ReplacementPlan
from design.file_icons import file_icon

DIALOG_QSS = """
QDialog { background: #1E1E24; }
QLabel#previewTitle { font-size: 16px; font-weight: 700; color: #F4F6FA; }
QLabel#previewSubtitle { color: #9EA3AD; font-size: 12px; }
QLabel#previewPattern {
    background: #232328; border: 1px solid #33333C; border-radius: 6px;
    padding: 6px 8px; color: #C9D1D9; font-family: Consolas, monospace;
}
QTreeWidget {
    background: #1A1C21; border: 1px solid #33333C; border-radius: 6px;
    color: #D7DAE0; font-family: Consolas, monospace; font-size: 12px;
}
QTreeWidget::item { padding: 2px 4px; }
QHeaderView::section {
    background: #262A31; color: #9EA3AD; border: none;
    border-right: 1px solid #33333C; border-bottom: 1px solid #33333C;
    padding: 6px 8px; font-weight: 600;
}
QPushButton {
    background: #2B3440; color: #E6EAF2; border: 1px solid #3B475A;
    border-radius: 6px; padding: 6px 14px;
}
QPushButton:hover { background: #344052; }
QPushButton:disabled { color: #6B7280; border-color: #2E3238; }
QPushButton#replaceConfirm { background: #2D6CDF; border-color: #2D6CDF; color: white; }
QPushButton#replaceConfirm:hover { background: #3B7BF0; }
"""


@designer_form
class ReplacePreviewDialog(QtWidgets.QDialog):
    """Shows every file/line the pending replace-all would touch."""

    def __init__(self, plan: ReplacementPlan, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle('Предпросмотр замены')
        self.setObjectName('replacePreviewDialog')
        self.setStyleSheet(DIALOG_QSS)
        self.resize(820, 560)
        self._build()
        self._populate()

    # -- construction ---------------------------------------------------
    def _build(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        title = QtWidgets.QLabel('Предпросмотр замены')
        title.setObjectName('previewTitle')
        layout.addWidget(title)

        self.subtitle = QtWidgets.QLabel(self.plan.summary())
        self.subtitle.setObjectName('previewSubtitle')
        layout.addWidget(self.subtitle)

        pattern_line = QtWidgets.QLabel(self._pattern_text())
        pattern_line.setObjectName('previewPattern')
        pattern_line.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        pattern_line.setWordWrap(True)
        layout.addWidget(pattern_line)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setIconSize(QtCore.QSize(16, 16))
        self.tree.setObjectName('previewTree')
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(['Файл / строка', 'Было', 'Станет'])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(False)
        self.tree.setAlternatingRowColors(False)
        header = self.tree.header()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(0, 240)
        layout.addWidget(self.tree, 1)

        note = QtWidgets.QLabel()
        note.setObjectName('previewSubtitle')
        note.setWordWrap(True)
        notes = []
        if self.plan.truncated:
            notes.append('Показаны не все файлы: список ограничен.')
        if self.plan.skipped:
            notes.append(f'Пропущено файлов: {len(self.plan.skipped)}.')
        if self.plan.failed:
            notes.append(f'Ошибок: {len(self.plan.failed)}.')
        note.setText(' '.join(notes))
        note.setVisible(bool(notes))
        layout.addWidget(note)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        self.cancel_button = QtWidgets.QPushButton('Отмена')
        self.cancel_button.setObjectName('previewCancel')
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)

        count = self.plan.total_matches
        self.confirm_button = QtWidgets.QPushButton(f'Заменить {count}')
        self.confirm_button.setObjectName('replaceConfirm')
        self.confirm_button.setEnabled(count > 0)
        self.confirm_button.setDefault(count > 0)
        self.confirm_button.clicked.connect(self.accept)
        buttons.addWidget(self.confirm_button)
        layout.addLayout(buttons)

    def _pattern_text(self) -> str:
        arrow = '→'
        kind = 'regex' if self.plan.regex else 'текст'
        return f'{kind}: {self.plan.pattern_text}  {arrow}  {self.plan.replacement}'

    def _populate(self):
        """Fill the tree: one expandable node per file with line diffs."""
        highlight_old = QtGui.QBrush(QtGui.QColor('#FF9B8A'))
        highlight_new = QtGui.QBrush(QtGui.QColor('#8ED6A8'))
        for file in self.plan.files:
            node = QtWidgets.QTreeWidgetItem([f'{file.rel}  ({file.count})', '', ''])
            node.setIcon(0, file_icon(file.path))
            node.setToolTip(0, str(file.path))
            font = node.font(0)
            font.setBold(True)
            node.setFont(0, font)
            self.tree.addTopLevelItem(node)
            for sample in file.samples:
                item = QtWidgets.QTreeWidgetItem(
                    [f'  строка {sample.line}', sample.before.strip(), sample.after.strip()]
                )
                item.setForeground(1, highlight_old)
                item.setForeground(2, highlight_new)
                item.setToolTip(1, sample.before)
                item.setToolTip(2, sample.after)
                node.addChild(item)
            node.setExpanded(True)

    # -- public API -----------------------------------------------------
    def accepted_plan(self) -> ReplacementPlan:
        return self.plan
