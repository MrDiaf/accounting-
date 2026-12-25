"""Rader -> bokföringsuppgifter med regler, utan språkmodell (1.17, 1.18, 1.19).

Varje fält får {"value", "conf", "box", "note"} och "ok" när en oberoende kontroll stöder
det. Belopp är heltal i öre, datum ISO-text.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher, get_close_matches

from .layout import Cell, Line, group_lines
from .money import parse_amount, vat_from_gross

RATES = (25, 12, 6)
VOCAB = ["moms", "varav", "därav", "total", "totalt", "rabatt", "betala", "betalt", "fakturanummer", "fakturanr",
         "fakturadatum", "förfallodatum", "inslaget", "kunder", "netto", "brutto", "datum", "summa", "kvitto",
         "faktura", "bankgiro", "referensnr", "organisationsnummer", "organisationsnr", "kontokort", "mottaget"]


def norm(text: str) -> str:
    """Gemener utan diakritiska tecken; thailändska vokaltecken behålls."""
    out = [ch for ch in unicodedata.normalize("NFKD", text.lower()) if not 0x300 <= ord(ch) <= 0x36F]
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", "".join(out))).strip()


_VOCAB = [norm(w) for w in VOCAB]


def label(text: str) -> str:
    """norm() plus rättning av vanliga OCR-fel i ledord, t.ex. 'Varay homs' -> 'varav moms'."""
    words = []
    for word in re.findall(r"[^\W\d_]+|\d+|[^\w\s]|\s", norm(text)):
        if re.fullmatch(r"[mhn][o0][mnai]+s", word):
            word = "moms"
        elif re.fullmatch(r"[iv]a[a-z]{1,2}[vy]|vam[vy]", word):
            word = "varav"
        elif len(word) >= 5 and word.isalpha() and word not in _VOCAB:
            word = (get_close_matches(word, _VOCAB, 1, 0.8) or [word])[0]
        words.append(word)
    return "".join(words)


MONEY = re.compile(
    r"(?<![\d.,])[-−]?(?:\d{1,3}(?:[ .,\u00a0]\d{3})+[.,]\d{2}|\d+[.,]\d{2})(?![\d]|[.,]\d|\s?%)"
    r"|(?<![\d.,-])\d{1,3}(?:[ \u00a0]?\d{3})*(?=\s?(?:kr\b|sek\b|:-|฿|บาท))", re.I)


def fix_percent(text: str) -> str:
    """OCR läser ofta procenttecknet som en siffra: '12.008' -> '12.00%', '(251)' -> '(25%)'."""
    text = re.sub(r"(?<!\d)(25|12|6|0)([.,]00)[831](?!\d)", r"\1\2%", text)
    text = re.sub(r"\((25|12|6)[1378]\)", r"(\1%)", text)
    return re.sub(r"%0(?= |$)", "0%", text)


def amounts(text: str) -> list[int]:
    return [v for m in MONEY.finditer(text) if (v := parse_amount(m.group(0))) is not None]


def luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def valid_orgno(value: str) -> bool:
    digits = re.sub(r"\D", "", value or "")
    return len(digits) == 10 and luhn(digits)


@dataclass
class Profile:
    """Det egna företaget, så att köparens uppgifter inte tas för leverantörens."""
    names: list[str] = field(default_factory=list)
    orgno: str = ""

    def is_own(self, text: str) -> bool:
        squash = re.sub(r"[^a-z]", "", norm(text))
        if len(squash) < 4:
            return False
        for name in self.names:
            own = re.sub(r"[^a-z]", "", norm(name))
            if len(own) >= 4 and (own in squash or SequenceMatcher(None, own, squash).ratio() > 0.8):
                return True
        return False


@dataclass
class Hit:
    value: object
    conf: float
    box: list | None
    score: float = 0


def _field(hit: Hit | None, ok=False, note="") -> dict:
    if hit is None or hit.value is None:
        return {"value": None, "conf": 0.0, "box": None, "ok": False, "note": note}
    return {"value": hit.value, "conf": round(hit.conf, 3), "box": hit.box, "ok": bool(ok), "note": note}


# --- den handskrivna eller stämplade konteringsrutan ---------------------------------------

def drop_posting_box(cells: list[Cell]) -> list[Cell]:
    """Ta bort en Debet/Kredit-ruta så att dess belopp inte läses som underlagets."""
    skip = set()
    for debit in cells:
        if norm(debit.text) != "debet":
            continue
        same = [c for c in cells if c.page == debit.page]
        credit = next((c for c in same if norm(c.text) == "kredit" and c.x0 > debit.x1
                       and abs(c.cy - debit.cy) < 6 * debit.h), None)
        heads = [c for c in same if norm(c.text) in ("konto", "belopp") and 0 < c.cy - debit.cy < 6 * debit.h]
        if not credit or not heads:
            continue
        step = max(debit.h, min(c.cy for c in heads if c.cx < credit.x0 or len(heads) == 1) - debit.cy)
        left = min(c.x0 for c in heads) - 1.5 * step
        right = max(c.x1 for c in heads) + 2.5 * step
        slope = (credit.cy - debit.cy) / (credit.cx - debit.cx)
        for c in same:
            rel = c.cy - (debit.cy + (c.cx - debit.cx) * slope)
            if left <= c.cx <= right and -0.7 * step <= rel <= 5.4 * step:
                if rel < step * 1.6 or re.fullmatch(r"[\d\s.,:/\-–—'xXoOlIhtTbsz]{1,12}", c.text):
                    skip.add(id(c))
    return [c for c in cells if id(c) not in skip]


# --- datum ---------------------------------------------------------------------------------

_MONTHS = {m: i for i, group in enumerate(
    [("jan", "ม.ค.", "มกราคม"), ("feb", "ก.พ.", "กุมภาพันธ์"), ("mar", "มี.ค.", "มีนาคม"), ("apr", "เม.ย.", "เมษายน"),
     ("maj", "may", "พ.ค.", "พฤษภาคม"), ("jun", "มิ.ย.", "มิถุนายน"), ("jul", "ก.ค.", "กรกฎาคม"),
     ("aug", "ส.ค.", "สิงหาคม"), ("sep", "ก.ย.", "กันยายน"), ("okt", "oct", "ต.ค.", "ตุลาคม"),
     ("nov", "พ.ย.", "พฤศจิกายน"), ("dec", "ธ.ค.", "ธันวาคม")], 1) for m in group}
_MONTH = "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True))
_ISO = re.compile(r"(2[05]\d\d)[-./ ]([01]\d)[-./ ]([0-3]\d)(?!\d)")
_COMPACT = re.compile(r"(?<!\d)(20\d\d)([01]\d)([0-3]\d)(?!\d)")
_DMY = re.compile(r"([0-3]?\d)[/.-]([01]?\d)[/.-](2[05]\d\d)(?!\d)")
_TEXT = re.compile(rf"(?<!\d)([0-3]?\d)\s*({_MONTH})[a-z]*\.?\s*(2[05]\d\d)")


def _date(year, month, day) -> str | None:
    year = int(year)
    if year > 2400:                 # buddhistisk tideräkning
        year -= 543
    try:
        return date(year, int(month), int(day)).isoformat()
    except ValueError:
        return None


def dates(text: str, compact: bool = False) -> list[str]:
    low, found = norm(text), []
    for m in _ISO.finditer(low):
        found.append((m.start(), _date(*m.groups())))
    if not found:
        found += [(m.start(), _date(m[3], m[2], m[1])) for m in _DMY.finditer(low)]
    found += [(m.start(), _date(m[3], _MONTHS[m[2]], m[1])) for m in _TEXT.finditer(low)]
    if compact:
        found += [(m.start(), _date(*m.groups())) for m in _COMPACT.finditer(low)]
    return [d for _, d in sorted(found, key=lambda f: f[0]) if d]


DUE = re.compile(r"forfall|oss tillhanda|betala senast|sista betal|betalas senast|due date|ครบกำหนด")
DOC_DATE = re.compile(r"datum|\bdate\b|วันที่")


def _find_dates(lines: list[Line], z: bool):
    doc, due = [], []
    height = max((l.y for l in lines), default=1) or 1
    for i, line in enumerate(lines):
        low = label(line.text)
        is_due = bool(DUE.search(low))
        for cell in line.cells:
            for value in dates(cell.text, compact=is_due or bool(DOC_DATE.search(low))):
                text, hit = norm(cell.text), Hit(value, cell.conf, cell.box)
                if is_due:
                    due.append(hit)
                    continue
                if re.search(r"fr\.?\s?o\.?\s?m|\bfrom\b|kosta|kr/", " ".join(
                        [low] + [label(l.text) for l in lines[max(0, i - 1):i]])):
                    continue
                if re.search(r"\d\s*-\s*\d{1,2}\s*[a-z]{3}", text):       # period, t.ex. 1 jan - 31 jan
                    hit.score, hit.conf = 5, min(hit.conf, 0.6)
                elif DOC_DATE.search(low):
                    hit.score = 100
                elif re.search(r"\b\d{1,2}[:.]\d{2}\b", re.sub(r"\d{4}[-./]\d\d[-./]\d\d|\d\d[/.-]\d\d[/.-]\d{4}", " ", line.text)):
                    hit.score = 90
                elif line.y < height * 0.3:
                    hit.score = 60
                else:
                    hit.score, hit.conf = 20, min(hit.conf, 0.6)
                doc.append(hit)
    if z and not doc:
        # Kvittolinjen kan ha blivit delvis felläst; låt henne fylla i i stället för att gissa.
        return None, None
    best = max(doc, key=lambda h: (h.score, h.conf), default=None)
    return best, (max(due, key=lambda h: h.conf) if due else None)


# --- belopp --------------------------------------------------------------------------------

def _right_amounts(line: Line, index: int) -> list[Hit]:
    """Belopp i ledordets ruta eller i rutorna till höger, fram till nästa ledord."""
    cell = line.cells[index]
    own = [Hit(v, cell.conf, cell.box) for v in amounts(cell.text)]
    if own:
        return own
    for other in line.cells[index + 1:]:
        found = amounts(other.text)
        if found:
            return [Hit(v, min(other.conf, 0.5 + cell.conf / 2), other.box) for v in found]
        if len(re.findall(r"[^\W\d_]", other.text)) >= 3:
            break
    return []


def _labelled(lines, patterns, exclude=None) -> list[Hit]:
    hits = []
    for line in lines:
        for i, cell in enumerate(line.cells):
            low = label(cell.text)
            if exclude and exclude.search(low):
                continue
            for pattern, score in patterns:
                if pattern.search(low):
                    found = _right_amounts(line, i)
                    if found:
                        # "Varav moms 29,80 beräknat på 119,20": momsen är det minsta beloppet.
                        hit = min(found, key=lambda h: h.value) if patterns is VAT else found[-1]
                        hits.append(Hit(hit.value, hit.conf, hit.box, score))
                    break
    return hits


def _rx(*pairs):
    return [(re.compile(p), s) for p, s in pairs]


TOTAL = _rx((r"att betala|amount due|total due|grand total|ยอดสุทธิ|รวมทั้งสิ้น|ยอดชำระ|จำนวนเงินรวม", 100),
            (r"^total(t|summa|belopp)?\b|^summa totalt|ยอดรวม|^รวม", 90),
            (r"^summa\b|^belopp$|^(att )?mottaget|^kontokort|^kort\b|^kop\b|^(visa|mastercard|swish|kontant)\b", 60))
TOTAL_Z = _rx((r"^.{0,2}inslaget", 100), (r"betalt", 95), (r"^net1\b", 90), (r"vgr ttl", 85),
              (r"total(t)? forsaljning|forsaljning inkl", 100))
NOT_TOTAL = re.compile(r"exkl|netto|moms|rabatt|spara|avrund|vaxel|dricks|\bvat\b|excl|ภาษี|ส่วนลด")
VAT = _rx((r"(var|dar)av\s.*moms|total(t)? moms|moms t[lt]|moms totalt|summa moms|\bvat\b|ภาษีมูลค่าเพิ่ม", 100),
          (r"^.{0,2}moms\b", 80))
NOT_VAT = re.compile(r"moms\s?(nummer|nr|reg|redovis)|(inkl|exkl)[a-z.]* moms|moms\s?\d? st\b|incl|excl|exkl")
NET = _rx((r"exkl\S* moms|fore moms|excl\S* (vat|tax)|sub ?total|moms ?underlag", 100), (r"^netto\b", 80))
NET_Z = _rx((r"^.{0,2}net$", 100), (r"exkl", 100))
DISCOUNT = _rx((r"^(erhallen |total |summa )?rabatt\W*$|^discount\W*$|ส่วนลด", 100),
               (r"^(erhallen |total |summa )?rabatt\b.*\d[.,]\d\d", 80))
RATE = re.compile(r"(?<!\d)(25|12|6|0)(?:[.,]0+)?\s?%")


def _vat_rates(lines: list[Line]) -> list[dict]:
    rows: dict[int, dict] = {}

    def add(rate, vat, net, conf, box, ok):
        old = rows.get(rate)
        if old is None or (ok, conf) > (old["ok"], old["conf"]):
            rows[rate] = {"rate": rate, "vat": vat, "net": net, "conf": conf, "box": box, "ok": ok}

    for i, line in enumerate(lines):
        low = label(fix_percent(line.text))
        # Tabell: Moms% | Moms | Netto | Brutto
        if "moms" in low and "netto" in low and not amounts(line.text):
            for row in lines[i + 1:i + 6]:
                if row.page != line.page:
                    break
                values = [v for c in row.cells for v in amounts(c.text)]
                if len(values) < 3 or values[0] not in (2500, 1200, 600, 0):
                    continue
                rate, rest = values[0] // 100, values[1:4]
                conf = min(c.conf for c in row.cells if amounts(c.text))
                # Välj det par som stämmer med satsen; en felläst siffra ska inte följa med.
                pairs = [(v, n) for v in rest for n in rest if v < n and abs(round(n * rate / 100) - v) <= 3]
                pairs = [p for p in pairs if len(rest) < 3 or abs(sum(p) - rest[2]) <= 2 or p == (rest[0], rest[1])]
                if pairs:
                    add(rate, *pairs[0], conf, row.cells[0].box, True)
                elif len(rest) >= 2:
                    add(rate, rest[0], rest[1], min(conf, 0.6), row.cells[0].box, False)
            continue
        # Uppställning: 25.00% moms på 0.00 12.00% 0.00 ... 0% 4185.00
        pairs = re.findall(r"(?<!\d)(25|12|6|0)(?:[.,]0+)?\s?%[^\d%]*?(-?\d[\d ]*[.,]\d\d)(?!\s?%)", low)
        if len(pairs) >= 3:
            for rate, base in pairs:
                if net := parse_amount(base):
                    add(int(rate), round(net * int(rate) / 100), net, min(c.conf for c in line.cells), line.cells[0].box, True)
            continue
        for j, cell in enumerate(line.cells):
            clow = label(fix_percent(cell.text))
            found_rates = {int(r) for r in RATE.findall(clow)}
            if "moms" not in clow or not found_rates or re.search(r"(inkl|exkl)\S* moms", clow):
                continue
            hits = _right_amounts(line, j)
            if not hits:
                continue
            values = sorted(h.value for h in hits)
            if len(found_rates) == 1:
                rate = found_rates.pop()
                vat, net = values[0], (values[-1] if len(values) > 1 else None)
                if vat or rate == 0:
                    ok = net is not None and abs(round(net * rate / 100) - vat) <= 2
                    add(rate, vat, net, hits[0].conf, hits[0].box, ok)
    return [rows[r] for r in sorted(rows, reverse=True)]


def rate_of(gross: int, vat: int, tolerance: int = 3) -> int | None:
    """Momssatsen om beloppen stämmer exakt med en svensk sats, annars None."""
    if vat == 0:
        return 0
    return next((r for r in RATES if abs(vat_from_gross(gross, r) - vat) <= tolerance), None)


def _solve_amounts(lines, z: bool):
    total = _labelled(lines, TOTAL_Z if z else TOTAL, NOT_TOTAL)
    vat = _labelled(lines, VAT, NOT_VAT)
    net = _labelled(lines, NET_Z if z else NET)
    discounts = _labelled(lines, DISCOUNT)
    rates = _vat_rates(lines)
    seen = {"total": sorted({h.value for h in total}), "vat": sorted({h.value for h in vat if h.score == 100})}

    def count(hits, value):
        return sum(h.value == value for h in hits)

    discount = max(discounts, key=lambda h: (h.score, h.conf), default=None)
    if discount:
        discount.value = abs(discount.value)
    good = [r for r in rates if r["net"] is not None and r["vat"] is not None and r["ok"]]
    table_vat = sum(r["vat"] for r in good) if good and len(good) == len(rates) else None
    table_net = sum(r["net"] for r in good) if table_vat is not None else None

    total = [h for h in total if h.value > 0] or total
    t = max(total, key=lambda h: (h.score, count(total, h.value), h.conf, h.value), default=None)
    t_ok = bool(t) and count(total, t.value) >= 2
    if table_vat is not None and (t is None or abs(table_net + table_vat - t.value) <= 100):
        if t is None:
            t = Hit(table_net + table_vat, min(r["conf"] for r in good), good[0]["box"])
        t_ok = True
        v = Hit(table_vat, min(r["conf"] for r in good), good[0]["box"])
        return t, t_ok, v, True, Hit(t.value - v.value, min(t.conf, v.conf), None), discount, rates, seen

    if t is None:
        v = max(vat, key=lambda h: (h.score, h.conf), default=None)
        n = max(net, key=lambda h: (h.score, h.conf), default=None)
        if v and n:
            t = Hit(v.value + n.value, 0.5, None)
        return t, False, v, False, n, discount, rates, seen

    vat += [Hit(r["vat"], r["conf"], r["box"], 90) for r in rates if r["vat"] is not None and len(rates) == 1]
    nets = net + [Hit(r["net"], r["conf"], r["box"], 90) for r in rates if r["net"] is not None and len(rates) == 1]

    def quality(h: Hit):
        if not 0 <= h.value <= t.value * 0.2005 + 2:
            return None
        points = h.score / 100
        points += 2 * (rate_of(t.value, h.value) is not None and h.value > 0)
        points += 2 * any(abs(t.value - h.value - n.value) <= 1 for n in nets)
        points -= 3 * bool(discount and discount.value and h.value == discount.value and len(vat) > 1)
        return points, count(vat, h.value), h.conf

    ranked = [(q, h) for h in vat if (q := quality(h))]
    v = max(ranked, key=lambda p: p[0])[1] if ranked else None
    exact_net = next((n for n in nets if v and abs(t.value - v.value - n.value) <= 1), None)
    v_ok = bool(v) and (exact_net is not None or (rate_of(t.value, v.value) or 0) > 0
                        or (v.value == 0 and any(abs(n.value - t.value) <= 1 for n in nets)))
    if not v_ok:
        # Momsen är felläst eller saknas: härled den om nettobeloppet ger en giltig sats.
        for n in sorted(nets, key=lambda n: -n.conf):
            if 0 < n.value < t.value and rate_of(t.value, t.value - n.value, 2):
                v = Hit(t.value - n.value, min(0.7, n.conf), n.box)
                return t, True, v, False, n, discount, rates, seen
    if v:
        printed = exact_net or next((n for n in net if abs(t.value - v.value - n.value) <= 100), None)
        n = printed or Hit(t.value - v.value, min(t.conf, v.conf), None)
    else:
        n = None
    return t, t_ok or v_ok, v, v_ok, n, discount, rates, seen


# --- identitet -----------------------------------------------------------------------------

def _orgno(lines, own: str) -> tuple[Hit | None, bool]:
    own_digits, found, own_seen = re.sub(r"\D", "", own or ""), [], False
    for line in lines:
        for cell in line.cells:
            low, text = label(line.text), cell.text
            for m in re.finditer(r"(?:(SE)\s?)?(?<!\d)(\d{6})\s?[-–—]?\s?(\d{4})(01)?(?!\d)", text, re.I):
                digits = m[2] + m[3]
                labelled = bool(re.search(r"\borg|moms|เลขประจำตัวผู้เสียภาษี", low)) or bool(m[1])
                if digits == own_digits:
                    own_seen = own_seen or bool(re.search(r"\borg", low))
                    continue
                if not labelled or (m[1] and not m[4]):
                    continue
                ok = luhn(digits)
                found.append(Hit(f"{digits[:6]}-{digits[6:]}", cell.conf if ok else min(cell.conf, 0.5), cell.box, 2 * ok))
    return max(found, key=lambda h: (h.score, h.conf), default=None), own_seen


GENERIC = re.compile(r"^(kvitto|faktura|invoice|receipt|kassakvitto|leveransadress|fakturaadress|datum|sida|page|tel|"
                     r"telefon|org|min oversikt|total|ej kvitto|original|kopia|ใบเสร็จ)")


def _supplier(lines, profile: Profile, suppliers: list[dict], orgno: str | None):
    if orgno:
        digits = re.sub(r"\D", "", orgno)
        for s in suppliers:
            if s.get("orgno") and re.sub(r"\D", "", s["orgno"]) == digits:
                return Hit(s["name"], 0.99, None), True
    cells = [c for line in lines for c in line.cells]
    texts = [(re.sub(r"[^\w]", "", norm(c.text)), c) for c in cells]
    everything = "|".join(t for t, _ in texts)
    best = None
    for s in suppliers:
        name = re.sub(r"[^\w]", "", norm(s["name"]))
        if len(name) < 3 or profile.is_own(s["name"]):
            continue
        for text, cell in texts:
            if name == text or (len(name) >= 5 and name in text):
                candidate = Hit(s["name"], cell.conf, cell.box, 2 + len(name) / 100)
            elif len(name) >= 8 and len(text) >= len(name) - 2:
                span = SequenceMatcher(None, name, text, False)
                size = sum(b.size for b in span.get_matching_blocks() if b.size > 1)
                if size / len(name) < 0.85:
                    continue
                candidate = Hit(s["name"], min(0.75, cell.conf), cell.box, size / len(name))
            else:
                continue
            if best is None or (candidate.score, candidate.conf) > (best.score, best.conf):
                best = candidate
        if best is None and len(name) >= 8 and name in everything.replace("|", ""):
            best = Hit(s["name"], 0.75, None, 1)
    if best:
        return best, best.score >= 2
    height = max((l.y for l in lines), default=1) or 1
    guesses = []
    # Varurader kommer efter datumraden; ett varunamn ska aldrig föreslås som leverantör.
    body = next((l.y for l in lines if dates(l.text) or amounts(l.text)), height * 0.2)
    for line in lines:
        for cell in line.cells:
            text = cell.text.strip(" .:;*-")
            if len(re.findall(r"[^\W\d_]", text)) < 3 or profile.is_own(text) or GENERIC.match(norm(text)) or ":" in text:
                continue
            company = bool(re.search(r"\b(AB|HB|KB|kommun|Aktiebolag|Ltd|Inc|GmbH)\b|จำกัด|ร้าน", text))
            if company or (line.y < min(body, height * 0.2) and cell.conf > 0.8 and not re.search(r"@|www|\d{3}", text)):
                guesses.append(Hit(text, min(0.7, cell.conf), cell.box, 3 * company + cell.h / 40 - line.y / height))
    return max(guesses, key=lambda h: h.score, default=None), False


REF = re.compile(r"\bocr\W*(ref\w*|nr|nummer|referens)|vid betalning ange|referensnr|\bocr\b\s*:")
NUMBER = re.compile(r"faktura\s?(nr|nummer|no)|invoice (no|number)|kvitto\s?(nr|nummer)|receipt no|เลขที่|^nr\s?:|\d\d nr\s?:")
TOKEN = re.compile(r"(?<!\w)(?!SE\d{10})[A-Za-z]{0,3}\d[\w/-]{2,24}", re.I)


def _after_label(lines, pattern) -> Hit | None:
    for line in lines:
        for i, cell in enumerate(line.cells):
            low = label(cell.text)
            m = pattern.search(low)
            if not m:
                continue
            tail = low[m.end():]
            if t := TOKEN.search(tail):
                original = re.search(re.escape(t.group(0)), cell.text, re.I)
                return Hit(original.group(0) if original else t.group(0).upper(), cell.conf, cell.box)
            for other in line.cells[i + 1:i + 3]:
                if (t := TOKEN.search(other.text)) and not dates(other.text):
                    return Hit(t.group(0), other.conf, other.box)
                if len(re.findall(r"[^\W\d_]", other.text)) >= 4:
                    break
    return None


PAYMENT = [("swish", r"\bswish\b(?!\W?(n(r|ummer)|\d))"),
           ("card", r"mastercard|\bvisa\b|kontokort|bankkort|^kort\b|contactless|บัตร"),
           ("cash", r"\bkontant\b|\bcash\b|เงินสด"),
           ("bankgiro", r"bankgiro"), ("plusgiro", r"plusgiro"), ("autogiro", r"autogiro")]


def _payment(lines):
    for value, pattern in PAYMENT:
        for line in lines:
            for cell in line.cells:
                if re.search(pattern, label(cell.text)):
                    return Hit(value, cell.conf, cell.box)
    return None


def _currency(text: str) -> tuple[str, bool]:
    for code, pattern in (("SEK", r"\bsek\b|\d\s?kr\b|\bkr\b"), ("THB", r"฿|บาท|\bthb\b"), ("EUR", r"€|\beur\b"),
                          ("USD", r"\busd\b|\$"), ("NOK", r"\bnok\b"), ("DKK", r"\bdkk\b")):
        if re.search(pattern, text):
            return code, True
    return "SEK", False


# --- Z-rapport -----------------------------------------------------------------------------

def _quantity(text: str) -> int | None:
    """'22 Q'. Sista tecknet är alltid ett Q, som OCR ofta läser som 0, O eller 9."""
    m = re.fullmatch(r"\W*(\d+)\s*[QO09巴]\W*", text.strip(), re.I)
    return int(m[1]) if m else None


def _z_fields(lines):
    out = {key: _field(None) for key in ("doc_no", "transactions", "returns")}
    groups, current, inside = [], None, False
    for line in lines:
        low = label(line.text)
        if "vgr/grupp" in low or low.startswith("vgr") and "ttl" not in low:
            inside = True
            continue
        if inside and re.search(r"grupp\s?[o0]|vgr ttl|transaktion", low):
            inside = False
        if inside:
            for cell in line.cells:
                if m := re.search(r"\b[DO][O0](\d)\b", cell.text):
                    current = {"name": f"D0{m[1]}", "amount": None, "count": None, "conf": cell.conf}
                    groups.append(current)
                elif current:
                    value = amounts(cell.text)
                    if value and "%" not in cell.text:
                        current["amount"], current["conf"] = value[-1], min(current["conf"], cell.conf)
                    elif (q := _quantity(cell.text)) is not None:
                        current["count"] = q
                    elif len(re.findall(r"[^\W\d_]", cell.text)) >= 3 and "%" not in cell.text and "kvitto" not in norm(cell.text):
                        current["name"] = cell.text.strip()
        for key, pattern in (("transactions", r"\bkunder\b"), ("transactions", r"\bnotor\b")):
            if re.search(pattern, low):
                for cell in line.cells:
                    if (q := _quantity(cell.text)) is not None:
                        out[key] = _field(Hit(q, cell.conf, cell.box), ok=out[key]["value"] == q)
        if m := re.search(r"(?<![\w*])[zZ2]1\s+(\d{4})(?!\d)", line.text):
            if out["doc_no"]["value"] is None:
                cell = next(c for c in line.cells if m[1] in c.text)
                out["doc_no"] = _field(Hit(m[1], cell.conf, cell.box))
    returns = _labelled(lines, _rx((r"retur|aterbetal|refund", 100)))
    if returns:
        out["returns"] = _field(returns[0])
    out["groups"] = {"value": [{k: g[k] for k in ("name", "amount", "count")} for g in groups if g["amount"] is not None],
                     "conf": min((g["conf"] for g in groups), default=0), "box": None, "ok": False, "note": ""}
    return out


# --- huvudfunktion -------------------------------------------------------------------------

def classify(lines: list[Line], profile: Profile, own_org_seen: bool) -> str:
    text = label(" \n ".join(l.text for l in lines))
    if re.search(r"z-?\s?rapport|dagsrapport", text) or (
            len(re.findall(r"\bgt\s?[123]\b|vgr|\bnotor\b|\bkunder\b|inslaget|transaktion|\bz1\b", text)) >= 3):
        return "z_report"
    invoice = bool(re.search(r"\bfaktura|\binvoice\b|bankgiro|forfallodatum|ใบแจ้งหนี้|ใบกำกับภาษี", text))
    receipt = bool(re.search(r"\bkvitto\b(?! pa)|kassakvitto|\breceipt\b|contactless|ใบเสร็จ", text))
    top = [c for line in lines[:3] for c in line.cells]
    address = any(re.search(r"adress|kund\b|bill to|leverera", label(c.text)) for c in top)
    if invoice and own_org_seen and not address and top:
        first = min(top, key=lambda c: (c.y // max(1, 2 * c.h), c.x0))
        if profile.is_own(first.text):
            return "sales_invoice"
    return "invoice" if invoice and not receipt else "receipt"


def extract(cells: list[Cell], profile: Profile | None = None, suppliers: list[dict] | None = None,
            doc_type: str | None = None) -> tuple[str, dict]:
    profile = profile or Profile()
    lines = group_lines(drop_posting_box([c for c in cells if c.text.strip()]))
    text = label(" \n ".join(l.text for l in lines))
    orgno, own_org = _orgno(lines, profile.orgno)
    doc_type = doc_type or classify(lines, profile, own_org)
    z = doc_type == "z_report"
    t, t_ok, v, v_ok, n, discount, rates, seen = _solve_amounts(lines, z)
    doc_date, due = _find_dates(lines, z)
    currency, currency_ok = _currency(text)
    if z and t and v and v_ok and not rates and (rate := rate_of(t.value, v.value)):
        rates = [{"rate": rate, "vat": v.value, "net": t.value - v.value, "conf": v.conf, "box": v.box, "ok": True}]
    if v and v_ok and len(rates) <= 1 and t and (rate := rate_of(t.value, v.value)) is not None:
        rates = [{"rate": rate, "vat": v.value, "net": t.value - v.value, "conf": v.conf, "box": v.box, "ok": True}]

    fields = {
        "doc_date": _field(doc_date, ok=bool(doc_date) and doc_date.score >= 60),
        "total": _field(t, t_ok), "net": _field(n, bool(n) and t_ok and v_ok), "vat": _field(v, v_ok),
        "vat_rates": {"value": [{k: r[k] for k in ("rate", "net", "vat")} for r in rates],
                      "conf": min((r["conf"] for r in rates), default=0), "box": None,
                      "ok": bool(rates) and all(r["ok"] for r in rates), "note": ""},
        "discount": _field(discount, bool(discount)),
        "currency": _field(Hit(currency, 0.95 if currency_ok else 0.6, None), currency_ok),
    }
    if z:
        fields.update(_z_fields(lines))
    else:
        if doc_type == "sales_invoice":
            supplier, known = _customer(lines, profile), False
        else:
            supplier, known = _supplier(lines, profile, suppliers or [], orgno and orgno.value)
        ref, number, pay = _after_label(lines, REF), _after_label(lines, NUMBER), _payment(lines)
        fields.update({
            "supplier": _field(supplier, known), "orgno": _field(orgno, bool(orgno) and valid_orgno(orgno.value)),
            "due_date": _field(due, bool(due)), "doc_no": _field(number, bool(number)),
            "ocr_ref": _field(ref, bool(ref) and ref.value.isdigit() and luhn(ref.value)), "payment_method": _field(pay, bool(pay)),
        })
    fields["_seen"] = seen
    return doc_type, fields


def _customer(lines, profile: Profile) -> Hit | None:
    best = None
    for line in lines[:12]:
        for cell in line.cells:
            if re.search(r"\b(AB|HB|KB|kommun|Aktiebolag)\b", cell.text) and not profile.is_own(cell.text):
                hit = Hit(cell.text.strip(), cell.conf, cell.box)
                best = best or hit
    return best


def plausible_date(value: str | None, today: date | None = None) -> bool:
    try:
        d = date.fromisoformat(value or "")
    except ValueError:
        return False
    today = today or date.today()
    return today - timedelta(days=7 * 366) <= d <= today + timedelta(days=1)


def is_old(value: str, today: date | None = None) -> bool:
    """Äldre än två år: möjligt, men oftare ett felläst årtal."""
    return date.fromisoformat(value) < (today or date.today()) - timedelta(days=2 * 366)


def merge_missing(first: dict, second: dict) -> dict:
    """Fyll tomma fält från en andra avläsning. Lästa värden ersätts aldrig."""
    out = dict(first)
    for key, item in second.items():
        if key != "_seen" and item.get("value") not in (None, "", []) and (out.get(key) or {}).get("value") in (None, "", []):
            out[key] = item
    return out
