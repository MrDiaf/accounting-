import re
import zipfile

import openpyxl
import pytest
from conftest import entry

from accountant.export import mall_a, mall_b
from accountant.export.mall_a_layout import TABS

SUPPLIERS = [{"name": "Butiken & Co", "export_code": 7, "account": 4010, "orgno": ""}, {"name": "Annan", "export_code": 3, "account": None, "orgno": ""}]
ACCOUNTS = [{"number": n, "name": str(n)} for n in (2013, 2641, 3041, 3043, 4010, 6950)]
COMPANY = {"name": "Testbolaget AB", "trade_names": ["Testköket"], "orgno": "556016-0680", "address": "", "phone": ""}
ENTRIES = [
    entry(1, "2026-01-30", "purchase", [("D", 4010, 10000), ("D", 2641, 2500), ("K", 2013, 12500)], "Butiken & Co", vat=2500),
    entry(2, "2026-02-01", "purchase", [("D", 6950, 418500), ("K", 2013, 418500)], "Okänd <AB>"),
    entry(3, "2026-02-02", "purchase", [("D", 4010, 5000), ("D", 6950, 3000), ("D", 2641, 2000), ("K", 2013, 9000), ("K", 1630, 1000)], "Annan", vat=2000),
    entry(4, "2026-04-01", "food_sales", [("D", 2013, 696000), ("K", 3043, 656604), ("K", 2631, 39396)], vat=39396),
    entry(5, "2026-05-31", "service_sales", [("D", 2013, 144000), ("K", 3041, 115200), ("K", 2611, 28800)], "Kund", 5, vat=28800),
    entry(6, "2026-06-01", "fee", [("D", 2013, 10001), ("K", 3041, 8001), ("K", 2611, 2000)], "Kund", vat=2000),
]


def close(ws, ref, want):
    assert ws[ref].value == pytest.approx(want, abs=0.005), ref


def check_a(book):
    buy, food = book[TABS["purchase"].name], book[TABS["food_sales"].name]
    assert [buy[f"{c}31"].value for c in "ABCDEG"] == [202601, 30, 7, 1, "Butiken & Co", 4010]
    close(buy, "H31", 100), close(buy, "I33", 125), close(buy, "H34", 4185)
    assert buy["E34"].value == "Okänd <AB>" and [buy[f"G{r}"].value for r in range(37, 43)] == [4010, 6950, 2641, 2013, 1630, 1630]
    close(buy, "F18", 100 + 4185 + 50 + 30 - 10)
    # LibreOffice uppdaterar pivottabellen själv och skriver då sitt eget ord för totalraden.
    assert {k if isinstance(k := buy[f"D{r}"].value, int) else "Totalsumma": buy[f"E{r}"].value for r in range(6, 12)} == pytest.approx(
        {1630: -10, 2013: -4400, 2641: 45, 4010: 150, 6950: 4215, "Totalsumma": 0})
    close(food, "F12", 6960), close(food, "G13", 6566.04), close(food, "G14", 393.96)
    assert [food[f"C{r}"].value for r in range(4, 7)] == [2013, 3043, 2631]
    close(food, "M4", -6566.04), close(food, "M5", -1152), close(food, "M7", -80.01), close(food, "H5", 4355), close(food, "H6", 45)
    close(food, "P8", -6566.04 - 1152 - 80.01 + 4355)
    assert book[TABS["service_sales"].name]["D11"].value == "Städning" and book[TABS["fee"].name]["D11"].value == "Arvode"
    assert book["namn"]["B2"].value == "Butiken & Co" and book["ใบเสร็จทำผม"]["C2"].value == "Testköket"


def test_mall_a_values_and_structure(tmp_path):
    out = tmp_path / "a.xlsx"
    mall_a.export(ENTRIES, 2026, out, SUPPLIERS, ACCOUNTS, COMPANY)
    check_a(openpyxl.load_workbook(out, data_only=True))
    with zipfile.ZipFile(mall_a.TEMPLATE) as a, zipfile.ZipFile(out) as b:
        assert set(a.namelist()) == set(b.namelist())
        types = b.read("[Content_Types].xml").decode()
        assert all(f'/{n}"' in types for n in b.namelist() if re.match(r"xl/(worksheets|pivot\w+|tables)/[^/]+\.xml$", n))


@pytest.mark.slow
def test_mall_a_recalculated(tmp_path, recalc):
    out = tmp_path / "a.xlsx"
    mall_a.export(ENTRIES, 2026, out, SUPPLIERS, ACCOUNTS, COMPANY)
    check_a(recalc(out))


def test_mall_a_other_year_and_empty(tmp_path):
    out = tmp_path / "a.xlsx"
    mall_a.export([dict(ENTRIES[0], date="2027-01-30")], 2027, out, SUPPLIERS, ACCOUNTS, COMPANY)
    book = openpyxl.load_workbook(out)
    assert "mat jan-dec 27" in book.sheetnames and "mat jan-dec 26" not in book.sheetnames
    assert book["mat jan-dec 27"]["A1"].value == "Avser jan-dec 2027"
    with zipfile.ZipFile(out) as z:
        assert not any("jan-dec26" in z.read(n).decode("utf-8", "replace") for n in z.namelist())
    mall_a.export([], 2026, out, [], [], {})
    assert openpyxl.load_workbook(out, data_only=True)[TABS["food_sales"].name]["P8"].value == 0


def test_mall_a_capacity(tmp_path):
    tab = TABS["fee"]
    with pytest.raises(mall_a.ExportError):
        mall_a.export([ENTRIES[5]] * (tab.capacity + 1), 2026, tmp_path / "a.xlsx", [], [], {})
    assert not (tmp_path / "a.xlsx").exists()


def test_template_has_no_private_data():
    with zipfile.ZipFile(mall_a.TEMPLATE) as z:
        text = "".join(re.sub(r"\{[0-9A-Fa-f-]{36}\}", "", z.read(n).decode("utf-8", "replace")) for n in z.namelist() if "theme" not in n)
        assert not any("pivotCacheRecords" in n or "custom" in n for n in z.namelist())
    assert not re.search(r"\d{6}-\d{4}|@[a-z]|C:\\|07\d-\d", text)


@pytest.mark.slow
def test_mall_b(tmp_path, recalc):
    out = tmp_path / "b.xlsx"
    evil = dict(ENTRIES[0], voucher=7, supplier='=HYPERLINK("x")')
    mall_b.export([*ENTRIES, evil], 2026, out, SUPPLIERS, ACCOUNTS, COMPANY)
    book = recalc(out)
    total = {r[0].value: r[1].value for r in book["Sammanställning"].iter_rows()}
    assert total["Differens (ska vara 0)"] == 0 and total["Antal verifikationer"] == 7
    assert total["Intäkter"] == pytest.approx(6566.04 + 1152 + 80.01) and total["Kostnader"] == pytest.approx(-(250 + 4185 + 30))
    assert total["Moms att betala"] == pytest.approx(393.96 + 288 + 20 - 70)
    assert book.sheetnames == ["Sammanställning", "Inköp", "Försäljning", "Moms", "Verifikationer", "Kontoplan"]
    assert openpyxl.load_workbook(out)["Inköp"]["C5"].data_type == "s"
