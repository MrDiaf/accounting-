import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from accountant.config import PROD, Config
from accountant.core.layout import Cell
from accountant.core.service import Service


def cells(*rows, page=0):
    """Rader med text -> textrutor på ett rutnät. ("Totalt", "100,00") blir två rutor."""
    out = []
    for y, row in enumerate(rows):
        for x, text in enumerate([row] if isinstance(row, str) else row):
            out.append(Cell.rect(text, x * 400, y * 40, x * 400 + 10 * len(text), y * 40 + 24, page, 0.98))
    return out


class FakeWorker:
    """Ersätter OCR-processen; svarar med förberedda rutor."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def begin(self):
        pass

    def read(self, img, deadline):
        self.calls += 1
        found = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return [(c.quad, c.text, c.conf) for c in found]


@pytest.fixture
def config(tmp_path):
    cfg = Config(PROD, tmp_path / "data")
    cfg.save()
    return cfg


@pytest.fixture
def service(config):
    svc = Service(config)
    svc.set_company({"name": "Testbolaget AB", "trade_names": ["Testköket"], "orgno": "556016-0680", "fiscal_start": "2026-01-01"})
    yield svc
    svc.close()


@pytest.fixture
def recalc(tmp_path):
    """Räkna om en arbetsbok i LibreOffice och läs värdena."""
    office = shutil.which("soffice")
    if not office:
        pytest.skip("LibreOffice saknas")

    def run(path):
        import openpyxl
        out = tmp_path / "recalc"
        subprocess.run([office, f"-env:UserInstallation={(tmp_path / 'lo').as_uri()}", "--headless", "--convert-to",
                        "xlsx:Calc MS Excel 2007 XML", "--outdir", str(out), str(path)], check=True, capture_output=True, timeout=110)
        return openpyxl.load_workbook(out / path.name, data_only=True)
    return run


def entry(voucher, day, category, journal, supplier="", sales_type=None, vat=0, **extra):
    lines = [{"side": s, "account": a, "amount": v} for s, a, v in journal]
    return {"id": voucher, "voucher": voucher, "date": day, "supplier": supplier, "doc_no": "", "doc_type": "receipt",
            "category": category, "sales_type": sales_type, "vat": vat, "currency": "SEK", "vat_rates": [], "orgno": "",
            "file": "", "total": sum(v for s, _, v in journal if s == "D"), "journal": lines, **extra}
