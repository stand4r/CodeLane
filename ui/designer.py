"""Qt Designer forms bound to the existing, signal-connected Python widgets.

Forms describe presentation; constructors still own models, signals and custom
painting. Only differences from the shipped baseline are applied, so a form
never replaces project data or settings with values from a design-time sample.
"""
from __future__ import annotations

from functools import wraps
import json
import logging
from pathlib import Path
import re
import stat
import xml.etree.ElementTree as ET

from PyQt6 import QtCore, QtGui, QtWidgets, sip, uic

FORMS = Path(__file__).resolve().parent / "forms"
_export_directory: Path | None = None
_exported: set[str] = set()
_cache: dict = {}
_log = logging.getLogger(__name__)


def form_name(cls):
    return cls.__module__.replace(".", "/") + "/" + cls.__name__ + ".ui"


def designer_form(cls):
    """Apply a class's form after its constructor has connected all signals."""
    original = cls.__init__

    @wraps(original)
    def initialize(self, *args, **kwargs):
        original(self, *args, **kwargs)
        # A decorated base constructor must not apply the derived class's form.
        if type(self) is cls:
            _present(self, form_name(cls))

    cls.__init__ = initialize
    cls.__designer_form__ = form_name(cls)
    return cls


def _present(widget, name):
    if _export_directory is not None:
        destination = _export_directory / name
        if name not in _exported:
            if not destination.exists():
                export_form(widget, destination)
            _exported.add(name)
    else:
        apply_form(widget, FORMS / name)


def designer_fragment(function):
    """Form for a page built lazily, after the containing window was created."""
    name = function.__module__.replace(".", "/") + "/" + function.__qualname__.replace(".", "/") + ".ui"
    @wraps(function)
    def build(*args, **kwargs):
        widget = function(*args, **kwargs)
        widget._designer_fragment_path = name
        _present(widget, name)
        return widget
    return build


def exec_designer(dialog, name):
    """Apply an inline dialog's form immediately before entering its event loop."""
    _present(dialog, name)
    if _export_directory is not None:
        return QtWidgets.QDialog.DialogCode.Rejected
    return dialog.exec()


def begin_export(directory):
    """Explicit developer operation; normal application startup never writes UI."""
    global _export_directory
    _export_directory = Path(directory)
    _exported.clear()


def end_export():
    global _export_directory
    _export_directory = None
    return sorted(_exported)


def _qt_class(obj):
    if type(obj) is QtWidgets.QBoxLayout:
        return ("QHBoxLayout" if obj.direction() in (obj.Direction.LeftToRight, obj.Direction.RightToLeft)
                else "QVBoxLayout")
    for cls in type(obj).__mro__:
        if cls.__module__ == "PyQt6.QtWidgets":
            # QTabBar is not in Designer's widget box / PyQt uic factory.
            return {"QTabBar": "QWidget", "QAbstractButton": "QPushButton"}.get(cls.__name__, cls.__name__)
    return "QWidget"


def _children(widget):
    """Public contents only; never export Qt's internal view/editor controls."""
    if isinstance(widget, QtWidgets.QMainWindow):
        return [w for w in (widget.menuWidget(), widget.centralWidget()) if w]
    if isinstance(widget, (QtWidgets.QTabWidget, QtWidgets.QStackedWidget,
                           QtWidgets.QSplitter, QtWidgets.QToolBox)):
        return [widget.widget(i) for i in range(widget.count())]
    if isinstance(widget, QtWidgets.QScrollArea):
        return [widget.widget()] if widget.widget() else []
    if isinstance(widget, QtWidgets.QDialogButtonBox):
        return []
    layout = QtWidgets.QWidget.layout(widget)
    return list(_layout_widgets(layout)) if layout else []


def _layout_widgets(layout):
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.widget() is not None:
            yield item.widget()
        elif item.layout() is not None:
            yield from _layout_widgets(item.layout())


