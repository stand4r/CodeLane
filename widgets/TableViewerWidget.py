"""High-performance Table Viewer for PyScribe.

Supports CSV, TSV, DSV, Excel (.xlsx, .xlsm), and tabular text data.
Features:
- Fast virtual QAbstractTableModel supporting 100,000+ rows smoothly.
- Live search and row filtering with match counter.
- Intelligent column sorting (detects numeric, date, and text types).
- Multi-sheet support for Excel workbooks.
- Automatic or manual delimiter selection (comma, semicolon, tab, pipe).
- Multi-encoding support (UTF-8, Windows-1251, CP866, Latin-1).
- First row as header toggle.
- Selection statistics (Count, Sum, Average, Min, Max for numeric cells).
- Copy options (Cell, TSV, CSV, Row).
- Export to CSV or JSON.
- Seamless toggle to text/code editor.
"""
from __future__ import annotations
from ui.designer import designer_form

import csv
import io
from itertools import islice
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt6 import QtCore, QtGui, QtWidgets


def _parse_number(val: str) -> Optional[float]:
    """Try to parse a string value into a float, supporting comma decimals."""
    if not val or not isinstance(val, str):
        return None
    s = val.strip().replace(" ", "").replace("\u00a0", "")
    if not s:
        return None
    # Support European style 1.234,56 or 1234,56
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    elif "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


