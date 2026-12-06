#!/bin/sh
# Install the Linux edition of Kvelyra into a private virtualenv.
# User install (default): ~/.local/share/kvelyra and ~/.local/bin/kvelyra
# System install:         sudo ./install.sh --system
set -eu

HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
SYSTEM=0
PREFIX=

while [ $# -gt 0 ]; do
    case "$1" in
        --system) SYSTEM=1; shift ;;
        --prefix)
            PREFIX=${2:?Нужен путь после --prefix}
            shift 2
            ;;
        *)
            echo "Неизвестный аргумент: $1" >&2
            echo "Использование: $0 [--system] [--prefix КАТАЛОГ]" >&2
            exit 2
            ;;
    esac
done

if [ "$SYSTEM" -eq 1 ]; then
    PREFIX=${PREFIX:-/opt/kvelyra}
    BIN=/usr/bin/kvelyra
    APP_DIR=/usr/share/applications
    ICON_ROOT=/usr/share/icons/hicolor
else
    DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
    PREFIX=${PREFIX:-"$DATA_HOME/kvelyra"}
    BIN="$HOME/.local/bin/kvelyra"
    APP_DIR="$DATA_HOME/applications"
    ICON_ROOT="$DATA_HOME/icons/hicolor"
fi

echo "Копирование Kvelyra в $PREFIX"
python3 "$HERE/stage_app.py" stage "$ROOT" "$PREFIX"
echo "Создание окружения Python"
python3 -m venv "$PREFIX/.venv"
"$PREFIX/.venv/bin/pip" install --disable-pip-version-check -r "$PREFIX/requirements.txt"

mkdir -p "$(dirname "$BIN")"
cat > "$BIN" <<EOF
#!/bin/sh
exec "$PREFIX/.venv/bin/python" "$PREFIX/main.py" "\$@"
EOF
chmod 755 "$BIN"

python3 "$HERE/stage_app.py" entry \
    --exec "$BIN" \
    --applications "$APP_DIR" \
    --icons "$ICON_ROOT" \
    --source "$PREFIX/src"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$ICON_ROOT" || true
fi

# Remove only the previous installer-managed CodeLane location. User settings
# in ~/.config and project-local .codelane directories are intentionally kept.
if [ "$SYSTEM" -eq 1 ]; then
    LEGACY_PREFIX=/opt/codelane
    LEGACY_BIN=/usr/bin/codelane
    LEGACY_APP=/usr/share/applications/codelane.desktop
    LEGACY_ICON_ROOT=/usr/share/icons/hicolor
else
    LEGACY_PREFIX="$DATA_HOME/codelane"
    LEGACY_BIN="$HOME/.local/bin/codelane"
    LEGACY_APP="$DATA_HOME/applications/codelane.desktop"
    LEGACY_ICON_ROOT="$DATA_HOME/icons/hicolor"
fi
if [ -f "$LEGACY_PREFIX/main.py" ] && [ -f "$LEGACY_PREFIX/VERSION" ]; then
    rm -rf -- "$LEGACY_PREFIX"
    rm -f -- "$LEGACY_BIN" "$LEGACY_APP"
    for size in 16 32 64 128 256; do
        rm -f -- "$LEGACY_ICON_ROOT/${size}x${size}/apps/codelane.png"
    done
    if [ "$SYSTEM" -eq 0 ]; then
        rm -f -- "$DATA_HOME/kio/servicemenus/codelane.desktop" \
            "$DATA_HOME/nautilus/scripts/Открыть в CodeLane"
    fi
fi

echo "Kvelyra установлен: $BIN"
if [ "$SYSTEM" -eq 0 ]; then
    echo "Если меню приложений не видит команду, добавьте $HOME/.local/bin в PATH."
fi
