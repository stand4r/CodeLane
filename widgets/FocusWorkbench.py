"""Focus workbench surfaces. Panels keep their state when the editor regains focus."""
from PyQt6 import QtCore, QtGui, QtWidgets

from design.icons import set_line_icon
from ui.designer import designer_form


def tool(parent, icon, label, slot):
    button = QtWidgets.QToolButton(parent)
    button.setObjectName("focusAction")
    button.setToolTip(label)
    button.setAccessibleName(label)
    button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    set_line_icon(button, icon)
    button.clicked.connect(slot)
    return button


def toolbar_viewport(toolbar):
    """Let a narrow editor group scroll tool actions instead of widening the window."""
    area = QtWidgets.QScrollArea()
    area.setObjectName("viewerToolbarViewport")
    area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setSizeAdjustPolicy(QtWidgets.QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
    area.setWidget(toolbar)
    area.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
    toolbar.layout().setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinimumSize)
    bar = area.horizontalScrollBar()

    def fit_height(low, high):
        area.setMinimumHeight(toolbar.minimumSizeHint().height() + (bar.sizeHint().height() if high > low else 0))

    bar.rangeChanged.connect(fit_height)
    return area


@designer_form
class AgentPrompt(QtWidgets.QFrame):
    """Start from the keyboard without duplicating the agent's chat state."""

    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.setObjectName("agentPrompt")
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(14, 5, 12, 5)
        layout.setSpacing(8)
        from widgets.AgentMark import AgentMark
        launch = tool(self, "spark", "Открыть ИИ-агента", window.show_ai_agent)
        mark = AgentMark(small=True, parent=launch)
        launch.setIcon(QtGui.QIcon())
        mark.move(4, 4)
        launch.setFixedSize(28, 28)
        layout.addWidget(launch)
        self.query = QtWidgets.QLineEdit(self)
        self.query.setObjectName("agentQuery")
        self.query.setPlaceholderText("Спросить или изменить код…")
        self.query.returnPressed.connect(self.submit)
        layout.addWidget(self.query, 1)
        layout.addWidget(tool(self, "paperclip", "Прикрепить файл", self.attach))
        layout.addWidget(tool(self, "enter", "Отправить запрос", self.submit))

    def attach(self):
        self.owner.show_ai_agent()
        self.owner.ai_panel._choose_attachments()

    def submit(self):
        panel = self.owner.ai_panel
        # A previous draft must never be silently sent along with a quick prompt.
        send = bool(self.query.text().strip()) and not panel.input.toPlainText().strip() and not panel._attachments
        self.owner.show_ai_agent()
        if send and panel.isVisible():
            panel.send_message()

    def transfer(self):
        text = self.query.text().strip()
        if text:
            field = self.owner.ai_panel.input
            field.moveCursor(QtGui.QTextCursor.MoveOperation.End)
            field.insertPlainText(("\n" if field.toPlainText() else "") + text)
            self.query.clear()


class FocusDeck(QtWidgets.QStackedWidget):
    """Secondary tools stay outside the editor groups, including in split view."""

    def __init__(self, window):
        super().__init__()
        self.owner = window
        self.setObjectName("focusDeck")
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setMinimumWidth(310)
        self.team = None
        self.widths = {}
        self.hide()

    def active(self):
        return None if self.isHidden() else self.currentWidget()

    def _remember(self):
        if self.active() and self.width() > 0:
            self.widths[self.active()] = self.width()

    def present(self, page):
        self._remember()
        w = self.owner
        total = w.focus_splitter.width()
        width = self.widths.get(page, round(total * 0.36))
        width = min(max(400, width), max(310, total - 390))
        if w.sidebar_visible and total - width - w.side_panel.width() < 490:
            w.toggle_sidebar()
        self.setCurrentWidget(page)
        self.show()
        page.show()
        w.focus_splitter.setSizes([max(1, total - width), width])
        w.agent_prompt.hide()
        w.agent_prompt.transfer()
        w.ai_panel.focus_input()

    def dismiss(self):
        self._remember()
        self.hide()
        w = self.owner
        w.agent_prompt.setVisible(w.extension_enabled("ai"))
        editor = w.get_current_editor()
        if editor:
            editor.editor.setFocus()

    def open_agent(self, background=False):
        if self.team is None:
            from widgets.AgentTeamTab import AgentTeamTab
            self.team = AgentTeamTab(self.owner.ai_panel, self)
            self.addWidget(self.team)
            self.team.idea.setPlaceholderText("Спросить агента…")
        if not background:
            self.present(self.team)


def highlight_patch(view):
    selections = []
    block = view.document().firstBlock()
    while block.isValid() and block.blockNumber() < 3000:
        mark = block.text()[:1]
        if mark in ("+", "-", "@"):
            line = QtWidgets.QTextEdit.ExtraSelection()
            line.cursor = QtGui.QTextCursor(block)
            color = {"+": "#69AB56", "-": "#D36858", "@": "#959595"}[mark]
            shade = QtGui.QColor(color)
            shade.setAlpha(44)
            line.format.setBackground(shade)
            line.format.setProperty(QtGui.QTextFormat.Property.FullWidthSelection, True)
            selections.append(line)
        block = block.next()
    view.setExtraSelections(selections)
