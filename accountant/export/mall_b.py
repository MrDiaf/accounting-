"""Export till mall B: standardiserad arbetsbok med levande formler (1.8)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="1F4E5F")
MONEY = '#,##0.00;[Red]-#,##0.00'


def _sheet(book, title, headers, widths):
    ws = book.create_sheet(title)
    ws.append(headers)
    for i, width in enumerate(widths, 1):
        cell = ws.cell(1, i)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEAD
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A2"
    return ws


def _finish(ws, money=(), dates=()):
    ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{max(2, ws.max_row)}"
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if cell.column_letter in money:
                cell.number_format = MONEY
            elif cell.column_letter in dates:
                cell.number_format = "yyyy-mm-dd"


def _text(value) -> str:
    """Text från underlag får aldrig tolkas som en formel i Excel."""
    value = str(value or "")
    return " " + value if value.startswith("=") else value


def export(entries: list[dict], year: int, target: Path, suppliers, accounts, company) -> None:
    book = Workbook()
    book.remove(book.active)
    summary = book.create_sheet("Sammanställning")
    buy = _sheet(book, "Inköp", ["Verifikation", "Datum", "Leverantör", "Org.nr", "Dokumentnr", "Netto", "Moms", "Totalt", "Valuta"],
                 [12, 12, 32, 15, 18, 14, 14, 14, 9])
    sell = _sheet(book, "Försäljning", ["Verifikation", "Datum", "Typ", "Kund", "Dokumentnr", "Netto", "Moms", "Totalt", "Valuta"],
                  [12, 12, 18, 32, 18, 14, 14, 14, 9])
    vat = _sheet(book, "Moms", ["Period", "Utgående 25 %", "Utgående 12 %", "Utgående 6 %", "Ingående", "Att betala"], [12, 16, 16, 16, 16, 16])
    log = _sheet(book, "Verifikationer", ["Verifikation", "Datum", "Period", "Text", "Konto", "Kontonamn", "Debet", "Kredit"],
                 [12, 12, 10, 36, 9, 34, 14, 14])
    chart = _sheet(book, "Kontoplan", ["Konto", "Namn", "Debet", "Kredit", "Saldo"], [9, 40, 14, 14, 14])
    names = {a["number"]: a["name"] for a in accounts}
    kinds = {"food_sales": "Dagskassa", "service_sales": "Tjänster", "resale": "Vidarefakturering", "fee": "Arvode"}

    for e in sorted(entries, key=lambda e: e["voucher"]):
        day = date.fromisoformat(e["date"])
        net = (e["total"] - e["vat"]) / 100
        money = [net, e["vat"] / 100, e["total"] / 100, e["currency"]]
        if e["category"] == "purchase":
            buy.append([e["voucher"], day, _text(e["supplier"]), e["orgno"], _text(e["doc_no"]), *money])
        else:
            sell.append([e["voucher"], day, kinds.get(e["category"], ""), _text(e["supplier"]), _text(e["doc_no"]), *money])
        for line in e["journal"]:
            amount = line["amount"] / 100
            log.append([e["voucher"], day, day.strftime("%Y-%m"), _text(e["supplier"] or kinds.get(e["category"], "")),
                        line["account"], names.get(line["account"], ""),
                        amount if line["side"] == "D" else None, amount if line["side"] == "K" else None])
    end = max(2, log.max_row)
    area = lambda col: f"Verifikationer!${col}$2:${col}${end}"

    for number in sorted(set(names) | {l["account"] for e in entries for l in e["journal"]}):
        r = chart.max_row + 1
        chart.append([number, names.get(number, ""), f"=SUMIFS({area('G')},{area('E')},A{r})",
                      f"=SUMIFS({area('H')},{area('E')},A{r})", f"=C{r}-D{r}"])
    for month in sorted({e["date"][:7] for e in entries}):
        r = vat.max_row + 1
        side = lambda acc, a, b: f"=SUMIFS({area(a)},{area('C')},A{r},{area('E')},{acc})-SUMIFS({area(b)},{area('C')},A{r},{area('E')},{acc})"
        vat.append([month, side(2611, "H", "G"), side(2621, "H", "G"), side(2631, "H", "G"), side(2641, "G", "H"), f"=B{r}+C{r}+D{r}-E{r}"])
    for ws, columns, dates in ((buy, "FGH", "B"), (sell, "FGH", "B"), (vat, "BCDEF", ""), (log, "GH", "B"), (chart, "CDE", "")):
        _finish(ws, columns, dates)

    def result(low, high):      # intäkter och kostnader ur huvudboken, kredit minus debet
        test = f'{area("E")},">={low}",{area("E")},"<{high}"'
        return f"=SUMIFS({area('H')},{test})-SUMIFS({area('G')},{test})"

    rows = [(_text(company.get("name")) or "Företag", None), ("Organisationsnummer", company.get("orgno", "")), ("Räkenskapsår", year), (None, None),
            ("Intäkter", result(3000, 4000)), ("Kostnader", result(4000, 9000)), ("Resultat", "=B5+B6"), (None, None),
            ("Utgående moms", f"=SUM(Moms!B2:D{max(2, vat.max_row)})"), ("Ingående moms", f"=SUM(Moms!E2:E{max(2, vat.max_row)})"),
            ("Moms att betala", "=B9-B10"), (None, None),
            ("Debet totalt", f"=SUM({area('G')})"), ("Kredit totalt", f"=SUM({area('H')})"),
            ("Differens (ska vara 0)", "=ROUND(B13-B14,2)"), ("Antal verifikationer", len(entries))]
    for row in rows:
        summary.append(row)
    summary.column_dimensions["A"].width, summary.column_dimensions["B"].width = 34, 18
    summary["A1"].font = Font(bold=True, size=14)
    for r in (5, 6, 7, 9, 10, 11, 13, 14, 15):
        summary.cell(r, 2).number_format = MONEY
    for r in (7, 11, 15):
        summary.cell(r, 1).font = summary.cell(r, 2).font = Font(bold=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".part")
    book.save(tmp)
    tmp.replace(target)
