"""Open an untrusted file and return positioned text for each page.

This module only ever runs inside the short-lived child process (see sandbox.py).
Coordinates are fractions of the upright page: x0, y0, x1, y1 from the top-left.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

import pypdfium2 as pdfium
from PIL import Image, ImageOps

OCR_DPI = 200
PREVIEW_DPI = 150
MIN_NATIVE_CHARACTERS = 40


class Unreadable(Exception):
    """The file cannot be processed. `code` is shown to the user."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Span:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    score: float | None = None
    # Native text keeps its individual words so evidence can point at just the value.
    words: list["Span"] = field(default_factory=list)

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def middle(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class PageText:
    index: int
    width: float
    height: float
    rotation: int
    source: str  # "native" or "ocr"
    skew: float  # degrees; used to follow tilted rows, never to move the evidence
    spans: list[Span]
    image: Image.Image

    @property
    def mean_score(self) -> float | None:
        scores = [s.score for s in self.spans if s.score is not None]
        return sum(scores) / len(scores) if scores else None


def inspect(path: Path, mime: str, max_pages: int, max_pixels: int) -> int:
    """Cheap safety check before a file is accepted. Returns the page count."""
    if mime == "application/pdf":
        pdf = _open_pdf(path)
        pages = len(pdf)
        if pages == 0:
            raise Unreadable("EMPTY_FILE")
        if pages > max_pages:
            raise Unreadable("TOO_MANY_PAGES")
        for page in pdf:
            width, height = page.get_size()
            if width * height * (OCR_DPI / 72) ** 2 > max_pixels:
                raise Unreadable("PAGE_TOO_LARGE")
        return pages
    _open_image(path, max_pixels)
    return 1


def read(path: Path, mime: str, max_pages: int, max_pixels: int) -> list[PageText]:
    inspect(path, mime, max_pages, max_pixels)
    if mime != "application/pdf":
        image = _open_image(path, max_pixels)
        return [_ocr_page(0, image, 0)]

    import pdfplumber  # slow to load, and not needed when only inspecting an upload

    pages = []
    pdf = _open_pdf(path)
    with pdfplumber.open(path) as text_layer:
        for index, page in enumerate(pdf):
            words = _native_words(text_layer.pages[index])
            rotation = page.get_rotation()
            if words:
                width, height = page.get_size()
                image = page.render(scale=PREVIEW_DPI / 72).to_pil().convert("RGB")
                spans = [_fraction(s, width, height) for s in _join_words(words)]
                pages.append(PageText(index, width, height, rotation, "native", 0.0, spans, image))
            else:
                image = page.render(scale=OCR_DPI / 72).to_pil().convert("RGB")
                pages.append(_ocr_page(index, image, rotation))
    return pages


def turned(page: PageText, degrees: int) -> PageText:
    """The same scan read again after turning it clockwise."""
    return _ocr_page(page.index, page.image.rotate(-degrees, expand=True), (page.rotation + degrees) % 360)


def _open_pdf(path: Path) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(path)
    except pdfium.PdfiumError as error:
        locked = "password" in str(error).lower() or "security" in str(error).lower()
        raise Unreadable("ENCRYPTED_PDF" if locked else "CORRUPT_FILE") from None


def _open_image(path: Path, max_pixels: int) -> Image.Image:
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(path, formats=["PNG", "JPEG"]) as image:
            if image.width * image.height > max_pixels:
                raise Unreadable("PAGE_TOO_LARGE")
            return ImageOps.exif_transpose(image).convert("RGB")
    except Unreadable:
        raise
    except Image.DecompressionBombError:
        raise Unreadable("PAGE_TOO_LARGE") from None
    except Exception:
        raise Unreadable("CORRUPT_FILE") from None


def _native_words(page) -> list[Span]:
    """Words from the PDF's own text, or nothing when that text is too thin or garbled to trust."""
    words = [
        Span(w["text"], w["x0"], w["top"], w["x1"], w["bottom"])
        for w in page.extract_words(use_text_flow=False, keep_blank_chars=False)
    ]
    text = "".join(w.text for w in words)
    if len(text) < MIN_NATIVE_CHARACTERS or text.count("(cid:") > len(words) * 0.05 or "\ufffd" in text:
        return []
    return words


def _join_words(words: list[Span]) -> list[Span]:
    """Join neighbouring words into phrases, the same shape OCR returns."""
    joined: list[Span] = []
    for word in sorted(words, key=lambda w: (round(w.middle / 3), w.x0)):
        last = joined[-1] if joined else None
        near = (last and abs(last.middle - word.middle) < 0.4 * max(last.height, word.height)
                and -1 <= word.x0 - last.x1 < 0.65 * word.height)
        if near:
            last.text += " " + word.text
            last.x1, last.y0, last.y1 = word.x1, min(last.y0, word.y0), max(last.y1, word.y1)
            last.words.append(word)
        else:
            joined.append(Span(word.text, word.x0, word.y0, word.x1, word.y1, words=[word]))
    return joined


def _fraction(span: Span, width: float, height: float) -> Span:
    return Span(span.text, span.x0 / width, span.y0 / height, span.x1 / width, span.y1 / height, span.score,
                [_fraction(w, width, height) for w in span.words])


_engine = None


def _ocr(image: Image.Image):
    global _engine
    if _engine is None:
        from rapidocr import RapidOCR

        # Without the step that turns single phrases around: it made "SON" out of "NOS". Whole pages are turned in understand.py.
        _engine = RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False})
    import numpy

    return _engine(numpy.asarray(image)[:, :, ::-1])


def _ocr_page(index: int, image: Image.Image, rotation: int) -> PageText:
    width, height = image.size
    result = _ocr(image)
    spans, angles = [], []
    if result.boxes is not None:
        for box, text, score in zip(result.boxes, result.txts, result.scores):
            xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
            if text.strip():
                spans.append(Span(text.strip(), max(min(xs), 0) / width, max(min(ys), 0) / height,
                                  min(max(xs) / width, 1), min(max(ys) / height, 1), float(score)))
            if xs[1] - xs[0] > 120:  # long text gives a dependable angle
                angles.append(math.degrees(math.atan2(ys[1] - ys[0], xs[1] - xs[0])))
    return PageText(index, width, height, rotation, "ocr", median(angles) if angles else 0.0, spans, image)
