"""OCR-motorer bakom ett litet gränssnitt så att motorn kan bytas (3.2).

En motor är en klass med `name` och `read(img) -> [(quad, text, conf)]`.
RapidOCR (PP-OCRv6 i ONNX) följer med pip-paketet, kör på CPU och behöver inget nät.
"""
from __future__ import annotations

import re
from pathlib import Path

THAI = re.compile(r"[\u0e00-\u0e7f]")


class RapidEngine:
    name = "rapidocr-ppocrv6"

    def __init__(self, models: str | None = None, thai: bool = False, threads: int = 0):
        import psutil
        from rapidocr import RapidOCR
        threads = threads or max(1, min(4, psutil.cpu_count(logical=False) or 2))
        params = {"Global.log_level": "error", "Global.max_side_len": 2400,
                  "EngineConfig.onnxruntime.intra_op_num_threads": threads}
        self.main = RapidOCR(params=params)
        self.thai = None
        if thai:
            from rapidocr import LangRec, ModelType, OCRVersion
            self.thai = RapidOCR(params={
                **params, **({"Global.model_root_dir": str(Path(models))} if models else {}),
                "Rec.lang_type": LangRec.TH, "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE})

    @staticmethod
    def _items(result):
        if result.boxes is None:
            return []
        return [(b.tolist(), t, float(s)) for b, t, s in zip(result.boxes, result.txts, result.scores)]

    def read(self, img):
        items = self._items(self.main(img))
        if self.thai:
            items = merge_thai(items, self._items(self.thai(img)))
        return items


def merge_thai(main, thai):
    """Använd den thailändska tolkningen bara för rutor där den faktiskt hittar thaitecken."""
    def centre(quad):
        return sum(p[0] for p in quad) / 4, sum(p[1] for p in quad) / 4

    out, used = [], set()
    for quad, text, conf in main:
        x, y = centre(quad)
        for i, (tq, tt, tc) in enumerate(thai):
            tx, ty = centre(tq)
            if i not in used and abs(tx - x) < 8 and abs(ty - y) < 8:
                used.add(i)
                if len(THAI.findall(tt)) >= 2 and tc > 0.6 and tc >= conf - 0.25:
                    text, conf = tt, tc
                break
        out.append((quad, text, conf))
    out += [t for i, t in enumerate(thai) if i not in used and len(THAI.findall(t[1])) >= 2]
    return out
