#!/usr/bin/env bash
# Installerar eller reparerar Accountant App på Ubuntu. Kan köras hur många gånger som helst.
# Datorns egen Python används aldrig: uv hämtar en egen till .tools, med rätt version för beroendena.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

# Samma versioner står i install.ps1.
UV_VERSION=0.14.0
PYTHON_VERSION=3.12.16
case "$(uname -m)" in
    x86_64) UV_HASH=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9 ;;
    aarch64) UV_HASH=8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef ;;
    *) echo "Processortypen $(uname -m) stöds inte."; exit 1 ;;
esac
UV_NAME="uv-$(uname -m)-unknown-linux-gnu"
UV=".tools/uv-$UV_VERSION/$UV_NAME/uv"
export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python" UV_CACHE_DIR="$PWD/.tools/cache" UV_LINK_MODE=copy UV_NO_CONFIG=1

if [ ! -x "$UV" ]; then
    echo "Hämtar installationsverktyget ..."
    mkdir -p ".tools/uv-$UV_VERSION"
    URL="https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$UV_NAME.tar.gz"
    if command -v curl >/dev/null; then curl -fsSL --retry 3 -o .tools/uv.tar.gz "$URL"; else wget -qO .tools/uv.tar.gz "$URL"; fi
    echo "$UV_HASH  .tools/uv.tar.gz" | sha256sum -c --quiet || { rm .tools/uv.tar.gz; echo "Den hämtade filen är skadad. Försök igen."; exit 1; }
    tar -xzf .tools/uv.tar.gz -C ".tools/uv-$UV_VERSION"
    rm .tools/uv.tar.gz
fi

# Qt behöver det här biblioteket för att öppna fönster under X11.
if ! ldconfig -p | grep -q libxcb-cursor.so.0; then
    echo "Obs: libxcb-cursor0 saknas. Om programmet inte öppnas, kör: sudo apt install libxcb-cursor0"
fi

# En miljö som saknas, är trasig eller har fel Python-version byggs om.
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' 2>/dev/null; then
    "$UV" python install "$PYTHON_VERSION" --no-bin
    "$UV" venv --clear --force --no-project --managed-python --python "$PYTHON_VERSION" .venv
fi
"$UV" pip install --python .venv/bin/python --only-binary :all: --require-hashes -r requirements.lock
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
rm -rf "$UV_CACHE_DIR"
echo "Klart. Starta programmet från programmenyn eller skrivbordet."
