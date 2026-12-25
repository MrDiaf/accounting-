"""Textrutor -> rader. Fotograferade sidor lutar och lutningen varierar över bilden."""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

import numpy as np


@dataclass
class Cell:
    text: str
    conf: float
    quad: list                      # fyra [x, y], medurs från övre vänstra hörnet
    page: int = 0
    y: float = 0.0                  # radläge efter lutningskorrigering

    @property
    def x0(self): return min(p[0] for p in self.quad)
    @property
    def x1(self): return max(p[0] for p in self.quad)
    @property
    def cy(self): return sum(p[1] for p in self.quad) / 4
    @property
    def cx(self): return sum(p[0] for p in self.quad) / 4
    @property
    def h(self):
        a, _, _, d = self.quad
        return max(1.0, float(np.hypot(d[0] - a[0], d[1] - a[1])))

    @property
    def box(self):
        ys = [p[1] for p in self.quad]
        return [self.page, self.x0, min(ys), self.x1, max(ys)]

    def to_dict(self):
        return {"text": self.text, "conf": round(self.conf, 3), "page": self.page,
                "quad": [[round(float(x), 1), round(float(y), 1)] for x, y in self.quad]}

    @classmethod
    def from_dict(cls, d):
        return cls(d["text"], d["conf"], d["quad"], d.get("page", 0))

    @classmethod
    def rect(cls, text, x0, y0, x1, y1, page=0, conf=1.0):
        return cls(text, conf, [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], page)


@dataclass
class Line:
    cells: list[Cell] = field(default_factory=list)

    @property
    def text(self): return " ".join(c.text for c in self.cells)
    @property
    def y(self): return median(c.y for c in self.cells)
    @property
    def h(self): return median(c.h for c in self.cells)
    @property
    def page(self): return self.cells[0].page


def _local_slopes(cells: list[Cell]) -> dict[int, float]:
    """Textens lutning vid varje ruta, från de närmaste breda rutorna.

    Ett uppslaget pärmblad böjer sig olika mycket i olika delar, så en gemensam
    lutning för hela sidan parar ihop ledord med raden ovanför eller under.
    """
    wide = []
    for c in cells:
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = c.quad
        width = ((bx - ax) + (cx - dx)) / 2
        if width > 3 * c.h:
            wide.append((c.cx, c.cy, ((by - ay) + (cy - dy)) / 2 / width, width))
    if not wide:
        return {id(c): 0.0 for c in cells}
    x, y, s, w = np.array(wide, dtype=float).T
    out = {}
    for c in cells:
        distance = np.hypot((x - c.cx), 1.5 * (y - c.cy))
        near = np.argsort(distance)[:7]
        order = near[np.argsort(s[near])]
        weight = np.cumsum(w[order] / (distance[order] + 4 * c.h))
        out[id(c)] = float(s[order[np.searchsorted(weight, weight[-1] / 2)]])
    return out


def group_lines(cells: list[Cell]) -> list[Line]:
    out: list[Line] = []
    for page in sorted({c.page for c in cells}):
        members = [c for c in cells if c.page == page and c.text.strip()]
        slope = _local_slopes(members)
        middle = (min(c.x0 for c in members) + max(c.x1 for c in members)) / 2

        for c in members:
            c.y = c.cy + (middle - c.cx) * slope[id(c)]
        # Koppla ihop grannar: närmast i höjd först, varje ruta får en vänster- och en högergranne.
        pairs = []
        for a in members:
            for b in members:
                if b.cx <= a.cx or b.x0 < a.x1 - 0.3 * min(a.x1 - a.x0, b.x1 - b.x0):
                    continue
                tilt = (slope[id(a)] + slope[id(b)]) / 2
                gap, size = abs(a.cy + (b.cx - a.cx) * tilt - b.cy), min(max(a.h, b.h), 1.6 * min(a.h, b.h))
                if gap < 0.55 * size:
                    pairs.append((b.x0 - a.x1 + 4 * gap, id(a), id(b)))
        right, left = {}, {}
        for _, a, b in sorted(pairs):
            if a not in right and b not in left:
                right[a], left[b] = b, a
        by_id, lines = {id(c): c for c in members}, []
        for c in members:
            if id(c) in left:
                continue
            chain, key = [c], id(c)
            while key in right:
                key = right[key]
                chain.append(by_id[key])
            lines.append(Line(chain))
        out += sorted(lines, key=lambda l: l.y)
    return out
