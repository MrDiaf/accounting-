"""Filformat och automatiskt val av avläsningsmetod per sida (1.14, 5.2)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .imaging import Edits, apply_edits, load_image, ocr_input
from .layout import Cell

IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".bmp"}
WORD, EXCEL = {".doc", ".docx"}, {".xls", ".xlsx"}
SUPPORTED = IMAGES | WORD | EXCEL | {".pdf"}
PDF_SCALE = 200 / 72


class UnsupportedFile(ValueError):
    pass


def kind(path: Path) -> str:
    ext = Path(path).suffix.lower()
    if ext in IMAGES:
        return "image"
    if ext == ".pdf":
        return "pdf"
    if ext in WORD:
        return "word"
    if ext in EXCEL:
        return "excel"
    raise UnsupportedFile(ext or "?")


def page_count(path: Path) -> int:
    what = kind(path)
    if what == "pdf":
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(path)
        try:
            return len(pdf)
        finally:
            pdf.close()
    if what == "image" and Path(path).suffix.lower() in (".tif", ".tiff"):
        from PIL import Image
        with Image.open(path) as im:
            return getattr(im, "n_frames", 1)
    if what == "excel":
        return max(1, len(_excel_sheets(path)))
    return 1


def _pdf_scale(sheet) -> float:
    """200 dpi, men skannade sidor återges i sin egen upplösning. Uppförstorade skanningar feltolkas."""
    import pypdfium2.raw as raw
    width, height = sheet.get_size()
    limit = min(PDF_SCALE, 2400 / max(width, height))
    for item in sheet.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
        left, bottom, right, top = item.get_bounds()
        if (right - left) * (top - bottom) > 0.6 * width * height:
            return min(limit, max(1.0, item.get_px_size()[0] / (right - left)))
    return limit


def page_image(path: Path, page: int = 0, scale: float | None = None):
    """Sidan som BGR-bild, eller None för Word och Excel."""
    what = kind(path)
    if what == "image":
        return load_image(path, page)
    if what == "pdf":
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(path)
        try:
            sheet = pdf[page]
            return sheet.render(scale=scale or _pdf_scale(sheet)).to_numpy()[:, :, :3].copy()
        finally:
            pdf.close()
    return None


def _pdf_text(path: Path, page: int) -> list[Cell]:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(path)
    try:
        sheet = pdf[page]
        text, height, scale = sheet.get_textpage(), sheet.get_height(), _pdf_scale(sheet)
        # Vissa PDF-filer lagrar varje tecken för sig, så teckenrutorna sätts ihop till textstycken här.
        rows: list[list] = []                       # [vänster, botten, höger, topp, text]
        content = text.get_text_range()
        for i, ch in enumerate(content[:text.count_chars()]):
            if ch.isspace() or not ch.isprintable():
                if rows and ch.isspace() and rows[-1][4][-1:] != " ":
                    rows[-1][4] += " "
                continue
            left, bottom, right, top = text.get_charbox(i, loose=True)
            size = max(top - bottom, 1)
            last = rows[-1] if rows else None
            if last and abs((last[1] + last[3]) - (bottom + top)) < size and -0.5 * size < left - last[2] < 0.9 * size:
                gap = left - last[2] > 0.18 * size and last[4][-1:] != " "
                last[4] += (" " if gap else "") + ch
                last[1], last[2], last[3] = min(last[1], bottom), max(last[2], right), max(last[3], top)
            else:
                rows.append([left, bottom, right, top, ch])
        return [Cell.rect(value.strip(), left * scale, (height - top) * scale, right * scale, (height - bottom) * scale, page)
                for left, bottom, right, top, value in rows if value.strip()]
    finally:
        pdf.close()


def _table_cells(rows, page: int) -> list[Cell]:
    return [Cell.rect(str(v).strip(), x * 200, y * 30, x * 200 + 180, y * 30 + 20, page)
            for y, row in enumerate(rows) for x, v in enumerate(row) if v is not None and str(v).strip()]


def _excel_sheets(path: Path) -> list[list[list]]:
    if Path(path).suffix.lower() == ".xls":
        import xlrd
        book = xlrd.open_workbook(path)
        sheets = []
        for sheet in book.sheets():
            rows = []
            for r in range(sheet.nrows):
                row = []
                for c in sheet.row(r):
                    if c.ctype == xlrd.XL_CELL_DATE:
                        row.append(xlrd.xldate_as_datetime(c.value, book.datemode).date().isoformat())
                    else:
                        row.append(c.value)
                rows.append(row)
            if any(v not in ("", None) for r in rows for v in r):
                sheets.append(rows)
        return sheets
    import openpyxl
    book = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        sheets = []
        for sheet in book.worksheets:
            rows = [[v.date().isoformat() if hasattr(v, "date") else v for v in row]
                    for row in sheet.iter_rows(values_only=True)]
            if any(v is not None for r in rows for v in r):
                sheets.append(rows)
        return sheets
    finally:
        book.close()


def _word_rows(path: Path) -> list[list[str]]:
    if Path(path).suffix.lower() == ".doc":
        office = shutil.which("soffice") or shutil.which("libreoffice")
        if not office:
            raise UnsupportedFile("DOC kräver LibreOffice. Spara filen som DOCX eller PDF.")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([office, f"-env:UserInstallation={Path(tmp, 'profil').as_uri()}", "--headless",
                            "--convert-to", "docx", "--outdir", tmp, str(path)],
                           check=True, capture_output=True, timeout=60)
            return _word_rows(Path(tmp) / (Path(path).stem + ".docx"))
    import docx
    from docx.table import Table
    document = docx.Document(str(path))
    rows = []
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                cells = []
                for cell in row.cells:              # sammanfogade celler upprepas
                    if not cells or cell._tc is not cells[-1]._tc:
                        cells.append(cell)
                rows.append([c.text for c in cells])
        else:
            rows += [line.split("\t") for line in block.text.splitlines()]
    return rows


def read_pages(path: Path, pages: list[int], worker=None, edits: dict | None = None,
               force_ocr: bool = False, timeout: float = 60, plain: bool = False) -> tuple[list[Cell], str]:
    """Läs sidorna och returnera textrutor samt metoden: text, cells, ocr eller mixed.

    `plain` läser fotot i färg och ursprunglig storlek. Det är sämre i genomsnitt men ser ibland
    text som går förlorad vid bildbehandlingen, och används därför som andra försök.
    """
    what, cells, methods = kind(path), [], set()
    deadline = time.monotonic() + timeout
    if worker:
        worker.begin()
    for page in pages:
        if what == "word":
            cells += _table_cells(_word_rows(path), 0)
            methods.add("text")
            break
        if what == "excel":
            sheets = _excel_sheets(path)
            if page < len(sheets):
                cells += _table_cells(sheets[page], page)
            methods.add("cells")
            continue
        edit = (edits or {}).get(page, Edits())
        if what == "pdf" and not force_ocr and edit == Edits():
            found = _pdf_text(path, page)
            if sum(ch.isalnum() for c in found for ch in c.text) >= 20:
                cells += found
                methods.add("text")
                continue
        if worker is None:
            continue
        source = page_image(path, page)
        visible = apply_edits(source, edit)
        given = apply_edits(source, edit, resize=False) if plain else ocr_input(visible, edit.auto)
        scale = visible.shape[1] / given.shape[1]           # rutorna anges alltid i den synliga bildens mått
        for quad, text, conf in worker.read(given, deadline):
            cells.append(Cell(text, conf, [[x * scale, y * scale] for x, y in quad], page))
        methods.add("ocr")
    return cells, (methods.pop() if len(methods) == 1 else "mixed" if methods else "manual")
