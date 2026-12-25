import json
from datetime import date
from pathlib import Path

import pytest
from conftest import cells

from accountant.core.extract import Profile, amounts, dates, extract, luhn, valid_orgno
from accountant.core.layout import Cell, group_lines
from accountant.core.validate import BAD, HIGH, UNSURE, check, check_journal, is_certain, level

OWN = Profile(["Testbolaget AB", "Testköket"], "556016-0680")
TODAY = date(2026, 12, 25)


def val(fields, key):
    return fields[key]["value"]


def test_receipt_with_discount_next_to_vat():
    kind, f = extract(cells("Asiatiska Butiken AB", "KVITTO", "2026-03-31 15:13 Nr:194444", ("RABATT", "214,70"),
                            ("ATT BETALA", "1932,30kr"), ("VARAV MOMS", "207,03kr"), ("KORT", "1932,30kr")), OWN)
    assert kind == "receipt" and val(f, "total") == 193230 and val(f, "vat") == 20703 and val(f, "discount") == 21470
    assert val(f, "vat_rates") == [{"rate": 12, "net": 172527, "vat": 20703}]
    assert val(f, "doc_date") == "2026-03-31" and val(f, "payment_method") == "card" and check(kind, f, today=TODAY) == []


def test_discount_booked_as_vat_is_flagged():
    kind, f = extract(cells("Butiken AB", "2026-03-31 15:13", ("RABATT", "214,70"), ("ATT BETALA", "1932,30"), ("VARAV MOMS", "207,03")), OWN)
    f["vat"]["value"], f["net"]["value"], f["vat_rates"]["value"] = 21470, 171760, []
    codes = {i["code"] for i in check(kind, f, today=TODAY)}
    assert "discount_as_vat" in codes and level("vat", f["vat"], check(kind, f, today=TODAY)) == BAD


def test_vat_table_with_two_rates():
    kind, f = extract(cells("Matbutiken AB", "2026-03-20 16:14", ("Total", "243,70 Kr"), ("Moms%", "Moms", "Netto", "Brutto"),
                            ("12,00", "25,70", "214,10", "239,80"), ("25,00", "0,78", "3,12", "3,90"), ("Varav moms", "218")), OWN)
    assert val(f, "vat") == 2648 and val(f, "net") == 21722
    assert [r["rate"] for r in val(f, "vat_rates")] == [25, 12]


def test_misread_vat_is_derived_but_never_green():
    _, f = extract(cells("Mobilbolaget AB", "2026-01-31", ("Belopp", "149,00"), "Varav (25%) moms: 25,80 kr beräknat på 119,20 kr"), OWN)
    assert val(f, "vat") == 2980 and level("vat", f["vat"], []) == UNSURE


def test_z_report():
    kind, f = extract(cells("Testköket", "ORG NR:5560160680", ("#003894 01/04/2026", "19:33"), "Z1 0324", ("GT1", "*00000852546.02"), "VGR/GRUPP",
                            ("D02", "57 Q"), ("Mat 2", "*6840.00"), "98.28%", ("D03", "6 Q"), ("Dricka", "*120.00"), "1.72%",
                            ("GRUPP01", "63 Q"), "*6960.00", "TRANSAKTION", ("NET1", "*6960.00"), ("MOMS 6%", "*393.96"),
                            ("MOMS TL", "*393.96"), ("NET", "*6566.04"), ("NOTOR", "22 Q"), ("KUNDER", "220"), ("INSLAGET", "*6960.00")), OWN)
    assert kind == "z_report" and val(f, "total") == 696000 and val(f, "vat") == 39396 and val(f, "net") == 656604
    assert val(f, "doc_date") == "2026-04-01" and val(f, "doc_no") == "0324" and val(f, "transactions") == 22
    assert val(f, "groups") == [{"name": "Mat 2", "amount": 684000, "count": 57}, {"name": "Dricka", "amount": 12000, "count": 6}]


