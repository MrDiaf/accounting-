"""Bildbehandling på arbetskopior (3.6). Originalfilen öppnas aldrig för skrivning."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

MIN_SIDE, MAX_SIDE = 1500, 2400


@dataclass
class Edits:
    """Hennes manuella justeringar. Koordinater är andelar (0–1) av bilden."""
    rotate: int = 0                     # grader medurs, 0/90/180/270
    brightness: int = 0                 # -100..100
    contrast: int = 0                   # -100..100
    crop: list | None = None            # [x0, y0, x1, y1] i den roterade bilden
    corners: list | None = None         # fyra hörn för perspektiv, i den roterade bilden
    auto: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


def load_image(path: Path, frame: int = 0) -> np.ndarray:
    if Path(path).suffix.lower() in (".heic", ".heif"):
        import pillow_heif
        pillow_heif.register_heif_opener()
    with Image.open(path) as im:
        if frame:
            im.seek(frame)
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P", "PA"):
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
        return np.asarray(im.convert("RGB"))[:, :, ::-1].copy()


def _order(points) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32)
    total, diff = pts.sum(1), np.diff(pts, axis=1)[:, 0]
    return np.float32([pts[total.argmin()], pts[diff.argmin()], pts[total.argmax()], pts[diff.argmax()]])


def warp(img: np.ndarray, corners) -> np.ndarray:
    quad = _order(corners)
    a, b, c, d = quad
    width = int(max(np.linalg.norm(b - a), np.linalg.norm(c - d)))
    height = int(max(np.linalg.norm(d - a), np.linalg.norm(c - b)))
    if width < 20 or height < 20:
        return img
    target = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(quad, target), (width, height),
                               borderValue=(255, 255, 255))


def find_document(img: np.ndarray):
    """Fyra hörn om ett ljust papper tydligt avtecknar sig mot en mörk bakgrund, annars None.

    Medvetet försiktig: en felaktig beskärning tar bort uppgifter, en utebliven gör det inte.
    """
    scale = 600 / max(img.shape[:2])
    gray = cv2.cvtColor(cv2.resize(img, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
    level, mask = cv2.threshold(cv2.GaussianBlur(gray, (7, 7), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    best = max(contours, key=cv2.contourArea)
    share = cv2.contourArea(best) / gray.size
    if not 0.25 < share < 0.93:
        return None
    quad = cv2.approxPolyDP(best, 0.02 * cv2.arcLength(best, True), True)
    if len(quad) != 4 or not cv2.isContourConvex(quad):
        return None
    if cv2.contourArea(quad) and cv2.contourArea(best) / cv2.contourArea(quad) < 0.93:
        return None
    inside = np.zeros_like(gray)
    cv2.fillConvexPoly(inside, quad, 255)
    if gray[inside > 0].mean() - gray[inside == 0].mean() < 60:
        return None
    return (quad.reshape(4, 2) / scale).tolist()


def flatten_light(gray: np.ndarray) -> np.ndarray:
    """Jämna ut skuggor genom att dividera med den uppskattade bakgrunden."""
    small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    background = cv2.medianBlur(cv2.dilate(small, np.ones((7, 7), np.uint8)), 21)
    background = cv2.resize(background, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
    return cv2.divide(gray, np.maximum(background, 1), scale=245)


def resize_for_ocr(img: np.ndarray) -> np.ndarray:
    longest = max(img.shape[:2])
    if longest < MIN_SIDE:
        factor, method = 1536 / longest, cv2.INTER_CUBIC
    elif longest > MAX_SIDE:
        factor, method = MAX_SIDE / longest, cv2.INTER_AREA
    else:
        return img
    return cv2.resize(img, None, fx=factor, fy=factor, interpolation=method)


def apply_edits(img: np.ndarray, edits: Edits, resize: bool = True) -> np.ndarray:
    """Synlig arbetsbild i färg: rotation, perspektiv, beskärning, ljus och storlek."""
    turns = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
    if edits.rotate % 360 in turns:
        img = cv2.rotate(img, turns[edits.rotate % 360])
    height, width = img.shape[:2]
    if edits.corners:
        img = warp(img, [(x * width, y * height) for x, y in edits.corners])
    elif edits.crop:
        x0, y0, x1, y1 = edits.crop
        part = img[int(y0 * height):int(y1 * height), int(x0 * width):int(x1 * width)]
        img = part if min(part.shape[:2]) >= 10 else img
    elif edits.auto and (corners := find_document(img)):
        img = warp(img, corners)
    if edits.brightness or edits.contrast:
        factor = 1 + edits.contrast / 100
        img = cv2.convertScaleAbs(img, alpha=factor, beta=edits.brightness * 1.28 + 128 * (1 - factor))
    return resize_for_ocr(img) if resize or max(img.shape[:2]) > MAX_SIDE else img


def ocr_input(img: np.ndarray, auto: bool = True) -> np.ndarray:
    """Gråbild till OCR. Den röda kanalen döljer röda stämplar och röda pennanteckningar."""
    gray = img[:, :, 2]
    if auto:
        gray = flatten_light(gray)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def encode_png(img: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("Bilden kunde inte kodas")
    return data.tobytes()
