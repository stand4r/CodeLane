#!/bin/sh
# Remove a Kvelyra install created by install.sh.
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
    rm -rf /opt/kvelyra
    rm -f /usr/bin/kvelyra /usr/share/applications/kvelyra.desktop
    rm -f /usr/share/icons/hicolor/16x16/apps/kvelyra.png \
          /usr/share/icons/hicolor/32x32/apps/kvelyra.png \
          /usr/share/icons/hicolor/64x64/apps/kvelyra.png \
          /usr/share/icons/hicolor/128x128/apps/kvelyra.png \
          /usr/share/icons/hicolor/256x256/apps/kvelyra.png
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database /usr/share/applications || true
    fi
    echo "Системная установка Kvelyra удалена."
    exit 0
fi

DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
rm -rf "$DATA_HOME/kvelyra"
rm -f "$HOME/.local/bin/kvelyra"
rm -f "$DATA_HOME/applications/kvelyra.desktop"
rm -f "$DATA_HOME/icons/hicolor/16x16/apps/kvelyra.png" \
      "$DATA_HOME/icons/hicolor/32x32/apps/kvelyra.png" \
      "$DATA_HOME/icons/hicolor/64x64/apps/kvelyra.png" \
      "$DATA_HOME/icons/hicolor/128x128/apps/kvelyra.png" \
      "$DATA_HOME/icons/hicolor/256x256/apps/kvelyra.png" \
      "$DATA_HOME/kio/servicemenus/kvelyra.desktop" \
      "$DATA_HOME/nautilus/scripts/Открыть в Kvelyra"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA_HOME/applications" || true
fi
echo "Пользовательская установка Kvelyra удалена."
