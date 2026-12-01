#!/bin/sh
# Remove a CodeLane install created by install.sh.
# User install (default) or: sudo ./uninstall.sh --system
set -eu

SYSTEM=0
while [ $# -gt 0 ]; do
    case "$1" in
        --system) SYSTEM=1; shift ;;
        *)
            echo "Неизвестный аргумент: $1" >&2
            exit 2
            ;;
    esac
done

if [ "$SYSTEM" -eq 1 ]; then
    rm -rf /opt/codelane
    rm -f /usr/bin/codelane /usr/share/applications/codelane.desktop
    rm -f /usr/share/icons/hicolor/16x16/apps/codelane.png \
          /usr/share/icons/hicolor/32x32/apps/codelane.png \
          /usr/share/icons/hicolor/64x64/apps/codelane.png \
          /usr/share/icons/hicolor/128x128/apps/codelane.png \
          /usr/share/icons/hicolor/256x256/apps/codelane.png
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database /usr/share/applications || true
    fi
    echo "Системная установка CodeLane удалена."
    exit 0
fi

DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
rm -rf "$DATA_HOME/codelane"
rm -f "$HOME/.local/bin/codelane"
rm -f "$DATA_HOME/applications/codelane.desktop"
rm -f "$DATA_HOME/icons/hicolor/16x16/apps/codelane.png" \
      "$DATA_HOME/icons/hicolor/32x32/apps/codelane.png" \
      "$DATA_HOME/icons/hicolor/64x64/apps/codelane.png" \
      "$DATA_HOME/icons/hicolor/128x128/apps/codelane.png" \
      "$DATA_HOME/icons/hicolor/256x256/apps/codelane.png" \
      "$DATA_HOME/kio/servicemenus/codelane.desktop" \
      "$DATA_HOME/nautilus/scripts/Открыть в CodeLane"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA_HOME/applications" || true
fi
echo "Пользовательская установка CodeLane удалена."
