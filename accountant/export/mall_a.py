"""Export till mall A: hennes egen arbetsbok (1.8)."""
from __future__ import annotations

from pathlib import Path

from lxml import etree

from ..config import RESOURCES
from ..core.extract import norm
from ..core.money import plain
from .mall_a_layout import SUPPLIER_ROWS, TABS, Tab, year_names
from .xlsx import Q, XlsxPackage

TEMPLATE = RESOURCES / "templates" / "mall_a.xlsx"
VAT_IN, OWNER = 2641, 2013


class ExportError(RuntimeError):
    pass


def _signed(line: dict) -> int:
    return line["amount"] if line["side"] == "D" else -line["amount"]


def export(entries: list[dict], year: int, target: Path, suppliers: list[dict], accounts: list[dict],
           company: dict, template: Path = TEMPLATE) -> dict:
    book = XlsxPackage(template, year_names(year))
    rename = year_names(year)
    summary = {}
    codes = {norm(s["name"]): s["export_code"] for s in suppliers}
    listed = _supplier_list(book.sheet(rename.get(TABS["purchase"].name, TABS["purchase"].name)), suppliers, entries)
    for category, tab in TABS.items():
        sheet = book.sheet(rename.get(tab.name, tab.name))
        mine = [e for e in entries if e["category"] == category]
        summary[category] = _fill(sheet, tab, mine, codes, listed)
        _pivot(book, rename.get(tab.name, tab.name), tab, summary[category])
    _registers(book, suppliers, accounts, company)
    _cache_summary(book.sheet(rename.get(TABS["food_sales"].name, TABS["food_sales"].name)),
                   book.sheet(rename.get(TABS["purchase"].name, TABS["purchase"].name)), summary)
    target.parent.mkdir(parents=True, exist_ok=True)
    book.save(target)
    return summary


def _supplier_list(sheet, suppliers, entries) -> set[str]:
    """Fyll uppslagslistan K:L. Leverantörer som används i år går först om listan inte räcker."""
    used = {norm(e["supplier"]) for e in entries if e["category"] == "purchase"}
    chosen = sorted(suppliers, key=lambda s: (norm(s["name"]) not in used, norm(s["name"])))[:len(SUPPLIER_ROWS)]
    for row, s in zip(SUPPLIER_ROWS, sorted(chosen, key=lambda s: norm(s["name"]))):
        sheet.set(f"K{row}", s["export_code"])
        sheet.set(f"L{row}", s["name"])
    return {norm(s["name"]) for s in chosen}


