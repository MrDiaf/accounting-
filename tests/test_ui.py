import re
import time
from pathlib import Path

import pytest
from conftest import FakeWorker, cells
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QMenu, QSpinBox, QTabWidget
from test_workflow import RECEIPT, image

from accountant.config import DEV, Config
from accountant.core.service import Service
from accountant.core.validate import value
from accountant.ui import dialogs, i18n, main, printing

UI = Path(main.__file__).parent


class Worker(FakeWorker):
    def start(self): pass
    def stop(self): pass
    def cancel(self): pass


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, service, monkeypatch):
    monkeypatch.setattr(main, "ask", lambda *a, **k: True)
    monkeypatch.setattr(main, "warn", lambda parent, text: pytest.fail(text))
    w = main.MainWindow(service.config, service, Worker(RECEIPT))
    w.show()
    yield w
    w.job and w.job.wait()
    w.timer.stop()
    w.hide()


def wait(app, condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        app.processEvents()
        assert time.monotonic() < end, "tidsgräns"
        time.sleep(0.01)


def used_strings():
    found = set()
    for path in UI.glob("*.py"):
        text = path.read_text("utf-8")
        for quote in "\"'":
            found |= set(re.findall(rf"(?:\btr|\b_)\(\s*{quote}([^{quote}\n]*){quote}", text))
    return found


def test_every_text_is_translated():
    for language in ("en", "th"):
        table = i18n.load(language)
        assert used_strings() - set(table) == set()
        for source, text in table.items():
            assert text.strip() and set(re.findall(r"\{\w+\}", source)) == set(re.findall(r"\{\w+\}", text)), source
    assert set(i18n.load("en")) - used_strings() == set()


@pytest.mark.parametrize("language", ["en", "th"])
def test_window_opens_in_other_languages(app, service, language):
    i18n.set_language(language)
    try:
        w = main.MainWindow(service.config, service, Worker(RECEIPT))
        assert w.approve.text() == {"en": "Approve", "th": "อนุมัติ"}[language]
        w.timer.stop()
    finally:
        i18n.set_language("sv")


def test_import_correct_and_approve(app, window, tmp_path):
    window.add_files([image(tmp_path / "a.png", 1), image(tmp_path / "b.png", 2)], "file")
    wait(app, lambda: window.job is None and window.review.doc and window.review.doc.status == "review")
    first = window.current
    assert window.review.inputs["total"].text() == "125,00" and window.approve.isEnabled()
    assert len(window.service.list("waiting")) == 1                    # nästa väntar på beslut
    window.review.journal.table.item(0, 0).setText("5460")
    window.review.inputs["supplier"].setText("Nya Butiken")
    window.review.inputs["supplier"].editingFinished.emit()
    assert window.service.get(first).journal[0]["account"] == 5460
    window.approve_current()
    assert window.service.get(first).status == "approved" and len(window.service.rules()) == 1
    wait(app, lambda: window.job is None and window.current not in (None, first))
    assert window.service.get(window.current).status == "review"
    window.reject_current()
    assert window.service.list("rejected") and window.current is None


def test_unreadable_input_is_not_saved(app, window):
    window.manual("receipt")
    box = window.review.inputs["total"]
    box.setText("tolv kronor")
    box.editingFinished.emit()
    assert value(window.service.get(window.current).fields, "total") is None and window.review.error
    box.setText("125")
    box.editingFinished.emit()
    window.review.inputs["vat"].setText("25,00")
    window.review.inputs["vat"].editingFinished.emit()
    assert [l["amount"] for l in window.service.get(window.current).journal] == [10000, 2500, 12500]


def test_failed_reading_offers_manual_entry(app, window, tmp_path):
    window.worker.read = lambda *a: (_ for _ in ()).throw(RuntimeError("trasig"))
    window.add_files([image(tmp_path / "a.png")], "file")
    wait(app, lambda: window.job is None and window.review.error)
    doc = window.service.get(window.current)
    assert doc.status == "review" and doc.method == "failed" and window.review.isEnabled()


def test_image_edits_are_kept_and_original_untouched(app, window, tmp_path):
    source = image(tmp_path / "a.png")
    before = source.read_bytes()
    window.add_files([source], "file")
    wait(app, lambda: window.job is None and window.review.doc.status == "review")
    window.rotate(90)
    window.edit_image(crop=[0.1, 0.1, 0.9, 0.9], corners=None)
    doc = window.service.get(window.current)
    assert doc.edits["0"]["rotate"] == 90 and doc.edits["0"]["crop"] == [0.1, 0.1, 0.9, 0.9]
    assert source.read_bytes() == before == Path(window.service.file(doc.file_id)["path"]).read_bytes()


def test_dialogs_open_and_save(app, window, service, monkeypatch):
    monkeypatch.setattr(dialogs, "warn", lambda parent, text: pytest.fail(text))
    service.set_supplier("A", account=4010), service.set_supplier("B")
    d = dialogs.RegisterDialog(window, service)
    d.suppliers.item(0, 0).setText("2"), d.suppliers.item(1, 0).setText("1")       # byt koder med varandra
    d.accept()
    assert {s["name"]: s["export_code"] for s in service.suppliers()} == {"A": 2, "B": 1}
    r = dialogs.RuleDialog(window, dialogs.Rule("", {}, service.templates()["receipt"]))
    r.name.setText("Test"), r.inputs["supplier"].setText("A"), r.inputs["min_amount"].setText("100,50")
    r.accept()
    assert r.rule.conditions == {"supplier": "A", "min_amount": 10050}
    service.save_rule(r.rule)
    assert dialogs.RulesDialog(window, service).table.rowCount() == 1
    dialogs.SettingsDialog(window, service.config).accept()
    dialogs.BackupDialog(window, service.config, service.db).accept()
    assert service.config["review_mode"] == "manual"


def test_development_is_clearly_marked(app, tmp_path):
    config = Config(DEV, tmp_path)
    service = Service(config)
    w = main.MainWindow(config, service, Worker(RECEIPT))
    assert w.findChild(QLabel, "dev") is not None and "UTVECKLING" in w.windowTitle()
    w.timer.stop(), service.close()


def test_pdf_output(app, window, tmp_path):
    import pypdfium2 as pdfium
    window.add_files([image(tmp_path / "a.png")], "file")
    wait(app, lambda: window.job is None and window.review.doc.status == "review")
    doc = window.review.doc
    jobs = {"copy": lambda d: printing.print_with_copy(d, doc, [window._render(doc, 0)]), "box": lambda d: printing.print_boxes(d, [doc] * 12),
            "blank": lambda d: printing.print_blank(d, window.service.templates()["receipt"], "Kvitto")}
    for name, job in jobs.items():
        path = tmp_path / f"{name}.pdf"
        job(printing.pdf_device(path))
        pdf = pdfium.PdfDocument(path)
        text = "".join(p.get_textpage().get_text_bounded() for p in pdf)
        pdf.close()
        assert "4010" in text and "Debet" in text and ("100" in text) == (name != "blank"), name


def test_menus_are_readable_when_the_computer_uses_dark_mode(app):
    before, sheet, style = app.palette(), app.styleSheet(), app.style().name()
    scheme = app.styleHints().colorScheme()
    try:
        app.setPalette(QPalette(QColor("#202020")))
        main.apply_theme(app)
        box = QComboBox()
        for widget in (QMenu(), box, box.view(), QSpinBox(), QTabWidget()):
            widget.ensurePolished()
            colors = widget.palette()
            for back, front in ((QPalette.Window, QPalette.WindowText), (QPalette.Base, QPalette.Text),
                                (QPalette.Button, QPalette.ButtonText), (QPalette.Highlight, QPalette.HighlightedText)):
                assert colors.color(back).lightness() - colors.color(front).lightness() > 120, (type(widget), back)
    finally:
        app.setStyleSheet(sheet)
        app.setStyle(style)
        app.styleHints().setColorScheme(scheme)
        app.setPalette(before)
