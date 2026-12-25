"""Rimlighetskontroller och färgmarkering (3.7).

Grönt kräver både hög OCR-säkerhet och stöd av en oberoende kontroll. En godkänd
rimlighetskontroll räcker alltså aldrig ensam.
"""
from __future__ import annotations

from datetime import date

from .extract import is_old, plausible_date, rate_of, valid_orgno

HIGH, UNSURE, BAD = "high", "unsure", "bad"
REQUIRED = {
    "receipt": ("supplier", "doc_date", "total", "vat"),
    "invoice": ("supplier", "doc_date", "total", "vat"),
    "sales_invoice": ("supplier", "doc_date", "total", "vat"),
    "z_report": ("doc_date", "total", "vat"),
}


def value(fields: dict, key: str):
    return (fields.get(key) or {}).get("value")


def check(doc_type: str, fields: dict, journal: list[dict] | None = None, today: date | None = None) -> list[dict]:
    """Lista med {"code", "severity": error|warning, "fields"}."""
    out = []

    def add(code, severity, *names):
        out.append({"code": code, "severity": severity, "fields": list(names)})

    total, net, vat, discount = (value(fields, k) for k in ("total", "net", "vat", "discount"))
    if None not in (total, net, vat) and abs(net + vat - total) > 100:        # öresavrundning tillåts
        add("sum_mismatch", "error", "total", "net", "vat")
    rows = value(fields, "vat_rates") or []
    for row in rows:
        if row.get("net") is not None and row.get("vat") is not None \
                and abs(round(row["net"] * row["rate"] / 100) - row["vat"]) > 5:
            add("rate_mismatch", "error", "vat_rates", "vat")
            break
    if rows and vat is not None and all(r.get("vat") is not None for r in rows) \
            and abs(sum(r["vat"] for r in rows) - vat) > 5:
        add("rates_sum_mismatch", "error", "vat_rates", "vat")
    if vat is not None and total:
        if vat > total * 0.2 + 2:
            add("vat_too_high", "error", "vat")
        elif not rows and vat and rate_of(total, vat) is None:
            add("vat_no_rate", "warning", "vat")
        # Samma belopp som rabatten, medan momsraden visar något annat (exemplet i 3.7).
        others = [v for v in (fields.get("_seen") or {}).get("vat", []) if v != vat]
        if discount and vat == discount and (others or rate_of(total, vat) is None):
            add("discount_as_vat", "error", "vat", "discount")
    doc_date, due = value(fields, "doc_date"), value(fields, "due_date")
    if doc_date and not plausible_date(doc_date, today):
        add("date_implausible", "error", "doc_date")
    elif doc_date and is_old(doc_date, today):
        add("date_old", "warning", "doc_date")
    if due:
        try:
            due_day = date.fromisoformat(due)
            if doc_date and due_day < date.fromisoformat(doc_date):
                add("due_before_date", "warning", "due_date")
        except ValueError:
            add("date_implausible", "error", "due_date")
    orgno = value(fields, "orgno")
    if orgno and not valid_orgno(orgno):
        add("orgno_invalid", "error", "orgno")
    if (value(fields, "currency") or "SEK") != "SEK":
        add("foreign_currency", "warning", "currency")
    for key in REQUIRED.get(doc_type, ()):
        if value(fields, key) in (None, ""):
            add("missing", "error", key)
    if journal is not None:
        out += check_journal(journal, total)
    return out


def check_journal(journal: list[dict], total: int | None = None) -> list[dict]:
    out = []
    used = [l for l in journal if l.get("amount")]
    debit = sum(l["amount"] for l in used if l["side"] == "D")
    credit = sum(l["amount"] for l in used if l["side"] == "K")
    if not used:
        out.append({"code": "journal_empty", "severity": "error", "fields": ["journal"]})
    elif debit != credit:
        out.append({"code": "journal_unbalanced", "severity": "error", "fields": ["journal"]})
    if any(not l.get("account") for l in used):
        out.append({"code": "account_missing", "severity": "error", "fields": ["journal"]})
    if any(l["amount"] < 0 for l in used):
        out.append({"code": "negative_amount", "severity": "error", "fields": ["journal"]})
    if used and total and debit == credit and debit != abs(total):
        out.append({"code": "journal_total_differs", "severity": "warning", "fields": ["journal", "total"]})
    return out


def level(key: str, item: dict | None, issues: list[dict], doc_type: str = "receipt") -> str | None:
    """Färgnivå för ett fält. None = tomt och frivilligt, ingen markering."""
    hit = [i for i in issues if key in i["fields"]]
    if any(i["severity"] == "error" for i in hit):
        return BAD
    empty = not item or item.get("value") in (None, "", [])
    if empty:
        return BAD if key in REQUIRED.get(doc_type, ()) else None
    if item.get("note") == "manual":
        return HIGH                                     # hon har själv kontrollerat värdet
    conf = item.get("conf", 0)
    if conf < 0.5:
        return BAD
    return HIGH if conf >= 0.9 and item.get("ok") and not hit else UNSURE


def is_certain(doc_type: str, fields: dict, issues: list[dict]) -> bool:
    return not issues and all(level(k, fields.get(k), issues, doc_type) == HIGH for k in REQUIRED.get(doc_type, ("total",)))