def _fill(sheet, tab: Tab, entries: list[dict], codes: dict, listed: set[str]) -> dict[int, int]:
    needed = sum(max(1, -(-len(e["journal"]) // 3)) for e in entries)
    if needed > tab.capacity:
        raise ExportError(f"Fliken {tab.name} har plats för {tab.capacity} verifikationer men {needed} behövs.")
    sums: dict[int, int] = {}
    row = tab.first
    for entry in entries:
        for line in entry["journal"]:
            sums[line["account"]] = sums.get(line["account"], 0) + _signed(line)
        write = _purchase if tab.category == "purchase" else _sale
        row = write(sheet, tab, entry, row, codes, listed)
    if entries and tab.category != "purchase":
        # Tomma block ska visa samma konton som de ifyllda, annars ger de extra rader i pivottabellen.
        accounts = [l["account"] for l in entries[-1]["journal"]]
        if len(accounts) == 3:
            for blank in range(row, tab.last - 1, 3):
                for i, account in enumerate(accounts):
                    sheet.set(f"E{blank + i}", account)
    elif not entries and tab.category != "purchase":
        for i in range(3):
            sums[int(sheet.raw(f"E{tab.first + i}"))] = 0
    return sums


def _head(sheet, entry, row, columns) -> None:
    ref, period, day = columns
    sheet.set(f"{ref}{row}", entry["voucher"])
    sheet.set(f"{period}{row}", int(entry["date"][:4] + entry["date"][5:7]))
    sheet.set(f"{day}{row}", int(entry["date"][8:10]))


def _free(sheet, tab, entry, row, debit, credit) -> int:
    """Kontering som inte passar hennes treradiga block skrivs rad för rad med rena belopp."""
    size = 3 * -(-len(entry["journal"]) // 3)
    filler = entry["journal"][-1]["account"]
    for i in range(size):
        line = entry["journal"][i] if i < len(entry["journal"]) else None
        r = row + i
        sheet.set(f"{tab.account}{r}", line["account"] if line else filler)
        sheet.clear(f"{debit}{r}"), sheet.clear(f"{credit}{r}")
        if line:
            sheet.set(f"{debit if line['side'] == 'D' else credit}{r}", float(plain(line["amount"])))
        sheet.set(f"{tab.amount}{r}", float(plain(_signed(line))) if line else 0, f"{debit}{r}-{credit}{r}")
    return row + size


def _purchase(sheet, tab, entry, row, codes, listed) -> int:
    _head(sheet, entry, row, ("D", "A", "B"))
    key, name = norm(entry["supplier"]), entry["supplier"]
    size = 3 * -(-len(entry["journal"]) // 3)
    if key in listed:
        sheet.set(f"C{row}", codes[key])
        sheet.set(f"E{row}", name, f"VLOOKUP(C{row},$K$37:$L$152,2,FALSE)")
    else:
        sheet.set(f"E{row}", name)
    for i in range(1, size):
        sheet.set(f"E{row + i}", name, f"+E{row}")
    cost = [l for l in entry["journal"] if l["side"] == "D" and l["account"] != VAT_IN]
    vat = [l for l in entry["journal"] if l["side"] == "D" and l["account"] == VAT_IN]
    credit = [l for l in entry["journal"] if l["side"] == "K"]
    if not (len(cost) == len(credit) == 1 and len(vat) <= 1):
        return _free(sheet, tab, entry, row, "H", "I")
    vat_amount = vat[0]["amount"] if vat else 0
    a, b, c = row, row + 1, row + 2
    sheet.set(f"G{a}", cost[0]["account"])
    sheet.set(f"G{b}", VAT_IN)
    sheet.set(f"G{c}", credit[0]["account"])
    net = float(plain(cost[0]["amount"]))
    sheet.set(f"H{a}", net, f"I{c}-H{b}")
    sheet.set(f"H{b}", float(plain(vat_amount)))
    sheet.set(f"I{c}", float(plain(credit[0]["amount"])))
    sheet.set(f"J{a}", net, f"H{a}-I{a}")
    sheet.set(f"J{b}", float(plain(vat_amount)), f"H{b}-I{b}")
    sheet.set(f"J{c}", -float(plain(credit[0]["amount"])), f"H{c}-I{c}")
    sheet.set(f"N{a}", vat_amount / cost[0]["amount"], f"+H{b}/H{a}")
    return row + 3


def _sale(sheet, tab, entry, row, codes, listed) -> int:
    from ..core.service import SALES_TYPES
    food = tab.category == "food_sales"
    _head(sheet, entry, row, ("A", "B", "C"))
    code = entry["sales_type"] or {"resale": 9, "fee": 8}.get(tab.category, 2)
    size = 3 * -(-len(entry["journal"]) // 3)
    if food:
        for i in range(size):
            sheet.set(f"D{row + i}", "Avhämtning")
    else:
        sheet.set(f"J{row}", code)
        for i in range(size):
            first = i % 3 == 0
            formula = f"VLOOKUP(J{row},$K$11:$L$136,2,FALSE)" if i == 0 else f"+D{row}"
            sheet.set(f"D{row + i}", SALES_TYPES.get(code, ""), formula)
            if first and i:
                sheet.clear(f"J{row + i}")
    debit = [l for l in entry["journal"] if l["side"] == "D"]
    net = [l for l in entry["journal"] if l["side"] == "K" and 3000 <= l["account"] < 4000]
    vat = [l for l in entry["journal"] if l["side"] == "K" and 2600 <= l["account"] < 2650]
    if not (len(debit) == len(net) == len(vat) == 1 and len(entry["journal"]) == 3):
        return _free(sheet, tab, entry, row, "F", "G")
    a, b, c = row, row + 1, row + 2
    values = {"F": debit[0]["amount"], "N": net[0]["amount"], "V": vat[0]["amount"]}
    total, base, tax = (float(plain(v)) for v in values.values())
    for r, line in ((a, debit[0]), (b, net[0]), (c, vat[0])):
        sheet.set(f"E{r}", line["account"])
    sheet.set(f"F{a}", total)
    if food:                                    # exakt moms från Z-rapporten i stället för 5,66 %
        sheet.set(f"G{b}", base, f"+F{a}-G{c}")
        sheet.set(f"G{c}", tax)
    else:
        exact = values["N"] * 10 == values["F"] * 8
        sheet.set(f"G{b}", base, f"+F{a}*0.8" if exact else None)
        sheet.set(f"G{c}", tax, f"+F{a}-G{b}")
    for r, v in ((a, total), (b, -base), (c, -tax)):
        sheet.set(f"H{r}", v, f"F{r}-G{r}")
    sheet.set(f"I{c}", tax / base if base else 0, f"+G{c}/G{b}")
    return row + 3


def _pivot(book, sheet_name: str, tab: Tab, sums: dict[int, int]) -> None:
    """Skriv pivottabellens resultat och definition så att den stämmer redan före uppdatering."""
    part = book.sheet_parts[sheet_name]
    table_part = book.related(part, "pivotTable")[0]
    cache_part = book.related(table_part, "pivotCacheDefinition")[0]
    table, cache, sheet = book.tree(table_part), book.tree(cache_part), book.sheet(sheet_name)
    accounts = sorted(sums) or [OWNER, VAT_IN]
    if tab.category == "food_sales":                # hennes ordning: motkonto, försäljning, moms
        accounts.sort(key=lambda a: (a >= 2600, a < 3000, a))
    blanks = tab.category == "purchase"
    label, value, header = tab.pivot
    if header + len(accounts) + 1 >= tab.header and tab.category == "purchase" or len(accounts) > 60:
        raise ExportError(f"För många konton för sammanställningen i fliken {tab.name}.")
    source = cache.find(f"{Q}cacheSource/{Q}worksheetSource")
    source.set("ref", f"{tab.source[0]}{tab.header}:{tab.source[1]}{tab.last}")

    axis = next(i for i, f in enumerate(table.find(Q + "pivotFields")) if f.get("axis") == "axisRow")
    shared = cache.find(Q + "cacheFields")[axis].find(Q + "sharedItems")
    for child in list(shared):
        shared.remove(child)
    shared.attrib.clear()
    if blanks:
        shared.set("containsBlank", "1")
    else:
        shared.set("containsSemiMixedTypes", "0")
    for key, val in (("containsString", 0), ("containsNumber", 1), ("containsInteger", 1), ("minValue", min(accounts)),
                     ("maxValue", max(accounts)), ("count", len(accounts) + blanks)):
        shared.set(key, str(val))
    for account in accounts:
        etree.SubElement(shared, Q + "n", v=str(account))
    if blanks:
        etree.SubElement(shared, Q + "m")

    items = table.find(Q + "pivotFields")[axis].find(Q + "items")
    for child in list(items):
        items.remove(child)
    for i in range(len(accounts)):
        etree.SubElement(items, Q + "item", x=str(i))
    if blanks:
        etree.SubElement(items, Q + "item", h="1", x=str(len(accounts)))
    etree.SubElement(items, Q + "item", t="default")
    items.set("count", str(len(items)))

    rows = table.find(Q + "rowItems")
    for child in list(rows):
        rows.remove(child)
    for i in range(len(accounts)):
        x = etree.SubElement(etree.SubElement(rows, Q + "i"), Q + "x")
        if i:
            x.set("v", str(i))
    etree.SubElement(etree.SubElement(rows, Q + "i", t="grand"), Q + "x")
    rows.set("count", str(len(rows)))
    table.find(Q + "location").set("ref", f"{label}{header}:{value}{header + len(accounts) + 1}")

    for i, account in enumerate(accounts, header + 1):
        sheet.set(f"{label}{i}", account)
        sheet.set(f"{value}{i}", float(plain(sums.get(account, 0))))
    end = header + len(accounts) + 1
    sheet.set(f"{label}{end}", "Totalsumma")
    sheet.set(f"{value}{end}", float(plain(sum(sums.values()))))


def _registers(book, suppliers, accounts, company) -> None:
    names, chart = book.sheet("namn"), book.sheet("konto")
    for row, s in enumerate(sorted(suppliers, key=lambda s: s["export_code"] or 0), 1):
        names.set(f"A{row}", s["export_code"])
        names.set(f"B{row}", s["name"])
        if s["account"]:
            names.set(f"D{row}", s["account"])
    for row, a in enumerate(accounts, 1):
        chart.set(f"A{row}", a["number"])
        chart.set(f"B{row}", a["name"])
    seller = (company.get("trade_names") or [company.get("name", "")])[0]
    for name in ("ใบเสร็จทำผม", "ใบเสร็จขายอาหาร"):
        sheet = book.sheet(name)
        for ref, text in (("C2", seller), ("C3", company.get("address")), ("C4", company.get("phone")), ("B21", company.get("orgno"))):
            if text:
                sheet.set(ref, text)
    if company.get("orgno"):
        book.sheet("mall köpa varor").set("J10", company["orgno"])


def _cache_summary(mat, buy, sums) -> None:
    """Beräknade resultat för sammanställningen, så att den visas rätt även utan omräkning."""
    def total(categories, low, high):
        return float(plain(sum(v for c in categories for a, v in sums[c].items() if low <= a <= high)))

    values = {}
    for col, cats in (("E", ["food_sales"]), ("F", ["service_sales"]), ("G", ["resale", "fee"])):
        values[f"{col}5"], values[f"{col}6"] = total(cats, 3000, 3999), total(cats, 2600, 2649)
        values[f"{col}4"] = total(cats, OWNER, OWNER)
    values["E6"] = round(values["E5"] * 0.06, 4)
    values["E4"] = -round(values["E5"] + values["E6"], 4)
    other = float(plain(sum(v for a, v in sums["purchase"].items() if a not in (OWNER, VAT_IN))))
    values.update({"H4": total(["purchase"], OWNER, OWNER), "H5": other, "H6": total(["purchase"], VAT_IN, VAT_IN),
                   "M4": values["E5"], "M5": values["F5"], "M6": total(["resale"], 3000, 3999),
                   "M7": total(["fee"], 3000, 3999), "O4": other})
    values["P4"] = round(values["M4"] + other, 2)
    for row in (5, 6, 7):
        values[f"P{row}"] = values[f"M{row}"]
    values["M8"] = round(sum(values[f"M{r}"] for r in range(4, 8)), 2)
    values["O8"], values["P8"] = other, round(values["M8"] + other, 2)
    for ref, value in values.items():
        if (formula := mat.formula(ref)) is not None:
            mat.set(ref, value, formula)
    buy.set("F18", other, buy.formula("F18"))
