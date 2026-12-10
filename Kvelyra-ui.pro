# Open this project in Qt Creator, then double-click a .ui file to enter Design.
# Python runs the application; this project is only the visual UI workspace.
TEMPLATE = aux
FORMS += $$files($$PWD/ui/forms/*.ui, true)
OTHER_FILES += $$files($$PWD/ui/forms/*.baseline.json, true)
OTHER_FILES += $$files($$PWD/widgets/*.py)
OTHER_FILES += $$files($$PWD/app/*.py)
OTHER_FILES += $$PWD/ui/designer.py
OTHER_FILES += $$PWD/design/theme.qss
OTHER_FILES += $$PWD/docs/QT_DESIGNER.md
