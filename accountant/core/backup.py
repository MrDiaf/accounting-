"""Säkerhetskopiering, kontroll och återställning (1.12)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

MAGIC = b"ACCBK1"
CHUNK = 1 << 20


class BackupError(RuntimeError):
    pass


def _key(password: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode())


def encrypt(source: Path, target: Path, password: str) -> None:
    """AES-256-GCM i block. Blocknummer och slutmarkering ingår så att avkortning upptäcks."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, prefix = os.urandom(16), os.urandom(7)
    cipher = AESGCM(_key(password, salt))
    with open(source, "rb") as src, open(target, "wb") as dst:
        dst.write(MAGIC + salt + prefix)
        block, number = src.read(CHUNK), 0
        while True:
            following = src.read(CHUNK)
            last = not following
            dst.write(cipher.encrypt(prefix + struct.pack(">I?", number, last), block, MAGIC))
            if last:
                return
            block, number = following, number + 1


def decrypt(source: Path, target: Path, password: str) -> None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    with open(source, "rb") as src, open(target, "wb") as dst:
        if src.read(len(MAGIC)) != MAGIC:
            raise BackupError("Filen är inte en krypterad säkerhetskopia")
        salt, prefix = src.read(16), src.read(7)
        cipher, number = AESGCM(_key(password, salt)), 0
        block = src.read(CHUNK + 16)
        while True:
            following = src.read(CHUNK + 16)
            last = not following
            try:
                dst.write(cipher.decrypt(prefix + struct.pack(">I?", number, last), block, MAGIC))
            except InvalidTag:
                raise BackupError("Fel lösenord eller skadad säkerhetskopia") from None
            if last:
                return
            block, number = following, number + 1


def is_encrypted(path: Path) -> bool:
    with open(path, "rb") as handle:
        return handle.read(len(MAGIC)) == MAGIC


def create(config, db, password: str | None = None) -> Path:
    folder = config.path("backups")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    name = f"backup-{config.profile}-{stamp}"
    with tempfile.TemporaryDirectory(dir=folder, prefix=".tmp-") as tmp:
        snapshot, archive = Path(tmp) / "database.sqlite3", Path(tmp) / "backup.zip"
        db.snapshot(snapshot)
        documents = config.path("documents")
        sums = {}
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            def add(path: Path, arc: str):
                digest = hashlib.sha256()
                with open(path, "rb") as src, z.open(zipfile.ZipInfo.from_file(path, arc), "w") as dst:
                    while block := src.read(CHUNK):
                        digest.update(block)
                        dst.write(block)
                sums[arc] = digest.hexdigest()

            add(snapshot, "database.sqlite3")           # innehåller även regler och konteringsmallar
            if config.file.exists():
                add(config.file, "settings.json")
            for sub, root in (("documents", documents), ("templates", config.base / "templates")):
                for path in sorted(root.rglob("*")) if root.exists() else []:
                    if path.is_file() and not path.name.endswith(".part"):
                        add(path, f"{sub}/{path.relative_to(root).as_posix()}")
            z.writestr("manifest.json", json.dumps(
                {"profile": config.profile, "created": stamp, "documents_root": str(documents), "sha256": sums}))
        target = folder / (name + (".zip.enc" if password else ".zip"))
        if password:
            encrypt(archive, Path(tmp) / "out", password)
            os.replace(Path(tmp) / "out", target)
        else:
            os.replace(archive, target)
    if config["backup"]["verify"]:
        verify(target, password)
    prune(folder, config.profile, config["backup"]["keep"])
    db.set_meta("last_backup", datetime.now().isoformat(timespec="seconds"))
    return target


def _open(path: Path, password: str | None, tmp: Path) -> Path:
    if not is_encrypted(path):
        return path
    if not password:
        raise BackupError("Säkerhetskopian är krypterad. Ange lösenordet.")
    plain = tmp / "plain.zip"
    decrypt(path, plain, password)
    return plain


