"""Miljöprofiler, sökvägar och inställningar (plan 2.4, 2.7).

Utveckling och produktion har skilda datamappar och skilda settings.json.
Ingen användardata skrivs i Git-repot.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

DEV, PROD = "development", "production"
RESOURCES = Path(__file__).parent / "resources"

DEFAULTS = {
    "language": "sv",
    "ocr_thai": False,
    "review_mode": "manual",          # manual | assisted | automatic (1.3)
    "save_rules": "ask",              # ask | never | always (1.4)
    "archive_copy": True,             # 1.9
    "archive_folders": "{year}/{month}/{type}",
    "archive_filename": "{date}_{supplier}_{id}",
    "export_template": "A",
    "ocr_timeout": 60,                # 3.3
    "log_level": "INFO",              # 2.6
    "log_days": 30,
    "backup": {"enabled": True, "every_hours": 24, "keep": 30, "verify": True, "encrypt": False},
    # Tomma värden = undermapp i datamappen
    "paths": {"database": "", "documents": "", "backups": "", "exports": "", "models": "", "logs": ""},
}
CHOICES = {
    "language": {"sv", "en", "th"},
    "review_mode": {"manual", "assisted", "automatic"},
    "save_rules": {"ask", "never", "always"},
    "export_template": {"A", "B"},
    "log_level": {"DEBUG", "INFO", "WARNING", "ERROR"},
}


def default_base() -> Path:
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return root / "AccountantApp"


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class Config:
    def __init__(self, profile: str = PROD, base: Path | None = None):
        if profile not in (DEV, PROD):
            raise ValueError(f"Okänd miljöprofil: {profile}")
        self.profile = profile
        base = Path(base) if base else default_base()
        # Utvecklingsdata ligger i en egen gren så att den kan raderas utan risk.
        self.base = base / "development" if profile == DEV else base
        self.file = self.base / "settings.json"
        self.values = copy.deepcopy(DEFAULTS)
        if self.is_dev:
            self.values["log_level"] = "DEBUG"
        if self.file.exists():
            self.values = _merge(self.values, json.loads(self.file.read_text("utf-8")))
        for key, allowed in CHOICES.items():
            if self.values[key] not in allowed:
                self.values[key] = DEFAULTS[key]

    @property
    def is_dev(self) -> bool:
        return self.profile == DEV

    def __getitem__(self, key):
        return self.values[key]

    def update(self, changes: dict) -> None:
        for key, value in changes.items():
            if key in CHOICES and value not in CHOICES[key]:
                raise ValueError(f"Ogiltigt värde för {key}: {value}")
        self.values = _merge(self.values, changes)
        self.save()

    def save(self) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.values, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.file)

    def path(self, kind: str) -> Path:
        custom = self.values["paths"].get(kind)
        folder = Path(custom).expanduser() if custom else self.base / kind
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    @property
    def db_file(self) -> Path:
        name = "accounting-dev.sqlite3" if self.is_dev else "accounting.sqlite3"
        return self.path("database") / name
