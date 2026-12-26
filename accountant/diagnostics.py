"""Diagnostik (2.6). Rapporten innehåller inga bokföringsuppgifter, namn eller sökvägar."""
from __future__ import annotations

import importlib.metadata
import json
import platform
import re
import shutil
import sys
from pathlib import Path

import psutil

from . import __version__

REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


def packages() -> dict[str, str]:
    out = {}
    for line in REQUIREMENTS.read_text().splitlines():
        if "win32" in line and sys.platform != "win32":
            continue
        if name := re.match(r"[A-Za-z0-9_-]+", line):
            try:
                out[name[0]] = importlib.metadata.version(name[0])
            except importlib.metadata.PackageNotFoundError:
                out[name[0]] = "SAKNAS"
    return out


def report(config, db=None) -> dict:
    memory = psutil.virtual_memory()
    try:
        import onnxruntime
        providers = onnxruntime.get_available_providers()
    except Exception as exc:
        providers = [type(exc).__name__]
    out = {
        "program": __version__, "profile": config.profile, "python": platform.python_version(),
        "system": f"{platform.system()} {platform.release()} {platform.machine()}",
        "cpu": {"cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count(), "model": _cpu()},
        "ram_gb": {"total": round(memory.total / 2**30, 1), "available": round(memory.available / 2**30, 1)},
        "ocr_providers": providers, "gpu_in_use": any("CPU" not in p and "Azure" not in p for p in providers),
        "disk_free_gb": {k: round(shutil.disk_usage(config.path(k)).free / 2**30, 1) for k in ("database", "documents", "backups")},
        "packages": packages(), "libreoffice": bool(shutil.which("soffice") or shutil.which("libreoffice")),
    }
    if db is not None:
        timing = db.one("SELECT COUNT(seconds), AVG(seconds), MAX(seconds) FROM documents")
        out["database"] = {"integrity": db.integrity(), "schema": db.one("PRAGMA user_version")[0],
                           "size_mb": round(config.db_file.stat().st_size / 1e6, 2),
                           "documents": {r[0]: r[1] for r in db.all("SELECT status, COUNT(*) FROM documents GROUP BY status")},
                           "missing_originals": sum(not Path(r[0]).exists() for r in db.all("SELECT path FROM files")),
                           "last_backup": db.get_meta("last_backup"),
                           "ocr_seconds": {"count": timing[0], "mean": round(timing[1] or 0, 1), "max": timing[2]}}
    return out


def _cpu() -> str:
    if sys.platform.startswith("linux"):
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor()


def problems(data: dict) -> list[str]:
    out = [f"Paketet {k} saknas" for k, v in data["packages"].items() if v == "SAKNAS"]
    if data["ram_gb"]["available"] < 0.7:
        out.append("Mindre än 0,7 GB ledigt minne")
    if min(data["disk_free_gb"].values()) < 1:
        out.append("Mindre än 1 GB ledigt diskutrymme")
    database = data.get("database")
    if database and database["integrity"] != "ok":
        out.append("Databasen är skadad. Återställ en säkerhetskopia.")
    if database and database["missing_originals"]:
        out.append(f"{database['missing_originals']} originalfiler hittas inte")
    return out


def as_text(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)