def _inventory(root):
    """Stable names prefer Python attributes; positional names cover local labels."""
    aliases = {}
    for attr, value in vars(root).items():
        if isinstance(value, QtWidgets.QWidget):
            aliases.setdefault(id(value), attr)
        elif isinstance(value, dict):
            for key, child in value.items():
                if isinstance(child, QtWidgets.QWidget) and isinstance(key, (str, int)):
                    aliases.setdefault(id(child), f"{attr}_{key}")
    objects, names, used = {}, {}, set()

    def visit(widget, path, is_root=False):
        candidate = "Form" if is_root else aliases.get(id(widget), widget.objectName() or path)
        candidate = re.sub(r"\W", "_", candidate)
        if not candidate or candidate[0].isdigit():
            candidate = "widget_" + candidate
        name, number = candidate, 2
        while name in used:
            name = f"{candidate}_{number}"
            number += 1
        used.add(name)
        names[id(widget)] = name
        objects[name] = widget
        # Nested custom components have their own editable form.
        if not is_root and (getattr(type(widget), "__designer_form__", None)
                            or getattr(widget, "_designer_fragment_path", None)):
            return
        for i, child in enumerate(_children(widget)):
            visit(child, f"{path}_{i}")
        actions = list(QtWidgets.QWidget.actions(widget))
        if isinstance(widget, QtWidgets.QToolButton) and widget.menu():
            actions.extend(widget.menu().actions())
        def visit_action(action, action_path):
            if id(action) in names:
                return
            action_name = re.sub(r"\W", "_", aliases.get(id(action), action.objectName() or action_path))
            while action_name in used:
                action_name += "_action"
            used.add(action_name)
            names[id(action)] = action_name
            objects[action_name] = action
            if action.menu():
                for j, child_action in enumerate(action.menu().actions()):
                    visit_action(child_action, f"{action_name}_{j}")
        for i, action in enumerate(actions):
            visit_action(action, f"{name}_action_{i}")

    visit(root, "widget", True)
    return objects, names


def _layouts(root):
    result = {}
    def visit_widget(widget, is_root=False):
        if not is_root and (getattr(type(widget), "__designer_form__", None)
                            or getattr(widget, "_designer_fragment_path", None)):
            return
        if isinstance(widget, QtWidgets.QDialogButtonBox):
            return
        layout = QtWidgets.QWidget.layout(widget)
        if isinstance(widget, (QtWidgets.QMainWindow, QtWidgets.QTabWidget, QtWidgets.QStackedWidget,
                               QtWidgets.QSplitter, QtWidgets.QToolBox, QtWidgets.QScrollArea)):
            for child in _children(widget):
                visit_widget(child)
        elif layout is not None:
            visit_layout(layout)
        else:
            for child in _children(widget):
                visit_widget(child)
    def visit_layout(layout):
        result[f"layout_{len(result) + 1}"] = layout
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.widget() is not None:
                visit_widget(item.widget())
            elif item.layout() is not None:
                visit_layout(item.layout())
    visit_widget(root, True)
    return result


def _property(element, name, value):
    prop = ET.SubElement(element, "property", name=name)
    if isinstance(value, bool):
        ET.SubElement(prop, "bool").text = str(value).lower()
    elif isinstance(value, int):
        ET.SubElement(prop, "number").text = str(value)
    elif isinstance(value, str):
        ET.SubElement(prop, "string").text = value
    elif isinstance(value, QtCore.QSize):
        size = ET.SubElement(prop, "size")
        ET.SubElement(size, "width").text = str(value.width())
        ET.SubElement(size, "height").text = str(value.height())
    else:
        raise TypeError(type(value))


def _enum(element, name, value):
    prop = ET.SubElement(element, "property", name=name)
    ET.SubElement(prop, "enum").text = value


