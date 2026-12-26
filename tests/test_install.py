"""Installationsskripten, låsfilen och guiden ska beskriva samma miljö."""
import re
import sys
from pathlib import Path

from accountant import diagnostics

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8-sig")


def test_scripts_pin_the_same_versions():
    sh, ps = read("install.sh"), read("install.ps1")
    assert re.search(r"^UV_VERSION=(\S+)", sh, re.M)[1] == re.search(r"\$uvVersion = '(.+)'", ps)[1]
    assert re.search(r"^PYTHON_VERSION=(\S+)", sh, re.M)[1] == re.search(r"\$pythonVersion = '(.+)'", ps)[1]


def test_lock_covers_every_requirement():
    def names(text):
        return {m.lower().replace("_", "-") for m in re.findall(r"^([A-Za-z0-9_-]+)[=><]", text, re.M)}
    assert names(read("requirements.txt")) <= names(read("requirements.lock"))


def test_windows_only_package_is_not_reported_missing_elsewhere(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert "msvc-runtime" not in diagnostics.packages()
    monkeypatch.setattr(sys, "platform", "win32")
    assert "msvc-runtime" in diagnostics.packages()
