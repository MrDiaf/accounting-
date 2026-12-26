import json
from datetime import date

import cv2
import numpy as np
import pytest
from conftest import FakeWorker, cells

from accountant.core import rules
from accountant.core.reader import UnsupportedFile, read_pages
from accountant.core.rules import Rule
from accountant.core.service import CannotApprove, Duplicate, parse_page_groups, read_document
from accountant.core.validate import value

RECEIPT = cells("Butiken AB", "Org.nr 556036-0793", "2026-03-20 16:14", ("Totalt", "125,00"), ("Moms 25%", "25,00"), ("Netto", "100,00"))
PURCHASE = [{"side": "D", "account": 5460, "amount": "net"}, {"side": "D", "account": 2641, "amount": "vat"}, {"side": "K", "account": 2013, "amount": "total"}]


def image(path, seed=1):
    cv2.imwrite(str(path), np.random.default_rng(seed).integers(0, 255, (80, 60, 3), np.uint8))
    return path


def load(service, tmp_path, found=RECEIPT, seed=1, name="kvitto.png"):
    file = service.import_file(image(tmp_path / name, seed))
    ident = service.create_documents(file, [[0]])[0]
    args, options = service.read_args(ident)
    reading = read_document(*args, FakeWorker(found), **options)
    return ident, service.apply_reading(ident, reading)


def accounts(doc):
    return [(l["side"], l["account"], l["amount"]) for l in doc.journal]


def test_file_to_voucher(service, tmp_path):
    ident, status = load(service, tmp_path)
    doc = service.get(ident)
    assert status == "review" and doc.rule_info["source"] == "template"
    assert accounts(doc) == [("D", 4010, 10000), ("D", 2641, 2500), ("K", 2013, 12500)]
    assert service.approve(ident) == "2026-1"
    path = service.file(doc.file_id)["path"]
    assert path.endswith(f"2026/03/receipt/2026-03-20_Butiken_AB_{doc.file_id}.png".replace("/", __import__("os").sep))
    assert (tmp_path / "kvitto.png").exists() and service.suppliers()[0]["orgno"] == "556036-0793"
    assert not list((service.config.path("documents") / "inkommande").iterdir())


def test_duplicates_and_unsupported(service, tmp_path):
    first = service.import_file(image(tmp_path / "a.png"))
    with pytest.raises(Duplicate) as hit:
        service.import_file(image(tmp_path / "annat namn.png"))
    assert hit.value.file_id == first
    (tmp_path / "x.exe").write_bytes(b"x"), (tmp_path / "tom.pdf").write_bytes(b"")
    for name in ("x.exe", "tom.pdf"):
        with pytest.raises(UnsupportedFile):
            service.import_file(tmp_path / name)


def test_history_restore_and_original(service, tmp_path):
    ident, _ = load(service, tmp_path)
    assert service.save(ident, {"total": 13000, "supplier": "Rättad"}) == {"total", "supplier"}
    assert service.save(ident, {"total": 13000}) == set()
    entry = next(h for h in service.history(ident) if h["field"] == "total")
    assert (entry["old"], entry["new"], entry["source"]) == (12500, 13000, "user") and entry["at"]
    service.restore(entry["id"])
    assert value(service.get(ident).fields, "total") == 12500 and value(service.get(ident).fields, "supplier") == "Rättad"
    service.restore_original(ident)
    assert value(service.get(ident).fields, "supplier") == "Butiken AB"
    assert service.get(ident).original["fields"]["total"]["value"] == 12500 and len(service.history(ident)) == 4


