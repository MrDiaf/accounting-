"""Huvudfönstret: dokumentlista, original och granskning sida vid sida."""
from __future__ import annotations

import sys
import tempfile
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QGuiApplication, QImage, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QSlider, QSplitter, QToolButton, QVBoxLayout, QWidget)

from .. import __version__, diagnostics
from ..config import RESOURCES
from ..core import backup, reader
from ..core.extract import dates
from ..core.imaging import Edits, apply_edits
from ..core.money import fmt, parse_amount
from ..core.service import SALES_TYPES, CannotApprove, Duplicate, Service, read_document
from ..core.validate import level, value
from ..export import mall_a, mall_b
from ..logs import LOG
from ..ocr.worker import OcrCancelled, OcrTimeout, OcrWorker
from . import labels, printing
from .dialogs import (BackupDialog, HistoryDialog, PagesDialog, RegisterDialog, RulesDialog, SettingsDialog, ask, combo, run_backup, show, warn)
from .i18n import set_language, tr
from .widgets import COLORS, ImageView, JournalEditor, to_qimage

STYLE = """
QMainWindow, QDialog { background: #f6f7f8; }
QWidget { font-size: 10.5pt; color: #1d2b33; }
QToolBar { background: #ffffff; border-bottom: 1px solid #d8dde1; padding: 4px; spacing: 4px; }
QPushButton, QToolButton { background: #ffffff; border: 1px solid #c4ccd2; border-radius: 4px; padding: 6px 12px; }
QPushButton:hover, QToolButton:hover { background: #edf3f5; }
QPushButton:disabled { color: #9aa5ac; background: #f1f3f4; }
QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus { border: 2px solid #1f6f86; }
QPushButton#primary { background: #1f6f86; color: #ffffff; border-color: #1f6f86; font-weight: 600; }
QPushButton#primary:hover { background: #185a6d; }
QPushButton#primary:disabled { background: #a9c3cb; border-color: #a9c3cb; color: #ffffff; }
QLineEdit, QComboBox, QPlainTextEdit, QListWidget, QTableWidget { background: #ffffff; border: 1px solid #c4ccd2; border-radius: 3px; padding: 3px; selection-background-color: #cfe4ea; selection-color: #1d2b33; }
QComboBox::drop-down { border: 0; width: 22px; }
QComboBox::down-arrow { image: url(ARROW); width: 10px; height: 10px; }
QToolButton::menu-indicator { subcontrol-position: right center; right: 5px; }
QToolButton[popupMode="2"] { padding-right: 22px; }
QTableWidget QLineEdit { padding: 0 2px; border-radius: 0; }
QHeaderView::section { background: #eef1f3; border: 0; border-bottom: 1px solid #d8dde1; padding: 4px; }
QScrollArea { border: 0; background: #f6f7f8; }
QLabel#dev { background: #b3261e; color: #ffffff; font-weight: 700; padding: 5px; }
"""
STYLE = STYLE.replace("ARROW", (RESOURCES / "arrow.png").as_posix())
MONEY_FIELDS = {"total", "net", "vat", "discount", "returns"}
VISIBLE = {
    "receipt": ("supplier", "orgno", "doc_date", "doc_no", "total", "net", "vat", "discount", "payment_method", "currency"),
    "invoice": ("supplier", "orgno", "doc_date", "due_date", "doc_no", "ocr_ref", "total", "net", "vat", "discount", "payment_method", "currency"),
    "sales_invoice": ("supplier", "doc_date", "due_date", "doc_no", "total", "net", "vat", "discount", "sales_type", "currency"),
    "z_report": ("doc_date", "doc_no", "total", "net", "vat", "transactions", "discount", "returns"),
}


class ReadJob(QThread):
    """Läser ett enda underlag. Databasen används bara i huvudtråden."""
    finished_ok = Signal(int, object)
    failed = Signal(int, str)

    def __init__(self, ident, args, options, worker):
        super().__init__()
        self.ident, self.args, self.options, self.worker = ident, args, options, worker

    def run(self):
        try:
            result = read_document(*self.args, self.worker, **self.options)
        except OcrCancelled:
            self.failed.emit(self.ident, "cancelled")
        except OcrTimeout:
            self.failed.emit(self.ident, "timeout")
        except Exception:
            LOG.exception("Avläsningen av underlag %s misslyckades", self.ident)
            self.failed.emit(self.ident, "failed")
        else:
            self.finished_ok.emit(self.ident, result)


