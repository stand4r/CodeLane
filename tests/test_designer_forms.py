"""Designer edits must affect the live UI without disconnecting its behavior."""
import xml.etree.ElementTree as ET
import ast
import io
from pathlib import Path
import shutil

from PyQt6 import QtWidgets, uic

from ui.designer import apply_form, export_form

ROOT = Path(__file__).resolve().parents[1]


def test_every_registered_component_and_inline_dialog_has_a_form():
    paths = [*sorted((ROOT / "widgets").glob("*.py")), ROOT / "app/top_bar.py",
             ROOT / "app/main_window.py", ROOT / "design/brand_mark.py"]
    expected = set()
    for path in paths:
        module_path = path.relative_to(ROOT).with_suffix("").as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for cls in tree.body:
            if not isinstance(cls, ast.ClassDef):
                continue
            if any(isinstance(d, ast.Name) and d.id == "designer_form" for d in cls.decorator_list):
                expected.add(f"{module_path}/{cls.name}.ui")
            for method in cls.body:
                if isinstance(method, ast.FunctionDef) and any(
                        isinstance(d, ast.Name) and d.id == "designer_fragment" for d in method.decorator_list):
                    expected.add(f"{module_path}/{cls.name}/{method.name}.ui")
        for call in ast.walk(tree):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "exec_designer":
                expected.add(ast.literal_eval(call.args[1]))
    for name in sorted(expected):
        path = ROOT / "ui/forms" / name
        assert path.is_file(), name
        assert path.with_suffix(".baseline.json").is_file(), name
    assert len(expected) >= 143


def test_all_shipped_forms_compile_and_open(qtbot):
    for path in sorted((ROOT / "ui/forms").rglob("*.ui")):
        uic.compileUi(str(path), io.StringIO())
        widget = uic.loadUi(str(path))
        qtbot.addWidget(widget)


def _sample():
    widget = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(widget)
    widget.label = QtWidgets.QLabel("Original")
    widget.button = QtWidgets.QPushButton("Run")
    widget.input = QtWidgets.QLineEdit("runtime value")
    layout.addWidget(widget.label)
    layout.addWidget(widget.button)
    layout.addWidget(widget.input)
    return widget


def test_designer_text_and_spacing_keep_signals_and_runtime_data(qtbot, tmp_path):
    widget = _sample()
    qtbot.addWidget(widget)
    path = tmp_path / "sample.ui"
    export_form(widget, path)
    tree = ET.parse(path)
    tree.find(".//widget[@name='label']/property[@name='text']/string").text = "Edited"
    tree.find(".//layout/property[@name='spacing']/number").text = "23"
    tree.write(path, encoding="utf-8")
    calls = []
    original_button = widget.button
    original_layout = widget.layout()
    widget.show()
    widget.button.clicked.connect(lambda: calls.append(True))
    widget.input.setText("current project data")
    apply_form(widget, path)
    assert widget.label.text() == "Edited"
    assert widget.layout().spacing() == 23
    assert widget.input.text() == "current project data"
    assert widget.button is original_button
    assert widget.layout() is original_layout
    assert not widget.button.isHidden()
    widget.button.click()
    assert calls == [True]


def test_designer_can_reorder_add_and_remove_controls(qtbot, tmp_path):
    widget = _sample()
    qtbot.addWidget(widget)
    path = tmp_path / "sample.ui"
    export_form(widget, path)
    tree = ET.parse(path)
    layout = tree.find(".//layout")
    items = layout.findall("item")
    for item in items:
        layout.remove(item)
    layout.append(items[1])
    layout.append(items[2])
    entry = ET.SubElement(layout, "item")
    label = ET.SubElement(entry, "widget", {"class": "QLabel", "name": "extraLabel"})
    prop = ET.SubElement(label, "property", name="text")
    ET.SubElement(prop, "string").text = "New label"
    layout.set("stretch", "0,0,0")
    tree.write(path, encoding="utf-8")
    apply_form(widget, path)
    assert widget.layout().itemAt(0).widget() is widget.button
    assert widget.layout().itemAt(1).widget() is widget.input
    assert widget.layout().itemAt(2).widget().text() == "New label"
    assert widget.label.isHidden()
    QtWidgets.QApplication.sendPostedEvents()
    assert widget.layout().itemAt(2).widget().text() == "New label"


def test_unchanged_form_does_not_replace_state_or_layout(qtbot, tmp_path):
    widget = _sample()
    qtbot.addWidget(widget)
    path = tmp_path / "sample.ui"
    export_form(widget, path)
    original_layout = widget.layout()
    widget.label.setText("Live result")
    apply_form(widget, path)
    assert widget.layout() is original_layout
    assert widget.label.text() == "Live result"
    preview = uic.loadUi(str(path))
    qtbot.addWidget(preview)
    assert preview.label.text() == "Original"


def test_designer_new_container_keeps_connected_children(qtbot, tmp_path):
    widget = _sample()
    qtbot.addWidget(widget)
    path = tmp_path / "sample.ui"
    export_form(widget, path)
    tree = ET.parse(path)
    layout = tree.find(".//layout")
    button_item = layout.findall("item")[1]
    button = button_item.find("widget")
    button_item.remove(button)
    panel = ET.SubElement(button_item, "widget", {"class": "QWidget", "name": "newPanel"})
    inner = ET.SubElement(panel, "layout", {"class": "QHBoxLayout", "name": "newLayout"})
    ET.SubElement(inner, "item").append(button)
    tree.write(path, encoding="utf-8")
    apply_form(widget, path)
    panel_live = widget.layout().itemAt(1).widget()
    assert panel_live.layout().itemAt(0).widget() is widget.button


