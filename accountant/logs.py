"""Roterande logg utan bokföringsinnehåll (plan 2.6).

Programmet loggar bara id:n, tider och feltyper. Filtret är ett extra skydd för
text från tredjepartsbibliotek och undantag: siffergrupper, e-post, citerad text
och sökvägar maskeras även i felsökningsläge.
"""
from __future__ import annotations

import logging
import logging.handlers
import re
import sys
import traceback
from pathlib import Path

LOG = logging.getLogger("accountant")
_MASKS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<e-post>"),
    (re.compile(r"'[^'\n]*'|\"[^\"\n]*\""), "<text>"),
    (re.compile(r"(?:[A-Za-z]:)?(?:[\\/][^\\/\n:]+){2,}"), "<sökväg>"),
    (re.compile(r"\d[\d \-.,]{4,}\d"), "<tal>"),
]


def redact(text: str) -> str:
    for pattern, replacement in _MASKS:
        text = pattern.sub(replacement, text)
    return text


class SafeFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        head = f"{self.formatTime(record)} {record.levelname} {record.name}: "
        body = redact(record.getMessage())
        if record.exc_info and record.exc_info[0]:
            # Undantagets text kan innehålla dokumentdata; behåll bara typ och plats.
            frames = traceback.extract_tb(record.exc_info[2])
            where = " < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(frames))
            body += f" [{record.exc_info[0].__name__} vid {where}]"
        return head + body


def setup(folder: Path, level: str = "INFO", days: int = 30) -> Path:
    target = folder / "accountant.log"
    handler = logging.handlers.TimedRotatingFileHandler(
        target, when="midnight", backupCount=max(1, days), encoding="utf-8")
    handler.setFormatter(SafeFormatter())
    for old in list(LOG.handlers):
        LOG.removeHandler(old)
        old.close()
    LOG.addHandler(handler)
    LOG.setLevel(level)
    LOG.propagate = False

    def crash(kind, value, tb):
        LOG.critical("Ohanterat fel", exc_info=(kind, value, tb))
        sys.__excepthook__(kind, value, tb)

    sys.excepthook = crash
    return target
