"""Start och underhållskommandon. Skripten i roten anropar det här."""
from __future__ import annotations

import argparse
import multiprocessing
import os
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(prog="accountant")
    parser.add_argument("--profile", choices=["production", "development"], default=os.environ.get("ACCOUNTANT_PROFILE", "production"))
    parser.add_argument("--base", type=Path, help="annan datamapp än standard")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--init", action="store_true", help="skapa inställningar och databas, eller migrera databasen")
    group.add_argument("--backup", action="store_true", help="säkerhetskopiera nu")
    group.add_argument("--check", action="store_true", help="kontrollera installationen, inklusive OCR")
    group.add_argument("--reset-dev", action="store_true", help="radera utvecklingsmiljöns data")
    args = parser.parse_args()

    from . import logs
    from .config import Config
    config = Config(args.profile, args.base)
    if args.reset_dev:
        from .core.service import reset_development
        reset_development(config)
        print("Utvecklingsmiljön är återställd.")
        return 0
    logs.setup(config.path("logs"), config["log_level"], config["log_days"])
    if args.init:
        return init(config)
    if args.backup:
        return make_backup(config)
    if args.check:
        return check(config)
    from .ui.main import run
    return run(config)


def init(config) -> int:
    from .core.service import Service
    from .logs import LOG
    if not config.file.exists():
        config.save()
    Service(config).close()
    if config["ocr_thai"]:
        from .ocr.engine import RapidEngine
        RapidEngine(str(config.path("models")), thai=True)          # laddar ner modellen
    LOG.info("Databas och inställningar är förberedda")
    print(f"Datamapp: {config.base}")
    return 0


def make_backup(config) -> int:
    """Körs före uppdatering. Rör inte schemat, så att kopian passar den gamla versionen."""
    import sqlite3
    from datetime import datetime
    if not config.db_file.exists():
        print("Ingen databas att säkerhetskopiera ännu.")
        return 0
    target = config.path("backups") / f"pre-update-{config.profile}-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
    source, copy = sqlite3.connect(config.db_file), sqlite3.connect(target)
    try:
        source.backup(copy)
        ok = copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        source.close(), copy.close()
    print(f"Databasen kopierad till {target}" if ok else "Kopian är skadad")
    return 0 if ok else 1


def check(config) -> int:
    import time

    import cv2
    import numpy as np

    from . import diagnostics
    from .core.service import Service
    from .ocr.worker import OcrWorker
    service = Service(config)
    data = diagnostics.report(config, service.db)
    service.close()
    faults = diagnostics.problems(data)
    img = np.full((200, 700, 3), 255, np.uint8)
    cv2.putText(img, "TOTAL 1234,50", (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4)
    worker = OcrWorker(str(config.path("models")), config["ocr_thai"])
    try:
        start = time.monotonic()
        found = " ".join(t for _, t, _ in worker.read(img, start + 60))
        if "1234" not in found.replace(" ", ""):
            faults.append("OCR läste inte provbilden rätt")
        print(f"OCR svarade på {time.monotonic() - start:.1f} s")
    except Exception as exc:
        faults.append(f"OCR fungerar inte ({type(exc).__name__})")
    finally:
        worker.stop()
    for fault in faults:
        print("FEL:", fault)
    print("Installationen fungerar." if not faults else "Installationen har problem.")
    return 1 if faults else 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
