"""Gör en tom mall A av hennes arbetsbok.

    .venv/bin/python tools/build_template_a.py "preferred_output/รายการลงบัญชี 2026.xlsx"

Behåller flikar, kolumner, språk, formler, pivottabeller och formatering. Tar bort alla
belopp, namn och metadata, och vägrar skriva filen om något av det finns kvar.
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lxml import etree
from openpyxl.formula.translate import Translator

from accountant.export.mall_a_layout import TABS
from accountant.export.xlsx import Q, REL, XlsxPackage, col_number, split_ref

OUT = Path(__file__).resolve().parents[1] / "accountant/resources/templates/mall_a.xlsx"
KEEP_TYPES = {1: "Klippning+ Färger+slingor", 2: "Klippning", 3: "Klippning+ Färger", 4: "Klippning+ slingor",
              5: "Städning", 6: "Hårfärg", 7: "Städning", 8: "Arvode", 9: "Vidarefakturering"}


def unshare(sheet) -> None:
    masters = {}
    for ref, cell in sheet.cells.items():
        f = cell.find(Q + "f")
        if f is not None and f.get("t") == "shared" and f.text:
            masters[f.get("si")] = (ref, f.text)
    for ref, cell in sheet.cells.items():
        f = cell.find(Q + "f")
        if f is not None and f.get("t") == "shared":
            origin, text = masters[f.get("si")]
            f.text = Translator("=" + text, origin).translate_formula(ref)[1:]
            for key in ("t", "ref", "si"):
                f.attrib.pop(key, None)


def is_constant(formula: str) -> bool:
    """'25.7+0.78' är inmatad data trots att det är en formel."""
    return not re.search(r"[A-Z]+\$?\d", formula)


def build(source: Path, out: Path) -> None:
    book = XlsxPackage(source)
    strings = ["".join(t.text or "" for t in si.iter(Q + "t")) for si in book.tree("xl/sharedStrings.xml")]
    secrets: set[str] = set()

    def text_of(cell):
        raw = cell.find(Q + "v")
        if raw is None:
            return None
        return strings[int(raw.text)] if cell.get("t") == "s" else raw.text

    def wipe(sheet, ref):
        cell = sheet.cells.get(ref)
        if cell is None:
            return
        value, f = text_of(cell), cell.find(Q + "f")
        if value:
            secrets.add(value.strip())
        if f is not None and f.text and is_constant(f.text):
            secrets.update(re.findall(r"\d+\.\d+", f.text))
        sheet.clear(ref)

    def region(sheet, columns, first, last):
        low, high = map(col_number, columns)
        return [r for r in list(sheet.cells) if first <= split_ref(r)[1] <= last and low <= col_number(split_ref(r)[0]) <= high]

    for name in book.sheet_parts:
        unshare(book.sheet(name))

    p = book.sheet(TABS["purchase"].name)
    for ref in region(p, ("A", "J"), 31, 2843):
        f = p.formula(ref)
        if f is None or is_constant(f):
            wipe(p, ref)
    for ref in region(p, ("K", "V"), 31, 3100):
        if not (ref[0] == "N" and p.formula(ref)):
            wipe(p, ref)
    for ref in region(p, ("D", "E"), 6, 29):
        wipe(p, ref)
    total = "J31:J2843"
    p.set("F18", formula=f"SUM({total})-SUMIF(G31:G2843,2013,{total})-SUMIF(G31:G2843,2641,{total})")

    for category in ("food_sales", "service_sales", "resale", "fee"):
        tab = TABS[category]
        s = book.sheet(tab.name)
        for ref in region(s, ("A", "J"), tab.first, tab.last + 2):
            col, row = split_ref(ref)
            f = s.formula(ref)
            if col in "ABCFJ" and (f is None or is_constant(f)) and row <= tab.last:
                wipe(s, ref)
            elif col == "G" and f is None:
                wipe(s, ref)
        # Återställ nettoformeln där hon skrivit om den för en enskild post.
        if category != "food_sales":
            for row in range(tab.first, tab.last, 3):
                s.set(f"G{row + 1}", formula=f"+F{row}*0.8")
                s.set(f"G{row + 2}", formula=f"+F{row}-G{row + 1}")
        for ref in region(s, ("K", "Z"), 1, 2000):
            row = split_ref(ref)[1]
            keep = (category == "food_sales" and row <= 8) or (category != "food_sales" and ref[0] in "KL" and row >= 10)
            if not keep:
                wipe(s, ref)
        if category != "food_sales":
            for row in range(11, 23):
                s.clear(f"K{row}"), s.clear(f"L{row}")
            for code, text in KEEP_TYPES.items():
                s.set(f"K{10 + code}", code)
                s.set(f"L{10 + code}", text)
            for ref in region(s, ("K", "L"), 20, 2000):
                wipe(s, ref)
        for ref in region(s, ("C", "D"), 4, 8):
            wipe(s, ref)

    # Summeringen läste fasta rader i pivottabellen och blev fel när ett nytt konto tillkom.
    m = book.sheet(TABS["food_sales"].name)

    def ledger(category, condition):
        t = TABS[category]
        area = lambda c: f"'{t.name}'!${c}${t.first}:${c}${t.last}"
        tests = ",".join(f'{area(t.account)},"{c}"' for c in condition)
        return f"SUMIFS({area(t.amount)},{tests})"

    sales, vat = (">=3000", "<4000"), (">=2600", "<2650")
    m.set("E4", formula="-SUM(E5:E6)")
    m.set("E5", formula=ledger("food_sales", sales))
    m.set("E6", formula="E5*6%")                       # hennes kontroll av momsen mot försäljningen
    for row, cond in ((4, ("=2013",)), (5, sales), (6, vat)):
        m.set(f"F{row}", formula=ledger("service_sales", cond))
        m.set(f"G{row}", formula=f"{ledger('resale', cond)}+{ledger('fee', cond)}")
    m.set("H4", formula=ledger("purchase", ("=2013",)))
    m.set("H6", formula=ledger("purchase", ("=2641",)))
    m.set("M4", formula="E5")
    m.set("M6", formula=ledger("resale", sales))
    m.set("M7", formula=ledger("fee", sales))

    for name in ("Blad3", "Blad5"):
        for ref in region(book.sheet(name), ("A", "K"), 2, 200):
            wipe(book.sheet(name), ref)
    for name in ("Blad1", "namn", "konto"):
        for ref in list(book.sheet(name).cells):
            wipe(book.sheet(name), ref)
    for name in ("ใบเสร็จทำผม", "ใบเสร็จขายอาหาร"):
        for ref in ("F1", "C2", "C3", "C4", "C9", "F14", "B21", "C14", "F31", "G31"):
            wipe(book.sheet(name), ref)
    old = book.sheet("Jan 21")
    for ref in list(old.cells):
        col, row = split_ref(ref)
        f = old.formula(ref)
        if row >= 10 and (col in "IJKLMN" or f is None and col != "D" or f is not None and is_constant(f)):
            wipe(old, ref)
    for ref in ("N3", "N4", "J10"):
        wipe(book.sheet("mall köpa varor"), ref)

    for name in book.sheet_parts:                       # cachade formelresultat är också hennes siffror
        sheet = book.sheet(name)
        for ref, cell in sheet.cells.items():
            f, v = cell.find(Q + "f"), cell.find(Q + "v")
            if f is not None and v is not None:
                if v.text and re.search(r"[A-Za-zÅÄÖåäö]", v.text) and not v.text.startswith("#"):
                    secrets.add(v.text.strip())
                cell.remove(v)
                cell.attrib.pop("t", None)
        for setup in sheet.root.iter(Q + "pageSetup"):
            setup.attrib.pop(f"{{{REL}}}id", None)
    for tab in TABS.values():                           # pivotkällan behöver värden redan när filen öppnas
        s = book.sheet(tab.name)
        for row in range(tab.first, tab.last + 1):
            if (f := s.formula(f"{tab.amount}{row}")) is not None:
                s.set(f"{tab.amount}{row}", 0, f)

    for part in [n for n in book.parts if re.search(r"pivotCacheRecords|printerSettings\d|calcChain|docProps/custom", n)]:
        if not part.endswith(".rels"):
            book.remove(part)
    for part in [n for n in book.parts if re.fullmatch(r"xl/pivotCache/pivotCacheDefinition\d+\.xml", n)]:
        root = book.tree(part)
        for key in (f"{{{REL}}}id", "recordCount", "refreshedBy", "refreshedDate"):
            root.attrib.pop(key, None)
        root.set("refreshOnLoad", "1")
        root.set("saveData", "0")
        source_name = root.find(f"{Q}cacheSource/{Q}worksheetSource").get("sheet")
        axis = {"ซื้อของ- jan-dec26": "บัญชี", "mat jan-dec 26": "Konto", "Jan 21": "Konto"}.get(source_name)
        for i, field in enumerate(root.find(Q + "cacheFields")):
            items = field.find(Q + "sharedItems")
            is_axis = field.get("name") == axis or axis is None and len(items) and all(
                n.tag == Q + "n" for n in items) and field.get("name") not in ("วันที่", "ปีเดือน")
            if not is_axis:
                for child in list(items):
                    items.remove(child)
                items.attrib.clear()

    core = book.tree("docProps/core.xml")
    for child in core:
        if etree.QName(child).localname in ("creator", "lastModifiedBy", "title", "subject", "description"):
            child.text = ""
    app = book.tree("docProps/app.xml")
    for child in list(app):
        if etree.QName(child).localname in ("Company", "Manager", "HyperlinkBase", "TitlesOfParts", "HeadingPairs"):
            app.remove(child)
    wb = book.tree("xl/workbook.xml")
    for child in list(wb):
        if etree.QName(child).localname == "AlternateContent":      # sökväg med användarnamn
            wb.remove(child)
    wb.find(Q + "calcPr").set("fullCalcOnLoad", "1")

    used = {int(c.find(Q + "v").text) for n in book.sheet_parts for c in book.sheet(n).cells.values()
            if c.get("t") == "s" and c.find(Q + "v") is not None}
    table = book.tree("xl/sharedStrings.xml")
    for i, si in enumerate(table):
        if i not in used:
            for child in list(si):
                si.remove(child)
            etree.SubElement(si, Q + "t").text = ""
    table.attrib.pop("count", None)
    table.attrib.pop("uniqueCount", None)

    # Allmänna ord och momsfaktorer som ingår i mallens egna rubriker och formler.
    kept = {strings[i].strip() for i in used} | set(KEEP_TYPES.values()) | {
        "moms", "Inköp material och varor", "0.2", "0.1071"}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".check")
    book.save(tmp)
    leaks = find_leaks(tmp, secrets - kept)
    if leaks:
        tmp.unlink()
        raise SystemExit(f"Mallen innehåller fortfarande {len(leaks)} privata värden, t.ex. i {sorted(leaks)[:5]}")
    tmp.replace(out)
    print(f"{out.name}: {len(book.sheet_parts)} flikar, {len(secrets - kept)} borttagna värden kontrollerade, inget kvar")


def find_leaks(path: Path, secrets: set[str]) -> set[str]:
    """Platser där ett borttaget värde fortfarande förekommer. Skriver aldrig ut själva värdet."""
    words = [s for s in secrets if re.search(r"[^\W\d_]{4}", s) and not s.startswith("#")]
    # Korta heltal (t.ex. 12) finns överallt i XML; belopp med ören och långa tal är särskiljande.
    numbers = {s for s in secrets if re.fullmatch(r"-?\d+\.\d+|\d{6,}", s) and not re.fullmatch(r"20\d{4}", s)}
    leaks = set()
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if re.search(r"styles|theme", name):
                continue
            data = re.sub(r"\{[0-9A-Fa-f-]{36}\}", "", z.read(name).decode("utf-8", "replace"))
            if re.search(r"Wegner|Nalin|Laksana|\d{6}-\d{4}|@", data):
                leaks.add(name + " (identitet)")
            if name.startswith("xl/worksheets") or "sharedStrings" in name or "pivot" in name:
                texts = " ".join(re.findall(r">([^<>]+)<", data)) + " " + " ".join(re.findall(r' v="([^"]*)"', data))
                leaks |= {f"{name} (text)" for w in words if w in texts}
                leaks |= {f"{name} (tal)" for _ in numbers & set(re.findall(r"-?\d+(?:\.\d+)?", texts))}
    return leaks


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else OUT)
