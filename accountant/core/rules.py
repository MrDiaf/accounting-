"""Regelbaserad kontering (1.19–1.21) och konteringsmallar (5.3).

En regelrad är {"side": "D"|"K", "account": int|None, "amount": roll}. Roller:
total, net, vat samt netNN/vatNN för en viss momssats.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .extract import norm
from .validate import value

ROLES = ("total", "net", "vat", "net25", "vat25", "net12", "vat12", "net6", "vat6", "net0")
CONDITIONS = ("supplier", "doc_type", "keyword", "min_amount", "max_amount", "vat_rate", "orgno")
SALES_ACCOUNTS = {25: (3041, 2611), 12: (3042, 2621), 6: (3043, 2631)}
DOC_TYPES = ("receipt", "invoice", "sales_invoice", "z_report")

DEFAULT_TEMPLATES = {
    "receipt": [{"side": "D", "account": 4010, "amount": "net"}, {"side": "D", "account": 2641, "amount": "vat"},
                {"side": "K", "account": 2013, "amount": "total"}],
    "invoice": [{"side": "D", "account": 4010, "amount": "net"}, {"side": "D", "account": 2641, "amount": "vat"},
                {"side": "K", "account": 2013, "amount": "total"}],
    "sales_invoice": [{"side": "D", "account": 2013, "amount": "total"},
                      {"side": "K", "account": 3041, "amount": "net25"}, {"side": "K", "account": 2611, "amount": "vat25"},
                      {"side": "K", "account": 3042, "amount": "net12"}, {"side": "K", "account": 2621, "amount": "vat12"},
                      {"side": "K", "account": 3043, "amount": "net6"}, {"side": "K", "account": 2631, "amount": "vat6"}],
}
DEFAULT_TEMPLATES["z_report"] = DEFAULT_TEMPLATES["sales_invoice"]
DEFAULT_ACCOUNTS = {
    1410: "Lager av råvaror", 1630: "Skattekonto", 2010: "Eget kapital", 2013: "Eget kapital, egna uttag/insättningar",
    2019: "Redovisat resultat", 2611: "Utgående moms 25 %", 2621: "Utgående moms 12 %", 2631: "Utgående moms 6 %",
    2641: "Ingående moms", 2650: "Moms redovisningskonto", 2710: "Preliminärskatt", 2730: "Arbetsgivaravgifter",
    2990: "Övriga interimsskulder", 3041: "Försäljning tjänst 25 %", 3042: "Försäljning 12 %", 3043: "Försäljning 6 %",
    3740: "Öres- och kronutjämning", 4010: "Inköp material och varor", 4990: "Lagerförändring",
    5220: "Hyra av inventarier", 5310: "Elförbrukning", 5410: "Förbrukningsinventarier", 5460: "Förbrukningsmaterial",
    5611: "Drivmedel", 5612: "Fordonsförsäkring och skatt", 6110: "Kontorsmaterial", 6212: "Mobiltelefon",
    6300: "Försäkringar", 6500: "Bank- och servicekostnader", 6530: "Redovisningstjänster", 6950: "Tillsynsavgifter",
    6990: "Övriga externa kostnader", 7010: "Löner", 7510: "Arbetsgivaravgifter",
}


@dataclass
class Rule:
    name: str
    conditions: dict
    lines: list[dict]
    id: int | None = None
    active: bool = True
    priority: int = 0
    source: str = "manual"

    @classmethod
    def from_row(cls, row) -> "Rule":
        return cls(row["name"], json.loads(row["conditions"]), json.loads(row["lines"]), row["id"],
                   bool(row["active"]), row["priority"], row["source"])

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("Regeln saknar namn")
        if not {k for k, v in self.conditions.items() if v not in (None, "")}:
            raise ValueError("Regeln måste ha minst ett villkor")
        if unknown := set(self.conditions) - set(CONDITIONS):
            raise ValueError(f"Okända villkor: {', '.join(unknown)}")
        sides = {l["side"] for l in self.lines}
        if sides != {"D", "K"}:
            raise ValueError("Regeln måste ha minst en debetrad och en kreditrad")
        for line in self.lines:
            if line["amount"] not in ROLES or not line.get("account"):
                raise ValueError("Varje regelrad behöver konto och belopp")


def matches(rule: Rule, doc_type: str, fields: dict, text: str) -> list[str] | None:
    """Namnen på uppfyllda villkor, eller None om något villkor inte stämmer."""
    hit = []
    total = value(fields, "total")
    rates = {r["rate"] for r in value(fields, "vat_rates") or []}
    for key, want in rule.conditions.items():
        if want in (None, ""):
            continue
        if key == "supplier":
            ok = norm(want) == norm(str(value(fields, "supplier") or ""))
        elif key == "doc_type":
            ok = want == doc_type
        elif key == "keyword":
            ok = norm(want) in norm(text)
        elif key == "min_amount":
            ok = total is not None and total >= want
        elif key == "max_amount":
            ok = total is not None and total <= want
        elif key == "vat_rate":
            ok = int(want) in rates
        elif key == "orgno":
            ok = "".join(filter(str.isdigit, want)) == "".join(filter(str.isdigit, value(fields, "orgno") or ""))
        else:
            ok = False
        if not ok:
            return None
        hit.append(key)
    return hit or None


@dataclass
class Decision:
    """Varför en kontering föreslogs; visas för henne (1.21)."""
    source: str                                 # rule | supplier | template | conflict
    lines: list[dict]
    rule_id: int | None = None
    reason: str = ""                            # only | priority | conditions | manual
    matched: list[dict] = field(default_factory=list)

    def info(self) -> dict:
        return {"source": self.source, "rule_id": self.rule_id, "reason": self.reason, "matched": self.matched}


def decide(rules: list[Rule], doc_type: str, fields: dict, text: str, templates: dict,
           suppliers: list[dict] | None = None, chosen: int | None = None) -> Decision:
    found = [(r, m) for r in rules if r.active and (m := matches(r, doc_type, fields, text))]
    found.sort(key=lambda p: (-p[0].priority, -len(p[1]), p[0].id or 0))
    matched = [{"id": r.id, "name": r.name, "priority": r.priority, "conditions": m} for r, m in found]
    if chosen is not None:
        for rule, _ in found:
            if rule.id == chosen:
                return Decision("rule", rule.lines, rule.id, "manual", matched)
    if found:
        best = found[0]
        if len(found) == 1:
            return Decision("rule", best[0].lines, best[0].id, "only", matched)
        second = found[1]
        if best[0].priority != second[0].priority:
            return Decision("rule", best[0].lines, best[0].id, "priority", matched)
        if len(best[1]) != len(second[1]):
            return Decision("rule", best[0].lines, best[0].id, "conditions", matched)
        tied = [r for r, m in found if r.priority == best[0].priority and len(m) == len(best[1])]
        if all(r.lines == tied[0].lines for r in tied):
            return Decision("rule", best[0].lines, best[0].id, "only", matched)
        return Decision("conflict", [], None, "", matched)
    template = templates.get(doc_type) or DEFAULT_TEMPLATES[doc_type]
    if doc_type in ("receipt", "invoice"):
        name = norm(str(value(fields, "supplier") or ""))
        account = next((s["account"] for s in suppliers or [] if s.get("account") and norm(s["name"]) == name), None)
        if account:
            lines = [dict(l, account=account) if l["amount"] == "net" else dict(l) for l in template]
            return Decision("supplier", lines)
    return Decision("template", [dict(l) for l in template])


def build_journal(lines: list[dict], fields: dict, keep_empty: bool = False) -> list[dict]:
    """Räkna ut belopp för varje rad. Nettot är total minus moms så att raderna alltid balanserar."""
    total, vat = value(fields, "total"), value(fields, "vat")
    rates = {r["rate"]: r for r in value(fields, "vat_rates") or []}
    split = [l for l in lines if l["amount"] not in ("total", "net", "vat")]
    # Rader per momssats måste summera exakt till totalen; öresdifferens läggs på största nettot.
    per_rate = {}
    if split and total is not None:
        if not rates and vat == 0:
            rates = {0: {"rate": 0, "vat": 0, "net": total}}
        for rate, row in rates.items():
            if row.get("vat") is not None:
                net = row["net"] if row.get("net") is not None else (total - row["vat"] if len(rates) == 1 else None)
                if net is not None:
                    per_rate[rate] = [net, row["vat"]]
        if per_rate:
            drift = total - sum(n + v for n, v in per_rate.values())
            if abs(drift) <= 100:
                per_rate[max(per_rate, key=lambda r: per_rate[r][0])][0] += drift
    out = []
    for line in lines:
        role, amount = line["amount"], None
        if role == "total":
            amount = total
        elif role == "vat":
            amount = vat
        elif role == "net":
            amount = total - vat if None not in (total, vat) else None
        else:
            kind, rate = role[:3], int(role[3:])
            if rate not in per_rate:
                if keep_empty and not per_rate:
                    out.append({"side": line["side"], "account": line["account"], "amount": None, "role": role})
                continue
            amount = per_rate[rate][0 if kind == "net" else 1]
        if amount == 0 and not keep_empty:
            continue
        side = line["side"]
        if amount is not None and amount < 0:           # kreditnota eller retur: byt sida
            side, amount = ("K" if side == "D" else "D"), -amount
        out.append({"side": side, "account": line["account"], "amount": amount, "role": role})
    return out


def fill_remaining(journal: list[dict]) -> list[dict]:
    """Räkna ut det enda saknade beloppet när det är entydigt (5.3)."""
    empty = [l for l in journal if l.get("account") and l.get("amount") is None]
    if len(empty) != 1:
        return journal
    line = empty[0]
    side = sum(l["amount"] for l in journal if l["amount"] is not None and l["side"] == line["side"])
    other = sum(l["amount"] for l in journal if l["amount"] is not None and l["side"] != line["side"])
    if other - side > 0:
        return [dict(l, amount=other - side) if l is line else l for l in journal]
    return journal


def rule_from_correction(doc_type: str, fields: dict, journal: list[dict]) -> Rule | None:
    """Gör en regel av en rättad kontering, om varje rad kan uttryckas som en beloppsroll."""
    supplier = value(fields, "supplier")
    conditions = {"doc_type": doc_type}
    if supplier and doc_type != "z_report":
        conditions["supplier"] = supplier
    total, vat = value(fields, "total"), value(fields, "vat")
    if total is None:
        return None
    by_amount = {total: "total"}
    if vat:
        by_amount.setdefault(vat, "vat")
        by_amount.setdefault(total - vat, "net")
    lines = []
    for line in journal:
        if not line.get("amount"):
            continue
        role = line.get("role") if line.get("role") in ROLES else by_amount.get(line["amount"])
        if role is None or not line.get("account"):
            return None
        lines.append({"side": line["side"], "account": line["account"], "amount": role})
    if {l["side"] for l in lines} != {"D", "K"}:
        return None
    # En momsfri faktura ger annars en regel som saknar moms nästa gång leverantören har moms.
    if not vat and doc_type in ("receipt", "invoice"):
        lines = [dict(l, amount="net") if l["amount"] == "total" and l["side"] == "D" else l for l in lines]
        lines.insert(1, {"side": "D", "account": 2641, "amount": "vat"})
    return Rule(str(supplier or doc_type), conditions, lines, source="correction")