class ReviewPanel(QWidget):
    """Fält, kontroller och kontering för det valda underlaget."""
    changed = Signal()
    focus = Signal(str)

    def __init__(self, service: Service):
        super().__init__()
        self.service, self.doc, self._loading, self.error = service, None, False, ""
        self.setMinimumWidth(410)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body, self.posting = QWidget(), QWidget()
        scroll.setWidget(self.body)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.posting)                       # konteringen syns alltid, utan att rulla
        self.layout_ = QVBoxLayout(self.body)
        self.head = QLabel()
        self.head.setWordWrap(True)
        self.layout_.addWidget(self.head)
        self.kind, self.category = combo(labels.DOC_TYPES), combo(labels.CATEGORIES)
        self.kind.activated.connect(lambda: self.apply(doc_type=self.kind.currentData()))
        self.category.activated.connect(self._category)
        self.form = QGridLayout()
        self.form.setVerticalSpacing(4)
        self.form.setColumnStretch(1, 1)
        self.layout_.addLayout(self.form)
        self.form.addWidget(QLabel(tr("Dokumenttyp")), 0, 0), self.form.addWidget(self.kind, 0, 1, 1, 2)
        self.form.addWidget(QLabel(tr("Flik i Excel")), 1, 0), self.form.addWidget(self.category, 1, 1, 1, 2)
        self.inputs, self.flags, self.names = {}, {}, {}
        for row, key in enumerate((k for k in labels.FIELDS if any(k in v for v in VISIBLE.values())), 2):
            if key == "payment_method":
                edit = combo(labels.PAYMENTS, None, "–")
                edit.activated.connect(lambda _=0, k=key: self._edited(k))
            elif key == "sales_type":
                edit = combo(SALES_TYPES, None, "–")
                edit.activated.connect(lambda _=0, k=key: self._edited(k))
            else:
                edit = QLineEdit()
                edit.editingFinished.connect(lambda k=key: self._edited(k))
                if key in MONEY_FIELDS:
                    edit.setAlignment(Qt.AlignRight)
                if key.endswith("date"):
                    edit.setPlaceholderText("ÅÅÅÅ-MM-DD")
                edit.focusInEvent = self._focus(edit, key)
            name, flag = QLabel(tr(labels.FIELDS[key])), QLabel()
            name.setBuddy(edit)
            flag.setFixedWidth(18)
            self.inputs[key], self.flags[key], self.names[key] = edit, flag, name
            self.form.addWidget(name, row, 0), self.form.addWidget(edit, row, 1), self.form.addWidget(flag, row, 2)
        self.rates = {}
        self.rate_box = QFrame()
        grid = QGridLayout(self.rate_box)
        grid.setContentsMargins(0, 4, 0, 4)
        for col, text in enumerate((tr("Momssats"), tr("Netto"), tr("Moms"))):
            grid.addWidget(QLabel(text), 0, col)
        for row, rate in enumerate((25, 12, 6), 1):
            grid.addWidget(QLabel(f"{rate} %"), row, 0)
            pair = (QLineEdit(), QLineEdit())
            for col, edit in enumerate(pair, 1):
                edit.setAlignment(Qt.AlignRight)
                edit.editingFinished.connect(self._rates_edited)
                grid.addWidget(edit, row, col)
            self.rates[rate] = pair
        self.layout_.addWidget(self.rate_box)
        self.groups = QLabel()
        self.layout_.addWidget(self.groups)
        self.layout_.addStretch()
        self.layout_ = QVBoxLayout(self.posting)
        self.layout_.setContentsMargins(8, 4, 8, 0)
        self.issues = QLabel()
        self.issues.setWordWrap(True)
        self.layout_.addWidget(self.issues)
        title = QHBoxLayout()
        title.addWidget(QLabel(f"<b>{tr('Kontering')}</b>"))
        title.addStretch()
        self.choose = QPushButton(tr("Välj regel …"))
        self.choose.clicked.connect(self._choose_rule)
        title.addWidget(self.choose)
        self.layout_.addLayout(title)
        self.why = QLabel()
        self.why.setWordWrap(True)
        self.layout_.addWidget(self.why)
        self.journal = JournalEditor(service.accounts)
        self.journal.changed.connect(self._journal)
        self.layout_.addWidget(self.journal)
        self.setEnabled(False)

    def _focus(self, edit, key):
        def handler(event):
            QLineEdit.focusInEvent(edit, event)
            self.focus.emit(key)
        return handler

    def load(self, doc) -> None:
        self.doc, self._loading = doc, True
        self.setEnabled(doc is not None and doc.status not in ("waiting", "rejected"))
        self.body.setVisible(doc is not None), self.posting.setVisible(doc is not None)
        if doc is None:
            self._loading = False
            return
        voucher = f" · {tr('Verifikation')} {doc.voucher}" if doc.voucher else ""
        seconds = f" · {doc.seconds:.0f} s" if doc.seconds else ""
        self.head.setText(f"<b>{tr(labels.STATUS[doc.status])}</b>{voucher}<br>{tr(labels.METHODS.get(doc.method, doc.method))}{seconds}")
        self.kind.setCurrentIndex(self.kind.findData(doc.doc_type))
        self.category.setCurrentIndex(max(0, self.category.findData(doc.category)))
        issues = doc.issues
        for key, edit in self.inputs.items():
            visible = key in VISIBLE[doc.doc_type]
            for w in (edit, self.flags[key], self.names[key]):
                w.setVisible(visible)
            v = value(doc.fields, key)
            if isinstance(edit, QComboBox):
                edit.setCurrentIndex(max(0, edit.findData(v)))
            else:
                edit.setText(fmt(v) if key in MONEY_FIELDS else "" if v is None else str(v))
                edit.setCursorPosition(0)
            state = level(key, doc.fields.get(key), issues, doc.doc_type)
            # Form och text utöver färgen, så att markeringen fungerar även utan färgseende.
            symbol, tip = {"high": ("✓", tr("Hög säkerhet")), "unsure": ("?", tr("Osäker avläsning")),
                           "bad": ("!", tr("Mycket osäker eller saknas"))}.get(state, ("", ""))
            color = COLORS.get(state, "#c4ccd2")
            self.flags[key].setText(f"<b style='color:{color}'>{symbol}</b>")
            self.flags[key].setToolTip(tip)
            edit.setToolTip(tip)
            edit.setAccessibleDescription(tip)
            edit.setStyleSheet(f"border: 1px solid {color}; border-left: 5px solid {color};" if state else "")
        if doc.doc_type == "sales_invoice":
            self.names["supplier"].setText(tr("Kund"))
        else:
            self.names["supplier"].setText(tr("Företag"))
        rows = {r["rate"]: r for r in value(doc.fields, "vat_rates") or []}
        for rate, (net, vat) in self.rates.items():
            net.setText(fmt(rows.get(rate, {}).get("net"))), vat.setText(fmt(rows.get(rate, {}).get("vat")))
        groups = value(doc.fields, "groups")
        self.groups.setVisible(bool(groups) and doc.doc_type == "z_report")
        self.groups.setText(f"<b>{tr('Varugrupper')}</b><br>" + show("groups", groups).replace("\n", "<br>") if groups else "")
        lines = [f"• {tr(labels.ISSUES[i['code']])}" + (" " + ", ".join(tr(labels.FIELDS[f]) for f in i["fields"]) if i["code"] == "missing" else "")
                 for i in issues]
        if self.error:
            lines.insert(0, f"• {self.error}")
        self.issues.setText("<br>".join(lines))
        self.issues.setVisible(bool(lines))
        self.issues.setStyleSheet("background:#fdf1ef; border:1px solid #e2b4ae; border-radius:4px; padding:8px; color:#7c1f16;")
        info = doc.rule_info or {}
        matched = info.get("matched", [])
        used = next((m["name"] for m in matched if m["id"] == info.get("rule_id")), "")
        why = tr(labels.SOURCES.get(info.get("source"), "")) if info.get("source") else ""
        if used:
            why = f"{why}: {used} ({tr(labels.REASONS.get(info.get('reason'), ''))})"
        if len(matched) > 1:
            why += f"<br>{tr('Regler som matchade')}: " + ", ".join(m["name"] for m in matched)
        self.why.setText(why)
        self.why.setVisible(bool(why))
        self.choose.setVisible(len(matched) > 1)
        self.journal.load(doc.journal)
        self._loading = False

    def _read(self, key):
        edit = self.inputs[key]
        if isinstance(edit, QComboBox):
            return edit.currentData()
        text = edit.text().strip()
        if not text:
            return None
        if key in MONEY_FIELDS:
            result = parse_amount(text)
        elif key.endswith("date"):
            result = next(iter(dates(text, compact=True)), None)
        elif key == "transactions":
            result = int(text) if text.isdigit() else None
        elif key == "currency":
            result = text.upper()[:3]
        else:
            return text
        if result is None:
            raise ValueError(key)
        return result

    def _edited(self, key):
        if self._loading or self.doc is None:
            return
        try:
            new = self._read(key)
        except ValueError:
            self.error = tr("Värdet i fältet {f} kunde inte tolkas och sparades inte.", f=tr(labels.FIELDS[key]))
            self.load(self.doc)
            return
        if new != value(self.doc.fields, key):
            self.apply({key: new})

    def _rates_edited(self):
        if self._loading or self.doc is None:
            return
        rows = []
        for rate, (net, vat) in self.rates.items():
            n, v = parse_amount(net.text()), parse_amount(vat.text())
            if v is not None or n is not None:
                rows.append({"rate": rate, "net": n, "vat": v})
        if rows != (value(self.doc.fields, "vat_rates") or []):
            values = {"vat_rates": rows}
            if rows and all(r["vat"] is not None for r in rows):
                values["vat"] = sum(r["vat"] for r in rows)
            self.apply(values)

    def _category(self):
        if self.doc:
            self._guard(lambda: self.service.save(self.doc.id, category=self.category.currentData()))

    def _journal(self):
        if self.doc and not self._loading:
            self._guard(lambda: self.service.save(self.doc.id, journal=self.journal.journal()))

    def _choose_rule(self):
        names = [f"{m['name']} ({len(m['conditions'])})" for m in self.doc.rule_info["matched"]]
        name, ok = QInputDialog.getItem(self, tr("Välj regel"), tr("Regel (antal uppfyllda villkor)"), names, 0, False)
        if ok:
            chosen = self.doc.rule_info["matched"][names.index(name)]["id"]
            self._guard(lambda: self.service.edit(self.doc.id, chosen=chosen))

    def apply(self, values=None, doc_type=None):
        if self.doc:
            self._guard(lambda: self.service.edit(self.doc.id, values, doc_type))

    def _guard(self, action):
        self.error = ""
        try:
            action()
        except CannotApprove as stop:
            self.error = " ".join(tr(labels.ISSUES[i["code"]]) for i in stop.issues)
        self.load(self.service.get(self.doc.id))
        self.changed.emit()