def _extract(path: Path, password: str | None, target: Path) -> dict:
    """Packa upp och kontrollera varje fil mot manifestet samt databasens integritet."""
    archive = _open(path, password, target)
    out = target / "content"
    out.mkdir()
    try:
        with zipfile.ZipFile(archive) as z:
            manifest = json.loads(z.read("manifest.json"))
            names = {n for n in z.namelist() if not n.endswith("/")} - {"manifest.json"}
            if names != set(manifest["sha256"]):
                raise BackupError("Säkerhetskopian saknar filer")
            for name, expected in manifest["sha256"].items():
                file = (out / name).resolve()
                if not file.is_relative_to(out.resolve()):
                    raise BackupError("Ogiltig sökväg i säkerhetskopian")
                file.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                with z.open(name) as src, open(file, "wb") as dst:
                    while block := src.read(CHUNK):
                        digest.update(block)
                        dst.write(block)
                if digest.hexdigest() != expected:
                    raise BackupError("En fil i säkerhetskopian är skadad")
    except (zipfile.BadZipFile, KeyError, ValueError, EOFError) as exc:
        raise BackupError("Säkerhetskopian kan inte läsas") from exc
    con = sqlite3.connect(out / "database.sqlite3")
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError("Databasen i säkerhetskopian är skadad")
    finally:
        con.close()
    return manifest


def verify(path: Path, password: str | None = None) -> None:
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".tmp-") as tmp:
        _extract(path, password, Path(tmp))


def restore(path: Path, config, password: str | None = None) -> None:
    """Återställ. Databasen måste vara stängd. Nuvarande data flyttas undan, raderas inte."""
    base = config.base
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix=".tmp-restore-") as tmp:
        manifest = _extract(path, password, Path(tmp))
        if manifest["profile"] != config.profile:
            raise BackupError("Säkerhetskopian tillhör en annan miljö")
        content = Path(tmp) / "content"
        documents, database = config.path("documents"), config.db_file
        old = base / f"before-restore-{datetime.now():%Y%m%d-%H%M%S-%f}"
        old.mkdir()
        for path_ in [database, *(database.with_name(database.name + s) for s in ("-wal", "-shm"))]:
            if path_.exists():
                shutil.move(path_, old / path_.name)
        shutil.move(content / "database.sqlite3", database)
        # Arkivet är tillväxtbart: lägg tillbaka det som saknas eller skiljer sig, ta inte bort nyare filer.
        for sub, root in (("documents", documents), ("templates", base / "templates")):
            source = content / sub
            for file in sorted(source.rglob("*")) if source.exists() else []:
                if file.is_file():
                    target = root / file.relative_to(source)
                    if target.exists():
                        keep = old / sub / file.relative_to(source)
                        keep.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(target, keep)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(file, target)
        con = sqlite3.connect(database)
        try:        # Arkivmappen kan ligga på en annan plats på den nya datorn.
            before = manifest["documents_root"]
            for ident, stored in con.execute("SELECT id, path FROM files WHERE copied=1").fetchall():
                for sep in ("/", "\\"):
                    if stored.startswith(before.rstrip("/\\") + sep):
                        rest = stored[len(before.rstrip("/\\")) + 1:].replace("\\", "/")
                        con.execute("UPDATE files SET path=? WHERE id=?", (str(documents / rest), ident))
                        break
            con.commit()
        finally:
            con.close()
        if (content / "settings.json").exists():
            saved = json.loads((content / "settings.json").read_text("utf-8"))
            saved.pop("paths", None)            # datorns egna lagringsplatser behålls
            config.update(saved)


def prune(folder: Path, profile: str, keep: int) -> None:
    files = sorted(folder.glob(f"backup-{profile}-*.zip*"), key=lambda p: p.name, reverse=True)
    for old in files[max(1, int(keep)):]:
        old.unlink()


def due(config, db) -> bool:
    if not config["backup"]["enabled"]:
        return False
    last = db.get_meta("last_backup")
    return not last or datetime.now() - datetime.fromisoformat(last) >= timedelta(hours=config["backup"]["every_hours"])