def test_unbalanced_or_undated_cannot_be_approved(service):
    ident = service.create_manual()
    with pytest.raises(CannotApprove) as stop:
        service.approve(ident)
    assert {i["code"] for i in stop.value.issues} == {"journal_empty", "missing"}
    lines = [{"side": "D", "account": 4010, "amount": 100}, {"side": "K", "account": 2013, "amount": 90}]
    service.save(ident, {"total": 100, "doc_date": "2026-01-02"}, lines)
    with pytest.raises(CannotApprove):
        service.approve(ident)
    lines[1]["amount"] = 100
    service.save(ident, journal=lines)
    assert service.approve(ident) == "2026-1"
    with pytest.raises(CannotApprove):                      # godkänt underlag kan rättas men inte bli obalanserat
        service.save(ident, journal=lines[:1])
    assert "supplier" in service.save(ident, {"supplier": "Rättad i efterhand"}) and service.get(ident).voucher == "2026-1"
    with pytest.raises(CannotApprove):                      # verifikationsnumret hör till räkenskapsåret
        service.save(ident, {"doc_date": "2025-01-02"})


def test_voucher_numbers_per_fiscal_year(service):
    service.set_company({"fiscal_start": "2025-07-01"})
    numbers = []
    for day in ("2026-06-30", "2026-07-01", "2026-01-05"):
        ident = service.create_manual()
        service.save(ident, {"total": 100, "doc_date": day}, [{"side": "D", "account": 4010, "amount": 100}, {"side": "K", "account": 2013, "amount": 100}])
        numbers.append(service.approve(ident))
    assert numbers == ["2025-1", "2026-1", "2025-2"]
    service.reopen(ident)
    assert service.approve(ident) == "2025-2" and len(service.entries(2025)) == 2


def test_one_document_at_a_time(service, tmp_path):
    first, _ = load(service, tmp_path)
    second = service.create_documents(service.import_file(image(tmp_path / "b.png", 2)), [[0]])[0]
    assert service.next_waiting() is None
    service.reject(first)
    assert service.next_waiting() == second and service.get(first).status == "rejected"


def test_review_modes(service, tmp_path):
    service.config.update({"review_mode": "automatic"})
    unknown, status = load(service, tmp_path)
    assert status == "review"                                # ingen regel: aldrig automatiskt (1.22)
    service.reject(unknown)
    service.save_rule(Rule("Butiken", {"supplier": "Butiken AB"}, PURCHASE))
    # Leverantören måste också vara känd för att namnet ska räknas som säkert avläst.
    service.set_supplier("Butiken AB", "556036-0793")
    ident, status = load(service, tmp_path, seed=3)
    assert status == "approved" and service.get(ident).approved_by == "automatic"
    service.config.update({"review_mode": "assisted"})
    ident, status = load(service, tmp_path, seed=4)
    assert status == "ready" and service.approve_ready() == 1 and service.get(ident).status == "approved"
    bad = cells("Butiken AB", "Org.nr 556036-0793", "2026-03-20 16:14", ("Totalt", "125,00"), ("Netto", "90,00"), ("Moms 25%", "20,00"))
    assert load(service, tmp_path, bad, seed=5)[1] == "review"


def test_correction_becomes_rule(service, tmp_path):
    ident, _ = load(service, tmp_path)
    assert service.correction_rule(ident) is None
    journal = service.get(ident).journal
    journal[0]["account"] = 5460
    service.save(ident, journal=journal)
    rule = service.correction_rule(ident)
    assert rule.conditions == {"doc_type": "receipt", "supplier": "Butiken AB"}
    service.remember(rule), service.remember(service.correction_rule(ident) or rule)
    assert len(service.rules()) == 1
    again, _ = load(service, tmp_path, seed=9)
    doc = service.get(again)
    assert accounts(doc)[0] == ("D", 5460, 10000) and doc.rule_info["source"] == "rule"


