#!/bin/sh
# Install the Linux edition of CodeLane into a private virtualenv.
# User install (default): ~/.local/share/codelane and ~/.local/bin/codelane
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
    PREFIX=${PREFIX:-/opt/codelane}
    BIN=/usr/bin/codelane
    APP_DIR=/usr/share/applications
    ICON_ROOT=/usr/share/icons/hicolor
else
    DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
    PREFIX=${PREFIX:-"$DATA_HOME/codelane"}
    BIN="$HOME/.local/bin/codelane"
    APP_DIR="$DATA_HOME/applications"
    ICON_ROOT="$DATA_HOME/icons/hicolor"
fi

echo "Копирование CodeLane в $PREFIX"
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

echo "CodeLane установлен: $BIN"
if [ "$SYSTEM" -eq 0 ]; then
    echo "Если меню приложений не видит команду, добавьте $HOME/.local/bin в PATH."
fi
