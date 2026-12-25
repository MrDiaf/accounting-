"""Gemensam beskrivning av mall A för byggverktyget och exporten."""
from __future__ import annotations

from dataclasses import dataclass

YEAR = 2026                                     # året i mallens fliknamn


@dataclass(frozen=True)
class Tab:
    category: str
    name: str
    first: int                                  # första raden i första blocket
    last: int                                   # sista raden i sista blocket
    header: int                                 # pivotkällans rubrikrad
    source: tuple[str, str]                     # pivotkällans kolumner
    account: str
    amount: str
    pivot: tuple[str, str, int]                 # etikettkolumn, värdekolumn, rubrikrad

    @property
    def capacity(self) -> int:
        return (self.last - self.first + 1) // 3


TABS = {t.category: t for t in (
    Tab("purchase", "ซื้อของ- jan-dec26", 31, 2843, 30, ("A", "J"), "G", "J", ("D", "E", 5)),
    Tab("food_sales", "mat jan-dec 26", 12, 749, 11, ("E", "H"), "E", "H", ("C", "D", 3)),
    Tab("service_sales", "Klipp o städa jan-dec26", 11, 478, 10, ("A", "H"), "E", "H", ("C", "D", 3)),
    Tab("resale", "Sälja vidare", 11, 475, 10, ("A", "H"), "E", "H", ("C", "D", 3)),
    Tab("fee", "Arvode jun-dec 26", 11, 475, 10, ("A", "H"), "E", "H", ("C", "D", 3)),
)}
SUPPLIER_ROWS = range(37, 153)                  # K37:L152 i inköpsfliken


def year_names(year: int) -> dict[str, str]:
    """Fliknamnen innehåller årtalet; byt det även i formler, pivottabeller och namn."""
    if year == YEAR:
        return {}
    short = f"{year % 100:02d}"
    names = {t.name: t.name[:-2] + short for t in TABS.values() if t.name.endswith("26")}
    return {**names, f"Avser jan-dec {YEAR}": f"Avser jan-dec {year}"}