def test_vat_free_invoice_with_rate_summary():
    kind, f = extract(cells(("Norra kommun", "FAKTURA"), ("Datum", "2026-05-05"), ("OCR-refnr", "801216391"),
                            "25.00% moms på 0.00 12.00% 0.00 6.00% 0.00 0% 4185.00", ("Oss tillhanda senast 20260531 Att betala i SEK", "4185.00"),
                            ("Bankgiro", "223-0746"), ("Att betala i SEK", "4185.00")), OWN)
    assert kind == "invoice" and val(f, "total") == 418500 and val(f, "vat") == 0
    assert val(f, "due_date") == "2026-05-31" and val(f, "doc_date") == "2026-05-05" and val(f, "ocr_ref") == "801216391"


def test_own_company_is_not_the_supplier_and_sales_invoice_is_recognised():
    own_first = cells(("Testköket", "Faktura"), ("", "Kunden AB"), ("Fakturadatum", "2026-05-31"), ("Därav moms 25 %", "288,00"),
                      ("Att betala SEK", "1 440,00"), "Org. nummer: 556016-0680")
    kind, f = extract([c for c in own_first if c.text], OWN)
    assert kind == "sales_invoice" and val(f, "supplier") == "Kunden AB" and val(f, "vat") == 28800
    kind, f = extract(cells("Grossisten AB", "Faktura", ("Momsnummer", "SE556016068001"), "Testbolaget AB",
                            ("Organisationsnr", "556036-0793"), ("Totalt", "125,00"), ("Moms 25%", "25,00")), OWN)
    assert kind == "invoice" and val(f, "supplier") == "Grossisten AB" and val(f, "orgno") == "556036-0793"


def test_posting_box_is_ignored():
    _, f = extract(cells("Butiken AB", "2026-03-20 10:00", ("Totalt", "100,00"), ("Varav moms", "20,00"), "", "",
                         ("Debet", "", "Kredit"), ("Konto", "Belopp", "Konto", "Belopp"), ("4010", "999,00", "2013", "888,00")), OWN)
    assert val(f, "total") == 10000 and val(f, "vat") == 2000


def test_nothing_is_invented_for_unreadable_text():
    kind, f = extract(cells("~~~ ¤¤", "x"), OWN)
    assert val(f, "total") is None and val(f, "vat") is None and val(f, "doc_date") is None
    assert not is_certain(kind, f, check(kind, f))
    assert extract([], OWN)[0] == "receipt"


def test_known_supplier_matches_by_orgno_and_ocr_errors():
    known = [{"name": "Thai Food Exempelvik", "orgno": ""}, {"name": "Matbutiken", "orgno": "556036-0793"}]
    assert val(extract(cells("Thai Fcod Exempelvik", ("Total", "50,00")), OWN, known)[1], "supplier") == "Thai Food Exempelvik"
    assert val(extract(cells("l4tb tkn", "Org.nr 556036-0793"), OWN, known)[1], "supplier") == "Matbutiken"


def test_dates_amounts_orgno():
    assert dates("#00396009/04/2026") == ["2026-04-09"] and dates("27 feb 2026") == ["2026-02-27"]
    assert dates("25/12/2569") == ["2026-12-25"] and dates("2026-13-45") == [] and dates("31 ธ.ค. 2569") == ["2026-12-31"]
    assert amounts("Moms 25.00% 12,50") == [1250] and amounts("2026-03-20 16:14") == [] and amounts("1 440,00") == [144000]
    assert valid_orgno("556016-0680") and not valid_orgno("556016-0681") and not valid_orgno("123") and luhn("0")