class TableViewModel(QtCore.QAbstractTableModel):
    """Virtual model for tabular rows and columns."""

    def __init__(self, headers: List[str], rows: List[List[str]], parent=None):
        super().__init__(parent)
        self._raw_headers = list(headers)
        self._raw_rows = rows
        self._sort_column = -1
        self._sort_keys = {}
        # Normalize column counts across all rows
        self._col_count = max(len(self._raw_headers), max((len(r) for r in self._raw_rows), default=0))
        if len(self._raw_headers) < self._col_count:
            self._raw_headers.extend([f"Колонка {i + 1}" for i in range(len(self._raw_headers), self._col_count)])

    def matches(self, row, needle):
        return any(needle in str(value).casefold() for value in self._raw_rows[row])

    def sort_key(self, index):
        row, col = index.row(), index.column()
        if col != self._sort_column:
            self._sort_column = col
            self._sort_keys.clear()
        if row not in self._sort_keys:
            self._sort_keys[row] = self.data(index, QtCore.Qt.ItemDataRole.UserRole)
        return self._sort_keys[row]

    def rowCount(self, parent=QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._raw_rows)

    def columnCount(self, parent=QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return self._col_count

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        if r < 0 or r >= len(self._raw_rows) or c < 0 or c >= self._col_count:
            return None

        row = self._raw_rows[r]
        val = row[c] if c < len(row) else ""
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            return str(val)
        if role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            num = _parse_number(val)
            if num is not None:
                return int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            return int(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        if role == QtCore.Qt.ItemDataRole.ToolTipRole:
            return str(val)
        if role == QtCore.Qt.ItemDataRole.UserRole:
            # Used for sorting: return float if numeric, else lowercase string
            num = _parse_number(val)
            return (0, num) if num is not None else (1, str(val).lower())
        return None

    def headerData(self, section: int, orientation: QtCore.Qt.Orientation, role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> Any:
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if orientation == QtCore.Qt.Orientation.Horizontal:
                if 0 <= section < len(self._raw_headers):
                    return self._raw_headers[section]
                return f"Колонка {section + 1}"
            return str(section + 1)
        if role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            return int(QtCore.Qt.AlignmentFlag.AlignCenter)
        return None

    def get_row(self, row: int) -> List[str]:
        if 0 <= row < len(self._raw_rows):
            values = self._raw_rows[row]
            return list(values) + [""] * (self._col_count - len(values))
        return []

    def get_headers(self) -> List[str]:
        return list(self._raw_headers)

    def get_all_rows(self) -> List[List[str]]:
        return [self.get_row(i) for i in range(len(self._raw_rows))]


class TableSortFilterProxy(QtCore.QSortFilterProxyModel):
    """Proxy model for search filtering and typed sorting."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._filter_text = ""
        self.setSortRole(QtCore.Qt.ItemDataRole.UserRole)
        self.setDynamicSortFilter(True)

    def set_filter_query(self, text: str):
        needle = text.strip().casefold()
        if needle == self._filter_text:
            return
        self._filter_text = needle
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QtCore.QModelIndex) -> bool:
        if not self._filter_text:
            return True
        model = self.sourceModel()
        if not model:
            return True
        return model.matches(source_row, self._filter_text)

    def lessThan(self, left: QtCore.QModelIndex, right: QtCore.QModelIndex) -> bool:
        model = self.sourceModel()
        left_data, right_data = model.sort_key(left), model.sort_key(right)
        if left_data is None or right_data is None:
            return super().lessThan(left, right)
        return left_data < right_data


@designer_form
class TableViewerWidget(QtWidgets.QWidget):
    """Full-featured viewer widget for tables (CSV, TSV, Excel)."""

    open_editor_requested = QtCore.pyqtSignal(str)

    def __init__(self, file_path: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.file_path: Optional[str] = str(Path(file_path).resolve()) if file_path else None
        self.setObjectName("tableViewer")

        self.sheets_data: Dict[str, Optional[List[List[str]]]] = {}
        self.current_sheet: str = ""
        self.first_row_as_header = True
        self.current_delimiter = "auto"
        self.current_encoding = "utf-8"

        self.source_model: Optional[TableViewModel] = None
        self.proxy_model: Optional[TableSortFilterProxy] = None

        self._filter_timer = QtCore.QTimer(self, singleShot=True, interval=170)
        self._filter_timer.timeout.connect(self._apply_search_filter)
        self._stats_timer = QtCore.QTimer(self, singleShot=True, interval=8)
        self._stats_timer.timeout.connect(self._next_stats)
        self._build_ui()
        if self.file_path:
            self.load_table(self.file_path)

    # UI Building
    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Toolbar
        toolbar = QtWidgets.QWidget()
        toolbar.setObjectName("tableToolbar")
        t_layout = QtWidgets.QHBoxLayout(toolbar)
        t_layout.setContentsMargins(8, 4, 8, 4)
        t_layout.setSpacing(6)

        # Search
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setObjectName("tableSearch")
        self.search_edit.setPlaceholderText("Поиск по таблице… (Ctrl+F)")
        self.search_edit.setFixedWidth(200)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_text)
        t_layout.addWidget(self.search_edit)

        self.match_count_lbl = QtWidgets.QLabel("")
        self.match_count_lbl.setObjectName("focusCaption")
        t_layout.addWidget(self.match_count_lbl)

        t_layout.addWidget(self._separator())

        # Delimiter selector
        self.delim_label = QtWidgets.QLabel("Разделитель:")
        t_layout.addWidget(self.delim_label)
        self.delim_combo = QtWidgets.QComboBox()
        self.delim_combo.addItem("Авто", "auto")
        self.delim_combo.addItem("Запятая (,)", ",")
        self.delim_combo.addItem("Точка с запятой (;)", ";")
        self.delim_combo.addItem("Табуляция (⇥)", "\t")
        self.delim_combo.addItem("Символ pipe (|)", "|")
        self.delim_combo.currentIndexChanged.connect(self._on_delim_changed)
        t_layout.addWidget(self.delim_combo)

        # Encoding selector
        self.enc_label = QtWidgets.QLabel("Кодировка:")
        t_layout.addWidget(self.enc_label)
        self.enc_combo = QtWidgets.QComboBox()
        self.enc_combo.addItem("UTF-8", "utf-8")
        self.enc_combo.addItem("Windows-1251", "cp1251")
        self.enc_combo.addItem("CP866", "cp866")
        self.enc_combo.addItem("Latin-1", "latin-1")
        self.enc_combo.currentIndexChanged.connect(self._on_encoding_changed)
        t_layout.addWidget(self.enc_combo)

        t_layout.addWidget(self._separator())

        # Header toggle
        self.header_btn = QtWidgets.QToolButton()
        self.header_btn.setText("Заголовок")
        self.header_btn.setCheckable(True)
        self.header_btn.setChecked(True)
        self.header_btn.setToolTip("Использовать первую строку как имена колонок")
        self.header_btn.toggled.connect(self._on_header_toggled)
        t_layout.addWidget(self.header_btn)

        # Resize columns
        self.fit_cols_btn = QtWidgets.QToolButton()
        self.fit_cols_btn.setText("Ширина колонок")
        self.fit_cols_btn.setToolTip("Автоматически выровнять ширину колонок по содержимому")
        self.fit_cols_btn.clicked.connect(self.resize_columns_to_contents)
        t_layout.addWidget(self.fit_cols_btn)

        t_layout.addStretch()

        # Export button
        self.export_btn = QtWidgets.QToolButton()
        self.export_btn.setText("Экспорт ▾")
        self.export_btn.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        export_menu = QtWidgets.QMenu(self.export_btn)
        act_exp_csv = export_menu.addAction("Экспорт в CSV…")
        act_exp_csv.triggered.connect(self.export_to_csv)
        act_exp_json = export_menu.addAction("Экспорт в JSON…")
        act_exp_json.triggered.connect(self.export_to_json)
        self.export_btn.setMenu(export_menu)
        t_layout.addWidget(self.export_btn)

        # Open in code/text editor
        self.open_editor_btn = QtWidgets.QToolButton()
        self.open_editor_btn.setText("Открыть как текст")
        self.open_editor_btn.setToolTip("Переключить просмотр на текстовый редактор")
        self.open_editor_btn.clicked.connect(self._request_open_in_editor)
        t_layout.addWidget(self.open_editor_btn)

        from widgets.FocusWorkbench import toolbar_viewport
        root.addWidget(toolbar_viewport(toolbar))

        value_row = QtWidgets.QHBoxLayout()
        value_row.setContentsMargins(8, 3, 8, 3)
        self.cell_label = QtWidgets.QLabel("—")
        self.cell_label.setMinimumWidth(44)
        self.cell_value = QtWidgets.QLineEdit()
        self.cell_value.setReadOnly(True)
        self.cell_value.setPlaceholderText("Значение выбранной ячейки")
        self.cell_value.setAccessibleName("Значение ячейки")
        value_row.addWidget(self.cell_label)
        value_row.addWidget(self.cell_value, 1)
        root.addLayout(value_row)

        # 2. Main Table View
        self.table_view = QtWidgets.QTableView()
        self.table_view.setObjectName("mainTableView")
        self.table_view.setAlternatingRowColors(True)
        self.table_view.horizontalHeader().setSortIndicator(-1, QtCore.Qt.SortOrder.AscendingOrder)
        self.table_view.horizontalHeader().setSortIndicatorClearable(True)
        self.table_view.horizontalHeader().setResizeContentsPrecision(80)
        self.table_view.setSortingEnabled(True)
        self.table_view.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table_view.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectItems)
        self.table_view.horizontalHeader().setSectionsMovable(True)
        self.table_view.horizontalHeader().setStretchLastSection(False)
        self.table_view.verticalHeader().setDefaultSectionSize(24)
        self.table_view.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.table_view.customContextMenuRequested.connect(self._show_context_menu)
        root.addWidget(self.table_view, 1)

        # 3. Sheet Bar (for multi-sheet Excel files)
        self.sheet_tab_bar = QtWidgets.QTabBar()
        self.sheet_tab_bar.setDocumentMode(True)
        self.sheet_tab_bar.setShape(QtWidgets.QTabBar.Shape.RoundedSouth)
        self.sheet_tab_bar.currentChanged.connect(self._on_sheet_changed)
        self.sheet_tab_bar.setVisible(False)
        root.addWidget(self.sheet_tab_bar)

        # 4. Status Bar
        self.status_bar = QtWidgets.QWidget()
        self.status_bar.setObjectName("tableStatus")
        s_layout = QtWidgets.QHBoxLayout(self.status_bar)
        s_layout.setContentsMargins(8, 2, 8, 2)
        self.status_left = QtWidgets.QLabel("Готово")
        self.status_right = QtWidgets.QLabel("")
        for label in (self.status_left, self.status_right):
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        s_layout.addWidget(self.status_left, 2)
        s_layout.addWidget(self.status_right, 3)
        root.addWidget(self.status_bar)

        # Keyboard shortcuts
        shortcut = QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Find, self, activated=self.search_edit.setFocus)
        shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut = QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Copy, self.table_view, activated=self.copy_selection)
        shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)

    @staticmethod
    def _separator() -> QtWidgets.QFrame:
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        line.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
        line.setObjectName("viewerSeparator")
        return line

    # Data Loading
    def _start_table_loading(self, message):
        from widgets.LoadingSpinner import LoadingOverlay
        if not hasattr(self, '_loading_overlay'):
            self._loading_overlay = LoadingOverlay(self)
            self._loading_overlay.setAttribute(
                QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
            )
        self._loading_overlay.start(message)

    def _stop_table_loading(self):
        if hasattr(self, '_loading_overlay'):
            self._loading_overlay.stop()

    def _table_load_failed(self, generation, error):
        if generation != self._load_generation:
            return
        self._stop_table_loading()
        self._show_error(f"Ошибка загрузки таблицы: {error}")

    def load_table(self, file_path: str):
        """Load tabular data from file (CSV, TSV, XLSX)."""
        self.file_path = str(Path(file_path).resolve())
        suffix = Path(self.file_path).suffix.lower()

        is_excel = suffix in {".xlsx", ".xlsm"}
        self.open_editor_btn.setVisible(not is_excel)
        self.delim_label.setVisible(not is_excel)
        self.delim_combo.setVisible(not is_excel)
        self.enc_label.setVisible(not is_excel)
        self.enc_combo.setVisible(not is_excel)

        if is_excel:
            self._load_excel_file(self.file_path)
        else:
            self._load_csv_file(self.file_path)

    def _load_csv_file(self, file_path: str):
        from services.background import run_async
        generation = getattr(self, '_load_generation', 0) + 1
        self._load_generation = generation
        encoding, delimiter = self.current_encoding, self.current_delimiter

        def read():
            raw_bytes = Path(file_path).read_bytes()
            text = TableViewerWidget._decode_bytes(raw_bytes, encoding)
            return TableViewerWidget._parse_csv_text(text, delimiter)

        try:
            if Path(file_path).stat().st_size < 1_000_000:
                self._csv_loaded(generation, file_path, read())
                return
        except Exception as exc:
            self._table_load_failed(generation, str(exc))
            return
        self._start_table_loading("Загрузка таблицы…")
        run_async(read,
                  on_done=lambda rows: self._csv_loaded(generation, file_path, rows),
                  on_error=lambda error: self._table_load_failed(generation, error),
                  parent=self)

    def _csv_loaded(self, generation, file_path, rows):
        if generation != self._load_generation:
            return
        try:
            sheet_name = Path(file_path).stem
            self.sheets_data = {sheet_name: rows}
            self.current_sheet = sheet_name

            self.sheet_tab_bar.setVisible(False)
            self._display_sheet_data(rows)
            self._update_status_left(f"Файл: {Path(file_path).name} · CSV · {len(rows):,} строк")
        except Exception as exc:
            self._show_error(f"Ошибка загрузки CSV таблицы: {exc}")
        finally:
            self._stop_table_loading()

    @staticmethod
    def _read_sheet(sheet):
        rows = []
        for row in sheet.iter_rows(values_only=True):
            end = len(row)
            while end and row[end - 1] is None:
                end -= 1
            rows.append(["" if value is None else str(value) for value in row[:end]])
        return rows

    def _load_excel_file(self, file_path: str):
        from services.background import run_async
        generation = getattr(self, '_load_generation', 0) + 1
        self._load_generation = generation

        def read():
            import openpyxl
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            try:
                sheets = {}
                budget = 50000
                for sheet in wb.worksheets:
                    cells = (sheet.max_row or 1) * (sheet.max_column or 1)
                    if sheets and (not sheet.max_row or cells > budget):
                        sheets[sheet.title] = None
                    else:
                        sheets[sheet.title] = TableViewerWidget._read_sheet(sheet)
                        budget -= cells
                return sheets
            finally:
                wb.close()

        self._start_table_loading("Загрузка книги Excel…")
        run_async(read,
                  on_done=lambda sheets: self._excel_loaded(generation, file_path, sheets),
                  on_error=lambda error: self._table_load_failed(generation, error),
                  parent=self)

    def _excel_loaded(self, generation, file_path, sheets):
        if generation != self._load_generation:
            return
        try:
            self.sheets_data = sheets or {"Sheet1": []}
            self.sheet_tab_bar.blockSignals(True)
            while self.sheet_tab_bar.count() > 0:
                self.sheet_tab_bar.removeTab(0)
            for name in self.sheets_data:
                self.sheet_tab_bar.addTab(name)
            self.sheet_tab_bar.blockSignals(False)
            self.sheet_tab_bar.setVisible(len(self.sheets_data) > 1)
            first_sheet = next(iter(self.sheets_data))
            self.current_sheet = first_sheet
            rows = self.sheets_data[first_sheet]
            self._display_sheet_data(rows)
            self._update_status_left(f"Файл: {Path(file_path).name} · Excel · Листов: {len(self.sheets_data)} · {len(rows):,} строк")
        except Exception as exc:
            self._show_error(f"Ошибка чтения Excel файла: {exc}")
        finally:
            self._stop_table_loading()

    @staticmethod
    def _decode_bytes(data: bytes, preferred_enc: str) -> str:
        if data.startswith(b"\xef\xbb\xbf"):
            return data.decode("utf-8-sig", errors="replace")
        encodings = [preferred_enc, "utf-8-sig", "utf-8", "cp1251", "latin-1"]
        for enc in encodings:
            try:
                return data.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
        return data.decode("utf-8", errors="replace")

    @staticmethod
    def _parse_csv_text(text: str, delimiter_setting: str) -> List[List[str]]:
        if not text.strip():
            return []

        delimiter = delimiter_setting
        if delimiter == "auto":
            delimiter = TableViewerWidget._detect_delimiter(text)

        rows = []
        try:
            return list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        except Exception:
            # Fallback simple split
            for line in text.splitlines():
                rows.append([c.strip() for c in line.split(delimiter)])
        return rows

    @staticmethod
    def _detect_delimiter(text: str) -> str:
        sample = "".join(islice(io.StringIO(text[:65536]), 30))
        try:
            sniffer = csv.Sniffer()
            dialect = sniffer.sniff(sample, delimiters=[",", ";", "\t", "|"])
            return dialect.delimiter
        except Exception:
            pass
        # Count frequency heuristics
        counts = {
            ",": sample.count(","),
            ";": sample.count(";"),
            "\t": sample.count("\t"),
            "|": sample.count("|"),
        }
        best = max(counts.items(), key=lambda kv: kv[1])
        return best[0] if best[1] > 0 else ","

    def _display_sheet_data(self, raw_rows: List[List[str]]):
        if not raw_rows:
            headers = ["Колонка 1"]
            data_rows = []
        elif self.first_row_as_header and len(raw_rows) > 0:
            headers = [c if c.strip() else f"Колонка {i + 1}" for i, c in enumerate(raw_rows[0])]
            data_rows = raw_rows[1:]
        else:
            max_c = max((len(r) for r in raw_rows), default=1)
            headers = [f"Колонка {i + 1}" for i in range(max_c)]
            data_rows = raw_rows

        self._stats_timer.stop()
        self._stats = None
        self.status_right.clear()
        self._current_cell(QtCore.QModelIndex())
        previous = self.source_model
        self.source_model = TableViewModel(headers, data_rows, self)
        if self.proxy_model is None:
            self.proxy_model = TableSortFilterProxy(self)
            self.table_view.setModel(self.proxy_model)
            selection = self.table_view.selectionModel()
            selection.selectionChanged.connect(self._on_selection_changed)
            selection.currentChanged.connect(self._current_cell)
        self.table_view.horizontalHeader().setSortIndicator(-1, QtCore.Qt.SortOrder.AscendingOrder)
        self.proxy_model.setSourceModel(self.source_model)
        if previous:
            previous.deleteLater()

        self._apply_search_filter()
        self.resize_columns_to_contents()

    def resize_columns_to_contents(self):
        """Fit columns to contents with reasonable upper limits."""
        if not self.proxy_model:
            return
        cols = self.proxy_model.columnCount()
        for col in range(min(150, cols)):
            self.table_view.resizeColumnToContents(col)
            width = self.table_view.columnWidth(col)
            self.table_view.setColumnWidth(col, max(60, min(360, width + 16)))

    def _current_cell(self, index):
        if not index.isValid():
            self.cell_label.setText("—")
            self.cell_value.clear()
            return
        source = self.proxy_model.mapToSource(index)
        column = source.column() + 1
        letters = ""
        while column:
            column, digit = divmod(column - 1, 26)
            letters = chr(65 + digit) + letters
        row = source.row() + 1 + int(self.first_row_as_header)
        self.cell_label.setText(f"{letters}{row}")
        self.cell_value.setText(str(source.data() or ""))
        self.cell_value.setCursorPosition(0)

    # Sheet / Delimiter / Encoding Handlers
    def _on_sheet_changed(self, index: int):
        sheet_name = self.sheet_tab_bar.tabText(index)
        if sheet_name not in self.sheets_data:
            return
        self.current_sheet = sheet_name
        generation = self._load_generation = self._load_generation + 1
        rows = self.sheets_data[sheet_name]
        if rows is not None:
            self._sheet_ready(generation, sheet_name, rows)
            return
        from services.background import run_async
        path = self.file_path
        self._display_sheet_data([])
        self._start_table_loading(f"Открываем лист {sheet_name}…")

        def read():
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            try:
                return TableViewerWidget._read_sheet(wb[sheet_name])
            finally:
                wb.close()

        run_async(read, lambda data: self._sheet_ready(generation, sheet_name, data),
                  lambda error: self._table_load_failed(generation, error), parent=self)

    def _sheet_ready(self, generation, sheet_name, rows):
        if generation != self._load_generation:
            return
        self._stop_table_loading()
        self.sheets_data[sheet_name] = rows
        self._display_sheet_data(rows)
        self._update_status_left(f"Лист: {sheet_name} · {len(rows):,} строк")

    def _on_delim_changed(self, index: int):
        self.current_delimiter = self.delim_combo.itemData(index) or "auto"
        if self.file_path and not self.file_path.lower().endswith((".xlsx", ".xlsm")):
            self._load_csv_file(self.file_path)

    def _on_encoding_changed(self, index: int):
        self.current_encoding = self.enc_combo.itemData(index) or "utf-8"
        if self.file_path and not self.file_path.lower().endswith((".xlsx", ".xlsm")):
            self._load_csv_file(self.file_path)

    def _on_header_toggled(self, checked: bool):
        self.first_row_as_header = checked
        if self.sheets_data.get(self.current_sheet) is not None:
            self._display_sheet_data(self.sheets_data[self.current_sheet])

    def _on_search_text(self, text: str):
        if text and self.source_model and self.source_model.rowCount() > 5000:
            self._filter_timer.start()
        else:
            self._apply_search_filter()

    def _apply_search_filter(self):
        self._filter_timer.stop()
        if not self.proxy_model:
            return
        query = self.search_edit.text()
        self.proxy_model.set_filter_query(query)
        total = self.source_model.rowCount() if self.source_model else 0
        filtered = self.proxy_model.rowCount()
        if query:
            self.match_count_lbl.setText(f"Найдено: {filtered:,} из {total:,}")
        else:
            self.match_count_lbl.setText(f"Строк: {total:,}")

    # Selection and Statistics
    def _on_selection_changed(self):
        self._stats_timer.stop()
        ranges = list(self.table_view.selectionModel().selection())
        count = sum(r.width() * r.height() for r in ranges)
        self.status_right.setToolTip("")
        self.status_right.setText(f"Выделено: {count:,} ячеек" if count else "")
        self._stats = self._statistics(ranges, count) if count else None
        if self._stats:
            self._next_stats()

    def _next_stats(self):
        info = next(self._stats)
        if info is None:
            self._stats_timer.start()
        else:
            self.status_right.setText(info)
            self.status_right.setToolTip(info)
            self._stats = None

    def _statistics(self, ranges, count):
        total = 0.0
        low, high = float("inf"), float("-inf")
        numeric = seen = 0
        for rect in ranges:
            for row in range(rect.top(), rect.bottom() + 1):
                source = self.proxy_model.mapToSource(self.proxy_model.index(row, 0))
                if not source.isValid():
                    continue
                values = self.source_model._raw_rows[source.row()]
                for value in values[rect.left():rect.right() + 1]:
                    number = _parse_number(value)
                    if number is not None:
                        numeric += 1
                        total += number
                        low, high = min(low, number), max(high, number)
                    seen += 1
                if seen >= 2000:
                    seen = 0
                    yield None
        info = f"Выделено: {count:,} ячеек"
        if numeric:
            info += (f"  ·  Сумма: {total:,.2f}  ·  Среднее: {total / numeric:,.2f}"
                     f"  ·  Мин: {low:,.2f}  ·  Макс: {high:,.2f}")
        yield info

    def _update_status_left(self, text: str):
        self.status_left.setText(text)
        self.status_left.setToolTip(text)

    def _show_error(self, message: str):
        self.status_left.setText(f"Ошибка: {message}")
        QtWidgets.QMessageBox.warning(self, "Ошибка таблицы", message)

    def _request_open_in_editor(self):
        if self.file_path:
            self.open_editor_requested.emit(self.file_path)

    # Copy and Context Menu
    def _show_context_menu(self, pos: QtCore.QPoint):
        menu = QtWidgets.QMenu(self)
        act_copy = menu.addAction("Копировать ячейку (Ctrl+C)")
        act_copy.triggered.connect(lambda: self.copy_selection())

        act_copy_tsv = menu.addAction("Копировать как TSV (для Excel)")
        act_copy_tsv.triggered.connect(lambda: self.copy_selection(delimiter="\t"))

        act_copy_csv = menu.addAction("Копировать как CSV")
        act_copy_csv.triggered.connect(lambda: self.copy_selection(delimiter=","))

        menu.addSeparator()
        act_copy_row = menu.addAction("Копировать всю строку")
        act_copy_row.triggered.connect(self.copy_current_row)

        act_select_all = menu.addAction("Выделить всё (Ctrl+A)")
        act_select_all.triggered.connect(self.table_view.selectAll)

        menu.exec(self.table_view.viewport().mapToGlobal(pos))

    def copy_selection(self, delimiter: str = "\t"):
        """Copy selected cells into clipboard formatted as tabular text."""
        selection = list(self.table_view.selectionModel().selection())
        if not selection:
            return
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=delimiter, lineterminator="\n")
        if len(selection) == 1:
            region = selection[0]
            for row in range(region.top(), region.bottom() + 1):
                index = self.proxy_model.mapToSource(self.proxy_model.index(row, 0))
                values = self.source_model.get_row(index.row())
                writer.writerow(values[region.left():region.right() + 1])
        else:
            # Keep disjoint ranges in visual row order, without building a QModelIndex per cell.
            ranges = {}
            for region in selection:
                for row in range(region.top(), region.bottom() + 1):
                    ranges.setdefault(row, []).append((region.left(), region.right()))
            for row, spans in sorted(ranges.items()):
                index = self.proxy_model.mapToSource(self.proxy_model.index(row, 0))
                values = self.source_model.get_row(index.row())
                writer.writerow(value for left, right in sorted(spans) for value in values[left:right + 1])
        QtWidgets.QApplication.clipboard().setText(output.getvalue().removesuffix("\n"))

    def copy_current_row(self):
        idx = self.table_view.currentIndex()
        if not idx.isValid() or not self.source_model:
            return
        src_row = self.proxy_model.mapToSource(idx).row() if self.proxy_model else idx.row()
        row_vals = self.source_model.get_row(src_row)
        QtWidgets.QApplication.clipboard().setText("\t".join(row_vals))

    # Exporting
    def export_to_csv(self):
        if not self.source_model:
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Экспорт в CSV", str(Path(self.file_path).with_suffix(".csv")) if self.file_path else "export.csv", "CSV (*.csv)"
        )
        if not out_path:
            return

        try:
            with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                if self.first_row_as_header:
                    writer.writerow(self.source_model.get_headers())
                for row in range(self.source_model.rowCount()):
                    writer.writerow(self.source_model.get_row(row))
            QtWidgets.QMessageBox.information(self, "Экспорт завершён", f"Таблица успешно сохранена в:\n{out_path}")
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка экспорта", str(exc))

    def export_to_json(self):
        if not self.source_model:
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Экспорт в JSON", str(Path(self.file_path).with_suffix(".json")) if self.file_path else "export.json", "JSON (*.json)"
        )
        if not out_path:
            return

        try:
            headers = self.source_model.get_headers()
            with open(out_path, "w", encoding="utf-8") as f:
                f.write("[")
                for i in range(self.source_model.rowCount()):
                    obj = {}
                    for h, val in zip(headers, self.source_model.get_row(i)):
                        parsed_num = _parse_number(val)
                        obj[h] = parsed_num if parsed_num is not None else val
                    f.write(",\n" if i else "\n")
                    json.dump(obj, f, ensure_ascii=False)
                f.write("\n]")
            QtWidgets.QMessageBox.information(self, "Экспорт завершён", f"Таблица успешно экспортирована в:\n{out_path}")
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Ошибка экспорта", str(exc))