def _widget_properties(widget, element, is_root):
    # Do not export text entered by a user, settings values, selection, enabled
    # state, document contents, combo choices, paths, or any model's rows.
    for name in ("toolTip", "statusTip", "whatsThis", "accessibleName",
                 "styleSheet", "windowTitle"):
        value = widget.property(name)
        if value:
            _property(element, name, value)
    if isinstance(widget, (QtWidgets.QLabel, QtWidgets.QAbstractButton,
                           QtWidgets.QGroupBox)):
        name = "title" if isinstance(widget, QtWidgets.QGroupBox) else "text"
        _property(element, name, widget.property(name))
    if isinstance(widget, (QtWidgets.QLineEdit, QtWidgets.QTextEdit,
                           QtWidgets.QPlainTextEdit)):
        _property(element, "placeholderText", widget.placeholderText())
    if isinstance(widget, QtWidgets.QLabel):
        _property(element, "wordWrap", widget.wordWrap())
        prop = ET.SubElement(element, "property", name="alignment")
        ET.SubElement(prop, "set").text = "|".join(
            "Qt::" + flag.name for flag in QtCore.Qt.AlignmentFlag
            if flag.value and widget.alignment().value & flag.value == flag.value
        )
    if isinstance(widget, QtWidgets.QAbstractButton):
        _property(element, "checkable", widget.isCheckable())
        _property(element, "iconSize", widget.iconSize())
    if isinstance(widget, QtWidgets.QToolButton):
        _property(element, "autoRaise", widget.autoRaise())
    if isinstance(widget, QtWidgets.QDialogButtonBox):
        prop = ET.SubElement(element, "property", name="standardButtons")
        flags = ["QDialogButtonBox::" + flag.name for flag in widget.StandardButton
                 if flag.value and widget.standardButtons().value & flag.value == flag.value]
        ET.SubElement(prop, "set").text = "|".join(flags) or "QDialogButtonBox::NoButton"
    for name, value, default in (
        ("minimumSize", widget.minimumSize(), QtCore.QSize(0, 0)),
        ("maximumSize", widget.maximumSize(), QtCore.QSize(16777215, 16777215)),
    ):
        if value != default:
            _property(element, name, value)
    policy = widget.sizePolicy()
    prop = ET.SubElement(element, "property", name="sizePolicy")
    size = ET.SubElement(prop, "sizepolicy", hsizetype=policy.horizontalPolicy().name,
                         vsizetype=policy.verticalPolicy().name)
    ET.SubElement(size, "horstretch").text = str(policy.horizontalStretch())
    ET.SubElement(size, "verstretch").text = str(policy.verticalStretch())
    if isinstance(widget, QtWidgets.QSplitter):
        _enum(element, "orientation", "Qt::" + widget.orientation().name)
        _property(element, "handleWidth", widget.handleWidth())
        _property(element, "childrenCollapsible", widget.childrenCollapsible())
    if isinstance(widget, QtWidgets.QScrollArea):
        _property(element, "widgetResizable", widget.widgetResizable())
    if is_root:
        geometry = ET.SubElement(ET.SubElement(element, "property", name="geometry"), "rect")
        for key, value in (("x", 0), ("y", 0), ("width", max(320, widget.width())),
                           ("height", max(160, widget.height()))):
            ET.SubElement(geometry, key).text = str(value)


