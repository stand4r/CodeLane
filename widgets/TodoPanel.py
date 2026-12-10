"""Панель задач проекта — данные в ``.kvelyra/tasks.json``."""
from __future__ import annotations
from ui.designer import designer_form

import datetime
import logging
import math
from pathlib import Path
from typing import Optional

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt, pyqtSignal

from core.project_state import PROJECT_FOLDER
from core.project_tasks import (
    STATUSES,
    Task,
    TaskAnchor,
    TaskStore,
    refresh_anchor,
    resolve_anchor_path,
)
from design.icons import line_icon, set_line_icon

logger = logging.getLogger(__name__)

# Иконка и цвет метки для каждого вида привязки задачи.
ANCHOR_ICONS = {
    "symbol": "code",
    "code": "code",
    "document": "document",
    "asset": "bookmark",
}
ANCHOR_COLORS = {
    "symbol": "#7EE787",
    "code": "#5EA6FF",
    "document": "#E3B341",
    "asset": "#C9A0FF",
}


@designer_form
class CheckCircleButton(QtWidgets.QAbstractButton):
    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hovered = False

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        rect = self.rect().adjusted(5, 5, -5, -5)

        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor("#0078D4"))
            painter.drawEllipse(rect)

            painter.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
            p1 = QtCore.QPointF(x + w * 0.28, y + h * 0.52)
            p2 = QtCore.QPointF(x + w * 0.45, y + h * 0.70)
            p3 = QtCore.QPointF(x + w * 0.74, y + h * 0.32)
            painter.drawLine(p1, p2)
            painter.drawLine(p2, p3)
        else:
            border_color = QtGui.QColor("#0078D4" if self._hovered else "#6E7681")
            painter.setPen(QtGui.QPen(border_color, 1.8))
            painter.setBrush(QtGui.QColor("#0078D4" if self._hovered else "transparent"))
            if self._hovered:
                painter.setBrush(QtGui.QColor(0, 120, 212, 40))
            painter.drawEllipse(rect)

            if self._hovered:
                painter.setPen(QtGui.QPen(QtGui.QColor("#0078D4"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
                p1 = QtCore.QPointF(x + w * 0.28, y + h * 0.52)
                p2 = QtCore.QPointF(x + w * 0.45, y + h * 0.70)
                p3 = QtCore.QPointF(x + w * 0.74, y + h * 0.32)
                painter.drawLine(p1, p2)
                painter.drawLine(p2, p3)


@designer_form
class StarButton(QtWidgets.QAbstractButton):
    def __init__(self, starred: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(starred)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Отметить как важную задачу" if not starred else "Снять отметку важности")
        self._hovered = False

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        rect = self.rect().adjusted(5, 5, -5, -5)
        cx = rect.center().x()
        cy = rect.center().y()
        r_outer = min(rect.width(), rect.height()) / 2.0
        r_inner = r_outer * 0.44

        points = []
        angle = -math.pi / 2.0
        step = math.pi / 5.0
        for i in range(10):
            r = r_outer if i % 2 == 0 else r_inner
            px = cx + r * math.cos(angle)
            py = cy + r * math.sin(angle)
            points.append(QtCore.QPointF(px, py))
            angle += step

        poly = QtGui.QPolygonF(points)

        if self.isChecked():
            painter.setPen(QtGui.QPen(QtGui.QColor("#FFB900"), 1.2))
            painter.setBrush(QtGui.QColor("#FFB900"))
            painter.drawPolygon(poly)
        else:
            color = QtGui.QColor("#FFB900" if self._hovered else "#6E7681")
            painter.setPen(QtGui.QPen(color, 1.4))
            painter.setBrush(QtGui.QColor(255, 185, 0, 35) if self._hovered else Qt.BrushStyle.NoBrush)
            painter.drawPolygon(poly)


@designer_form
class AnchorChip(QtWidgets.QToolButton):
    """Метка задачи по проекту: файл/строка, объект кода, страница, ресурс.

    Клик открывает место в проекте; подсказка показывает полное описание и
    состояние привязки («перемещено», «не найдено»).
    """

    def __init__(self, anchor: TaskAnchor, state: str = "ok", parent=None):
        super().__init__(parent)
        self.anchor = anchor if isinstance(anchor, TaskAnchor) else TaskAnchor()
        self.state = state or "ok"
        self.setObjectName("taskAnchorChip")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setIconSize(QtCore.QSize(13, 13))
        self.refresh()

    def refresh(self, state: Optional[str] = None) -> None:
        if state is not None:
            self.state = state
        if not self.anchor.has_target():
            self.setVisible(False)
            return
        kind = self.anchor.kind or "code"
        color = ANCHOR_COLORS.get(kind, "#5EA6FF")
        suffix = ""
        if self.state == "moved":
            suffix = " · перемещено"
        elif self.state == "missing":
            suffix = " · не найдено"
            color = "#F0A0A0"
        self.setText(f"{self.anchor.label}{suffix}")
        self.setIcon(line_icon(ANCHOR_ICONS.get(kind, "code"), color))
        tooltip = self.anchor.describe
        if suffix:
            tooltip += f"\n{suffix.strip(' ·')}, откройте метку, чтобы перейти"
        else:
            tooltip += "\nКлик — открыть место в проекте"
        self.setToolTip(tooltip)
        self.setVisible(True)
        self.setStyleSheet(f"""
            QToolButton#taskAnchorChip {{
                color: {color};
                background: rgba(255, 255, 255, 0.04);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 4px;
                padding: 1px 6px;
                font-size: 10px;
                font-family: "Cascadia Mono", "Consolas", "Courier New", monospace;
            }}
            QToolButton#taskAnchorChip:hover {{
                color: #FFFFFF;
                background: rgba(0, 120, 212, 0.22);
                border-color: {color};
            }}
        """)


@designer_form
class TaskCardWidget(QtWidgets.QFrame):
    task_status_changed = pyqtSignal(str, str)
    task_priority_changed = pyqtSignal(str, str)
    task_delete_requested = pyqtSignal(str)
    task_rebind_requested = pyqtSignal(str)
    task_unanchor_requested = pyqtSignal(str)
    open_anchor_requested = pyqtSignal(object)
    scenario_requested = pyqtSignal(str)

    def __init__(self, task: Task, parent=None):
        super().__init__(parent)
        self.task = task
        self.setObjectName("taskCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._build_ui()
        self._apply_style()

    def _apply_style(self):
        self.setStyleSheet("""
            QFrame#taskCard {
                background: #252931;
                border: 1px solid #343A46;
                border-radius: 10px;
            }
            QFrame#taskCard:hover {
                background: #2D3440;
                border-color: #465367;
            }
        """)

    def _build_ui(self):
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)

        self.check_circle = CheckCircleButton(checked=self.task.is_done, parent=self)
        self.check_circle.setAccessibleName("Готовность задачи")
        self.check_circle.clicked.connect(self._on_check_clicked)
        layout.addWidget(self.check_circle, 0, Qt.AlignmentFlag.AlignTop)

        body_layout = QtWidgets.QVBoxLayout()
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(4)

        self.title_label = QtWidgets.QLabel(self.task.title)
        self.title_label.setWordWrap(True)
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

        font = self.title_label.font()
        font.setPointSize(10)
        if self.task.is_done:
            font.setStrikeOut(True)
            self.title_label.setFont(font)
            self.title_label.setStyleSheet("color: #A4AAB5; background: transparent;")
        else:
            self.title_label.setFont(font)
            self.title_label.setStyleSheet(
                "color: #EDEDED; font-weight: 500; background: transparent;"
            )
        body_layout.addWidget(self.title_label)

        meta_layout = QtWidgets.QHBoxLayout()
        meta_layout.setContentsMargins(0, 0, 0, 0)
        meta_layout.setSpacing(6)

        if self.task.priority in ("urgent", "high") and not self.task.is_done:
            prio_lbl = QtWidgets.QLabel("Срочно" if self.task.priority == "urgent" else "Высокий")
            prio_lbl.setStyleSheet("""
                background: #3A1D1D;
                color: #F85149;
                border: 1px solid #6E2626;
                border-radius: 4px;
                padding: 1px 6px;
                font-size: 10px;
                font-weight: bold;
            """)
            meta_layout.addWidget(prio_lbl)

        if self.task.source == "scenario" and not self.task.is_done:
            scenario_lbl = QtWidgets.QLabel("Сценарий")
            scenario_lbl.setStyleSheet("color: #5EA6FF; font-size: 11px; background: transparent;")
            meta_layout.addWidget(scenario_lbl)

        if self.task.status == "doing" and not self.task.is_done:
            doing_lbl = QtWidgets.QLabel("В работе")
            doing_lbl.setStyleSheet("""
                background: #1C2D42;
                color: #58A6FF;
                border: 1px solid #234E7B;
                border-radius: 4px;
                padding: 1px 6px;
                font-size: 10px;
                font-weight: 600;
            """)
            meta_layout.addWidget(doing_lbl)

        meta_layout.addStretch()
        body_layout.addLayout(meta_layout)

        state = getattr(self.task, "anchor_state", "ok")
        self.anchor_chip = AnchorChip(self.task.anchor, state=state, parent=self)
        self.anchor_chip.clicked.connect(self._on_location_clicked)
        self.anchor_chip.setAccessibleName("Метка задачи по проекту")
        if self.task.has_anchor:
            chip_row = QtWidgets.QHBoxLayout()
            chip_row.setContentsMargins(0, 0, 0, 0)
            chip_row.addWidget(self.anchor_chip, 0, Qt.AlignmentFlag.AlignLeft)
            chip_row.addStretch(1)
            body_layout.addLayout(chip_row)

        layout.addLayout(body_layout, 1)

        is_starred = self.task.priority in ("urgent", "high")
        self.star_btn = StarButton(starred=is_starred, parent=self)
        self.star_btn.setAccessibleName("Важность задачи")
        self.star_btn.clicked.connect(self._on_star_clicked)
        layout.addWidget(self.star_btn, 0, Qt.AlignmentFlag.AlignTop)

    def _on_check_clicked(self):
        new_state = self.check_circle.isChecked()
        self.task_status_changed.emit(self.task.id, "done" if new_state else "todo")

    def _on_star_clicked(self):
        new_starred = self.star_btn.isChecked()
        new_priority = "urgent" if new_starred else "medium"
        self.task_priority_changed.emit(self.task.id, new_priority)

    def _on_location_clicked(self):
        if self.task.has_anchor:
            self.open_anchor_requested.emit(self.task.anchor)

    def mouseDoubleClickEvent(self, event):
        if self.task.has_anchor:
            self.open_anchor_requested.emit(self.task.anchor)
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #1E1E22;
                border: 1px solid #323238;
                color: #EDEDED;
                padding: 4px;
                border-radius: 6px;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 4px;
                font-size: 12px;
            }
            QMenu::item:selected {
                background: #0078D4;
                color: #FFFFFF;
            }
        """)

        act_toggle = menu.addAction(
            line_icon("back" if self.task.is_done else "check"),
            "Вернуть в активные" if self.task.is_done else "Отметить как выполненную"
        )
        act_toggle.triggered.connect(
            lambda: self.task_status_changed.emit(self.task.id, "todo" if self.task.is_done else "done")
        )

        is_starred = self.task.priority in ("urgent", "high")
        act_star = menu.addAction(line_icon("star"), "Снять отметку важности" if is_starred else "Отметить как важную")
        act_star.triggered.connect(lambda: self.task_priority_changed.emit(
            self.task.id, "medium" if is_starred else "urgent"
        ))

        status_menu = menu.addMenu("Статус")
        for s_key, s_label in STATUSES.items():
            act = status_menu.addAction(s_label)
            if self.task.status == s_key:
                act.setEnabled(False)
            act.triggered.connect(
                lambda checked=False, sk=s_key: self.task_status_changed.emit(self.task.id, sk)
            )

        menu.addSeparator()

        if self.task.has_anchor:
            act_goto = menu.addAction(line_icon("code"), "Перейти к привязке в проекте")
            act_goto.triggered.connect(self._on_location_clicked)
            act_unanchor = menu.addAction(line_icon("close"), "Снять привязку с проекта")
            act_unanchor.triggered.connect(
                lambda: self.task_unanchor_requested.emit(self.task.id)
            )

        act_rebind = menu.addAction(
            line_icon("bookmark"),
            "Перепривязать к текущему месту" if self.task.has_anchor
            else "Привязать к текущему месту",
        )
        act_rebind.triggered.connect(lambda: self.task_rebind_requested.emit(self.task.id))

        if self.task.source == "scenario":
            act_scenario = menu.addAction(line_icon("scenario"), "Открыть фразу в сценарии")
            act_scenario.triggered.connect(
                lambda: self.scenario_requested.emit(self.task.title)
            )

        act_copy = menu.addAction(line_icon("copy"), "Копировать текст задачи")
        act_copy.triggered.connect(lambda: QtWidgets.QApplication.clipboard().setText(self.task.title))

        menu.addSeparator()

        act_del = menu.addAction(line_icon("trash"), "Удалить задачу")
        act_del.triggered.connect(lambda: self.task_delete_requested.emit(self.task.id))

        menu.exec(event.globalPos())


@designer_form
class TodoPanel(QtWidgets.QWidget):
    open_location_requested = pyqtSignal(str, int)
    open_anchor_requested = pyqtSignal(object)
    scenario_requested = pyqtSignal(str)
    task_count_changed = pyqtSignal(int, bool)

    def __init__(self, main_window=None, parent=None):
        q_parent = parent if isinstance(parent, QtWidgets.QWidget) else (
            main_window if isinstance(main_window, QtWidgets.QWidget) else None
        )
        super().__init__(q_parent)
        self.main_window = main_window
        self.setObjectName("todoPanel")

        self.root_path: Optional[Path] = None
        self.task_store: TaskStore = TaskStore(None)
        self.completed_collapsed: bool = False

        self._build_ui()

    def _build_ui(self):
        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 10)
        main_layout.setSpacing(10)

        header_layout = QtWidgets.QVBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(2)

        top_row = QtWidgets.QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        title_lbl = QtWidgets.QLabel("Задачи")
        title_lbl.setStyleSheet("font-size: 23px; font-weight: 700; color: #F4F6FA;")
        top_row.addWidget(title_lbl)

        top_row.addStretch()

        self.btn_refresh = QtWidgets.QToolButton()
        self.btn_refresh.setToolTip("Обновить задачи")
        set_line_icon(self.btn_refresh, "refresh", size=14)
        self.btn_refresh.setObjectName("msGhostBtn")
        self.btn_refresh.clicked.connect(self.refresh_tasks)
        top_row.addWidget(self.btn_refresh)

        self.btn_more = QtWidgets.QToolButton()
        self.btn_more.setToolTip("Дополнительно")
        set_line_icon(self.btn_more, "more", size=14)
        self.btn_more.setObjectName("msGhostBtn")
        self.btn_more.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self._build_more_menu()
        top_row.addWidget(self.btn_more)

        header_layout.addLayout(top_row)

        self.subtitle_lbl = QtWidgets.QLabel(self._get_formatted_date())
        self.subtitle_lbl.setStyleSheet("font-size: 11px; color: #9E9EA7;")
        header_layout.addWidget(self.subtitle_lbl)

        main_layout.addLayout(header_layout)

        self.add_capsule = QtWidgets.QFrame()
        self.add_capsule.setObjectName("addCapsule")
        self.add_capsule.setStyleSheet("""
            QFrame#addCapsule {
                background: #232328;
                border: 1px solid #33333C;
                border-radius: 8px;
                padding: 4px 6px;
            }
            QFrame#addCapsule:focus-within {
                background: #28282E;
                border: 1px solid #0078D4;
            }
        """)
        add_layout = QtWidgets.QVBoxLayout(self.add_capsule)
        add_layout.setContentsMargins(6, 4, 6, 4)
        add_layout.setSpacing(6)

        input_row = QtWidgets.QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(8)

        add_button = QtWidgets.QToolButton()
        add_button.setObjectName("msGhostBtn")
        add_button.setToolTip("Добавить задачу")
        add_button.setAccessibleName("Добавить задачу")
        set_line_icon(add_button, "add", size=20)
        add_button.clicked.connect(self._create_quick_task)
        input_row.addWidget(add_button)

        self.input_task_title = QtWidgets.QLineEdit()
        self.input_task_title.setPlaceholderText("Добавить задачу (Enter)...")
        self.input_task_title.setStyleSheet("""
            QLineEdit {
                background: transparent;
                border: none;
                color: #EDEDED;
                font-size: 13px;
                padding: 2px 0;
            }
            QLineEdit:focus { border: none; }
        """)
        self.input_task_title.returnPressed.connect(self._create_quick_task)
        input_row.addWidget(self.input_task_title, 1)

        self.add_star_btn = StarButton(starred=False, parent=self.add_capsule)
        self.add_star_btn.setToolTip("Сделать новую задачу важной")
        input_row.addWidget(self.add_star_btn)

        self.btn_pin = QtWidgets.QToolButton()
        self.btn_pin.setObjectName("msGhostBtn")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setChecked(True)
        self.btn_pin.setIconSize(QtCore.QSize(16, 16))
        set_line_icon(self.btn_pin, "bookmark")
        self.btn_pin.setToolTip(
            "Привязать новую задачу к текущему месту в проекте (объект кода, строка, страница)"
        )
        self.btn_pin.toggled.connect(lambda _state: self._refresh_anchor_hint())
        input_row.addWidget(self.btn_pin)

        add_layout.addLayout(input_row)

        self.anchor_hint = QtWidgets.QLabel("")
        self.anchor_hint.setObjectName("taskAnchorHint")
        self.anchor_hint.setWordWrap(True)
        self.anchor_hint.setStyleSheet(
            "color: #8E8E98; font-size: 10px; background: transparent;"
        )
        add_layout.addWidget(self.anchor_hint)
        self._refresh_anchor_hint()

        main_layout.addWidget(self.add_capsule)

        self.scroll_area = QtWidgets.QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll_area.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self.cards_container = QtWidgets.QWidget()
        self.cards_container.setObjectName("cardsContainer")
        self.cards_container.setStyleSheet("QWidget#cardsContainer { background: transparent; }")
        self.cards_layout = QtWidgets.QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 4, 0, 4)
        self.cards_layout.setSpacing(6)

        self.scroll_area.setWidget(self.cards_container)
        main_layout.addWidget(self.scroll_area, 1)

        # Ghost buttons general styling
        self.setStyleSheet("""
            QToolButton#msGhostBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 4px;
            }
            QToolButton#msGhostBtn::menu-indicator { image: none; width: 0; }
            QToolButton#msGhostBtn:hover, QToolButton#msGhostBtn:focus {
                background: #27272D;
                border-color: #383842;
            }
        """)

    def _get_formatted_date(self) -> str:
        days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
        months = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
        now = datetime.datetime.now()
        day_str = days[now.weekday()]
        return f"{day_str}, {now.day} {months[now.month - 1]}"

    def _build_more_menu(self):
        menu = QtWidgets.QMenu(self.btn_more)
        menu.setStyleSheet(self._menu_style())

        act_md = menu.addAction(line_icon("document"), "Экспорт в Markdown (TODO.md)")
        act_md.triggered.connect(self._export_markdown)

        act_json = menu.addAction(line_icon("code"), "Экспорт в JSON")
        act_json.triggered.connect(self._export_json)

        menu.addSeparator()

        act_clear_done = menu.addAction(line_icon("trash"), "Удалить выполненные задачи")
        act_clear_done.triggered.connect(self._clear_done_tasks)

        self.btn_more.setMenu(menu)

    def _menu_style(self) -> str:
        return """
            QMenu {
                background: #1E1E22;
                border: 1px solid #323238;
                color: #EDEDED;
                padding: 4px;
                border-radius: 6px;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 4px;
                font-size: 12px;
            }
            QMenu::item:selected {
                background: #0078D4;
                color: #FFFFFF;
            }
        """

    def set_project(self, project_root: Optional[str | Path]):
        self.root_path = Path(project_root).resolve() if project_root else None
        self.task_store.set_root(str(self.root_path) if self.root_path else None)
        # Метки задач подтягиваются к текущему коду проекта.
        self.task_store.sync_anchors()
        self._refresh_anchor_hint()
        self._render_tasks()

    def refresh_tasks(self):
        if self.root_path and self.root_path.is_dir():
            previous_tasks = list(self.task_store.tasks)
            previous_error = self.task_store.error
            self.task_store.load()
            self.task_store.sync_anchors()
            if self.task_store.tasks == previous_tasks and self.task_store.error == previous_error:
                return
        self._refresh_anchor_hint()
        self._render_tasks()

    def _capture_anchor(self) -> Optional[TaskAnchor]:
        """Текущее место в проекте для новой задачи (если привязка включена)."""
        if not self.btn_pin.isChecked():
            return None
        window = self.main_window
        if window is None or not hasattr(window, "capture_task_anchor"):
            return None
        try:
            anchor = window.capture_task_anchor()
        except Exception:
            logger.exception("Не удалось определить место задачи в проекте")
            return None
        return anchor if isinstance(anchor, TaskAnchor) and anchor.has_target() else None

    def _refresh_anchor_hint(self) -> None:
        """Показать, к какому месту проекта привяжется новая задача."""
        if not hasattr(self, "anchor_hint"):
            return
        anchor = self._capture_anchor()
        if anchor is not None:
            self.anchor_hint.setText(f"Метка: {anchor.label}")
            self.anchor_hint.setToolTip(anchor.describe)
            self.anchor_hint.setStyleSheet(
                "color: #7EE787; font-size: 10px; background: transparent;"
            )
        else:
            self.anchor_hint.setText("Без привязки к месту в проекте")
            self.anchor_hint.setToolTip(
                "Откройте файл или документ и включите метку, чтобы задача привязалась к объекту кода"
            )
            self.anchor_hint.setStyleSheet(
                "color: #8E8E98; font-size: 10px; background: transparent;"
            )

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_anchor_hint()

    def _create_quick_task(self):
        title = self.input_task_title.text().strip()
        if not title:
            return

        priority = "urgent" if self.add_star_btn.isChecked() else "medium"
        anchor = self._capture_anchor()
        if self.root_path is None:
            self.input_task_title.setToolTip(
                f"Откройте проект — задачи сохраняются в {PROJECT_FOLDER}/tasks.json"
            )
            return
        self.task_store.add(
            title=title,
            priority=priority,
            source="manual",
            tag="TASK",
            anchor=anchor,
        )

        if self.task_store.error:
            self.input_task_title.setToolTip(self.task_store.error)
            return
        self.input_task_title.setToolTip("")
        self.input_task_title.clear()
        self.add_star_btn.setChecked(False)
        self._refresh_anchor_hint()
        self._render_tasks()

    def _on_task_status_changed(self, task_id: str, status: str):
        self.task_store.set_status(task_id, status)
        self._render_tasks()

    def _on_task_priority_changed(self, task_id: str, priority: str):
        self.task_store.update(task_id, priority=priority)
        self._render_tasks()

    def _on_task_delete_requested(self, task_id: str):
        self.task_store.remove(task_id)
        self._render_tasks()

    def _on_task_rebind_requested(self, task_id: str):
        """Перепривязать существующую задачу к месту в редакторе."""
        anchor = self._capture_anchor()
        if anchor is None:
            self.input_task_title.setToolTip(
                "Откройте файл или документ, чтобы привязать задачу к этому месту"
            )
            return
        self.task_store.set_anchor(task_id, anchor)
        self._render_tasks()

    def _on_task_unanchor_requested(self, task_id: str):
        self.task_store.set_anchor(task_id, None)
        self._render_tasks()

    def _open_scenario_phrase(self, title: str):
        window = self.main_window
        panel = getattr(window, "scenario_panel", None) if window is not None else None
        bar = getattr(window, "activity_bar", None) if window is not None else None
        if panel is None or bar is None:
            return
        bar.set_activity("scenario")
        panel.focus_phrase(title)

    def _jump_to_task_anchor(self, anchor: TaskAnchor):
        if not isinstance(anchor, TaskAnchor) or not anchor.has_target():
            return
        # Объект кода мог переместиться: сначала подтягиваем метку по имени.
        refresh_anchor(self.root_path, anchor)
        self.open_anchor_requested.emit(anchor)
        if self.main_window and hasattr(self.main_window, "open_task_anchor"):
            self.main_window.open_task_anchor(anchor, self.root_path)
            return
        if anchor.kind == "code":
            abs_path = resolve_anchor_path(self.root_path, anchor)
            self._jump_to_location(abs_path, max(1, anchor.line or 1))
        elif anchor.is_symbol:
            abs_path = resolve_anchor_path(self.root_path, anchor)
            if abs_path:
                self._jump_to_location(abs_path, max(1, anchor.line or 1))

    def _jump_to_location(self, file_rel_or_abs: str, line: int):
        if not file_rel_or_abs:
            return
        abs_path = (self.root_path / file_rel_or_abs).resolve() if self.root_path else Path(file_rel_or_abs).resolve()
        line = max(1, line)
        self.open_location_requested.emit(str(abs_path), line)
        if self.main_window and hasattr(self.main_window, "open_analysis_location"):
            self.main_window.open_analysis_location(str(abs_path), line)

    def _toggle_completed_section(self):
        self.completed_collapsed = not self.completed_collapsed
        self._render_tasks()

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout():
                self._clear_layout(item.layout())

    def _render_tasks(self):
        self._clear_layout(self.cards_layout)

        all_tasks = list(self.task_store.tasks)
        active_count = sum(1 for t in all_tasks if not t.is_done)
        has_urgent = any(t.priority in ("urgent", "high") and not t.is_done for t in all_tasks)

        self.task_count_changed.emit(active_count, has_urgent)

        ordered = list(all_tasks)
        ordered.sort(key=lambda t: t.sort_key)

        active_tasks = [t for t in ordered if not t.is_done]
        done_tasks = [t for t in ordered if t.is_done]

        for t in active_tasks:
            card = TaskCardWidget(t, parent=self.cards_container)
            card.task_status_changed.connect(self._on_task_status_changed)
            card.task_priority_changed.connect(self._on_task_priority_changed)
            card.task_delete_requested.connect(self._on_task_delete_requested)
            card.task_rebind_requested.connect(self._on_task_rebind_requested)
            card.task_unanchor_requested.connect(self._on_task_unanchor_requested)
            card.open_anchor_requested.connect(self._jump_to_task_anchor)
            card.scenario_requested.connect(self._open_scenario_phrase)
            self.cards_layout.addWidget(card)

        if done_tasks:
            done_header_btn = QtWidgets.QPushButton()
            set_line_icon(done_header_btn, "chevron-right" if self.completed_collapsed else "chevron-down", size=16)
            done_header_btn.setText("Завершено")
            done_header_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            done_header_btn.setStyleSheet("""
                QPushButton {
                    background: transparent;
                    color: #8E8E98;
                    border: none;
                    text-align: left;
                    font-size: 12px;
                    font-weight: 600;
                    padding: 8px 4px 4px 4px;
                }
                QPushButton:hover {
                    color: #D4D4D8;
                }
            """)
            done_header_btn.clicked.connect(self._toggle_completed_section)
            self.cards_layout.addWidget(done_header_btn)

            if not self.completed_collapsed:
                for t in done_tasks:
                    card = TaskCardWidget(t, parent=self.cards_container)
                    card.task_status_changed.connect(self._on_task_status_changed)
                    card.task_priority_changed.connect(self._on_task_priority_changed)
                    card.task_delete_requested.connect(self._on_task_delete_requested)
                    card.task_rebind_requested.connect(self._on_task_rebind_requested)
                    card.task_unanchor_requested.connect(self._on_task_unanchor_requested)
                    card.open_anchor_requested.connect(self._jump_to_task_anchor)
                    card.scenario_requested.connect(self._open_scenario_phrase)
                    self.cards_layout.addWidget(card)

        if not active_tasks and not done_tasks:
            empty_frame = QtWidgets.QFrame()
            empty_l = QtWidgets.QVBoxLayout(empty_frame)
            empty_l.setContentsMargins(20, 40, 20, 40)
            empty_l.setSpacing(10)
            empty_l.setAlignment(Qt.AlignmentFlag.AlignCenter)

            icon_lbl = QtWidgets.QLabel()
            icon_lbl.setPixmap(line_icon("checklist", "#78B9FF").pixmap(38, 38))
            icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_l.addWidget(icon_lbl)

            msg_title = QtWidgets.QLabel("Список задач пуст")
            msg_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            msg_title.setStyleSheet("color: #EDEDED; font-size: 14px; font-weight: 600;")
            empty_l.addWidget(msg_title)

            msg_desc = QtWidgets.QLabel("Добавьте задачу, чтобы спланировать работу.")
            msg_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            msg_desc.setWordWrap(True)
            msg_desc.setStyleSheet("color: #71717A; font-size: 12px;")
            empty_l.addWidget(msg_desc)

            self.cards_layout.addWidget(empty_frame)

        self.cards_layout.addStretch(1)

    def _export_markdown(self):
        default_path = (self.root_path / "TODO.md") if self.root_path else Path("TODO.md")
        fp, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Экспорт задач в Markdown", str(default_path), "Markdown Files (*.md);;All Files (*)"
        )
        if fp:
            self.task_store.export_markdown(filepath=fp, include_done=True)
            QtWidgets.QMessageBox.information(self, "Экспорт завершён", f"Задачи успешно экспортированы в {Path(fp).name}")

    def _export_json(self):
        default_path = (self.root_path / "tasks_export.json") if self.root_path else Path("tasks_export.json")
        fp, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Экспорт задач в JSON", str(default_path), "JSON Files (*.json);;All Files (*)"
        )
        if fp:
            self.task_store.export_json(filepath=fp)
            QtWidgets.QMessageBox.information(self, "Экспорт завершён", f"Задачи успешно экспортированы в {Path(fp).name}")

    def _clear_done_tasks(self):
        cleared = self.task_store.clear_done()
        self._render_tasks()
        QtWidgets.QMessageBox.information(self, "Очистка", f"Удалено выполненных задач: {cleared}")
