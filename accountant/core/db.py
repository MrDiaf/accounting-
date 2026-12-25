"""SQLite med migreringar, miljöskydd och oföränderlig historik (1.7, 1.11, 2.7)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

MIGRATIONS = [
    """
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE accounts (number INTEGER PRIMARY KEY, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE suppliers (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, orgno TEXT NOT NULL DEFAULT '',
        account INTEGER, export_code INTEGER UNIQUE);
    CREATE TABLE files (
        id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
        path TEXT NOT NULL, copied INTEGER NOT NULL, source TEXT NOT NULL, imported_at TEXT NOT NULL);
    CREATE TABLE documents (
        id INTEGER PRIMARY KEY, file_id INTEGER REFERENCES files(id), pages TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'waiting'
            CHECK (status IN ('waiting','review','ready','approved','rejected','error')),
        doc_type TEXT NOT NULL DEFAULT 'receipt', method TEXT NOT NULL DEFAULT '',
        fields TEXT NOT NULL DEFAULT '{}', original TEXT, journal TEXT NOT NULL DEFAULT '[]',
        category TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
        edits TEXT NOT NULL DEFAULT '{}', rule_info TEXT NOT NULL DEFAULT '{}',
        voucher_year INTEGER, voucher_no INTEGER, seconds REAL,
        created_at TEXT NOT NULL, approved_at TEXT, approved_by TEXT NOT NULL DEFAULT '',
        UNIQUE (voucher_year, voucher_no));
    CREATE INDEX documents_status ON documents(status);
    CREATE TABLE history (
        id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id),
        at TEXT NOT NULL, field TEXT NOT NULL, old TEXT, new TEXT, source TEXT NOT NULL);
    CREATE INDEX history_document ON history(document_id);
    CREATE TRIGGER history_no_update BEFORE UPDATE ON history
        BEGIN SELECT RAISE(ABORT, 'Historiken kan inte ändras'); END;
    CREATE TRIGGER history_no_delete BEFORE DELETE ON history
        BEGIN SELECT RAISE(ABORT, 'Historiken kan inte raderas'); END;
    CREATE TRIGGER original_locked BEFORE UPDATE OF original ON documents
        WHEN OLD.original IS NOT NULL AND NEW.original IS NOT OLD.original
        BEGIN SELECT RAISE(ABORT, 'Ursprungligt OCR-resultat kan inte ändras'); END;
    CREATE TABLE rules (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
        priority INTEGER NOT NULL DEFAULT 0, conditions TEXT NOT NULL, lines TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'manual', created_at TEXT NOT NULL);
    CREATE TABLE templates (doc_type TEXT PRIMARY KEY, lines TEXT NOT NULL);
    """,
]


class ProfileMismatch(RuntimeError):
    pass


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str, profile: str):
        self.path = Path(path)
        self.con = sqlite3.connect(self.path, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.execute("PRAGMA journal_mode=WAL")
        try:
            self._migrate(profile)
        except Exception:
            self.con.close()
            raise

    def _migrate(self, profile: str) -> None:
        version = self.con.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("Databasen kommer från en nyare programversion. Uppdatera programmet.")
        if version:
            owner = self.get_meta("profile")
            if owner != profile:
                raise ProfileMismatch(f"Databasen tillhör miljön {owner}, inte {profile}.")
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            # executescript hanterar triggrar; BEGIN/COMMIT gör varje steg odelbart.
            try:
                self.con.executescript(f"BEGIN;{script}\nPRAGMA user_version={number};COMMIT;")
            except Exception:
                if self.con.in_transaction:
                    self.con.execute("ROLLBACK")
                raise
        if not version:
            self.set_meta("profile", profile)
            self.set_meta("installed_at", now())     # behövs för Gmail-gränsen i 4.7

    @contextmanager
    def tx(self):
        if self.con.in_transaction:
            yield self.con
            return
        self.con.execute("BEGIN IMMEDIATE")
        try:
            yield self.con
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        self.con.execute("COMMIT")

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        return self.con.execute(sql, args).fetchall()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self.con.execute(sql, args).fetchone()

    def run(self, sql: str, *args) -> int:
        return self.con.execute(sql, args).lastrowid

    def get_meta(self, key: str, default=None):
        row = self.one("SELECT value FROM meta WHERE key=?", key)
        return row[0] if row else default

    def set_meta(self, key: str, value) -> None:
        self.run("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, str(value))

    def get_json(self, key: str, default):
        raw = self.get_meta(key)
        return json.loads(raw) if raw else default

    def set_json(self, key: str, value) -> None:
        self.set_meta(key, json.dumps(value, ensure_ascii=False))

    def integrity(self) -> str:
        return self.con.execute("PRAGMA integrity_check").fetchone()[0]

    def snapshot(self, target: Path) -> None:
        copy = sqlite3.connect(target)
        try:
            self.con.backup(copy)
        finally:
            copy.close()

    def close(self) -> None:
        self.con.close()