def export_form(root, path):
    """Capture a representative, isolated instance as a standard Qt .ui file."""
    objects, names = _inventory(root)
    document = ET.Element("ui", version="4.0")
    ET.SubElement(document, "class").text = type(root).__name__
    layout_number = 0

    def layout_xml(layout, parent):
        nonlocal layout_number
        layout_number += 1
        element = ET.SubElement(parent, "layout", {"class": _qt_class(layout),
                                                  "name": f"layout_{layout_number}"})
        margins = layout.contentsMargins()
        for name, value in (("leftMargin", margins.left()), ("topMargin", margins.top()),
                            ("rightMargin", margins.right()), ("bottomMargin", margins.bottom()),
                            ("spacing", layout.spacing())):
            _property(element, name, value)
        if isinstance(layout, QtWidgets.QBoxLayout):
            element.set("stretch", ",".join(str(layout.stretch(i)) for i in range(layout.count())))
        for i in range(layout.count()):
            item = layout.itemAt(i)
            attrs = {}
            if isinstance(layout, QtWidgets.QGridLayout):
                row, col, rowspan, colspan = layout.getItemPosition(i)
                attrs = dict(row=str(row), column=str(col), rowspan=str(rowspan), colspan=str(colspan))
            elif isinstance(layout, QtWidgets.QFormLayout):
                row, role = layout.getItemPosition(i)
                attrs = dict(row=str(row), column=str(0 if role == layout.ItemRole.LabelRole else 1))
                if role == layout.ItemRole.SpanningRole:
                    attrs.update(column="0", colspan="2")
            if item.alignment():
                attrs["alignment"] = "|".join("Qt::" + flag.name for flag in QtCore.Qt.AlignmentFlag
                    if flag.value and item.alignment().value & flag.value == flag.value)
            entry = ET.SubElement(element, "item", attrs)
            if item.widget() is not None:
                widget_xml(item.widget(), entry)
            elif item.layout() is not None:
                layout_xml(item.layout(), entry)
            else:
                spacer = ET.SubElement(entry, "spacer", name=f"spacer_{layout_number}_{i}")
                horizontal = isinstance(layout, QtWidgets.QHBoxLayout)
                _enum(spacer, "orientation", "Qt::Horizontal" if horizontal else "Qt::Vertical")
                policy = item.spacerItem().sizePolicy()
                stretch = policy.horizontalPolicy() if horizontal else policy.verticalPolicy()
                _enum(spacer, "sizeType", "QSizePolicy::" + stretch.name)
                _property(spacer, "sizeHint", item.sizeHint())

    def widget_xml(widget, parent, is_root=False):
        name = names[id(widget)]
        classname = _qt_class(widget)
        # A main window's custom title bar is shown as a menu bar in Designer.
        if isinstance(root, QtWidgets.QMainWindow) and widget is root.menuWidget():
            classname = "QMenuBar"
        element = ET.SubElement(parent, "widget", {"class": classname, "name": name})
        _widget_properties(widget, element, is_root)
        if not is_root and (getattr(type(widget), "__designer_form__", None)
                            or getattr(widget, "_designer_fragment_path", None)):
            # Represent custom components by their Qt base. Designer requires
            # no Python plugin; the live custom widget is retained at runtime.
            prop = ET.SubElement(element, "property", name="designerSourceForm", stdset="0")
            ET.SubElement(prop, "string").text = (getattr(widget, "_designer_fragment_path", None)
                                                 or type(widget).__designer_form__)
            return element
        if isinstance(widget, QtWidgets.QMainWindow):
            for child in _children(widget):
                widget_xml(child, element)
        elif isinstance(widget, (QtWidgets.QTabWidget, QtWidgets.QStackedWidget,
                                 QtWidgets.QSplitter, QtWidgets.QToolBox, QtWidgets.QScrollArea)):
            for i, child in enumerate(_children(widget)):
                page = widget_xml(child, element)
                if isinstance(widget, (QtWidgets.QTabWidget, QtWidgets.QToolBox)):
                    attr = ET.SubElement(page, "attribute", name="title" if isinstance(widget, QtWidgets.QTabWidget) else "label")
                    ET.SubElement(attr, "string").text = widget.tabText(i) if isinstance(widget, QtWidgets.QTabWidget) else widget.itemText(i)
        elif not isinstance(widget, QtWidgets.QDialogButtonBox) and QtWidgets.QWidget.layout(widget):
            layout_xml(QtWidgets.QWidget.layout(widget), element)
        return element

    widget_xml(root, document, True)
    top = document.find("widget")
    for name, obj in objects.items():
        if isinstance(obj, QtGui.QAction):
            action = ET.SubElement(top, "action", name=name)
            for key in ("text", "toolTip", "statusTip", "checkable"):
                _property(action, key, obj.property(key))
    ET.SubElement(document, "resources")
    ET.SubElement(document, "connections")
    ET.indent(document, space=" ")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(document).write(path, encoding="utf-8", xml_declaration=True)
    # Baseline is deliberately separate: Designer can rewrite the .ui freely.
    baseline = _description(document)
    path.with_suffix(".baseline.json").write_text(json.dumps(baseline, ensure_ascii=False,
                                                          indent=1) + "\n", encoding="utf-8")


