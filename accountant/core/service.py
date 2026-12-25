"""Arbetsflödet från fil till godkänd verifikation. Gränssnittet anropar bara detta lager."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .. import logs
from . import archive, reader, rules
from .db import Database, now
from .extract import Profile, extract, merge_missing, norm, rate_of
from .imaging import Edits
from .rules import DEFAULT_ACCOUNTS, DEFAULT_TEMPLATES, DOC_TYPES, Decision, Rule
from .validate import REQUIRED, check, check_journal, is_certain, value

CATEGORIES = ("purchase", "food_sales", "service_sales", "resale", "fee")
SALES_TYPES = {1: "Klippning+ Färger+slingor", 2: "Klippning", 3: "Klippning+ Färger", 4: "Klippning+ slingor",
               5: "Städning", 6: "Hårfärg", 7: "Städning", 8: "Arvode", 9: "Vidarefakturering"}
FIELD_KEYS = ("supplier", "orgno", "doc_date", "due_date", "total", "net", "vat", "vat_rates", "discount",
              "payment_method", "currency", "ocr_ref", "doc_no", "groups", "transactions", "returns", "sales_type")
BLOCKING = {"journal_empty", "journal_unbalanced", "account_missing", "negative_amount"}
EMPTY = (None, "", [])


class Duplicate(Exception):
    def __init__(self, file_id: int):
        super().__init__("Filen finns redan")
        self.file_id = file_id


class CannotApprove(Exception):
    def __init__(self, issues):
        super().__init__("Underlaget kan inte godkännas")
        self.issues = issues


@dataclass
class Document:
    id: int
    file_id: int | None
    pages: list[int]
    status: str
    doc_type: str
    method: str
    fields: dict
    journal: list[dict]
    category: str
    text: str
    edits: dict
    rule_info: dict
    voucher_year: int | None
    voucher_no: int | None
    seconds: float | None
    created_at: str
    approved_at: str | None
    approved_by: str
    original: dict | None = field(repr=False, default=None)

    @property
    def voucher(self) -> str:
        return f"{self.voucher_year}-{self.voucher_no}" if self.voucher_no else ""

    @property
    def issues(self) -> list[dict]:
        return check(self.doc_type, self.fields, self.journal)


@dataclass
class Reading:
    doc_type: str
    fields: dict
    cells: list[dict]
    text: str
    method: str
    seconds: float
    edits: dict


def default_category(doc_type: str) -> str:
    return {"z_report": "food_sales", "sales_invoice": "service_sales"}.get(doc_type, "purchase")


def parse_page_groups(text: str, count: int) -> list[list[int]]:
    """'1-2, 3, 4+6' -> [[0, 1], [2], [3, 5]]. Varje grupp blir ett underlag (1.15)."""
    groups, used = [], set()
    for part in filter(None, (p.strip() for p in text.split(","))):
        pages = []
        for piece in part.split("+"):
            m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", piece)
            if not m:
                raise ValueError(part)
            first, last = int(m[1]), int(m[2] or m[1])
            if not 1 <= first <= last <= count:
                raise ValueError(part)
            pages += range(first - 1, last)
        if used & set(pages) or len(set(pages)) != len(pages):
            raise ValueError(part)
        used |= set(pages)
        groups.append(pages)
    if not groups:
        raise ValueError(text)
    return groups


def read_document(path: Path, pages: list[int], worker, profile: Profile, suppliers: list[dict], *,
                  edits: dict | None = None, force_ocr=False, timeout: float = 60, doc_type: str | None = None) -> Reading:
    """Läs ett underlag. Rör inte databasen och kan därför köras i en bakgrundstråd."""
    start = time.monotonic()
    page_edits = {int(p): Edits(**e) for p, e in (edits or {}).items()}
    cells, method = reader.read_pages(path, pages, worker, page_edits, force_ocr, timeout)
    kind, fields = extract(cells, profile, suppliers, doc_type)
    missing = [k for k in REQUIRED[kind] if value(fields, k) in EMPTY]
    left = timeout - (time.monotonic() - start)
    # Andra försöket läser fotot obehandlat, om det ryms inom tidsgränsen.
    if method in ("ocr", "mixed") and missing and left > 1.5 * (time.monotonic() - start):
        again, _ = reader.read_pages(path, pages, worker, page_edits, force_ocr, left, plain=True)
        _, second = extract(again, profile, suppliers, kind)
        fields = merge_missing(fields, second)
        fields["_seen"] = {k: sorted(set(v) | set(second["_seen"].get(k, []))) for k, v in fields["_seen"].items()}
    return Reading(kind, fields, [c.to_dict() for c in cells], "\n".join(c.text for c in cells), method,
                   round(time.monotonic() - start, 2), {str(p): e.to_dict() for p, e in page_edits.items()})


class Service:
    def __init__(self, config):
        self.config = config
        self.db = Database(config.db_file, config.profile)
        if not self.db.one("SELECT 1 FROM accounts LIMIT 1") and not self.db.get_meta("seeded"):
            with self.db.tx():
                for number, name in DEFAULT_ACCOUNTS.items():
                    self.db.run("INSERT INTO accounts(number,name) VALUES(?,?)", number, name)
                self.db.set_meta("seeded", 1)

    def close(self):
        self.db.close()

    # --- företagsprofil och register ---------------------------------------------------------

    def company(self) -> dict:
        year = date.today().year
        return {"name": "", "trade_names": [], "orgno": "", "address": "", "phone": "",
                "fiscal_start": f"{year}-01-01", "excel_file": "", **self.db.get_json("company", {})}

    def set_company(self, data: dict) -> None:
        self.db.set_json("company", {**self.company(), **data})

    def profile(self) -> Profile:
        company = self.company()
        return Profile([n for n in [company["name"], *company["trade_names"]] if n], company["orgno"])

    def fiscal_year(self, iso: str) -> int:
        """Räkenskapsåret betecknas med det år då det börjar."""
        year, start = int(iso[:4]), self.company()["fiscal_start"][5:]
        return year if iso[5:] >= start else year - 1

    def accounts(self) -> list[dict]:
        return [dict(r) for r in self.db.all("SELECT number, name, active FROM accounts ORDER BY number")]

    def set_account(self, number: int, name: str, active=True) -> None:
        if not 1000 <= int(number) <= 9999:
            raise ValueError("Kontonummer ska ha fyra siffror")
        self.db.run("INSERT INTO accounts VALUES(?,?,?) ON CONFLICT(number) DO UPDATE SET name=excluded.name, "
                    "active=excluded.active", int(number), name.strip(), int(active))

    def delete_account(self, number: int) -> None:
        self.db.run("DELETE FROM accounts WHERE number=?", number)

    def suppliers(self) -> list[dict]:
        return [dict(r) for r in self.db.all("SELECT * FROM suppliers ORDER BY name COLLATE NOCASE")]

    def set_supplier(self, name: str, orgno="", account: int | None = None, export_code: int | None = None,
                     ident: int | None = None) -> int:
        name = name.strip()
        if not name:
            raise ValueError("Leverantören saknar namn")
        with self.db.tx():
            if export_code is None:
                row = self.db.one("SELECT export_code FROM suppliers WHERE id=?", ident) if ident else None
                export_code = row[0] if row and row[0] else (self.db.one("SELECT MAX(export_code) FROM suppliers")[0] or 0) + 1
            if ident:
                self.db.run("UPDATE suppliers SET name=?, orgno=?, account=?, export_code=? WHERE id=?",
                            name, orgno, account, export_code, ident)
                return ident
            return self.db.run("INSERT INTO suppliers(name,orgno,account,export_code) VALUES(?,?,?,?)",
                               name, orgno, account, export_code)

    def delete_supplier(self, ident: int) -> None:
        self.db.run("DELETE FROM suppliers WHERE id=?", ident)

    def templates(self) -> dict:
        saved = {r["doc_type"]: json.loads(r["lines"]) for r in self.db.all("SELECT * FROM templates")}
        return {t: saved.get(t) or DEFAULT_TEMPLATES[t] for t in DOC_TYPES}

    def set_template(self, doc_type: str, lines: list[dict]) -> None:
        self.db.run("INSERT INTO templates VALUES(?,?) ON CONFLICT(doc_type) DO UPDATE SET lines=excluded.lines",
                    doc_type, json.dumps(lines))

    # --- regler --------------------------------------------------------------------------------

    def rules(self) -> list[Rule]:
        return [Rule.from_row(r) for r in self.db.all("SELECT * FROM rules ORDER BY priority DESC, id")]

    def save_rule(self, rule: Rule) -> int:
        rule.validate()
        data = (rule.name.strip(), int(rule.active), int(rule.priority),
                json.dumps(rule.conditions, ensure_ascii=False), json.dumps(rule.lines), rule.source)
        if rule.id:
            self.db.run("UPDATE rules SET name=?,active=?,priority=?,conditions=?,lines=?,source=? WHERE id=?", *data, rule.id)
        else:
            rule.id = self.db.run("INSERT INTO rules(name,active,priority,conditions,lines,source,created_at) "
                                  "VALUES(?,?,?,?,?,?,?)", *data, now())
        return rule.id

    def delete_rule(self, ident: int) -> None:
        self.db.run("DELETE FROM rules WHERE id=?", ident)

    def remember(self, rule: Rule) -> int:
        """Spara en regel från en korrigering; samma villkor ersätter den tidigare regeln."""
        for old in self.rules():
            if old.source == "correction" and old.conditions == rule.conditions:
                rule.id, rule.priority, rule.active = old.id, old.priority, old.active
        return self.save_rule(rule)

    # --- import --------------------------------------------------------------------------------

    def import_file(self, path: Path | str, source: str = "file") -> int:
        path = Path(path).resolve()
        reader.kind(path)
        if path.stat().st_size == 0:
            raise reader.UnsupportedFile("Filen är tom")
        digest = archive.sha256(path)
        if row := self.db.one("SELECT id FROM files WHERE sha256=?", digest):
            raise Duplicate(row[0])
        stored, copied = path, bool(self.config["archive_copy"]) or source == "clipboard"
        if copied:
            target = self.config.path("documents") / "inkommande" / (archive.safe_name(path.stem) + path.suffix.lower())
            stored = archive.copy_verified(path, target, digest)
        ident = self.db.run("INSERT INTO files(sha256,name,path,copied,source,imported_at) VALUES(?,?,?,?,?,?)",
                            digest, path.name, str(stored), int(copied), source, now())
        logs.LOG.info("Fil %s importerad via %s", ident, source)
        return ident

    def file(self, ident: int) -> dict:
        return dict(self.db.one("SELECT * FROM files WHERE id=?", ident))

    def documents_of(self, file_id: int) -> list[int]:
        return [r[0] for r in self.db.all("SELECT id FROM documents WHERE file_id=? ORDER BY id", file_id)]

    def create_documents(self, file_id: int, groups: list[list[int]]) -> list[int]:
        with self.db.tx():
            return [self.db.run("INSERT INTO documents(file_id,pages,created_at) VALUES(?,?,?)",
                                file_id, json.dumps(g), now()) for g in groups]

    def create_manual(self, doc_type: str = "receipt") -> int:
        journal = rules.build_journal(self.templates()[doc_type], {}, keep_empty=True)
        return self.db.run("INSERT INTO documents(status,doc_type,method,journal,category,created_at) VALUES(?,?,?,?,?,?)",
                           "review", doc_type, "manual", json.dumps(journal), default_category(doc_type), now())

    # --- läsning -------------------------------------------------------------------------------

    def get(self, ident: int) -> Document:
        row = self.db.one("SELECT * FROM documents WHERE id=?", ident)
        if row is None:
            raise KeyError(ident)
        data = dict(row)
        for key in ("pages", "fields", "journal", "rule_info", "edits", "original"):
            data[key] = json.loads(data[key]) if data[key] else None
        return Document(**data)

    def list(self, *statuses: str) -> list[dict]:
        where = f"WHERE d.status IN ({','.join('?' * len(statuses))})" if statuses else ""
        out = []
        for r in self.db.all(f"SELECT d.id, d.status, d.doc_type, d.fields, d.voucher_year, d.voucher_no, d.pages, f.name "
                             f"FROM documents d LEFT JOIN files f ON f.id=d.file_id {where} ORDER BY d.id DESC", *statuses):
            fields = json.loads(r["fields"])
            out.append({"id": r["id"], "status": r["status"], "doc_type": r["doc_type"], "file": r["name"] or "",
                        "supplier": value(fields, "supplier"), "date": value(fields, "doc_date"),
                        "total": value(fields, "total"),
                        "voucher": f"{r['voucher_year']}-{r['voucher_no']}" if r["voucher_no"] else ""})
        return out

    def next_waiting(self) -> int | None:
        """Nästa underlag i tur, men bara när det aktuella är avslutat (1.13)."""
        if self.db.one("SELECT 1 FROM documents WHERE status='review' LIMIT 1"):
            return None
        row = self.db.one("SELECT id FROM documents WHERE status='waiting' ORDER BY id LIMIT 1")
        return row[0] if row else None

    def read_args(self, ident: int, **options) -> tuple[tuple, dict]:
        doc = self.get(ident)
        args = (Path(self.file(doc.file_id)["path"]), doc.pages)
        return args, {"profile": self.profile(), "suppliers": self.suppliers(),
                      "timeout": self.config["ocr_timeout"], **options}

    def propose(self, doc_type: str, fields: dict, text: str, chosen: int | None = None) -> tuple[Decision, list[dict]]:
        decision = rules.decide(self.rules(), doc_type, fields, text, self.templates(), self.suppliers(), chosen)
        return decision, rules.build_journal(decision.lines, fields)

    def apply_reading(self, ident: int, reading: Reading) -> str:
        """Spara avläsningen, föreslå kontering och avgör status enligt granskningsläget (1.3)."""
        fields = dict(reading.fields)
        if reading.doc_type == "sales_invoice":
            low = norm(reading.text)
            code = 5 if "stadning" in low else 6 if "harfarg" in low else 2 if "klipp" in low else None
            fields["sales_type"] = {"value": code, "conf": 0.7, "box": None, "ok": False, "note": ""}
        decision, journal = self.propose(reading.doc_type, fields, reading.text)
        before = self.get(ident)
        original = None
        if before.original is None:
            original = json.dumps({"cells": reading.cells, "fields": fields, "doc_type": reading.doc_type,
                                   "method": reading.method, "at": now()}, ensure_ascii=False)
        status = before.status if before.status == "approved" else "review"
        with self.db.tx():
            if before.original is not None:
                self._log_changes(ident, before, reading.doc_type, fields, journal, before.category, "ocr")
            self.db.run("UPDATE documents SET status=?,doc_type=?,method=?,fields=?,journal=?,category=?,text=?,edits=?,"
                        "rule_info=?,seconds=?,original=COALESCE(original,?) WHERE id=?",
                        status, reading.doc_type, reading.method, json.dumps(fields, ensure_ascii=False),
                        json.dumps(journal), default_category(reading.doc_type), reading.text, json.dumps(reading.edits),
                        json.dumps(decision.info(), ensure_ascii=False), reading.seconds, original, ident)
        logs.LOG.info("Underlag %s läst med %s på %.1f s", ident, reading.method, reading.seconds)
        if status == "approved" or self.config["review_mode"] == "manual":
            return status
        doc = self.get(ident)
        # Utan regel eller känd leverantör är kontot en gissning och ska alltid granskas (1.22).
        if decision.source not in ("rule", "supplier") and doc.doc_type != "z_report" \
                or not is_certain(doc.doc_type, doc.fields, doc.issues):
            return "review"
        if self.config["review_mode"] == "automatic":
            self.approve(ident, by="automatic")
            return "approved"
        self.db.run("UPDATE documents SET status='ready' WHERE id=?", ident)
        return "ready"

    def set_error(self, ident: int, code: str) -> None:
        """Avläsningen misslyckades; underlaget kan fyllas i för hand."""
        doc = self.get(ident)
        if doc.original is None:
            journal = doc.journal or rules.build_journal(self.templates()[doc.doc_type], {}, keep_empty=True)
            self.db.run("UPDATE documents SET status='review', method=?, journal=?, category=? WHERE id=?",
                        code, json.dumps(journal), doc.category or default_category(doc.doc_type), ident)
        logs.LOG.warning("Underlag %s kunde inte läsas: %s", ident, code)

    # --- ändringar och historik ------------------------------------------------------------------

    def _log(self, ident: int, name: str, old, new, source: str) -> None:
        self.db.run("INSERT INTO history(document_id,at,field,old,new,source) VALUES(?,?,?,?,?,?)", ident, now(), name,
                    json.dumps(old, ensure_ascii=False), json.dumps(new, ensure_ascii=False), source)

    def _log_changes(self, ident, before: Document, doc_type, fields, journal, category, source) -> set[str]:
        changed = set()
        for key in FIELD_KEYS:
            old, new = value(before.fields, key), value(fields, key)
            if old != new and not (old in EMPTY and new in EMPTY):
                self._log(ident, key, old, new, source)
                changed.add(key)
        for key, old, new in (("doc_type", before.doc_type, doc_type), ("journal", before.journal, journal),
                              ("category", before.category, category)):
            if old != new:
                self._log(ident, key, old, new, source)
                changed.add(key)
        return changed

    def save(self, ident: int, values: dict | None = None, journal: list[dict] | None = None,
             doc_type: str | None = None, category: str | None = None, source: str = "user",
             rule_info: dict | None = None) -> set[str]:
        """Spara hennes ändringar. Returnerar namnen på det som ändrades."""
        doc = self.get(ident)
        if unknown := set(values or {}) - set(FIELD_KEYS):
            raise ValueError(f"Okända fält: {unknown}")
        fields = dict(doc.fields)
        for key, new in (values or {}).items():
            if new in EMPTY:
                new = None
            if value(fields, key) != new:
                fields[key] = {"value": new, "conf": 1.0, "box": None, "ok": True, "note": "manual"}
        doc_type, category = doc_type or doc.doc_type, category or doc.category
        journal = doc.journal if journal is None else journal
        if doc.status == "approved" and (blocking := [i for i in check_journal(journal) if i["code"] in BLOCKING]):
            raise CannotApprove(blocking)
        if doc.status == "approved" and self._voucher_year(fields) != doc.voucher_year:
            raise CannotApprove([{"code": "voucher_year_locked", "severity": "error", "fields": ["doc_date"]}])
        with self.db.tx():
            changed = self._log_changes(ident, doc, doc_type, fields, journal, category, source)
            if changed or rule_info is not None:
                self.db.run("UPDATE documents SET fields=?,journal=?,doc_type=?,category=?,rule_info=? WHERE id=?",
                            json.dumps(fields, ensure_ascii=False), json.dumps(journal), doc_type, category,
                            json.dumps(doc.rule_info if rule_info is None else rule_info, ensure_ascii=False), ident)
        return changed

    def edit(self, ident: int, values: dict | None = None, doc_type: str | None = None, chosen: int | None = None) -> Document:
        """Spara fältändringar och räkna om det som följer av dem.

        Konteringen räknas bara om så länge hon inte själv har ändrat den.
        """
        doc, values = self.get(ident), dict(values or {})

        def key(lines):
            return [(l["side"], l["account"], l.get("amount")) for l in lines if l.get("amount")]

        _, before = self.propose(doc.doc_type, doc.fields, doc.text, doc.rule_info.get("rule_id"))
        untouched = key(before) == key(doc.journal)
        merged = {**{k: value(doc.fields, k) for k in ("total", "vat", "net")}, **values}
        if {"total", "vat"} & set(values) and "net" not in values and None not in (merged["total"], merged["vat"]):
            values["net"] = merged["total"] - merged["vat"]
        if {"total", "vat"} & set(values) and "vat_rates" not in values and len(value(doc.fields, "vat_rates") or []) <= 1:
            rate = rate_of(merged["total"], merged["vat"]) if None not in (merged["total"], merged["vat"]) else None
            values["vat_rates"] = [{"rate": rate, "net": merged["total"] - merged["vat"], "vat": merged["vat"]}] if rate else None
        with self.db.tx():
            self.save(ident, values, doc_type=doc_type,
                      category=default_category(doc_type) if doc_type and doc_type != doc.doc_type else None)
            if untouched or chosen is not None or doc_type and doc_type != doc.doc_type:
                doc = self.get(ident)
                decision, journal = self.propose(doc.doc_type, doc.fields, doc.text, chosen)
                if not key(journal):                    # behåll förtryckta konton tills beloppen är kända
                    journal = rules.build_journal(decision.lines, doc.fields, keep_empty=True)
                self.save(ident, journal=journal, rule_info=decision.info())
        return self.get(ident)

    def history(self, ident: int) -> list[dict]:
        return [{**dict(r), "old": json.loads(r["old"]), "new": json.loads(r["new"])}
                for r in self.db.all("SELECT * FROM history WHERE document_id=? ORDER BY id DESC", ident)]

    def restore(self, history_id: int) -> None:
        """Sätt tillbaka värdet före en ändring. Återställningen blir i sin tur en ny historikpost."""
        row = self.db.one("SELECT * FROM history WHERE id=?", history_id)
        old = json.loads(row["old"])
        if row["field"] == "status":
            raise ValueError("Status återställs med Öppna igen")
        if row["field"] in ("journal", "doc_type", "category"):
            self.save(row["document_id"], source="restore", **{row["field"]: old})
        else:
            self.save(row["document_id"], {row["field"]: old}, source="restore")

    def restore_original(self, ident: int) -> None:
        """Tillbaka till det ursprungliga OCR-resultatet."""
        doc = self.get(ident)
        if not doc.original:
            raise ValueError("Underlaget har ingen avläsning")
        fields = doc.original["fields"]
        _, journal = self.propose(doc.original["doc_type"], fields, doc.text)
        with self.db.tx():
            self._log_changes(ident, doc, doc.original["doc_type"], fields, journal, doc.category, "restore")
            self.db.run("UPDATE documents SET fields=?, doc_type=?, journal=? WHERE id=?",
                        json.dumps(fields, ensure_ascii=False), doc.original["doc_type"], json.dumps(journal), ident)

    # --- godkännande ---------------------------------------------------------------------------

    def _voucher_year(self, fields: dict) -> int | None:
        day = value(fields, "doc_date")
        try:
            return self.fiscal_year(date.fromisoformat(day or "").isoformat())
        except ValueError:
            return None

    def approve(self, ident: int, by: str = "user") -> str:
        doc = self.get(ident)
        if doc.status == "approved":
            return doc.voucher
        issues = [i for i in doc.issues if i["code"] in BLOCKING]
        year = self._voucher_year(doc.fields)
        if year is None:
            issues.append({"code": "missing", "severity": "error", "fields": ["doc_date"]})
        if value(doc.fields, "total") is None:
            issues.append({"code": "missing", "severity": "error", "fields": ["total"]})
        if issues:
            raise CannotApprove(issues)
        with self.db.tx():
            number = doc.voucher_no
            if number is None or doc.voucher_year != year:
                if number is not None:      # ett utdelat nummer flyttas aldrig till ett annat år
                    raise CannotApprove([{"code": "voucher_year_locked", "severity": "error", "fields": ["doc_date"]}])
                number = (self.db.one("SELECT MAX(voucher_no) FROM documents WHERE voucher_year=?", year)[0] or 0) + 1
            self.db.run("UPDATE documents SET status='approved',voucher_year=?,voucher_no=?,approved_at=?,approved_by=? "
                        "WHERE id=?", year, number, now(), by, ident)
            self._log(ident, "status", doc.status, "approved", by)
            self._learn_supplier(doc)
        self._file_away(ident)
        logs.LOG.info("Underlag %s godkänt (%s)", ident, by)
        return f"{year}-{number}"

    def approve_ready(self) -> int:
        """Gemensamt godkännande av de säkra underlagen i assisterat läge."""
        idents = [d["id"] for d in reversed(self.list("ready"))]
        for ident in idents:
            self.approve(ident, by="group")
        return len(idents)

    def reject(self, ident: int) -> None:
        self._set_status(ident, "rejected")

    def reopen(self, ident: int) -> None:
        self._set_status(ident, "review")

    def _set_status(self, ident: int, status: str) -> None:
        doc = self.get(ident)
        if doc.status != status:
            with self.db.tx():
                self.db.run("UPDATE documents SET status=? WHERE id=?", status, ident)
                self._log(ident, "status", doc.status, status, "user")

    def _learn_supplier(self, doc: Document) -> None:
        """Kom ihåg namn och organisationsnummer så att leverantören känns igen även på ett otydligt kvitto."""
        name, orgno = value(doc.fields, "supplier"), value(doc.fields, "orgno") or ""
        if doc.doc_type not in ("receipt", "invoice") or not name:
            return
        row = self.db.one("SELECT * FROM suppliers WHERE name=?", name)
        if row is None:
            self.set_supplier(name, orgno)
        elif orgno and not row["orgno"]:
            self.db.run("UPDATE suppliers SET orgno=? WHERE id=?", orgno, row["id"])

    def _file_away(self, ident: int) -> None:
        """Flytta arkivkopian från 'inkommande' till år/månad/typ. Användarens egen fil rörs aldrig."""
        doc = self.get(ident)
        if not doc.file_id:
            return
        file = self.file(doc.file_id)
        current, root = Path(file["path"]), self.config.path("documents")
        if not file["copied"] or current.parent != root / "inkommande" or not current.exists():
            return
        target = archive.target_path(root, self.config["archive_folders"], self.config["archive_filename"],
                                     when=value(doc.fields, "doc_date"), doc_type=doc.doc_type,
                                     supplier=value(doc.fields, "supplier") or doc.doc_type, ident=file["id"],
                                     suffix=current.suffix)
        final = archive.copy_verified(current, target, file["sha256"])
        self.db.run("UPDATE files SET path=? WHERE id=?", str(final), file["id"])
        os.unlink(current)

    def correction_rule(self, ident: int) -> Rule | None:
        """En regel att erbjuda när hennes kontering skiljer sig från förslaget (1.4)."""
        doc = self.get(ident)
        _, suggested = self.propose(doc.doc_type, doc.fields, doc.text, doc.rule_info.get("rule_id"))

        def key(lines):
            return sorted((l["side"], l["account"], l["amount"]) for l in lines if l.get("amount"))

        if key(suggested) == key(doc.journal):
            return None
        return rules.rule_from_correction(doc.doc_type, doc.fields, doc.journal)

    # --- exportunderlag och testdata ---------------------------------------------------------------

    def entries(self, year: int) -> list[dict]:
        out = []
        for row in self.db.all("SELECT id FROM documents WHERE status='approved' AND voucher_year=?", year):
            doc = self.get(row[0])
            out.append({"id": doc.id, "voucher": doc.voucher_no, "date": value(doc.fields, "doc_date"),
                        "supplier": value(doc.fields, "supplier") or "", "doc_no": value(doc.fields, "doc_no") or "",
                        "doc_type": doc.doc_type, "category": doc.category or default_category(doc.doc_type),
                        "sales_type": value(doc.fields, "sales_type"), "total": value(doc.fields, "total") or 0,
                        "vat": value(doc.fields, "vat") or 0, "currency": value(doc.fields, "currency") or "SEK",
                        "vat_rates": value(doc.fields, "vat_rates") or [], "orgno": value(doc.fields, "orgno") or "",
                        "file": self.file(doc.file_id)["path"] if doc.file_id else "",
                        "journal": [l for l in doc.journal if l.get("amount")]})
        return sorted(out, key=lambda e: (e["date"], e["voucher"]))

    def import_register(self, path: Path) -> tuple[int, int]:
        """Hämta leverantörer (fliken namn) och konton (fliken konto) från hennes arbetsbok."""
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        names = {norm(s["name"]) for s in self.suppliers()}
        codes = {s["export_code"] for s in self.suppliers()}
        known = {a["number"] for a in self.accounts()}
        added = [0, 0]
        try:
            with self.db.tx():
                if "namn" in book.sheetnames:
                    for row in book["namn"].iter_rows(values_only=True):
                        code, name = row[0], str(row[1] or "").strip() if len(row) > 1 else ""
                        account = row[3] if len(row) > 3 and isinstance(row[3], int) else None
                        if name and norm(name) not in names:
                            code = code if isinstance(code, int) and code not in codes else max([*codes, 0]) + 1
                            self.set_supplier(name, account=account, export_code=code)
                            names.add(norm(name))
                            codes.add(code)
                            added[0] += 1
                if "konto" in book.sheetnames:
                    for row in book["konto"].iter_rows(values_only=True):
                        if len(row) > 1 and isinstance(row[0], int) and row[1] and row[0] not in known:
                            self.set_account(row[0], str(row[1]))
                            added[1] += 1
        finally:
            book.close()
        return added[0], added[1]


def reset_development(config) -> None:
    """Radera utvecklingsmiljöns data (2.7). Vägrar i produktion och utanför utvecklingsmappen."""
    if not config.is_dev or config.base.name != "development":
        raise PermissionError("Bara utvecklingsmiljön kan återställas")
    if config.base.exists():
        shutil.rmtree(config.base)