class MainWindow(QMainWindow):
    def __init__(self, config, service: Service | None = None, worker: OcrWorker | None = None):
        super().__init__()
        self.config, self.service = config, service or Service(config)
        self.worker = worker or OcrWorker(str(config.path("models")), config["ocr_thai"])
        self.job, self.current, self.page, self.pending_restore = None, None, 0, None
        self.images: dict[int, QImage] = {}
        self.setWindowTitle(f"Accountant App {__version__}" + (f" – {tr('UTVECKLING')}" if config.is_dev else ""))
        self.setAcceptDrops(True)
        self.resize(1360, 820)
        self._build()
        self.refresh()
        self.worker.start()                                 # modellen laddas direkt vid start (3.4)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._scheduled_backup)
        self.timer.start(15 * 60 * 1000)

    # --- uppbyggnad ----------------------------------------------------------------------------

    def _action(self, text, handler, shortcut=None):
        action = QAction(text, self)
        action.triggered.connect(lambda _=False: handler())
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setToolTip(f"{text} ({QKeySequence(shortcut).toString(QKeySequence.NativeText)})")
        self.addAction(action)
        return action

    def _menu(self, bar, text, actions):
        button = QToolButton()
        button.setText(text)
        button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(button)
        for a in actions:
            menu.addAction(a) if a else menu.addSeparator()
        button.setMenu(menu)
        bar.addWidget(button)

    def _build(self):
        bar = self.addToolBar("")
        bar.setMovable(False)
        bar.addAction(self._action(tr("Öppna fil"), self.open_files, "Ctrl+O"))
        bar.addAction(self._action(tr("Klistra in bild"), self.paste, "Ctrl+V"))
        self._menu(bar, tr("Registrera manuellt"), [self._action(tr(text), lambda k=kind: self.manual(k)) for kind, text in labels.DOC_TYPES.items()])
        bar.addSeparator()
        bar.addAction(self._action(tr("Exportera till Excel"), self.export, "Ctrl+E"))
        self._menu(bar, tr("Skriv ut"), [
            self._action(tr("Underlag med kontering"), lambda: self.output("copy")), self._action(tr("Bara konteringsrutan"), lambda: self.output("box")),
            self._action(tr("Alla godkända konteringsrutor"), lambda: self.output("all")), self._action(tr("Tomma konteringsrutor"), lambda: self.output("blank"))])
        bar.addSeparator()
        bar.addAction(self._action(tr("Regler"), lambda: self._dialog(RulesDialog(self, self.service))))
        bar.addAction(self._action(tr("Register"), lambda: self._dialog(RegisterDialog(self, self.service))))
        bar.addAction(self._action(tr("Säkerhetskopior"), self.backups))
        self._menu(bar, tr("Mer"), [self._action(tr("Inställningar"), self.settings), self._action(tr("Diagnostik"), self.diagnostics),
                                    self._action(tr("Öppna datamappen"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.config.base))))])

        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        if self.config.is_dev:
            banner = QLabel(tr("UTVECKLINGSMILJÖ – testdata, inte riktig bokföring"))
            banner.setObjectName("dev")
            banner.setAlignment(Qt.AlignCenter)
            outer.addWidget(banner)
        split = QSplitter()
        outer.addWidget(split, 1)
        self.setCentralWidget(central)

        left = QWidget()
        col = QVBoxLayout(left)
        self.filter = QComboBox()
        for text, states in ((tr("Att göra"), ("waiting", "review", "ready", "error")), (tr("Godkända"), ("approved",)), (tr("Avvisade"), ("rejected",)), (tr("Alla"), ())):
            self.filter.addItem(text, states)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.currentItemChanged.connect(self._selected)
        self.group = QPushButton()
        self.group.clicked.connect(self.approve_ready)
        for w in (self.filter, self.list, self.group):
            col.addWidget(w)
        split.addWidget(left)

        middle = QWidget()
        col = QVBoxLayout(middle)
        tools = QHBoxLayout()
        self.view = ImageView()
        self.view.region.connect(lambda box: self.edit_image(crop=box, corners=None))
        self.view.corners.connect(lambda points: self.edit_image(corners=points, crop=None))
        self.prev_page, self.next_page, self.page_label = QPushButton("‹"), QPushButton("›"), QLabel()
        self.prev_page.setAccessibleName(tr("Föregående sida")), self.next_page.setAccessibleName(tr("Nästa sida"))
        self.prev_page.clicked.connect(lambda: self.turn(-1)), self.next_page.clicked.connect(lambda: self.turn(1))
        self.image_tools = []
        for text, tip, handler in (
                ("⟲", tr("Rotera åt vänster"), lambda: self.rotate(-90)), ("⟳", tr("Rotera åt höger"), lambda: self.rotate(90)),
                (tr("Beskär"), tr("Dra en ruta runt det område som ska läsas"), lambda: self.view.set_mode("region")),
                (tr("Räta upp"), tr("Klicka på papprets fyra hörn"), lambda: self.view.set_mode("corners")),
                (tr("Nollställ"), tr("Ta bort alla bildjusteringar"), self.reset_image)):
            button = QPushButton(text)
            button.setToolTip(tip), button.setAccessibleName(tip)
            button.clicked.connect(lambda _=False, h=handler: h())
            self.image_tools.append(button)
            tools.addWidget(button)
        for w in (self.prev_page, self.page_label, self.next_page):
            tools.addWidget(w)
        tools.addStretch()
        self.read_again = QPushButton(tr("Läs igen"))
        self.read_again.clicked.connect(lambda: self.start_read(self.current, force=True))
        tools.addWidget(self.read_again)
        col.addLayout(tools)
        sliders = QHBoxLayout()
        self.sliders = {}
        for key, text in (("brightness", tr("Ljusstyrka")), ("contrast", tr("Kontrast"))):
            slider = QSlider(Qt.Horizontal)
            slider.setRange(-80, 80)
            slider.setAccessibleName(text)
            slider.sliderReleased.connect(lambda k=key: self.edit_image(**{k: self.sliders[k].value()}))
            self.sliders[key] = slider
            sliders.addWidget(QLabel(text)), sliders.addWidget(slider)
        col.addLayout(sliders)
        col.addWidget(self.view, 1)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.hide()
        col.addWidget(self.text, 1)
        busy = QHBoxLayout()
        self.progress, self.cancel = QProgressBar(), QPushButton(tr("Avbryt avläsningen"))
        self.progress.setRange(0, 0)
        self.progress.setFormat(tr("Läser underlaget …"))
        self.cancel.clicked.connect(self.worker.cancel)
        busy.addWidget(self.progress, 1), busy.addWidget(self.cancel)
        self.busy = QWidget()
        self.busy.setLayout(busy)
        self.busy.hide()
        col.addWidget(self.busy)
        split.addWidget(middle)

        right = QWidget()
        col = QVBoxLayout(right)
        self.review = ReviewPanel(self.service)
        self.review.changed.connect(self._review_changed)
        self.review.focus.connect(self._focus_field)
        col.addWidget(self.review, 1)
        row = QHBoxLayout()
        self.history = QPushButton(tr("Historik"))
        self.history.clicked.connect(self.show_history)
        self.reject = QPushButton(tr("Avvisa"))
        self.reject.clicked.connect(self.reject_current)
        self.approve = QPushButton(tr("Godkänn"))
        self.approve.setObjectName("primary")
        self.approve.setShortcut(QKeySequence("Ctrl+Return"))
        self.approve.setToolTip("Ctrl+Enter")
        self.approve.clicked.connect(self.approve_current)
        for w in (self.history, self.reject, self.approve):
            row.addWidget(w)
        col.addLayout(row)
        split.addWidget(right)
        split.setSizes([250, 640, 470])
        split.setStretchFactor(1, 1)

    # --- listan ----------------------------------------------------------------------------------

    def refresh(self, *_):
        self.list.blockSignals(True)
        self.list.clear()
        for d in self.service.list(*self.filter.currentData()):
            name = d["supplier"] or (tr("Dagskassa") if d["doc_type"] == "z_report" and d["status"] != "waiting" else d["file"] or tr("Manuell registrering"))
            second = "  ".join(x for x in (d["date"], fmt(d["total"])) if x)
            text = "\n".join(x for x in (name, second, tr(labels.STATUS[d["status"]]) + (f" · {d['voucher']}" if d["voucher"] else "")) if x)
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, d["id"])
            self.list.addItem(item)
            if d["id"] == self.current:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        ready = len(self.service.list("ready"))
        self.group.setText(tr("Godkänn alla säkra ({n})", n=ready))
        self.group.setVisible(ready > 0)
        if self.current is None and self.list.count() and not self.job:
            self.show_document(self.list.item(0).data(Qt.UserRole))
        self._buttons()

    def _selected(self, item, _old=None):
        if item is not None:
            self.show_document(item.data(Qt.UserRole))

    def show_document(self, ident: int | None):
        self.current, self.page, self.images = ident, 0, {}
        doc = self.service.get(ident) if ident else None
        self.review.error = ""
        self.review.load(doc)
        self._show_page()
        self._buttons()
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == ident and self.list.currentRow() != i:
                self.list.blockSignals(True)
                self.list.setCurrentRow(i)
                self.list.blockSignals(False)

    def _buttons(self):
        doc, busy = self.review.doc, self.job is not None
        status = doc.status if doc else ""
        file = bool(doc and doc.file_id)
        self.approve.setEnabled(status in ("review", "ready") and not busy)
        self.reject.setEnabled(status in ("review", "ready", "waiting", "rejected") and not busy)
        self.reject.setText(tr("Öppna igen") if status == "rejected" else tr("Avvisa"))
        self.history.setEnabled(bool(doc))
        self.read_again.setEnabled(file and not busy and status != "rejected")
        for w in (*self.image_tools, *self.sliders.values()):
            w.setEnabled(file and not busy and self.view.item is not None)

    # --- bilden ------------------------------------------------------------------------------------

    def _edits(self, page: int) -> Edits:
        return Edits(**self.review.doc.edits.get(str(page), {})) if self.review.doc else Edits()

    def _render(self, doc, page: int) -> QImage | None:
        if page not in self.images:
            path = Path(self.service.file(doc.file_id)["path"])
            img = reader.page_image(path, page)
            if img is not None:
                edits = Edits(**doc.edits.get(str(page), {}))
                # Direktläst PDF har koordinater från originalsidan utan beskärning.
                img = img if doc.method == "text" and edits == Edits() else apply_edits(img, edits)
            self.images[page] = to_qimage(img) if img is not None else None
        return self.images[page]

    def _show_page(self):
        doc = self.review.doc
        pages = doc.pages if doc else []
        self.page_label.setText(f"{self.page + 1} / {len(pages)}" if len(pages) > 1 else "")
        for w, on in ((self.prev_page, self.page > 0), (self.next_page, self.page < len(pages) - 1)):
            w.setVisible(len(pages) > 1), w.setEnabled(on)
        self.text.hide(), self.view.show()
        if not doc:
            return self.view.show_image(None, tr("Öppna en fil, dra hit den eller klistra in en bild."))
        if not doc.file_id:
            return self.view.show_image(None, tr("Manuell registrering utan digitalt underlag."))
        number = pages[self.page]
        try:
            image = self._render(doc, number)
        except Exception:
            LOG.exception("Underlag %s kunde inte visas", doc.id)
            return self.view.show_image(None, tr("Originalet kunde inte visas."))
        if image is None:
            self.view.hide(), self.text.show()
            self.view.item = None
            return self.text.setPlainText(doc.text)
        self.view.show_image(image)
        for key, slider in self.sliders.items():
            slider.setValue(getattr(self._edits(number), key))
        self._marks()

    def _marks(self):
        doc = self.review.doc
        if doc and doc.file_id and self.view.item:
            issues, boxes = doc.issues, []
            for key, item in doc.fields.items():
                if key != "_seen" and item.get("box") and item["box"][0] == doc.pages[self.page]:
                    boxes.append((item["box"][1:], level(key, item, issues, doc.doc_type)))
            self.view.mark(boxes)

    def _focus_field(self, key):
        item = (self.review.doc.fields.get(key) or {}) if self.review.doc else {}
        if item.get("box") and item["box"][0] == self.review.doc.pages[self.page]:
            self.view.focus_box(item["box"][1:])

    def turn(self, step):
        self.page += step
        self._show_page()

    def rotate(self, angle):
        self.edit_image(rotate=(self._edits(self.review.doc.pages[self.page]).rotate + angle) % 360, crop=None, corners=None)

    def reset_image(self):
        self._store_edits(Edits())

    def edit_image(self, **changes):
        """Justera arbetskopian. Avläsningen körs om när hon väljer Läs igen."""
        doc = self.review.doc
        edits = self._edits(doc.pages[self.page]).to_dict()
        if changes.get("crop") and edits["crop"]:           # beskärning av en redan beskuren bild
            x0, y0, x1, y1 = edits["crop"]
            a, b, c, d = changes["crop"]
            changes["crop"] = [x0 + a * (x1 - x0), y0 + b * (y1 - y0), x0 + c * (x1 - x0), y0 + d * (y1 - y0)]
        elif changes.get("crop") and edits["corners"]:
            return warn(self, tr("Nollställ bilden innan du beskär en upprätad bild."))
        if changes.get("corners") and (edits["crop"] or edits["corners"]):
            return warn(self, tr("Nollställ bilden innan du rätar upp den."))
        self._store_edits(Edits(**{**edits, **changes}))

    def _store_edits(self, edits: Edits):
        import json
        doc, number = self.review.doc, self.review.doc.pages[self.page]
        doc.edits[str(number)] = edits.to_dict()
        self.service.db.run("UPDATE documents SET edits=? WHERE id=?", json.dumps(doc.edits), doc.id)
        self.images.pop(number, None)
        self._show_page()
        self.view.mark([])                                  # gamla rutor stämmer inte med den nya bilden
        self.statusBar().showMessage(tr("Välj Läs igen för att läsa av den justerade bilden."), 8000)

    # --- import --------------------------------------------------------------------------------------

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.add_files([Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()], "drop")

    def open_files(self):
        kinds = " ".join(f"*{e} *{e.upper()}" for e in sorted(reader.SUPPORTED))
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Välj underlag"), "", f"{tr('Underlag')} ({kinds})")
        self.add_files([Path(p) for p in paths], "file")

    def paste(self):
        mime = QGuiApplication.clipboard().mimeData()
        if mime.hasUrls():
            return self.add_files([Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()], "clipboard")
        image = QGuiApplication.clipboard().image()
        if image.isNull():
            return self.statusBar().showMessage(tr("Urklipp innehåller ingen bild."), 5000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"urklipp-{date.today().isoformat()}.png"
            image.save(str(path))
            self.add_files([path], "clipboard")

    def add_files(self, paths: list[Path], source: str):
        notes = []
        for path in paths:
            try:
                count = reader.page_count(path)
                file = self.service.import_file(path, source)
            except Duplicate as same:
                notes.append(tr("{f} finns redan i programmet.", f=path.name))
                known = self.service.documents_of(same.file_id)
                if known:
                    self.show_document(known[0])
                    continue
                file = same.file_id
            except reader.UnsupportedFile:
                notes.append(tr("{f} har ett format som inte stöds.", f=path.name))
                continue
            except Exception:
                LOG.exception("En fil kunde inte importeras")
                notes.append(tr("{f} kunde inte läsas.", f=path.name))
                continue
            groups = [[0]]
            if count > 1:
                dialog = PagesDialog(self, path, count)
                if not dialog.exec():
                    continue
                groups = dialog.groups
            self.service.create_documents(file, groups)
        if notes:
            warn(self, "\n".join(notes))
        self.refresh()
        self.advance()

    def manual(self, kind: str):
        ident = self.service.create_manual(kind)
        self.filter.setCurrentIndex(0)
        self.show_document(ident)
        self.refresh()

    # --- avläsning -------------------------------------------------------------------------------------

    def advance(self):
        """Läs nästa underlag i tur om inget pågår och det aktuella är avslutat (1.13)."""
        if self.job is None:
            ident = self.service.next_waiting()
            if ident is not None:
                self.start_read(ident)
            elif waiting := len(self.service.list("waiting")):
                self.statusBar().showMessage(tr("{n} underlag väntar. Godkänn eller avvisa det aktuella först.", n=waiting), 8000)

    def start_read(self, ident: int, force=False):
        if self.job is not None or ident is None:
            return
        doc = self.service.get(ident)
        if force and self.service.history(ident) and not ask(
                self, tr("Ska underlaget läsas igen?"), tr("Dina ändringar ersätts, men finns kvar i historiken.")):
            return
        try:
            args, options = self.service.read_args(ident, edits=doc.edits, force_ocr=force and reader.kind(
                Path(self.service.file(doc.file_id)["path"])) in ("pdf", "image"))
        except Exception:
            LOG.exception("Underlag %s kunde inte öppnas", ident)
            return self._failed(ident, "failed")
        self.show_document(ident)
        self.job = ReadJob(ident, args, options, self.worker)
        self.job.finished_ok.connect(self._read)
        self.job.failed.connect(self._failed)
        self.busy.show()
        self.review.setEnabled(False)
        self._buttons()
        self.job.start()

    def _end_job(self):
        if self.job:
            self.job.wait()
        self.job = None
        self.busy.hide()

    def _read(self, ident, reading):
        self._end_job()
        try:
            status = self.service.apply_reading(ident, reading)
        except Exception:
            LOG.exception("Avläsningen av underlag %s kunde inte sparas", ident)
            return self._failed(ident, "failed")
        self.show_document(ident)
        self.refresh()
        if status in ("approved", "ready"):
            QTimer.singleShot(0, self.advance)

    def _failed(self, ident, code):
        self._end_job()
        self.service.set_error(ident, code)
        self.show_document(ident)
        self.review.error = tr(labels.METHODS[code]) + ". " + tr("Fyll i uppgifterna för hand eller välj Läs igen.")
        self.review.load(self.service.get(ident))
        self.refresh()

    # --- beslut -------------------------------------------------------------------------------------------

    def _review_changed(self):
        self._marks()
        self.refresh()

    def approve_current(self):
        focus = QApplication.focusWidget()
        if focus is not None:
            focus.clearFocus()                              # spara ett fält som fortfarande redigeras
        doc = self.review.doc
        if doc is None or self.review.error:
            return
        problems = [i for i in doc.issues if i["severity"] == "error"]
        soft = [i for i in problems if i["code"] not in ("journal_empty", "journal_unbalanced", "account_missing", "negative_amount")]
        hard = len(soft) != len(problems) or value(doc.fields, "total") is None or not value(doc.fields, "doc_date")
        if soft and not hard:
            text = "\n".join(tr(labels.ISSUES[i["code"]]) + (" " + ", ".join(tr(labels.FIELDS[f]) for f in i["fields"]) if i["code"] == "missing" else "") for i in soft)
            if not ask(self, tr("Kontrollerna hittade fel. Ska underlaget godkännas ändå?"), text):
                return
        rule = self.service.correction_rule(doc.id)
        try:
            voucher = self.service.approve(doc.id)
        except CannotApprove as stop:
            return warn(self, "\n".join(tr(labels.ISSUES[i["code"]]) + (" " + ", ".join(tr(labels.FIELDS[f]) for f in i["fields"]) if i["code"] == "missing" else "") for i in stop.issues))
        self.statusBar().showMessage(tr("Godkänt som verifikation {v}.", v=voucher), 6000)
        mode = self.config["save_rules"]
        if rule and (mode == "always" or mode == "ask" and ask(
                self, tr("Ska programmet föreslå samma kontering nästa gång?"),
                f"{rule.name}: " + ", ".join(f"{tr('Debet') if l['side'] == 'D' else tr('Kredit')} {l['account']}" for l in rule.lines))):
            self.service.remember(rule)
        self._next()

    def reject_current(self):
        doc = self.review.doc
        if doc.status == "rejected":
            self.service.reopen(doc.id)
            self.show_document(doc.id)
            return self.refresh()
        self.service.reject(doc.id)
        self._next()

    def approve_ready(self):
        count = self.service.approve_ready()
        self.statusBar().showMessage(tr("{n} underlag godkändes.", n=count), 6000)
        self._next()

    def _next(self):
        self.current = None
        self.review.load(None)
        self._show_page()
        self.refresh()
        self.advance()

    def show_history(self):
        dialog = HistoryDialog(self, self.service, self.review.doc.id)
        dialog.exec()
        if dialog.restored:
            self.show_document(self.current)
            self.refresh()

    # --- export och utskrift ------------------------------------------------------------------------------------

    def export(self):
        years = [r[0] for r in self.service.db.all("SELECT DISTINCT voucher_year FROM documents WHERE status='approved' ORDER BY 1 DESC")]
        if not years:
            return warn(self, tr("Det finns inga godkända underlag att exportera."))
        year = years[0]
        if len(years) > 1:
            text, ok = QInputDialog.getItem(self, tr("Exportera till Excel"), tr("Räkenskapsår"), [str(y) for y in years], 0, False)
            if not ok:
                return
            year = int(text)
        template, company = self.config["export_template"], self.service.company()
        default = company["excel_file"] or str(self.config.path("exports") / (f"รายการลงบัญชี {year}.xlsx" if template == "A" else f"Bokföring {year}.xlsx"))
        path, _ = QFileDialog.getSaveFileName(self, tr("Exportera till Excel"), default, "Excel (*.xlsx)")
        if not path:
            return
        target = Path(path).with_suffix(".xlsx")
        entries = self.service.entries(year)
        try:
            args = (entries, year, target, self.service.suppliers(), self.service.accounts(), company)
            mall_a.export(*args) if template == "A" else mall_b.export(*args)
        except mall_a.ExportError as stop:
            return warn(self, str(stop))
        except OSError:
            return warn(self, tr("Filen kunde inte sparas. Stäng den i Excel och försök igen."))
        LOG.info("Export med mall %s: %s verifikationer", template, len(entries))
        note = ""
        if any(e["currency"] != "SEK" for e in entries):
            note = tr("Underlag i utländsk valuta exporterades utan omräkning till kronor.")
        if ask(self, tr("{n} verifikationer exporterades. Ska filen öppnas?", n=len(entries)), note):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def output(self, what: str):
        doc = self.review.doc
        if what in ("copy", "box") and doc is None:
            return warn(self, tr("Välj ett underlag först."))
        documents = [self.service.get(d["id"]) for d in reversed(self.service.list("approved"))] if what == "all" else []
        if what == "all" and not documents:
            return warn(self, tr("Det finns inga godkända underlag."))
        kind = "receipt"
        if what == "blank":
            names = [tr(t) for t in labels.DOC_TYPES.values()]
            name, ok = QInputDialog.getItem(self, tr("Tomma konteringsrutor"), tr("Konteringsmall"), names, 0, False)
            if not ok:
                return
            kind = list(labels.DOC_TYPES)[names.index(name)]
        box = QMessageBox(QMessageBox.Question, tr("Skriv ut"), tr("Vill du skriva ut eller spara som PDF?"), parent=self)
        to_pdf, to_printer = box.addButton(tr("Spara som PDF"), QMessageBox.AcceptRole), box.addButton(tr("Skriv ut"), QMessageBox.ActionRole)
        box.addButton(tr("Avbryt"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is to_pdf:
            path, _ = QFileDialog.getSaveFileName(self, tr("Spara som PDF"), str(self.config.path("exports") / "kontering.pdf"), "PDF (*.pdf)")
            if not path:
                return
            device = printing.pdf_device(Path(path).with_suffix(".pdf"))
        elif box.clickedButton() is to_printer:
            from PySide6.QtPrintSupport import QPrintDialog, QPrinter
            device = QPrinter(QPrinter.HighResolution)
            if not QPrintDialog(device, self).exec():
                return
        else:
            return
        try:
            if what == "blank":
                printing.print_blank(device, self.service.templates()[kind][:6], tr(labels.DOC_TYPES[kind]))
            elif what == "copy":
                images = [self._render(doc, p) for p in doc.pages] if doc.file_id else []
                printing.print_with_copy(device, doc, [i for i in images if i is not None])
            else:
                printing.print_boxes(device, documents or [doc])
        except Exception:
            LOG.exception("Utskriften misslyckades")
            return warn(self, tr("Utskriften misslyckades."))
        self.statusBar().showMessage(tr("Klart"), 5000)

    # --- övrigt ---------------------------------------------------------------------------------------------------

    def _dialog(self, dialog):
        dialog.exec()
        if self.current:
            self.show_document(self.current)

    def settings(self):
        SettingsDialog(self, self.config).exec()
        LOG.setLevel(self.config["log_level"])

    def backups(self):
        dialog = BackupDialog(self, self.config, self.service.db)
        if dialog.exec() and dialog.restore_from:
            self.pending_restore = dialog.restore_from
            self.close()

    def _scheduled_backup(self):
        # En krypterad kopia kräver hennes lösenord; fråga en gång per tillfälle och aldrig mitt i en avläsning.
        if self.job is None and QApplication.activeModalWidget() is None and backup.due(self.config, self.service.db):
            if run_backup(self, self.config, self.service.db) is None:
                self.timer.stop()

    def diagnostics(self):
        data = diagnostics.report(self.config, self.service.db)
        faults = diagnostics.problems(data)
        text = "\n".join(faults) if faults else tr("Inga fel hittades.")
        if ask(self, text, tr("Ska en rapport sparas? Den innehåller inga bokföringsuppgifter.")):
            path, _ = QFileDialog.getSaveFileName(self, tr("Spara rapport"), "diagnostik.json", "JSON (*.json)")
            if path:
                Path(path).write_text(diagnostics.as_text(data), "utf-8")

    def closeEvent(self, event):
        if self.job is not None:
            self.worker.cancel()
            self.job.wait(8000)
        self.timer.stop()
        self.worker.stop()
        self.service.close()
        if self.pending_restore:
            path, password = self.pending_restore
            try:
                backup.restore(path, self.config, password)
                QMessageBox.information(self, tr("Klart"), tr("Säkerhetskopian är återställd. Starta programmet igen."))
            except Exception:
                LOG.exception("Återställningen misslyckades")
                warn(self, tr("Återställningen misslyckades. Tidigare uppgifter finns kvar i datamappen."))
        event.accept()


def apply_theme(app) -> None:
    """Ljust utseende även när datorn har mörkt läge; annars blir menyer och listor mörk text på mörk botten."""
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette(QColor("#f6f7f8"))
    text, muted = QColor("#1d2b33"), QColor("#9aa5ac")
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText, QPalette.ToolTipText, QPalette.HighlightedText):
        palette.setColor(role, text)
        palette.setColor(QPalette.Disabled, role, muted)
    for role in (QPalette.Base, QPalette.ToolTipBase):
        palette.setColor(role, QColor("#ffffff"))
    palette.setColor(QPalette.AlternateBase, QColor("#eef1f3"))
    palette.setColor(QPalette.Highlight, QColor("#cfe4ea"))
    palette.setColor(QPalette.PlaceholderText, muted)
    app.setPalette(palette)
    app.setStyleSheet(STYLE)


def run(config) -> int:
    from PySide6.QtCore import QLockFile
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Accountant App")
    apply_theme(app)
    set_language(config["language"])
    lock = QLockFile(str(config.base / "app.lock"))
    if not lock.tryLock(200):
        QMessageBox.information(None, "Accountant App", tr("Programmet är redan öppet."))
        return 1
    try:
        window = MainWindow(config)
    except Exception as exc:
        LOG.exception("Programmet kunde inte starta")
        QMessageBox.critical(None, "Accountant App", f"{tr('Programmet kunde inte starta.')}\n{exc}")
        return 1
    window.show()
    QTimer.singleShot(500, window.advance)
    QTimer.singleShot(3000, window._scheduled_backup)
    return app.exec()