def _canonical(element):
    return (element.tag, tuple(sorted(element.attrib.items())),
            (element.text or "").strip(), tuple(_canonical(child) for child in element))


def _description(document):
    properties, layouts, classes, containers = {}, {}, {}, {}
    for widget in (node for node in document.iter() if node.tag in ("widget", "action")):
        name = widget.get("name")
        classes[name] = widget.get("class")
        properties[name] = {prop.get("name"): _canonical(prop) for prop in widget.findall("property")}
        layout = widget.find("layout")
        if widget.get("class") in ("QTabWidget", "QStackedWidget", "QSplitter", "QToolBox", "QScrollArea"):
            containers[name] = [(child.get("name"), [(attr.get("name"), attr.findtext("string"))
                                                    for attr in child.findall("attribute")])
                                for child in widget.findall("widget")]
        if layout is not None:
            # Layout properties and positions matter; widget presentation is
            # handled separately and must not trigger layout reconstruction.
            def structure(node):
                if node.tag == "widget":
                    return ("widget", node.get("name"))
                return (node.tag, tuple(sorted(node.attrib.items())),
                        (node.text or "").strip(), tuple(structure(c) for c in node))
            layouts[name] = structure(layout)
    # JSON-normalized for comparisons with the on-disk baseline.
    return json.loads(json.dumps(dict(properties=properties, layouts=layouts, classes=classes,
                                     containers=containers)))


def _read_form(path):
    baseline_path = path.with_suffix(".baseline.json")
    try:
        form = path.stat()
        baseline_info = baseline_path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(form.st_mode) or not stat.S_ISREG(baseline_info.st_mode):
        return None
    stamp = (form.st_mtime_ns, baseline_info.st_mtime_ns)
    cached = _cache.get(path)
    if cached and cached[0] == stamp:
        return cached[1]
    document = ET.parse(path).getroot()
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    description = _description(document)
    result = (document, baseline, description) if description != baseline else None
    _cache[path] = stamp, result
    return result


def apply_form(root, path):
    """Apply saved Designer changes without replacing existing signal receivers."""
    path = Path(path)
    try:
        data = _read_form(path)
        if data is None:
            return
        _apply(root, path, *data)
    except Exception:
        _log.exception("Cannot apply Qt Designer form %s", path)
        raise


