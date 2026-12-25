"""Utskrift och PDF (5.4). Allt ritas med samma funktioner oavsett skrivare eller fil."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen

from ..core.money import fmt
from .i18n import tr

BOX_W, BOX_H = 118.0, 40.0                      # mm, samma proportioner som stämpeln på underlagen


def pdf_device(path: Path) -> QPdfWriter:
    device = QPdfWriter(str(path))
    device.setResolution(300)
    device.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(12, 12, 12, 12), QPageLayout.Millimeter))
    return device


class Canvas:
    """QPainter i millimeter."""
    def __init__(self, device):
        self.device, self.painter = device, QPainter()
        if not self.painter.begin(device):
            raise OSError("Utskriften kunde inte startas")
        self.mm = device.logicalDpiX() / 25.4
        self.width, self.height = device.width() / self.mm, device.height() / self.mm

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.painter.end()

    def rect(self, x, y, w, h) -> QRectF:
        return QRectF(x * self.mm, y * self.mm, w * self.mm, h * self.mm)

    def text(self, x, y, w, h, text, size=9, align=Qt.AlignLeft, bold=False):
        font = QFont("Sans Serif")
        font.setPixelSize(max(1, int(size * 0.3528 * self.mm)))
        font.setBold(bold)
        self.painter.setFont(font)
        self.painter.drawText(self.rect(x, y, w, h), int(align | Qt.AlignVCenter), str(text))

    def line(self, x0, y0, x1, y1, dotted=False):
        self.painter.setPen(QPen(Qt.black, 0.2 * self.mm, Qt.DotLine if dotted else Qt.SolidLine))
        self.painter.drawLine(int(x0 * self.mm), int(y0 * self.mm), int(x1 * self.mm), int(y1 * self.mm))

    def new_page(self):
        self.device.newPage()


def box_height(journal: list[dict]) -> float:
    rows = max(4, sum(l["side"] == "D" for l in journal), sum(l["side"] == "K" for l in journal))
    return BOX_H * (rows + 2) / 6


def draw_box(c: Canvas, x: float, y: float, journal: list[dict], amounts=True) -> float:
    """Konteringsrutan: debet till vänster, kredit till höger, kronor och ören i var sin kolumn."""
    sides = [[l for l in journal if l["side"] == s] for s in "DK"]
    rows = max(4, *map(len, sides))
    step, half = BOX_H / 6, BOX_W / 2
    height = step * (rows + 2)
    for i in range(rows + 3):
        c.line(x, y + i * step, x + BOX_W, y + i * step, dotted=2 < i < rows + 2)
    for side, title in enumerate((tr("Debet"), tr("Kredit"))):
        left = x + side * half
        c.text(left, y, half, step, title, 9, Qt.AlignHCenter)
        c.text(left, y + step, 14, step, tr("Konto"), 8, Qt.AlignHCenter)
        c.text(left + 14, y + step, half - 14, step, tr("Belopp"), 8, Qt.AlignHCenter)
        c.line(left, y, left, y + height)
        c.line(left + 14, y + step, left + 14, y + height)
        c.line(left + half - 9, y + 2 * step, left + half - 9, y + height)
        for i, line in enumerate(sides[side]):
            top = y + (i + 2) * step
            c.text(left, top, 14, step, line.get("account") or "", 9, Qt.AlignHCenter)
            if amounts and line.get("amount") is not None:
                whole, frac = fmt(line["amount"]).split(",")
                c.text(left + 14, top, half - 25, step, whole, 9, Qt.AlignRight)
                c.text(left + half - 8, top, 7, step, frac, 9, Qt.AlignHCenter)
    c.line(x + BOX_W, y, x + BOX_W, y + height)
    return height


def print_blank(device, journal: list[dict], title: str, copies: int = 12) -> None:
    """Tomma rutor med förtryckta konton, två i bredd går inte på A4 så de staplas."""
    with Canvas(device) as c:
        y = 0.0
        for i in range(copies):
            need = box_height(journal) + 10
            if y + need > c.height:
                c.new_page()
                y = 0.0
            c.text(0, y, BOX_W, 5, title, 7)
            y += 5 + draw_box(c, 0, y + 5, journal, amounts=False) + 5


def print_boxes(device, documents: list) -> None:
    """Ifyllda rutor att klippa ut och fästa på fysiska underlag."""
    with Canvas(device) as c:
        y = 0.0
        for doc in documents:
            if y and y + box_height(doc.journal) + 10 > c.height:
                c.new_page()
                y = 0.0
            c.text(0, y, BOX_W, 5, _title(doc), 8, bold=True)
            y += 5 + draw_box(c, 0, y + 5, doc.journal) + 5


def print_with_copy(device, doc, images: list[QImage]) -> None:
    """Kopia av underlaget med konteringsrutan under. Originalfilen läses men ändras inte."""
    with Canvas(device) as c:
        reserve = box_height(doc.journal) + 10
        for i, image in enumerate(images or [None]):
            if i:
                c.new_page()
            last = i == max(0, len(images) - 1)
            space = c.height - (reserve if last else 0)
            if image is not None and not image.isNull():
                size = image.size().scaled(int(c.width * c.mm), int(space * c.mm), Qt.KeepAspectRatio)
                c.painter.drawImage(QRectF((c.width * c.mm - size.width()) / 2, 0, size.width(), size.height()), image)
            if last:
                c.text(0, space, c.width, 6, _title(doc), 8, bold=True)
                draw_box(c, 0, space + 7, doc.journal)


def _title(doc) -> str:
    get = lambda k: (doc.fields.get(k) or {}).get("value") or ""
    return "  ·  ".join(str(p) for p in (doc.voucher and f"{tr('Verifikation')} {doc.voucher}", get("doc_date"), get("supplier"), get("doc_no")) if p)
