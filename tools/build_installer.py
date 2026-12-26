"""Bygger installationsguiden för Windows: dist/AccountantApp-Setup.exe. Körs på Linux.

    ./install.sh && sudo apt install nsis
    .venv/bin/python tools/build_installer.py

Guiden innehåller en egen Python, beroendena i requirements.lock och de filer i accountant/ som Git känner till.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from accountant import __version__  # noqa: E402

BUILD, OUT = ROOT / "build", ROOT / "dist" / "AccountantApp-Setup.exe"
STAGE = BUILD / "stage"


def main() -> None:
    uv = os.environ.get("UV") or next(map(str, ROOT.glob(".tools/uv-*/*/uv")), None) or shutil.which("uv")
    makensis = os.environ.get("MAKENSIS") or shutil.which("makensis")
    if not uv or not makensis:
        sys.exit("uv eller makensis saknas. Kör: ./install.sh && sudo apt install nsis")
    # Samma Python-version som i installationsskripten.
    version = re.search(r"^PYTHON_VERSION=(\S+)", (ROOT / "install.sh").read_text(), re.M)[1]
    python_id = f"cpython-{version}-windows-x86_64-none"
    env = {**os.environ, "UV_PYTHON_INSTALL_DIR": str(BUILD / "python"), "UV_NO_CONFIG": "1", "UV_LINK_MODE": "copy"}

    shutil.rmtree(STAGE, ignore_errors=True)
    subprocess.run([uv, "python", "install", python_id, "--no-bin"], check=True, env=env)
    shutil.copytree(BUILD / "python" / python_id, STAGE / "python", ignore_dangling_symlinks=True)
    site = STAGE / "python" / "Lib" / "site-packages"
    subprocess.run([uv, "pip", "install", "-q", "--target", site, "--python-platform", "x86_64-pc-windows-msvc",
                    "--python-version", "3.12", "--only-binary", ":all:", "--require-hashes", "-r", ROOT / "requirements.lock"],
                   check=True, env=env)
    # Windows söker först bredvid python.exe. Då räcker det att Visual C++-biblioteken ligger där.
    runtime = list((site / "Scripts").glob("*140*.dll"))
    if not {"msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"} <= {p.name for p in runtime}:
        sys.exit("Visual C++-biblioteken saknas i paketet msvc-runtime")
    for dll in runtime:
        shutil.copy2(dll, STAGE / "python")

    files = subprocess.run(["git", "ls-files", "-z", "accountant", "requirements.txt"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    for name in filter(None, files.split("\0")):
        target = STAGE / "app" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)

    OUT.parent.mkdir(exist_ok=True)
    size = sum(p.stat().st_size for p in STAGE.rglob("*") if p.is_file()) // 1024
    subprocess.run([makensis, "-V2", "-INPUTCHARSET", "UTF8", f"-DVERSION={__version__}", f"-DSTAGE={STAGE}", f"-DOUT={OUT}",
                    f"-DSIZE_KB={size}", ROOT / "tools" / "installer.nsi"], check=True)
    print(f"{OUT} ({OUT.stat().st_size / 2**20:.0f} MB, version {__version__})")


if __name__ == "__main__":
    main()