def test_thai_receipt():
    _, f = extract(cells("ร้านอาหารสมหมาย", "ใบเสร็จรับเงิน เลขที่ 1234", "วันที่ 25/12/2569", ("ภาษีมูลค่าเพิ่ม 7%", "6,54"),
                         ("ยอดสุทธิ", "100,00 บาท")), OWN)
    assert val(f, "total") == 10000 and val(f, "currency") == "THB" and val(f, "doc_date") == "2026-12-25"
    assert {"code": "foreign_currency", "severity": "warning", "fields": ["currency"]} in check("receipt", f, today=TODAY)


def test_sloping_page_pairs_label_with_right_row():
    quads = []
    for i, (name, amount) in enumerate([("Rabatt", "10,00"), ("Totalt", "200,00"), ("Moms 25%", "40,00"), ("Netto", "160,00")]):
        for x, text, w in ((0, name, 120), (900, amount, 120)):
            y = 100 + i * 30 + x * 0.06                     # lutar två rader över sidan
            quads.append(Cell(text, 0.99, [[x, y], [x + w, y + w * 0.06], [x + w, y + w * 0.06 + 20], [x, y + 20]]))
    assert [l.text for l in group_lines(quads)] == ["Rabatt 10,00", "Totalt 200,00", "Moms 25% 40,00", "Netto 160,00"]


def test_checks():
    base = {k: {"value": v, "conf": 1, "ok": True, "note": ""} for k, v in
            {"supplier": "A", "doc_date": "2026-05-01", "total": 12500, "net": 10000, "vat": 2500}.items()}

    def codes(**change):
        f = {**base, **{k: {"value": v, "conf": 1, "ok": True, "note": ""} for k, v in change.items()}}
        return {i["code"] for i in check("receipt", f, today=TODAY)}
    assert codes() == set()
    assert codes(net=9000) == {"sum_mismatch"} and codes(vat=2600, net=9900) == {"vat_too_high"}
    assert codes(doc_date="2031-01-01") == {"date_implausible"} and codes(due_date="2026-04-01") == {"due_before_date"}
    assert codes(doc_date="2023-05-01") == {"date_old"}
    assert codes(orgno="556016-0681") == {"orgno_invalid"} and codes(supplier=None) == {"missing"}
    assert codes(vat_rates=[{"rate": 12, "net": 10000, "vat": 2500}]) == {"rate_mismatch"}
    line = lambda s, a, v: {"side": s, "account": a, "amount": v}
    assert check_journal([line("D", 4010, 5), line("K", 2013, 5)]) == []
    assert check_journal([line("D", 4010, 5), line("K", 2013, 4)])[0]["code"] == "journal_unbalanced"
    assert check_journal([])[0]["code"] == "journal_empty"
    assert check_journal([line("D", None, 5), line("K", 2013, 5)])[0]["code"] == "account_missing"


def test_green_needs_both_ocr_confidence_and_check():
    ok = {"value": 100, "conf": 0.95, "ok": True, "note": ""}
    assert level("total", ok, []) == HIGH
    assert level("total", {**ok, "ok": False}, []) == UNSURE and level("total", {**ok, "conf": 0.7}, []) == UNSURE
    assert level("total", None, []) == BAD and level("discount", None, []) is None


PRIVATE = Path(__file__).parent / "private"


@pytest.mark.skipif(not (PRIVATE / "expected.json").exists(), reason="privata exempelbilder saknas")
def test_private_samples():
    """De nio exempelbilderna: högst fyra kända oläsliga fält, och inget värde får vara fel."""
    data = json.loads((PRIVATE / "expected.json").read_text())
    known = [{"name": n} for n in data["suppliers"]]
    empty = []
    for name, want in data["docs"].items():
        found = [Cell.from_dict(c) for c in json.loads((PRIVATE / f"{name}.json").read_text())]
        kind, f = extract(found, Profile(**data["profile"]), known)
        assert kind == want["type"], name
        for key, value in want.items():
            if key != "type" and val(f, key) != value:
                assert level(key, f[key], []) != HIGH, (name, key)
                assert val(f, key) is None, (name, key, val(f, key))
                empty.append((name, key))
    assert len(empty) <= 4, empty