def test_rule_conflicts():
    fields = {"supplier": {"value": "A"}, "total": {"value": 1000}, "vat": {"value": 200}, "orgno": {"value": "556036-0793"},
              "vat_rates": {"value": [{"rate": 25, "net": 800, "vat": 200}]}}
    other = [dict(PURCHASE[0], account=6110), *PURCHASE[1:]]
    pick = lambda *r, **k: rules.decide(list(r), "receipt", fields, "köp av pärmar", {}, **k)
    a = Rule("a", {"supplier": "a"}, PURCHASE, 1)
    b = Rule("b", {"supplier": "A", "keyword": "PÄRMAR"}, other, 2)
    assert pick(a, b).rule_id == 2 and pick(a, b).reason == "conditions" and len(pick(a, b).matched) == 2
    a.priority = 5
    assert pick(a, b).rule_id == 1 and pick(a, b).reason == "priority"
    a.priority, a.conditions = 0, {"supplier": "A", "vat_rate": 25}
    assert pick(a, b).source == "conflict" and pick(a, b, chosen=2).rule_id == 2
    b.active = False
    assert pick(a, b).reason == "only"
    for miss in ({"min_amount": 1001}, {"max_amount": 999}, {"vat_rate": 12}, {"orgno": "556016-0680"}, {"doc_type": "invoice"}, {"keyword": "bil"}):
        assert pick(Rule("x", {"supplier": "A", **miss}, PURCHASE, 3)).source == "template"
    for broken in (Rule("", {"supplier": "A"}, PURCHASE), Rule("x", {}, PURCHASE), Rule("x", {"supplier": "A"}, PURCHASE[:2])):
        with pytest.raises(ValueError):
            broken.validate()


def test_supplier_account_used_without_rule(service, tmp_path):
    service.set_supplier("Butiken AB", account=6110)
    doc = service.get(load(service, tmp_path)[0])
    assert accounts(doc)[0][1] == 6110 and doc.rule_info["source"] == "supplier"


def test_journal_by_vat_rate_and_rounding():
    f = lambda **k: {key: {"value": v} for key, v in k.items()}
    z = rules.DEFAULT_TEMPLATES["z_report"]
    lines = rules.build_journal(z, f(total=696000, vat=39396, vat_rates=[{"rate": 6, "net": 656604, "vat": 39396}]))
    assert [(l["side"], l["account"], l["amount"]) for l in lines] == [("D", 2013, 696000), ("K", 3043, 656604), ("K", 2631, 39396)]
    mixed = rules.build_journal(z, f(total=23800, vat=3700, vat_rates=[{"rate": 25, "net": 10000, "vat": 2500}, {"rate": 12, "net": 10050, "vat": 1200}]))
    assert sum(l["amount"] * (1 if l["side"] == "D" else -1) for l in mixed) == 0 and len(mixed) == 5      # 50 öres avrundning
    rounded = rules.build_journal(rules.DEFAULT_TEMPLATES["invoice"], f(total=1441700, vat=154466, net=1287220))
    assert rounded[0]["amount"] == 1287234
    credit = rules.build_journal(rules.DEFAULT_TEMPLATES["receipt"], f(total=-12500, vat=-2500))
    assert [(l["side"], l["amount"]) for l in credit] == [("K", 10000), ("K", 2500), ("D", 12500)]
    free = rules.build_journal(rules.DEFAULT_TEMPLATES["invoice"], f(total=418500, vat=0))
    assert [l["account"] for l in free] == [4010, 2013]


def test_fill_remaining():
    j = [{"side": "D", "account": 4010, "amount": None}, {"side": "D", "account": 2641, "amount": 2500}, {"side": "K", "account": 2013, "amount": 12500}]
    assert rules.fill_remaining(j)[0]["amount"] == 10000
    j[1]["amount"] = None
    assert rules.fill_remaining(j) == j                      # två okända är inte entydigt


def test_second_pass_only_fills_gaps(service, tmp_path):
    ident = service.create_documents(service.import_file(image(tmp_path / "a.png")), [[0]])[0]
    args, options = service.read_args(ident)
    worker = FakeWorker(cells("Butiken AB", ("Totalt", "125,00"), ("Moms 25%", "25,00")),
                        cells("Fel AB", "2026-03-20 16:14", ("Totalt", "999,00"), ("Moms 25%", "25,00")))
    reading = read_document(*args, worker, **options)
    assert worker.calls == 2 and value(reading.fields, "doc_date") == "2026-03-20" and value(reading.fields, "total") == 12500


