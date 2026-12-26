"""Kontrollsummor och lokalt dokumentarkiv (1.9, 1.10)."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path


def sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def safe_name(text: str, fallback: str = "okand") -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", str(text))
    text = re.sub(r"\s+", "_", text).strip("._ ")
    # Windows tillåter inte dessa som filnamn.
    if not text or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", text):
        return fallback
    return text[:80]


def copy_verified(source: Path, target: Path, digest: str) -> Path:
    """Kopiera utan att skriva över och kontrollera att kopian är identisk."""
    target.parent.mkdir(parents=True, exist_ok=True)
    stem, number = target.stem, 1
    while target.exists():
        if sha256(target) == digest:
            return target
        number += 1
        target = target.with_name(f"{stem}_{number}{target.suffix}")
    tmp = target.with_name(target.name + ".part")
    try:
        shutil.copyfile(source, tmp)
        if sha256(tmp) != digest:
            raise OSError("Kopian i arkivet stämmer inte med originalet")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def target_path(root: Path, folders: str, filename: str, *, when: str, doc_type: str, supplier: str,
                ident: int, suffix: str) -> Path:
    year, month = (when or "0000-00")[:4], (when or "0000-00")[5:7]
    values = {"year": year, "month": month, "type": safe_name(doc_type), "date": when or "utan-datum",
              "supplier": safe_name(supplier), "id": ident}
    parts = [safe_name(part.format(**values)) for part in re.split(r"[\\/]", folders) if part.strip()]
    return root.joinpath(*parts, safe_name(filename.format(**values), str(ident)) + suffix.lower())
