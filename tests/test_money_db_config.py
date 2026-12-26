import logging
import sqlite3

import pytest

from accountant import logs
from accountant.config import DEV, PROD, Config
from accountant.core.db import Database, ProfileMismatch
from accountant.core.money import fmt, parse_amount, vat_from_gross
from accountant.core.service import reset_development


@pytest.mark.parametrize("text,ore", [
    ("1 932,30", 193230), ("1932.30kr", 193230), ("1,544.66", 154466), ("12 872,20 SEK", 1287220), ("*6960.00", 696000),
    ("149:-", 14900), ("4185", 418500), ("-0,80", -80), ("1.234.567,89", 123456789), ("12.500", 1250000), ("0,00", 0),
    ("abc", None), ("", None), (None, None), ("1,2345", None), (149, 14900), (26.48, 2648)])
def test_parse_amount(text, ore):
    assert parse_amount(text) == ore


def test_format_and_vat():
    assert fmt(-123456789) == "-1 234 567,89" and fmt(5) == "0,05" and fmt(None) == ""
    assert vat_from_gross(696000, 6) == 39396 and vat_from_gross(193230, 12) == 20703


def test_profiles_are_separate_and_protected(tmp_path):
    prod, dev = Config(PROD, tmp_path), Config(DEV, tmp_path)
    assert prod.db_file != dev.db_file and dev["log_level"] == "DEBUG" and prod["log_level"] == "INFO"
    Database(prod.db_file, PROD).close()
    with pytest.raises(ProfileMismatch):
        Database(prod.db_file, DEV)
    dev.save()
    with pytest.raises(PermissionError):
        reset_development(prod)
    reset_development(dev)
    assert prod.db_file.exists() and not dev.base.exists()


def test_settings_roundtrip_and_validation(tmp_path):
    cfg = Config(PROD, tmp_path)
    cfg.update({"backup": {"keep": 5}})
    again = Config(PROD, tmp_path)
    assert again["backup"]["keep"] == 5 and again["backup"]["enabled"] is True
    with pytest.raises(ValueError):
        cfg.update({"review_mode": "yolo"})


def test_history_and_original_are_immutable(service):
    ident = service.create_manual()
    service.save(ident, {"supplier": "A"})
    for sql in ("UPDATE history SET new='x'", "DELETE FROM history"):
        with pytest.raises(sqlite3.DatabaseError):
            service.db.run(sql)
    service.db.run("UPDATE documents SET original='{}' WHERE id=?", ident)
    with pytest.raises(sqlite3.DatabaseError):
        service.db.run("UPDATE documents SET original='{\"a\":1}' WHERE id=?", ident)


def test_newer_database_is_refused(tmp_path):
    db = Database(tmp_path / "a.sqlite3", PROD)
    db.run("PRAGMA user_version=99")
    db.close()
    with pytest.raises(RuntimeError):
        Database(tmp_path / "a.sqlite3", PROD)


def test_log_hides_bookkeeping_content(tmp_path):
    path = logs.setup(tmp_path, "DEBUG")
    logs.LOG.debug("Läste kund@example.com total 1 932,30 org 556016-0680 fil '/home/x/kvitto.pdf'")
    try:
        raise ValueError("Hemlig Leverantör 1932,30")
    except ValueError:
        logs.LOG.exception("Fel i underlag %s", 7)
    for handler in logs.LOG.handlers:
        handler.flush()
    text = path.read_text("utf-8")
    for secret in ("kund@", "1 932", "556016", "kvitto.pdf", "Hemlig", "1932,30"):
        assert secret not in text
    assert "ValueError" in text and "underlag 7" in text
    logging.shutdown([])
