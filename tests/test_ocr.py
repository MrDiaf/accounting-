import threading
import time

import numpy as np
import pytest

from accountant.core.extract import Profile
from accountant.core.imaging import Edits, apply_edits, find_document
from accountant.core.service import read_document
from accountant.core.validate import value
from accountant.ocr.worker import OcrCancelled, OcrTimeout, OcrWorker


def paper(lines, path=None):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (900, 120 + 60 * len(lines)), "white")
    draw, font = ImageDraw.Draw(im), ImageFont.load_default(34)
    for i, (left, right) in enumerate(lines):
        draw.text((60, 50 + i * 60), left, "black", font)
        draw.text((620, 50 + i * 60), right, "black", font)
    if path:
        im.save(path)
    return np.array(im)[:, :, ::-1].copy()


@pytest.fixture(scope="module")
def worker():
    w = OcrWorker()
    yield w
    w.stop()


@pytest.mark.slow
def test_real_engine_reads_photo_and_scanned_pdf(worker, tmp_path):
    from PIL import Image
    lines = [("Testbutiken AB", ""), ("2026-03-20 16:14", ""), ("Totalt", "1 250,00"), ("Moms 25%", "250,00"), ("Kontokort", "1 250,00")]
    paper(lines, tmp_path / "a.png")
    Image.open(tmp_path / "a.png").save(tmp_path / "a.pdf")
    for name in ("a.png", "a.pdf"):
        r = read_document(tmp_path / name, [0], worker, Profile(), [])
        assert r.method == "ocr" and r.doc_type == "receipt"
        assert [value(r.fields, k) for k in ("total", "vat", "doc_date", "supplier")] == [125000, 25000, "2026-03-20", "Testbutiken AB"]


@pytest.mark.slow
def test_cancel_and_timeout_then_reading_works_again(worker):
    img = paper([("Totalt", "100,00")] * 12)
    worker.begin()
    threading.Timer(0.3, worker.cancel).start()
    start = time.monotonic()
    with pytest.raises(OcrCancelled):
        for _ in range(20):
            worker.read(img, time.monotonic() + 60)
    assert time.monotonic() - start < 10
    worker.begin()
    with pytest.raises(OcrTimeout):
        worker.read(img, time.monotonic() - 1)
    assert any("Totalt" in t for _, t, _ in worker.read(paper([("Totalt", "1,00")]), time.monotonic() + 60))


def test_text_pdf_needs_no_ocr(tmp_path):
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QApplication
    from accountant.ui.printing import Canvas, pdf_device
    QApplication.instance() or QApplication([])
    assert QPainter
    with Canvas(pdf_device(tmp_path / "t.pdf")) as c:
        for i, (a, b) in enumerate([("Grossisten AB Faktura", ""), ("Fakturadatum", "2026-05-02"), ("Moms 25%", "25,00"), ("Att betala", "125,00 kr")]):
            c.text(0, 10 + i * 10, 80, 8, a), c.text(100, 10 + i * 10, 60, 8, b)
    r = read_document(tmp_path / "t.pdf", [0], None, Profile(), [])
    assert r.method == "text" and value(r.fields, "total") == 12500 and value(r.fields, "doc_date") == "2026-05-02"


def test_image_edits_and_document_detection():
    img = np.full((800, 600, 3), 30, np.uint8)
    img[100:700, 100:500] = 240
    corners = find_document(img)
    assert corners and np.allclose(sorted(p[0] for p in corners), [100, 100, 499, 499], atol=6)
    assert find_document(np.full((800, 600, 3), 200, np.uint8)) is None
    cut = apply_edits(img, Edits(crop=[0.25, 0.25, 0.75, 0.75]), resize=False)
    assert cut.shape[:2] == (400, 300) and cut.min() == 240
    assert apply_edits(img, Edits(rotate=90, auto=False), resize=False).shape[:2] == (600, 800)
    assert max(apply_edits(np.zeros((5000, 100, 3), np.uint8), Edits()).shape) == 2400
