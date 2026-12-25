"""Alla filformat i kravspecifikationen kan öppnas, och originalet ändras aldrig."""
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from accountant.core import reader
from accountant.core.extract import Profile
from accountant.core.service import read_document
from accountant.core.validate import value

ROWS = [("Grossisten AB Faktura", ""), ("Fakturadatum", "2026-05-02"), ("Moms 25%", "25,00"), ("Att betala", "125,00")]


@pytest.mark.parametrize("ext", ["jpg", "png", "webp", "tiff", "bmp", "heic"])
def test_image_formats(tmp_path, ext):
    path = tmp_path / f"a.{ext}"
    if ext == "heic":
        import pillow_heif
        pillow_heif.register_heif_opener()
    Image.new("RGB", (320, 200), (200, 30, 30)).save(path)
    before = path.read_bytes()
    img = reader.page_image(path)
    assert reader.page_count(path) == 1 and img.shape == (200, 320, 3)
    assert np.allclose(img.mean((0, 1)), [30, 30, 200], atol=8)            # BGR
    assert path.read_bytes() == before


def test_multipage_tiff(tmp_path):
    pages = [Image.new("RGB", (100, 80), c) for c in ("red", "blue")]
    pages[0].save(tmp_path / "a.tiff", save_all=True, append_images=pages[1:])
    assert reader.page_count(tmp_path / "a.tiff") == 2
    assert reader.page_image(tmp_path / "a.tiff", 1)[0, 0].tolist() == [255, 0, 0]


def write_docx(path):
    import docx
    d = docx.Document()
    d.add_paragraph(ROWS[0][0])
    table = d.add_table(len(ROWS) - 1, 2)
    for row, (a, b) in zip(table.rows, ROWS[1:]):
        row.cells[0].text, row.cells[1].text = a, b
    d.add_paragraph("Tack")          # LibreOffice tappar tabellen i .doc om dokumentet slutar med den
    d.save(path)


def write_xlsx(path):
    import openpyxl
    wb = openpyxl.Workbook()
    for row in ROWS:
        wb.active.append(row)
    wb.save(path)


@pytest.mark.parametrize("name,write", [("a.docx", write_docx), ("a.xlsx", write_xlsx)])
def test_office_files_need_no_ocr(tmp_path, name, write):
    path = tmp_path / name
    write(path)
    r = read_document(path, [0], None, Profile(), [])
    assert (value(r.fields, "total"), value(r.fields, "vat"), value(r.fields, "doc_date")) == (12500, 2500, "2026-05-02")


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice saknas")
@pytest.mark.parametrize("name,write", [("a.docx", write_docx), ("a.xlsx", write_xlsx)])
def test_old_office_formats(tmp_path, name, write):
    write(tmp_path / name)
    old = name[:-1]
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/lo", "--headless", "--convert-to", old.split(".")[1],
                    "--outdir", str(tmp_path), str(tmp_path / name)], check=True, capture_output=True, timeout=100)
    r = read_document(tmp_path / old, [0], None, Profile(), [])
    assert (value(r.fields, "total"), value(r.fields, "vat"), value(r.fields, "doc_date")) == (12500, 2500, "2026-05-02")


def test_unknown_and_damaged_files(tmp_path):
    (tmp_path / "a.zip").write_bytes(b"PK")
    with pytest.raises(reader.UnsupportedFile):
        reader.page_count(tmp_path / "a.zip")
    (tmp_path / "b.pdf").write_bytes(b"inte en pdf")
    with pytest.raises(Exception):
        reader.page_count(tmp_path / "b.pdf")
