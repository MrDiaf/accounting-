"""Belopp lagras som heltal i öre så att summor alltid blir exakta."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_AMOUNT = re.compile(r"[-−–]?\d[\d\s.,'’\u00a0\u202f]*")


def parse_amount(text) -> int | None:
    """Tolka '1 932,30', '1,544.66', '6960.00', '149:-' eller '4185' som öre."""
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float, Decimal)):
        return to_ore(Decimal(str(text)))
    match = _AMOUNT.search(str(text))
    if not match:
        return None
    raw = match.group(0)
    negative = raw[0] in "-−–"
    raw = re.sub(r"[^\d.,]", "", raw).strip(".,")
    last = max(raw.rfind(","), raw.rfind("."))
    if last >= 0:
        whole, frac = re.sub(r"[.,]", "", raw[:last]), raw[last + 1:]
        mixed = "," in raw and "." in raw
        if len(frac) == 3 and not mixed:      # 1.932 eller 12,500 = tusental
            whole, frac = whole + frac, ""
        elif len(frac) > 2 and not mixed:
            return None
        raw = f"{whole or '0'}.{frac or '0'}"
    try:
        value = to_ore(Decimal(raw))
    except InvalidOperation:
        return None
    return -value if negative else value


def to_ore(value: Decimal) -> int:
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def fmt(ore: int | None, sep: str = " ") -> str:
    if ore is None:
        return ""
    sign = "-" if ore < 0 else ""
    whole, frac = divmod(abs(ore), 100)
    return f"{sign}{whole:,}".replace(",", sep) + f",{frac:02d}"


def plain(ore: int) -> str:
    """Punktdecimal för XML och beräkningar."""
    sign = "-" if ore < 0 else ""
    whole, frac = divmod(abs(ore), 100)
    return f"{sign}{whole}.{frac:02d}" if frac else f"{sign}{whole}"


def vat_from_gross(gross: int, rate: int | float) -> int:
    rate = Decimal(str(rate))
    return int((Decimal(gross) * rate / (100 + rate)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
