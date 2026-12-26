"""Bildvisare och konteringsruta."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QCompleter, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core.money import fmt, parse_amount
from ..core.rules import fill_remaining
from .i18n import tr

COLORS = {"high": "#2e8b57", "unsure": "#c98a00", "bad": "#c0392b"}


def to_qimage(img) -> QImage:
    height, width = img.shape[:2]
    return QImage(img.tobytes(), width, height, 3 * width, QImage.Format_BGR888).copy()


class ImageView(QGraphicsView):
    """Zoom med mushjulet, panorera genom att dra. Kan markera ett område eller fyra hörn."""
    region = Signal(list)
    corners = Signal(list)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(QColor("#e9ecee"))
        self.setMinimumWidth(320)
        self.item, self.mode, self._start, self._marks, self._points, self._fit = None, "", None, [], [], True

    def show_image(self, image: QImage | None, message="") -> None:
        self.scene().clear()
        self.item, self._marks, self._points = None, [], []
        if image is None or image.isNull():
            self.scene().addText(message)
            self.setSceneRect(self.scene().itemsBoundingRect())
            self.resetTransform()
            return
        self.item = QGraphicsPixmapItem(QPixmap.fromImage(image))
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setSceneRect(self.item.boundingRect())
        self.fit()

    def fit(self):
        self._fit = True
        if self.item:
            self.fitInView(self.item, Qt.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit:
            self.fit()

    def mark(self, boxes: list[tuple[list, str]]) -> None:
        for old in self._marks:
            self.scene().removeItem(old)
        self._marks = []
        if not self.item:
            return
        for (x0, y0, x1, y1), level in boxes:
            color = QColor(COLORS.get(level, "#3b7ea1"))
            pen = QPen(color, 2)
            pen.setCosmetic(True)
            fill = QColor(color)
            fill.setAlpha(45)
            self._marks.append(self.scene().addRect(QRectF(x0 - 3, y0 - 3, x1 - x0 + 6, y1 - y0 + 6), pen, fill))

    def focus_box(self, box) -> None:
        if self.item and box and not self._fit:
            self.centerOn((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)

    def set_mode(self, mode: str) -> None:
        self.mode, self._points = mode, []
        self.setDragMode(QGraphicsView.ScrollHandDrag if not mode else QGraphicsView.RubberBandDrag if mode == "region" else QGraphicsView.NoDrag)
        self.viewport().setCursor(Qt.CrossCursor if mode else Qt.ArrowCursor)

    def wheelEvent(self, event):
        self._fit = False
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        if 0.05 < self.transform().m11() * factor < 20:
            self.scale(factor, factor)

    def _share(self, point: QPointF) -> list[float]:
        rect = self.item.boundingRect()
        return [min(1.0, max(0.0, point.x() / rect.width())), min(1.0, max(0.0, point.y() / rect.height()))]

    def mousePressEvent(self, event):
        if self.item and self.mode:
            point = self.mapToScene(event.position().toPoint())
            if self.mode == "region":
                self._start = point
            elif self.mode == "corners":
                self._points.append(point)
                pen = QPen(QColor("#3b7ea1"), 2)
                pen.setCosmetic(True)
                self._marks.append(self.scene().addPolygon(QPolygonF(self._points), pen))
                if len(self._points) == 4:
                    points = [self._share(p) for p in self._points]
                    self.set_mode("")
                    self.corners.emit(points)
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self.mode == "region" and self._start is not None and self.item:
            a, b = self._share(self._start), self._share(self.mapToScene(event.position().toPoint()))
            self._start = None
            box = [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
            self.set_mode("")
            if box[2] - box[0] > 0.02 and box[3] - box[1] > 0.02:
                self.region.emit(box)


class AccountDelegate(QStyledItemDelegate):
    def __init__(self, parent, accounts):
        super().__init__(parent)
        self.accounts = accounts                    # funktion som ger aktuell kontoplan

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        completer = QCompleter([f"{a['number']} {a['name']}" for a in self.accounts() if a["active"]], editor)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.popup().setMinimumWidth(280)
        editor.setCompleter(completer)
        return editor

    def setModelData(self, editor, model, index):
        digits = editor.text().strip()[:4]
        model.setData(index, digits if digits.isdigit() and len(digits) == 4 else "")


class JournalEditor(QWidget):
    """Debet till vänster och kredit till höger, som på pappersunderlagen (5.3)."""
    changed = Signal()

    def __init__(self, accounts):
        super().__init__()
        self.accounts, self._loading = accounts, False
        self.table = QTableWidget(4, 4)
        self.table.setHorizontalHeaderLabels([f"{tr('Debet')}\n{tr('Konto')}", f"\n{tr('Belopp')}", f"{tr('Kredit')}\n{tr('Konto')}", f"\n{tr('Belopp')}"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(27)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.AllEditTriggers)
        head = self.table.horizontalHeader()
        for col in range(4):
            head.setSectionResizeMode(col, QHeaderView.Stretch if col % 2 else QHeaderView.Interactive)
            if col % 2 == 0:
                self.table.setColumnWidth(col, 70)
                self.table.setItemDelegateForColumn(col, AccountDelegate(self.table, accounts))
        self.table.setFixedHeight(4 * 27 + 50)
        self.table.cellChanged.connect(self._edited)
        self.sums = QLabel()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        row.addWidget(self.sums)
        layout.addLayout(row)

    def load(self, journal: list[dict]) -> None:
        self._loading = True
        sides = [[l for l in journal if l["side"] == s] for s in "DK"]
        self.table.setRowCount(max(4, *(len(s) + 1 for s in sides)))
        names = {a["number"]: a["name"] for a in self.accounts()}
        for col, lines in ((0, sides[0]), (2, sides[1])):
            for row in range(self.table.rowCount()):
                line = lines[row] if row < len(lines) else {}
                account = QTableWidgetItem(str(line.get("account") or ""))
                account.setToolTip(names.get(line.get("account"), ""))
                account.setData(Qt.UserRole, line.get("role"))
                amount = QTableWidgetItem(fmt(line.get("amount")))
                amount.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, col, account)
                self.table.setItem(row, col + 1, amount)
        self._loading = False
        self._show_sums()

    def journal(self) -> list[dict]:
        out = []
        for side, col in (("D", 0), ("K", 2)):
            for row in range(self.table.rowCount()):
                account, amount = self.table.item(row, col), self.table.item(row, col + 1)
                number = account.text().strip() if account else ""
                value = parse_amount(amount.text()) if amount else None
                if number or value is not None:
                    line = {"side": side, "account": int(number) if number.isdigit() else None, "amount": value}
                    if account and account.data(Qt.UserRole):
                        line["role"] = account.data(Qt.UserRole)
                    out.append(line)
        return out

    def _edited(self, row, col):
        if self._loading:
            return
        if col % 2:                                  # ett handskrivet belopp följer inte längre en roll
            self.table.blockSignals(True)
            self.table.item(row, col - 1).setData(Qt.UserRole, None)
            self.table.blockSignals(False)
        lines = self.journal()
        self.load(fill_remaining(lines) if col % 2 else lines)
        self.changed.emit()

    def _show_sums(self):
        lines = [l for l in self.journal() if l["amount"]]
        debit = sum(l["amount"] for l in lines if l["side"] == "D")
        credit = sum(l["amount"] for l in lines if l["side"] == "K")
        color = COLORS["high"] if debit == credit and debit else COLORS["bad"]
        self.sums.setText(f"{tr('Debet')} <b>{fmt(debit)}</b> &nbsp; {tr('Kredit')} <b>{fmt(credit)}</b> &nbsp; "
                          f"<span style='color:{color}'>{tr('Differens')} <b>{fmt(debit - credit)}</b></span>")