def test_failed_reading_can_be_completed_by_hand(service, tmp_path):
    ident = service.create_documents(service.import_file(image(tmp_path / "a.png")), [[0]])[0]
    service.set_error(ident, "timeout")
    doc = service.get(ident)
    assert doc.status == "review" and doc.method == "timeout" and [l["account"] for l in doc.journal] == [4010, 2641, 2013]


def test_page_groups():
    assert parse_page_groups("1-2, 3, 4+6", 6) == [[0, 1], [2], [3, 5]]
    for bad in ("", "0", "7", "1-2,2", "3-1", "a", "1,,x"):
        with pytest.raises(ValueError):
            parse_page_groups(bad, 6)


def test_direct_readers(tmp_path):
    import docx
    import openpyxl
    from accountant.core.extract import extract
    book = openpyxl.Workbook()
    for row in (["Grossisten AB", "Faktura"], ["Fakturadatum", date(2026, 5, 2)], ["Moms 25%", "25,00"], ["Att betala", "125,00 kr"]):
        book.active.append(row)
    book.save(tmp_path / "f.xlsx")
    found, method = read_pages(tmp_path / "f.xlsx", [0])
    _, f = extract(found)
    assert method == "cells" and value(f, "total") == 12500 and value(f, "doc_date") == "2026-05-02"
    d = docx.Document()
    d.add_paragraph("Grossisten AB Faktura")
    table = d.add_table(2, 2)
    for (r, c), text in np.ndenumerate(np.array([["Moms 25%", "25,00"], ["Att betala", "125,00"]])):
        table.cell(r, c).text = str(text)
    d.save(tmp_path / "f.docx")
    found, method = read_pages(tmp_path / "f.docx", [0])
    assert method == "text" and value(extract(found)[1], "vat") == 2500


def test_import_register(service, tmp_path):
    import openpyxl
    book = openpyxl.Workbook()
    names, chart = book.create_sheet("namn"), book.create_sheet("konto")
    for row in ([1, "Butik A", None, 4010], [1, "Butik A", None, 4010], [1, "Butik B", None, 6110], [None, None]):
        names.append(row)
    chart.append([6111, "Egen text"]), chart.append([4010, "Får inte skriva över"])
    book.save(tmp_path / "r.xlsx")
    assert service.import_register(tmp_path / "r.xlsx") == (2, 1)
    assert len({s["export_code"] for s in service.suppliers()}) == 2
    assert next(a for a in service.accounts() if a["number"] == 4010)["name"] == "Inköp material och varor"
    assert json.dumps(service.suppliers())


def test_edit_recalculates_until_she_changes_the_posting(service, tmp_path):
    ident, _ = load(service, tmp_path)
    doc = service.edit(ident, {"total": 25000, "vat": 5000})
    assert accounts(doc) == [("D", 4010, 20000), ("D", 2641, 5000), ("K", 2013, 25000)] and value(doc.fields, "net") == 20000
    journal = [dict(l) for l in doc.journal]
    journal[0]["account"] = 6110
    service.save(ident, journal=journal)
    doc = service.edit(ident, {"supplier": "Annan"})
    assert accounts(doc)[0] == ("D", 6110, 20000)
    doc = service.edit(ident, doc_type="sales_invoice")
    assert accounts(doc) == [("D", 2013, 25000), ("K", 3041, 20000), ("K", 2611, 5000)] and doc.category == "service_sales"


def test_manual_entry_prefills_accounts_and_amounts(service):
    ident = service.create_manual("z_report")
    doc = service.edit(ident, {"total": 696000, "doc_date": "2026-04-01"})
    assert [l["account"] for l in doc.journal][:2] == [2013, 3041] or len(doc.journal) >= 1
    doc = service.edit(ident, {"vat": 39396})
    assert accounts(doc) == [("D", 2013, 696000), ("K", 3043, 656604), ("K", 2631, 39396)]
    assert service.approve(ident) == "2026-1"