def test_designer_tab_titles_order_and_menu_actions(qtbot, tmp_path):
    widget = QtWidgets.QWidget()
    qtbot.addWidget(widget)
    layout = QtWidgets.QVBoxLayout(widget)
    widget.tabs = QtWidgets.QTabWidget()
    first, second = QtWidgets.QWidget(), QtWidgets.QWidget()
    widget.tabs.addTab(first, "First")
    widget.tabs.addTab(second, "Second")
    layout.addWidget(widget.tabs)
    menu_button = QtWidgets.QToolButton()
    menu = QtWidgets.QMenu(menu_button)
    action = menu.addAction("Run")
    menu_button.setMenu(menu)
    layout.addWidget(menu_button)
    path = tmp_path / "tabs.ui"
    export_form(widget, path)
    tree = ET.parse(path)
    pages = tree.find(".//widget[@name='tabs']")
    a, b = pages.findall("widget")
    pages.remove(a)
    pages.remove(b)
    b.find("attribute/string").text = "Edited tab"
    pages.append(b)
    pages.append(a)
    for action_node in tree.findall(".//action"):
        text = action_node.find("property[@name='text']/string")
        if text.text == "Run":
            text.text = "Edited action"
    tree.write(path, encoding="utf-8")
    apply_form(widget, path)
    assert widget.tabs.widget(0) is second
    assert widget.tabs.widget(1) is first
    assert widget.tabs.tabText(0) == "Edited tab"
    assert action.text() == "Edited action"


def _edit_shipped_form(monkeypatch, tmp_path, name):
    from ui import designer
    source = designer.FORMS / name
    destination = tmp_path / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    shutil.copyfile(source.with_suffix(".baseline.json"), destination.with_suffix(".baseline.json"))
    monkeypatch.setattr(designer, "FORMS", tmp_path)
    return destination


def test_real_search_panel_uses_saved_designer_edits(qtbot, monkeypatch, tmp_path):
    from widgets.SearchPanel import SearchPanel
    path = _edit_shipped_form(monkeypatch, tmp_path, "widgets/SearchPanel/SearchPanel.ui")
    tree = ET.parse(path)
    tree.find(".//widget[@name='query']/property[@name='placeholderText']/string").text = "Designer search"
    tree.find(".//layout/property[@name='spacing']/number").text = "19"
    tree.write(path, encoding="utf-8")
    panel = SearchPanel()
    qtbot.addWidget(panel)
    assert panel.query.placeholderText() == "Designer search"
    assert panel.layout().spacing() == 19
    assert panel.preview_button.receivers(panel.preview_button.clicked) > 0


def test_real_lazy_settings_page_uses_saved_designer_edits(qtbot, monkeypatch, tmp_path):
    from utils import settings_manager
    from widgets.SettingsWidget import SettingsWidget
    monkeypatch.setattr(settings_manager, "_settings_manager",
                        settings_manager.SettingsManager(tmp_path / "settings.json"))
    path = _edit_shipped_form(monkeypatch, tmp_path,
                             "widgets/SettingsWidget/SettingsWidget/_terminal_page.ui")
    tree = ET.parse(path)
    layout = tree.find(".//layout")
    layout.find("property[@name='spacing']/number").text = "27"
    tree.write(path, encoding="utf-8")
    panel = SettingsWidget()
    qtbot.addWidget(panel)
    index = next(i for i, spec in panel._page_builders.items() if spec[2].__name__ == "_terminal_page")
    assert index in panel._page_builders
    panel._select_page(index)
    assert index not in panel._page_builders
    scroll = panel._pages.widget(index)
    page = scroll.widget().layout().itemAt(2).widget()
    assert page.layout().spacing() == 27


def test_designer_can_change_layout_type_and_keep_python_references(qtbot, tmp_path):
    widget = _sample()
    qtbot.addWidget(widget)
    widget.box = widget.layout()
    path = tmp_path / "sample.ui"
    export_form(widget, path)
    tree = ET.parse(path)
    layout = tree.find(".//layout")
    layout.set("class", "QGridLayout")
    layout.attrib.pop("stretch")
    for i, item in enumerate(layout.findall("item")):
        item.set("row", "0")
        item.set("column", str(i))
    layout.set("columnstretch", "1,2,3")
    tree.write(path, encoding="utf-8")
    apply_form(widget, path)
    assert isinstance(widget.layout(), QtWidgets.QGridLayout)
    assert widget.box is widget.layout()
    assert widget.box.itemAtPosition(0, 1).widget() is widget.button
    assert widget.box.columnStretch(2) == 3


def test_designer_reset_property_clears_the_original_value(qtbot, tmp_path):
    widget = _sample()
    qtbot.addWidget(widget)
    widget.label.setStyleSheet("color: red;")
    path = tmp_path / "sample.ui"
    export_form(widget, path)
    tree = ET.parse(path)
    label = tree.find(".//widget[@name='label']")
    label.remove(label.find("property[@name='styleSheet']"))
    tree.write(path, encoding="utf-8")
    apply_form(widget, path)
    assert widget.label.styleSheet() == ""