def _apply(root, path, document, baseline, description):
    live, _ = _inventory(root)
    layouts = _layouts(root)
    original_layouts = layouts.copy()
    visibility = {w: not w.isHidden() for w in live.values() if isinstance(w, QtWidgets.QWidget)}
    template = uic.loadUi(str(path))
    reference = {w.objectName(): w for w in template.findChildren(QtCore.QObject)}
    reference[document.find("widget").get("name")] = template
    try:
        for name, props in description["properties"].items():
            target = live.get(name)
            source = reference.get(name)
            if target is None or source is None:
                continue
            original = baseline["properties"].get(name, {})
            for key in props.keys() | original.keys():
                if props.get(key) != original.get(key):
                    if key == "geometry":
                        target.resize(source.size())
                    elif key == "visible":
                        target.setVisible(not source.isHidden())
                    else:
                        target.setProperty(key, source.property(key))
        changed = {name for name, layout in description["layouts"].items()
                   if layout != baseline["layouts"].get(name)}
        # Rebuild only containers whose arrangement changed. Existing controls
        # and their signal connections survive moves, nesting and deletion.
        for name in changed:
            if name in live and name in reference:
                _replace_layout(live[name], reference[name], live, layouts, visibility)
        replacements = {old: layouts[name] for name, old in original_layouts.items()
                        if layouts.get(name) is not old}
        if replacements:
            for owner in live.values():
                for attribute, value in list(vars(owner).items()):
                    if isinstance(value, QtWidgets.QLayout) and value in replacements:
                        setattr(owner, attribute, replacements[value])
        for name, contents in description["containers"].items():
            original = baseline.get("containers", {}).get(name, [])
            if contents != original and name in live:
                _update_container(live[name], contents, original, live, reference, visibility)
        # Apply nested container layout changes even if the outer layout did not.
        root._designer_added_widgets = [w for name, w in reference.items()
                                        if isinstance(w, QtWidgets.QWidget) and name not in live
                                        and w.parent() is not None and not template.isAncestorOf(w)]
    finally:
        template.deleteLater()


def _clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.layout() is not None:
            _clear_layout(item.layout())
            item.layout().setParent(None)


def _replace_layout(target, source, live, layouts, visibility):
    source_layout = QtWidgets.QWidget.layout(source)
    if source_layout is None:
        return
    previous = QtWidgets.QWidget.layout(target)
    old_widgets = set(_layout_widgets(previous)) if previous else set()
    if previous:
        _clear_layout(previous)
    inserted = set()

    def clone(layout):
        candidate = layouts.get(layout.objectName())
        compatible_box = isinstance(candidate, QtWidgets.QBoxLayout) and isinstance(layout, QtWidgets.QBoxLayout)
        result = candidate if type(candidate) is type(layout) or compatible_box else type(layout)()
        layouts[layout.objectName()] = result
        if compatible_box:
            result.setDirection(layout.direction())
        if result.count():
            _clear_layout(result)
        result.setContentsMargins(layout.contentsMargins())
        result.setSpacing(layout.spacing())
        result.setSizeConstraint(layout.sizeConstraint())
        if isinstance(result, QtWidgets.QGridLayout):
            result.setHorizontalSpacing(layout.horizontalSpacing())
            result.setVerticalSpacing(layout.verticalSpacing())
            for row in range(layout.rowCount()):
                result.setRowStretch(row, layout.rowStretch(row))
                result.setRowMinimumHeight(row, layout.rowMinimumHeight(row))
            for column in range(layout.columnCount()):
                result.setColumnStretch(column, layout.columnStretch(column))
                result.setColumnMinimumWidth(column, layout.columnMinimumWidth(column))
        elif isinstance(result, QtWidgets.QFormLayout):
            result.setHorizontalSpacing(layout.horizontalSpacing())
            result.setVerticalSpacing(layout.verticalSpacing())
            result.setFieldGrowthPolicy(layout.fieldGrowthPolicy())
            result.setRowWrapPolicy(layout.rowWrapPolicy())
            result.setLabelAlignment(layout.labelAlignment())
            result.setFormAlignment(layout.formAlignment())
        records = []
        for i in range(layout.count()):
            item = layout.itemAt(i)
            position = layout.getItemPosition(i) if isinstance(layout, (QtWidgets.QGridLayout, QtWidgets.QFormLayout)) else None
            stretch = layout.stretch(i) if isinstance(layout, QtWidgets.QBoxLayout) else 0
            records.append((item.widget(), item.layout(), item.spacerItem(), item.alignment(), position, stretch))
        for sample, nested, spacer, alignment, position, stretch in records:
            if sample is not None:
                control = live.get(sample.objectName(), sample)
                if control is sample:
                    _bind_added(control, live, visibility)
                control.setParent(target)
                inserted.add(control)
                entry = QtWidgets.QWidgetItem(control)
            elif nested is not None:
                control = None
                entry = clone(nested)
            else:
                control = None
                policy = spacer.sizePolicy()
                entry = QtWidgets.QSpacerItem(spacer.sizeHint().width(), spacer.sizeHint().height(),
                                              policy.horizontalPolicy(), policy.verticalPolicy())
            if isinstance(result, QtWidgets.QGridLayout):
                row, col, rowspan, colspan = position
                if isinstance(entry, QtWidgets.QLayout):
                    result.addLayout(entry, row, col, rowspan, colspan, alignment)
                else:
                    result.addItem(entry, row, col, rowspan, colspan, alignment)
            elif isinstance(result, QtWidgets.QFormLayout):
                row, role = position
                if isinstance(entry, QtWidgets.QLayout):
                    result.setLayout(row, role, entry)
                else:
                    result.setItem(row, role, entry)
            elif isinstance(entry, QtWidgets.QLayout):
                result.addLayout(entry, stretch)
            else:
                result.addItem(entry)
                result.setStretch(result.count() - 1, stretch)
                entry.setAlignment(alignment)
        return result

    replacement = clone(source_layout)
    if previous is not replacement:
        if previous is not None:
            sip.delete(previous)
        target.setLayout(replacement)
    for widget in old_widgets - inserted:
        widget.hide()
    for widget in inserted:
        # Preserve visibility of runtime controls (spinners, conditional fields).
        widget.setVisible(visibility.get(widget, True))


