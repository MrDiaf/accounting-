"""Ändra celler direkt i en xlsx-fils XML.

Excel-bibliotek som läser in och skriver om hela arbetsboken riskerar att tappa eller skada
pivottabeller och formatering. Här rörs bara de celler som faktiskt ändras.
"""
from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path

from lxml import etree

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
Q = "{%s}" % NS
_REF = re.compile(r"([A-Z]+)(\d+)")


def col_number(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def split_ref(ref: str) -> tuple[str, int]:
    col, row = _REF.fullmatch(ref).groups()
    return col, int(row)


class Sheet:
    def __init__(self, root):
        self.root = root
        self.data = root.find(Q + "sheetData")
        self.rows = {int(r.get("r")): r for r in self.data}
        self.cells = {c.get("r"): c for r in self.data for c in r}

    def cell(self, ref: str):
        if ref in self.cells:
            return self.cells[ref]
        col, number = split_ref(ref)
        row = self.rows.get(number)
        if row is None:
            row = etree.Element(Q + "row", r=str(number))
            later = [n for n in self.rows if n > number]
            if later:
                self.rows[min(later)].addprevious(row)
            else:
                self.data.append(row)
            self.rows[number] = row
        cell = etree.Element(Q + "c", r=ref)
        after = next((c for c in row if col_number(split_ref(c.get("r"))[0]) > col_number(col)), None)
        if after is not None:
            after.addprevious(cell)
        else:
            row.append(cell)
        self.cells[ref] = cell
        row.attrib.pop("spans", None)
        return cell

    def clear(self, ref: str) -> None:
        cell = self.cells.get(ref)
        if cell is not None:
            for child in list(cell):
                cell.remove(child)
            cell.attrib.pop("t", None)

    def set(self, ref: str, value=None, formula: str | None = None) -> None:
        """Skriv ett värde, eller en formel med `value` som senast beräknat resultat."""
        cell = self.cell(ref)
        self.clear(ref)
        if formula is not None:
            etree.SubElement(cell, Q + "f").text = formula
        if value is None:
            return
        if isinstance(value, str):
            if formula is not None:
                cell.set("t", "str")
                etree.SubElement(cell, Q + "v").text = value
            else:
                cell.set("t", "inlineStr")
                text = etree.SubElement(etree.SubElement(cell, Q + "is"), Q + "t")
                text.text = value
                text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        else:
            etree.SubElement(cell, Q + "v").text = str(value)

    def formula(self, ref: str) -> str | None:
        cell = self.cells.get(ref)
        f = cell.find(Q + "f") if cell is not None else None
        return None if f is None else f.text or ""

    def raw(self, ref: str) -> str | None:
        cell = self.cells.get(ref)
        v = cell.find(Q + "v") if cell is not None else None
        return None if v is None else v.text


class XlsxPackage:
    def __init__(self, path: Path, rename: dict[str, str] | None = None):
        with zipfile.ZipFile(path) as z:
            self.parts = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
        for old, new in (rename or {}).items():
            for name, data in self.parts.items():
                if name.endswith(".xml"):
                    self.parts[name] = data.replace(old.encode(), new.encode())
        self._trees: dict[str, etree._Element] = {}
        self._sheets: dict[str, Sheet] = {}
        rels = self.rels("xl/workbook.xml")
        book = self.tree("xl/workbook.xml")
        self.sheet_parts = {s.get("name"): rels[s.get(f"{{{REL}}}id")][1] for s in book.find(Q + "sheets")}

    def tree(self, part: str):
        if part not in self._trees:
            self._trees[part] = etree.fromstring(self.parts[part])
        return self._trees[part]

    @staticmethod
    def rels_name(part: str) -> str:
        folder, name = posixpath.split(part)
        return f"{folder}/_rels/{name}.rels"

    def rels(self, part: str) -> dict[str, tuple[str, str]]:
        """{id: (typ, målets sökväg i paketet)}"""
        name = self.rels_name(part)
        if name not in self.parts:
            return {}
        out = {}
        for rel in self.tree(name):
            target = rel.get("Target")
            full = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
                posixpath.join(posixpath.dirname(part), target))
            out[rel.get("Id")] = (rel.get("Type").rsplit("/", 1)[-1], full)
        return out

    def related(self, part: str, kind: str) -> list[str]:
        return [target for k, target in self.rels(part).values() if k == kind]

    def sheet(self, name: str) -> Sheet:
        if name not in self._sheets:
            self._sheets[name] = Sheet(self.tree(self.sheet_parts[name]))
        return self._sheets[name]

    def remove(self, part: str) -> None:
        self.parts.pop(part, None)
        self._trees.pop(part, None)
        self.parts.pop(self.rels_name(part), None)
        self._trees.pop(self.rels_name(part), None)
        types = self.tree("[Content_Types].xml")
        for item in list(types):
            if item.get("PartName") == "/" + part:
                types.remove(item)
        for name in [n for n in self.parts if n.endswith(".rels")]:
            folder = posixpath.dirname(posixpath.dirname(name))
            for rel in list(self.tree(name)):
                target = rel.get("Target")
                full = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
                if full == part:
                    self.tree(name).remove(rel)

    def save(self, path: Path) -> None:
        for name, root in self._trees.items():
            self.parts[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        tmp = Path(path).with_name(Path(path).name + ".part")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                for name in sorted(self.parts, key=lambda n: n != "[Content_Types].xml"):
                    z.writestr(name, self.parts[name])
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
