"""Dialoger för sidindelning, regler, register, historik, säkerhetskopior och inställningar."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..core import backup, reader
from ..core.money import fmt, parse_amount
from ..core.rules import Rule
from ..core.service import parse_page_groups
from . import labels
from .i18n import LANGUAGES, tr
from .widgets import to_qimage


def ask(parent, text: str, detail="") -> bool:
    box = QMessageBox(QMessageBox.Question, tr("Bekräfta"), text, parent=parent)
    box.setInformativeText(detail)
    yes = box.addButton(tr("Ja"), QMessageBox.YesRole)
    box.addButton(tr("Nej"), QMessageBox.NoRole)
    box.exec()
    return box.clickedButton() is yes


def warn(parent, text: str) -> None:
    QMessageBox.warning(parent, tr("Kontrollera"), text)


def combo(options: dict, current=None, empty: str | None = None) -> QComboBox:
    box = QComboBox()
    if empty is not None:
        box.addItem(empty, None)
    for key, text in options.items():
        box.addItem(tr(text), key)
    box.setCurrentIndex(max(0, box.findData(current)))
    return box


def buttons(dialog: QDialog, save=True) -> QDialogButtonBox:
    box = QDialogButtonBox()
    if save:
        box.addButton(tr("Spara"), QDialogButtonBox.AcceptRole)
        box.addButton(tr("Avbryt"), QDialogButtonBox.RejectRole)
    else:
        box.addButton(tr("Stäng"), QDialogButtonBox.RejectRole)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


def table(headers: list[str], stretch: int = 1) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return t


class PagesDialog(QDialog):
    """Välj vilka sidor som hör till respektive underlag (1.15)."""
    def __init__(self, parent, path: Path, count: int):
        super().__init__(parent)
        self.setWindowTitle(tr("Dela upp sidor"))
        self.count, self.groups = count, []
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Filen har {n} sidor. Skriv vilka sidor som hör ihop, med komma mellan underlagen.", n=count)))
        thumbs = QListWidget()
        thumbs.setViewMode(QListWidget.IconMode)
        thumbs.setIconSize(QSize(130, 180))
        thumbs.setResizeMode(QListWidget.Adjust)
        for page in range(min(count, 60)):
            icon = QIcon()
            try:
                img = reader.page_image(path, page, 0.4)
                if img is not None:
                    icon = QIcon(QPixmap.fromImage(to_qimage(img)).scaled(130, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            except Exception:
                pass                                # miniatyren är bara en hjälp; sidan kan ändå väljas
            thumbs.addItem(QListWidgetItem(icon, str(page + 1)))
        thumbs.setMinimumSize(620, 230)
        layout.addWidget(thumbs)
        self.edit = QLineEdit(f"1-{count}")
        layout.addWidget(self.edit)
        layout.addWidget(QLabel(tr("Exempel: 1-2, 3, 4+6 ger tre underlag.")))
        row = QHBoxLayout()
        for text, value in ((tr("Allt är ett underlag"), f"1-{count}"), (tr("Ett underlag per sida"), ", ".join(map(str, range(1, count + 1))))):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, v=value: self.edit.setText(v))
            row.addWidget(button)
        layout.addLayout(row)
        layout.addWidget(buttons(self))

    def accept(self):
        try:
            self.groups = parse_page_groups(self.edit.text(), self.count)
        except ValueError:
            return warn(self, tr("Sidorna kunde inte tolkas. Varje sida får bara förekomma en gång."))
        super().accept()


class LinesTable(QTableWidget):
    """Rader för sida, konto och beloppsroll i regler och konteringsmallar."""
    def __init__(self, lines: list[dict]):
        super().__init__(0, 3)
        self.setHorizontalHeaderLabels([tr("Sida"), tr("Konto"), tr("Belopp")])
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.setMinimumHeight(190)
        for line in lines:
            self.add(line)

    def add(self, line=None):
        line = line or {"side": "D", "account": None, "amount": "net"}
        row = self.rowCount()
        self.insertRow(row)
        self.setCellWidget(row, 0, combo({"D": tr("Debet"), "K": tr("Kredit")}, line["side"]))
        self.setItem(row, 1, QTableWidgetItem(str(line["account"] or "")))
        self.setCellWidget(row, 2, combo(labels.ROLES, line["amount"]))

    def lines(self) -> list[dict]:
        out = []
        for row in range(self.rowCount()):
            text = self.item(row, 1).text().strip()
            if text:
                out.append({"side": self.cellWidget(row, 0).currentData(), "account": int(text) if text.isdigit() else None,
                            "amount": self.cellWidget(row, 2).currentData()})
        return out

    def controls(self) -> QHBoxLayout:
        row = QHBoxLayout()
        add, remove = QPushButton(tr("Lägg till rad")), QPushButton(tr("Ta bort rad"))
        add.clicked.connect(lambda: self.add())
        remove.clicked.connect(lambda: self.removeRow(self.currentRow()))
        row.addWidget(add), row.addWidget(remove), row.addStretch()
        return row


class RuleDialog(QDialog):
    def __init__(self, parent, rule: Rule):
        super().__init__(parent)
        self.setWindowTitle(tr("Konteringsregel"))
        self.setMinimumWidth(520)
        self.rule, c = rule, rule.conditions
        layout, form = QVBoxLayout(self), QFormLayout()
        self.name, self.priority, self.active = QLineEdit(rule.name), QSpinBox(), QCheckBox(tr("Aktiv"))
        self.priority.setRange(-999, 999)
        self.priority.setValue(rule.priority)
        self.active.setChecked(rule.active)
        form.addRow(tr("Namn"), self.name)
        form.addRow(tr("Prioritet (högst vinner)"), self.priority)
        form.addRow("", self.active)
        form.addRow(QLabel(f"<b>{tr('Villkor')}</b> – {tr('tomma villkor används inte')}"))
        self.inputs = {k: QLineEdit(str(c.get(k) or "")) for k in ("supplier", "keyword", "orgno")}
        self.inputs |= {k: QLineEdit(fmt(c.get(k))) for k in ("min_amount", "max_amount")}
        self.inputs["doc_type"] = combo(labels.DOC_TYPES, c.get("doc_type"), "–")
        self.inputs["vat_rate"] = combo({25: "25 %", 12: "12 %", 6: "6 %", 0: "0 %"}, c.get("vat_rate"), "–")
        for key, text in labels.CONDITIONS.items():
            form.addRow(tr(text), self.inputs[key])
        layout.addLayout(form)
        layout.addWidget(QLabel(f"<b>{tr('Kontering')}</b>"))
        self.lines = LinesTable(rule.lines)
        layout.addWidget(self.lines)
        layout.addLayout(self.lines.controls())
        layout.addWidget(buttons(self))

    def accept(self):
        conditions = {}
        for key, widget in self.inputs.items():
            value = widget.currentData() if isinstance(widget, QComboBox) else widget.text().strip()
            if key in ("min_amount", "max_amount") and value:
                value = parse_amount(value)
                if value is None:
                    return warn(self, tr("Beloppet kunde inte tolkas."))
            if value not in (None, ""):
                conditions[key] = value
        rule = Rule(self.name.text(), conditions, self.lines.lines(), self.rule.id, self.active.isChecked(), self.priority.value(), "manual")
        try:
            rule.validate()
        except ValueError:
            return warn(self, tr("Regeln behöver ett namn, minst ett villkor samt minst en debetrad och en kreditrad med konto."))
        self.rule = rule
        super().accept()


class RulesDialog(QDialog):
    def __init__(self, parent, service):
        super().__init__(parent)
        self.setWindowTitle(tr("Konteringsregler"))
        self.resize(760, 460)
        self.service = service
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Högst prioritet vinner, därefter flest uppfyllda villkor. Vid lika väljer du själv i granskningen.")))
        self.table = table([tr("Aktiv"), tr("Namn"), tr("Prioritet"), tr("Villkor"), tr("Konton")], 3)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.doubleClicked.connect(self.edit)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        for text, action in ((tr("Ny regel"), self.new), (tr("Ändra"), self.edit), (tr("Aktivera/inaktivera"), self.toggle), (tr("Radera"), self.delete)):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, a=action: a())
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(buttons(self, save=False))
        self.refresh()

    def refresh(self):
        self.rules = self.service.rules()
        self.table.setRowCount(len(self.rules))
        for row, rule in enumerate(self.rules):
            parts = []
            for key, value in rule.conditions.items():
                shown = fmt(value) if key.endswith("_amount") else tr(labels.DOC_TYPES[value]) if key == "doc_type" else f"{value} %" if key == "vat_rate" else value
                parts.append(f"{tr(labels.CONDITIONS[key])}: {shown}")
            cells = ("✓" if rule.active else "–", rule.name, rule.priority, ", ".join(parts), ", ".join(f"{l['side']} {l['account']}" for l in rule.lines))
            for col, value in enumerate(cells):
                self.table.setItem(row, col, QTableWidgetItem(str(value)))

    def current(self) -> Rule | None:
        row = self.table.currentRow()
        return self.rules[row] if 0 <= row < len(self.rules) else None

    def new(self):
        self._edit(Rule("", {}, self.service.templates()["receipt"]))

    def edit(self, *_):
        if rule := self.current():
            self._edit(rule)

    def _edit(self, rule):
        dialog = RuleDialog(self, rule)
        if dialog.exec():
            self.service.save_rule(dialog.rule)
            self.refresh()

    def toggle(self):
        if rule := self.current():
            rule.active = not rule.active
            self.service.save_rule(rule)
            self.refresh()

    def delete(self):
        if (rule := self.current()) and ask(self, tr("Ska regeln raderas?"), rule.name):
            self.service.delete_rule(rule.id)
            self.refresh()


class RegisterDialog(QDialog):
    """Företagsprofil, leverantörer, kontoplan och konteringsmallar."""
    def __init__(self, parent, service):
        super().__init__(parent)
        self.setWindowTitle(tr("Företag och register"))
        self.resize(720, 560)
        self.service = service
        layout, self.tabs = QVBoxLayout(self), QTabWidget()
        layout.addWidget(self.tabs)
        self._company_tab(), self._supplier_tab(), self._account_tab(), self._template_tab()
        layout.addWidget(buttons(self))

    def _page(self, title):
        page = QWidget()
        self.tabs.addTab(page, title)
        return QVBoxLayout(page)

    def _company_tab(self):
        layout, form, data = self._page(tr("Företag")), QFormLayout(), self.service.company()
        self.company = {k: QLineEdit(", ".join(data[k]) if k == "trade_names" else str(data[k])) for k in
                        ("name", "trade_names", "orgno", "address", "phone", "fiscal_start", "excel_file")}
        for key, text in (("name", tr("Företagsnamn")), ("trade_names", tr("Andra namn på underlag (komma emellan)")), ("orgno", tr("Organisationsnummer")),
                          ("address", tr("Adress")), ("phone", tr("Telefon")), ("fiscal_start", tr("Räkenskapsårets första dag (ÅÅÅÅ-MM-DD)")),
                          ("excel_file", tr("Excel-fil"))):
            form.addRow(text, self.company[key])
        layout.addLayout(form)
        layout.addWidget(QLabel(tr("Namnen används för att skilja det egna företaget från leverantören på ett underlag.")))
        button = QPushButton(tr("Hämta leverantörer och konton från Excel-fil …"))
        button.clicked.connect(self._import)
        layout.addWidget(button)
        layout.addStretch()

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Välj Excel-fil"), "", "Excel (*.xlsx)")
        if path:
            try:
                suppliers, accounts = self.service.import_register(Path(path))
            except Exception:
                return warn(self, tr("Filen kunde inte läsas."))
            self.fill_suppliers(), self.fill_accounts()
            QMessageBox.information(self, tr("Klart"), tr("{a} leverantörer och {b} konton lades till.", a=suppliers, b=accounts))

    def _supplier_tab(self):
        layout = self._page(tr("Leverantörer"))
        self.suppliers = table([tr("Kod i Excel"), tr("Namn"), tr("Organisationsnummer"), tr("Standardkonto")])
        layout.addWidget(self.suppliers)
        layout.addLayout(self._row_buttons(self.suppliers))
        self.fill_suppliers()

    def fill_suppliers(self):
        self.removed_suppliers, rows = [], self.service.suppliers()
        self._fill(self.suppliers, [(s["export_code"], s["name"], s["orgno"], s["account"] or "") for s in rows], [s["id"] for s in rows])

    def _account_tab(self):
        layout = self._page(tr("Kontoplan"))
        self.accounts = table([tr("Konto"), tr("Namn")])
        layout.addWidget(self.accounts)
        layout.addLayout(self._row_buttons(self.accounts))
        self.fill_accounts()

    def fill_accounts(self):
        rows = self.service.accounts()
        self._fill(self.accounts, [(a["number"], a["name"]) for a in rows], [a["number"] for a in rows])

    def _template_tab(self):
        layout = self._page(tr("Konteringsmallar"))
        tabs, self.templates = QTabWidget(), {}
        for kind, lines in self.service.templates().items():
            page = QWidget()
            inner = QVBoxLayout(page)
            self.templates[kind] = LinesTable(lines)
            inner.addWidget(self.templates[kind])
            inner.addLayout(self.templates[kind].controls())
            tabs.addTab(page, tr(labels.DOC_TYPES[kind]))
        layout.addWidget(tabs)

    @staticmethod
    def _fill(t, rows, keys):
        t.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.UserRole, keys[r])
                t.setItem(r, c, item)

    def _row_buttons(self, t):
        row = QHBoxLayout()
        add, remove = QPushButton(tr("Lägg till rad")), QPushButton(tr("Ta bort rad"))

        def new():
            r = t.rowCount()
            t.insertRow(r)
            for c in range(t.columnCount()):
                t.setItem(r, c, QTableWidgetItem(""))
            t.scrollToBottom()
        add.clicked.connect(new)
        remove.clicked.connect(lambda: t.removeRow(t.currentRow()))
        row.addWidget(add), row.addWidget(remove), row.addStretch()
        return row

    @staticmethod
    def _read(t):
        return [(t.item(r, 0).data(Qt.UserRole), [t.item(r, c).text().strip() for c in range(t.columnCount())]) for r in range(t.rowCount())]

    def accept(self):
        from datetime import date
        s = self.service
        data = {k: w.text().strip() for k, w in self.company.items()}
        data["trade_names"] = [n.strip() for n in data["trade_names"].split(",") if n.strip()]
        try:
            date.fromisoformat(data["fiscal_start"])
        except ValueError:
            return warn(self, tr("Räkenskapsårets första dag måste skrivas som ÅÅÅÅ-MM-DD."))
        try:
            with s.db.tx():
                s.set_company(data)
                rows = [(k, r) for k, r in self._read(self.suppliers) if r[1]]
                for old in {x["id"] for x in s.suppliers()} - {k for k, _ in rows}:
                    s.delete_supplier(old)
                s.db.run("UPDATE suppliers SET export_code=NULL")       # koder får byta plats med varandra
                for ident, (code, name, orgno, account) in sorted(rows, key=lambda r: not r[1][0]):
                    s.set_supplier(name, orgno, int(account) if account else None, int(code) if code else None, ident)
                rows = [r for _, r in self._read(self.accounts) if r[0]]
                for old in {a["number"] for a in s.accounts()} - {int(r[0]) for r in rows}:
                    s.delete_account(old)
                for number, name in rows:
                    s.set_account(int(number), name)
                for kind, lines in self.templates.items():
                    s.set_template(kind, [l for l in lines.lines() if l["account"]])
        except Exception:
            return warn(self, tr("Registren kunde inte sparas. Kontrollera att namn och koder är unika och att konton har fyra siffror."))
        super().accept()


class HistoryDialog(QDialog):
    def __init__(self, parent, service, ident: int):
        super().__init__(parent)
        self.setWindowTitle(tr("Ändringshistorik"))
        self.resize(780, 420)
        self.service, self.ident, self.restored = service, ident, False
        layout = QVBoxLayout(self)
        self.table = table([tr("Tid"), tr("Fält"), tr("Tidigare värde"), tr("Nytt värde"), tr("Ändrat av")], 2)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(True)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        back, original = QPushButton(tr("Återställ det tidigare värdet")), QPushButton(tr("Återställ hela den ursprungliga avläsningen"))
        back.clicked.connect(self.restore)
        original.clicked.connect(self.original)
        original.setEnabled(bool(service.get(ident).original))
        row.addWidget(back), row.addWidget(original), row.addStretch()
        layout.addLayout(row)
        layout.addWidget(buttons(self, save=False))
        self.refresh()

    def refresh(self):
        self.rows = self.service.history(self.ident)
        self.table.setRowCount(len(self.rows))
        for r, h in enumerate(self.rows):
            cells = (h["at"].replace("T", " "), tr(labels.FIELDS.get(h["field"], h["field"])), show(h["field"], h["old"]), show(h["field"], h["new"]), tr(labels.HISTORY.get(h["source"], h["source"])))
            for c, text in enumerate(cells):
                self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.resizeRowsToContents()
        self.table.resizeColumnToContents(0)

    def restore(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.rows) and self.rows[row]["field"] != "status":
            self._try(lambda: self.service.restore(self.rows[row]["id"]))

    def original(self):
        if ask(self, tr("Ska alla ändringar ersättas med den ursprungliga avläsningen?")):
            self._try(lambda: self.service.restore_original(self.ident))

    def _try(self, action):
        from ..core.service import CannotApprove
        try:
            action()
            self.restored = True
        except CannotApprove as stop:
            warn(self, "\n".join(tr(labels.ISSUES[i["code"]]) for i in stop.issues))
        self.refresh()


def show(field: str, value) -> str:
    if value in (None, "", []):
        return "–"
    if field == "journal":
        return "\n".join(f"{l['side']} {l['account'] or '?'}  {fmt(l['amount'])}" for l in value)
    if field == "vat_rates":
        return "\n".join(f"{r['rate']} %: {fmt(r['net'])} / {fmt(r['vat'])}" for r in value)
    if field == "groups":
        return "\n".join(f"{g['name']}: {fmt(g['amount'])}" + (f" ({g['count']})" if g["count"] is not None else "") for g in value)
    if field in ("total", "net", "vat", "discount", "returns"):
        return fmt(value)
    for name, names in (("doc_type", labels.DOC_TYPES), ("category", labels.CATEGORIES), ("status", labels.STATUS), ("payment_method", labels.PAYMENTS)):
        if field == name:
            return tr(names.get(value, str(value)))
    return str(value)


class BackupDialog(QDialog):
    def __init__(self, parent, config, db):
        super().__init__(parent)
        self.setWindowTitle(tr("Säkerhetskopior"))
        self.resize(620, 440)
        self.config, self.db, self.restore_from = config, db, None
        b, layout, form = config["backup"], QVBoxLayout(self), QFormLayout()
        self.enabled, self.encrypted, self.verify = QCheckBox(tr("Kopiera automatiskt")), QCheckBox(tr("Kryptera med lösenord")), QCheckBox(tr("Kontrollera varje ny kopia"))
        self.enabled.setChecked(b["enabled"]), self.encrypted.setChecked(b["encrypt"]), self.verify.setChecked(b["verify"])
        self.hours, self.keep = QSpinBox(), QSpinBox()
        self.hours.setRange(1, 720), self.hours.setValue(b["every_hours"])
        self.keep.setRange(1, 1000), self.keep.setValue(b["keep"])
        self.folder = QLineEdit(str(config.path("backups")))
        form.addRow("", self.enabled)
        form.addRow(tr("Timmar mellan kopiorna"), self.hours)
        form.addRow(tr("Antal kopior som behålls"), self.keep)
        form.addRow(tr("Mapp"), self.folder)
        form.addRow("", self.verify)
        form.addRow("", self.encrypted)
        layout.addLayout(form)
        note = QLabel(tr("Lösenordet sparas inte. Utan lösenordet kan en krypterad kopia inte återställas. Med kryptering på frågar programmet efter lösenordet när en kopia ska göras."))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.list = QListWidget()
        layout.addWidget(self.list)
        row = QHBoxLayout()
        for text, action in ((tr("Kopiera nu"), self.create), (tr("Kontrollera"), self.check), (tr("Återställ …"), self.restore), (tr("Välj annan fil …"), self.browse)):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, a=action: a())
            row.addWidget(button)
        layout.addLayout(row)
        layout.addWidget(buttons(self))
        self.refresh()

    def refresh(self):
        self.list.clear()
        for path in sorted(self.config.path("backups").glob(f"backup-{self.config.profile}-*.zip*"), reverse=True):
            item = QListWidgetItem(f"{path.name}   {path.stat().st_size / 1e6:.1f} MB")
            item.setData(Qt.UserRole, str(path))
            self.list.addItem(item)

    def store(self) -> bool:
        folder = self.folder.text().strip()
        if folder and not Path(folder).expanduser().is_absolute():
            warn(self, tr("Ange en fullständig sökväg."))
            return False
        paths = {} if Path(folder) == self.config.path("backups") else {"paths": {"backups": folder}}
        self.config.update({"backup": {"enabled": self.enabled.isChecked(), "encrypt": self.encrypted.isChecked(), "verify": self.verify.isChecked(),
                                       "every_hours": self.hours.value(), "keep": self.keep.value()}, **paths})
        return True

    def accept(self):
        if self.store():
            super().accept()

    def create(self):
        if self.store() and run_backup(self, self.config, self.db):
            self.refresh()

    def selected(self) -> Path | None:
        item = self.list.currentItem() or self.list.item(0)
        return Path(item.data(Qt.UserRole)) if item else None

    def check(self, path=None):
        path = path or self.selected()
        if not path:
            return False, None
        password = None
        try:
            if backup.is_encrypted(path):
                password = ask_password(self, confirm=False)
                if password is None:
                    return False, None
            backup.verify(path, password)
        except (backup.BackupError, OSError):
            warn(self, tr("Kopian kunde inte läsas. Lösenordet är fel eller filen skadad."))
            return False, None
        if self.sender() is not None and self.restore_from is None:
            QMessageBox.information(self, tr("Klart"), tr("Kopian är hel."))
        return True, password

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Välj säkerhetskopia"), "", "*.zip *.enc")
        if path:
            self.restore(Path(path))

    def restore(self, path=None):
        path = path or self.selected()
        if path and ask(self, tr("Ska kopian ersätta programmets nuvarande uppgifter?"), tr("Nuvarande uppgifter flyttas till en egen mapp och raderas inte. Programmet stängs efteråt.")):
            self.restore_from = (path, None)
            ok, password = self.check(path)
            self.restore_from = (path, password) if ok else None
            if ok:
                super().accept()


def ask_password(parent, confirm=True) -> str | None:
    text, ok = QInputDialog.getText(parent, tr("Lösenord"), tr("Lösenord för säkerhetskopian"), QLineEdit.Password)
    if not ok or not text:
        return None
    if confirm:
        again, ok = QInputDialog.getText(parent, tr("Lösenord"), tr("Upprepa lösenordet"), QLineEdit.Password)
        if not ok or again != text:
            warn(parent, tr("Lösenorden är inte lika."))
            return None
    return text


def run_backup(parent, config, db) -> Path | None:
    password = None
    if config["backup"]["encrypt"]:
        password = ask_password(parent)
        if password is None:
            return None
    try:
        return backup.create(config, db, password)
    except (backup.BackupError, OSError):
        from ..logs import LOG
        LOG.exception("Säkerhetskopieringen misslyckades")
        warn(parent, tr("Säkerhetskopian kunde inte skapas. Kontrollera mappen och ledigt utrymme."))
        return None


class SettingsDialog(QDialog):
    def __init__(self, parent, config):
        super().__init__(parent)
        self.setWindowTitle(tr("Inställningar"))
        self.config = config
        layout, form = QVBoxLayout(self), QFormLayout()
        self.inputs = {
            "language": combo(LANGUAGES, config["language"]),
            "review_mode": combo({"manual": tr("Manuell – godkänn varje underlag"), "assisted": tr("Assisterad – säkra underlag godkänns tillsammans"),
                                  "automatic": tr("Automatisk – bara undantag granskas")}, config["review_mode"]),
            "save_rules": combo({"ask": tr("Fråga varje gång"), "never": tr("Spara aldrig"), "always": tr("Spara automatiskt")}, config["save_rules"]),
            "export_template": combo({"A": tr("Mall A – befintlig arbetsbok"), "B": tr("Mall B – standardiserad")}, config["export_template"]),
            "log_level": combo({k: k for k in ("DEBUG", "INFO", "WARNING", "ERROR")}, config["log_level"]),
        }
        for key, text in (("language", tr("Språk")), ("review_mode", tr("Granskning")), ("save_rules", tr("Regler efter korrigering")),
                          ("export_template", tr("Exportmall")), ("log_level", tr("Loggnivå"))):
            form.addRow(text, self.inputs[key])
        self.thai, self.copy = QCheckBox(tr("Läs även thailändsk text (långsammare)")), QCheckBox(tr("Kopiera underlag till arkivet"))
        self.thai.setChecked(config["ocr_thai"]), self.copy.setChecked(config["archive_copy"])
        self.timeout, self.days = QSpinBox(), QSpinBox()
        self.timeout.setRange(10, 600), self.timeout.setValue(config["ocr_timeout"])
        self.days.setRange(1, 3650), self.days.setValue(config["log_days"])
        self.folders, self.filename = QLineEdit(config["archive_folders"]), QLineEdit(config["archive_filename"])
        form.addRow("", self.thai)
        form.addRow(tr("Längsta tid per underlag (sekunder)"), self.timeout)
        form.addRow("", self.copy)
        form.addRow(tr("Mappar i arkivet"), self.folders)
        form.addRow(tr("Filnamn i arkivet"), self.filename)
        form.addRow(tr("Dagar som loggar sparas"), self.days)
        self.paths = {}
        for key, text in (("database", tr("Databas")), ("documents", tr("Originaldokument")), ("exports", tr("Excel-exporter")),
                          ("models", tr("OCR-modeller")), ("logs", tr("Loggfiler"))):
            self.paths[key] = QLineEdit(config["paths"][key])
            self.paths[key].setPlaceholderText(str(config.base / key))
            form.addRow(text, self.paths[key])
        layout.addLayout(form)
        note = QLabel(tr("Språk, OCR och lagringsplatser börjar gälla nästa gång programmet startas. Befintliga filer flyttas inte."))
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addWidget(buttons(self))

    def accept(self):
        paths = {k: w.text().strip() for k, w in self.paths.items()}
        if any(p and not Path(p).expanduser().is_absolute() for p in paths.values()):
            return warn(self, tr("Ange en fullständig sökväg."))
        try:
            sample = dict(year="2026", month="01", type="t", date="d", supplier="s", id=1)
            self.folders.text().format(**sample)
            if "{id}" not in self.filename.text():
                raise ValueError
            self.filename.text().format(**sample)
        except (KeyError, ValueError, IndexError):
            return warn(self, tr("Mappar och filnamn får innehålla {year}, {month}, {type}, {date}, {supplier} och {id}. Filnamnet måste innehålla {id}."))
        self.config.update({**{k: w.currentData() for k, w in self.inputs.items()}, "ocr_thai": self.thai.isChecked(), "archive_copy": self.copy.isChecked(),
                            "ocr_timeout": self.timeout.value(), "log_days": self.days.value(), "archive_folders": self.folders.text(),
                            "archive_filename": self.filename.text(), "paths": paths})
        super().accept()
