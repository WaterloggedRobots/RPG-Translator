"""OCR engines that read Japanese from a screenshot.

* ``windows``: the OCR built into Windows 10/11 (``pip install winocr``). Fast
  and offline; needs the Japanese language's OCR feature installed.
* ``tesseract``: Tesseract with the ``jpn`` language (``pip install pytesseract``
  plus the Tesseract program).
* ``manga-ocr``: a Japanese text model (``pip install manga-ocr``). The most
  accurate on stylised fonts, slower, no positions (box mode only).
"""

from __future__ import annotations

import re
import shutil
import sys
from dataclasses import dataclass

from PIL import Image, ImageOps, ImageStat

from ..text import JP_RE


@dataclass
class Line:
    text: str
    x: int
    y: int
    w: int
    h: int


class OcrError(RuntimeError):
    pass


def clean(text: str) -> str:
    """Remove the spaces OCR puts between Japanese characters."""
    text = re.sub(r"(?<=[^\x00-\x7f])[ \t]+(?=[^\x00-\x7f])", "", text)
    return text.strip()


def prepare(img: Image.Image, scale: int = 2) -> Image.Image:
    """Grey, enlarged, dark text on light background: what OCR reads best."""
    g = img.convert("L")
    if ImageStat.Stat(g).mean[0] < 128:
        g = ImageOps.invert(g)
    g = ImageOps.autocontrast(g)
    if scale != 1:
        g = g.resize((g.width * scale, g.height * scale), Image.LANCZOS)
    # Tesseract misses characters that touch the edge of the image.
    return ImageOps.expand(g, border=PAD, fill=255)


PAD = 16


class OcrEngine:
    name = "?"
    gives_positions = True

    def read(self, img: Image.Image) -> list[Line]:
        raise NotImplementedError


class WindowsOcr(OcrEngine):
    name = "windows"

    def __init__(self, lang: str = "ja"):
        import winocr  # noqa: F401
        self.lang = lang

    def read(self, img):
        import asyncio
        import winocr
        scale = 2 if img.height < 400 else 1
        src = img.convert("RGBA")
        if scale != 1:
            src = src.resize((img.width * scale, img.height * scale), Image.LANCZOS)
        res = asyncio.run(winocr.recognize_pil(src, self.lang))
        lines = []
        for ln in getattr(res, "lines", []) or []:
            words = list(getattr(ln, "words", []) or [])
            if not words:
                continue
            xs = [w.bounding_rect.x for w in words]
            ys = [w.bounding_rect.y for w in words]
            x2 = [w.bounding_rect.x + w.bounding_rect.width for w in words]
            y2 = [w.bounding_rect.y + w.bounding_rect.height for w in words]
            lines.append(Line(clean(ln.text), int(min(xs) / scale), int(min(ys) / scale),
                              int((max(x2) - min(xs)) / scale), int((max(y2) - min(ys)) / scale)))
        return lines


class TesseractOcr(OcrEngine):
    name = "tesseract"

    def __init__(self, lang: str = "jpn"):
        import pytesseract
        if sys.platform == "win32" and not shutil.which("tesseract"):
            default = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            pytesseract.pytesseract.tesseract_cmd = default
        try:
            langs = pytesseract.get_languages(config="")
        except Exception as e:  # tesseract missing
            raise OcrError(f"Tesseract is not installed or not on PATH ({e})") from e
        if lang not in langs:
            raise OcrError(f"Tesseract has no '{lang}' language data; install tesseract-ocr-jpn")
        self.lang = lang
        self.tess = pytesseract

    def read(self, img):
        scale = 2
        g = prepare(img, scale)
        d = self.tess.image_to_data(g, lang=self.lang, config="--psm 6",
                                    output_type=self.tess.Output.DICT)
        groups: dict[tuple, list[int]] = {}
        for i, word in enumerate(d["text"]):
            if word.strip() and float(d["conf"][i]) >= 0:
                key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
                groups.setdefault(key, []).append(i)
        lines = []
        for idx in groups.values():
            text = clean(" ".join(d["text"][i] for i in idx))
            x = min(d["left"][i] for i in idx)
            y = min(d["top"][i] for i in idx)
            x2 = max(d["left"][i] + d["width"][i] for i in idx)
            y2 = max(d["top"][i] + d["height"][i] for i in idx)
            x, y, x2, y2 = (max(0, v - PAD) for v in (x, y, x2, y2))
            lines.append(Line(text, x // scale, y // scale, (x2 - x) // scale, (y2 - y) // scale))
        return lines


class MangaOcr(OcrEngine):
    name = "manga-ocr"
    gives_positions = False

    def __init__(self):
        from manga_ocr import MangaOcr as _M
        self.model = _M()

    def read(self, img):
        text = clean(self.model(img.convert("RGB")))
        return [Line(text, 0, 0, img.width, img.height)] if text else []


def make_ocr(name: str = "auto") -> OcrEngine:
    errors = []
    order = {"auto": ["windows", "tesseract", "manga-ocr"] if sys.platform == "win32"
             else ["tesseract", "manga-ocr"]}.get(name, [name])
    for n in order:
        try:
            if n == "windows":
                return WindowsOcr()
            if n == "tesseract":
                return TesseractOcr()
            if n == "manga-ocr":
                return MangaOcr()
            raise OcrError(f"unknown OCR engine {n!r}")
        except (ImportError, OcrError) as e:
            errors.append(f"{n}: {e}")
    raise OcrError("no OCR engine available:\n  " + "\n  ".join(errors))


def has_jp(s: str) -> bool:
    return bool(JP_RE.search(s))


@dataclass
class Block:
    text: str
    x: int
    y: int
    w: int
    h: int


def group_lines(lines: list[Line]) -> list[Block]:
    """Merge OCR lines into paragraphs (lines close together, overlapping)."""
    lines = sorted((l for l in lines if l.text), key=lambda l: (l.y, l.x))
    blocks: list[list[Line]] = []
    for ln in lines:
        for b in blocks:
            last = b[-1]
            gap = ln.y - (last.y + last.h)
            overlap = min(ln.x + ln.w, max(l.x + l.w for l in b)) - max(ln.x, min(l.x for l in b))
            if -last.h / 2 <= gap <= max(last.h, ln.h) * 0.9 and overlap > -last.h:
                b.append(ln)
                break
        else:
            blocks.append([ln])
    out = []
    for b in blocks:
        x = min(l.x for l in b)
        y = min(l.y for l in b)
        out.append(Block("\n".join(l.text for l in b), x, y,
                         max(l.x + l.w for l in b) - x, max(l.y + l.h for l in b) - y))
    return out