def _bind_added(widget, live, visibility):
    """A new Designer container can wrap existing connected controls."""
    layout = QtWidgets.QWidget.layout(widget)
    if layout:
        for sample in list(_layout_widgets(layout)):
            existing = live.get(sample.objectName())
            if existing is not None and existing is not sample:
                removed = layout.replaceWidget(sample, existing)
                if removed is not None:
                    sample.hide()
                    sample.setParent(None)
                    sample.deleteLater()
                    existing.setVisible(visibility.get(existing, True))
            else:
                _bind_added(sample, live, visibility)


def _update_container(target, contents, original, live, reference, visibility):
    blocker = QtCore.QSignalBlocker(target)
    original_names = {entry[0] for entry in original}
    new_names = {entry[0] for entry in contents}
    for name in original_names - new_names:
        child = live.get(name)
        if child is None:
            continue
        if isinstance(target, (QtWidgets.QTabWidget, QtWidgets.QToolBox)):
            index = target.indexOf(child)
            if index >= 0:
                if isinstance(target, QtWidgets.QTabWidget):
                    target.removeTab(index)
                else:
                    target.removeItem(index)
        elif isinstance(target, QtWidgets.QStackedWidget):
            target.removeWidget(child)
        child.hide()
        child.setParent(None)
    for i, (name, attributes) in enumerate(contents):
        child = live.get(name, reference.get(name))
        if child is None:
            continue
        if name not in live:
            _bind_added(child, live, visibility)
        labels = dict(attributes)
        if isinstance(target, QtWidgets.QTabWidget):
            current = target.currentWidget()
            previous = target.indexOf(child)
            icon = target.tabIcon(previous) if previous >= 0 else QtGui.QIcon()
            tooltip = target.tabToolTip(previous) if previous >= 0 else ""
            if previous >= 0:
                target.removeTab(previous)
            target.insertTab(i, child, icon, labels.get("title", "Page"))
            target.setTabToolTip(i, tooltip)
            if current is not None:
                target.setCurrentWidget(current)
        elif isinstance(target, QtWidgets.QToolBox):
            previous = target.indexOf(child)
            if previous >= 0:
                target.removeItem(previous)
            target.insertItem(i, child, labels.get("label", "Page"))
        elif isinstance(target, (QtWidgets.QStackedWidget, QtWidgets.QSplitter)):
            target.insertWidget(i, child)
        elif isinstance(target, QtWidgets.QScrollArea):
            target.takeWidget()
            target.setWidget(child)
    blocker.unblock()
