"""OCR i en egen process.

Modellen ligger kvar i minnet mellan dokumenten (3.4). Processen kan avbrytas mitt i en
beräkning utan att gränssnittet påverkas, och startas då om (3.3).
"""
from __future__ import annotations

import multiprocessing as mp
import threading
import time


class OcrCancelled(Exception):
    pass


class OcrTimeout(Exception):
    pass


class OcrError(Exception):
    pass


def _serve(pipe, models, thai):
    try:
        from accountant.ocr.engine import RapidEngine
        engine = RapidEngine(models, thai)
        pipe.send(("ready", engine.name))
    except Exception as exc:
        pipe.send(("failed", type(exc).__name__))
        return
    while True:
        try:
            img = pipe.recv()
        except EOFError:
            return
        if img is None:
            return
        try:
            pipe.send(("ok", engine.read(img)))
        except Exception as exc:
            pipe.send(("failed", type(exc).__name__))


class OcrWorker:
    def __init__(self, models: str | None = None, thai: bool = False):
        self.models, self.thai = models, thai
        self.engine = ""
        self._proc = self._pipe = None
        self._cancel = threading.Event()
        self._lock = threading.RLock()

    def start(self) -> None:
        with self._lock:
            if self._proc and self._proc.is_alive():
                return
            ctx = mp.get_context("spawn")
            self._pipe, child = ctx.Pipe()
            self._proc = ctx.Process(target=_serve, args=(child, self.models, self.thai), daemon=True)
            self._proc.start()
            child.close()
            self.engine = ""

    def _wait(self, deadline: float):
        while not self._pipe.poll(0.1):
            if self._cancel.is_set():
                self.stop()
                raise OcrCancelled
            if time.monotonic() > deadline:
                self.stop()
                raise OcrTimeout
            if not self._proc.is_alive():
                self.stop()
                raise OcrError("OCR-processen avslutades")
        try:
            kind, value = self._pipe.recv()
        except (EOFError, OSError):
            self.stop()
            raise OcrError("OCR-processen avslutades") from None
        if kind == "failed":
            raise OcrError(value)
        return value

    def begin(self) -> None:
        """Nollställ en tidigare avbrytning innan ett nytt dokument läses."""
        self._cancel.clear()

    def read(self, img, deadline: float):
        with self._lock:
            if self._cancel.is_set():
                raise OcrCancelled
            self.start()
            if not self.engine:
                self.engine = self._wait(deadline)
            self._pipe.send(img)
            return self._wait(deadline)

    def cancel(self) -> None:
        self._cancel.set()

    def stop(self) -> None:
        proc, pipe, self._proc, self._pipe, self.engine = self._proc, self._pipe, None, None, ""
        if pipe:
            pipe.close()
        if proc and proc.is_alive():
            proc.terminate()
            proc.join(3)
            if proc.is_alive():
                proc.kill()
                proc.join(3)
