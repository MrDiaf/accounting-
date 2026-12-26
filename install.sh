#!/usr/bin/env bash
# Installerar Accountant App på Ubuntu. Kräver inte sudo om systempaketen redan finns.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

PYTHON=${PYTHON:-python3}
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Python 3.12 eller nyare krävs."; exit 1; }
if ! "$PYTHON" -c 'import ensurepip, venv' 2>/dev/null; then
    echo "Paketet för virtuella miljöer saknas. Kör: sudo apt install python3-venv"; exit 1
fi
# Qt behöver det här biblioteket för att öppna fönster under X11.
if ! ldconfig -p | grep -q libxcb-cursor.so.0; then
    echo "Obs: libxcb-cursor0 saknas. Om programmet inte öppnas, kör: sudo apt install libxcb-cursor0"
fi

[ -x .venv/bin/python ] || "$PYTHON" -m venv .venv
.venv/bin/python -m pip install --upgrade pip -q
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m accountant --init
.venv/bin/python -m accountant --check

APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
SHORTCUT="$APPS/accountant-app.desktop"
cat > "$SHORTCUT" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Accountant App
Comment=Avläsning och kontering av underlag
Exec="$PWD/start.sh"
Path=$PWD
Icon=accessories-calculator
Terminal=false
Categories=Office;Finance;
DESKTOP
chmod +x "$SHORTCUT" start.sh update.sh
DESK=$(command -v xdg-user-dir >/dev/null && xdg-user-dir DESKTOP || echo "$HOME/Desktop")
if [ -d "$DESK" ] && [ "$DESK" != "$HOME" ]; then
    cp "$SHORTCUT" "$DESK/" && chmod +x "$DESK/accountant-app.desktop"
    command -v gio >/dev/null && gio set "$DESK/accountant-app.desktop" metadata::trusted true 2>/dev/null || true
fi
echo "Klart. Starta programmet från programmenyn eller skrivbordet."
