"""OCR service: PDF/image in, text + word boxes with confidence out.

Pipeline per page: (PDF -> image via pdf2image) -> grayscale -> deskew -> denoise ->
adaptive threshold -> pytesseract.image_to_data (lang eng+ara).
"""

from __future__ import annotations

import io
import re
from collections import defaultdict

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps
from pytesseract import Output

from ..schemas import OcrResult, WordBox
from . import _tools

PDF_DPI = 300
MAX_PAGES = 10
PSM = 6  # assume a uniform block of text; works well for invoice bodies and tables
MAX_SKEW_DEG = 10.0
SKEW_STEP_DEG = 0.25
MIN_SKEW_TO_FIX = 0.3
DENOISE_STRENGTH = 8
THRESHOLD_BLOCK = 31
THRESHOLD_C = 15
MAX_SIDE_PX = 5000


class OcrError(RuntimeError):
    """``code`` is a stable identifier the UI/API maps to a translated message."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---- loading ---------------------------------------------------------------


def load_pages(data: bytes, poppler_path: str | None = None) -> list[Image.Image]:
    if data[:5] == b"%PDF-":
        from pdf2image import convert_from_bytes
        from pdf2image.exceptions import (
            PDFInfoNotInstalledError,
            PDFPageCountError,
            PDFSyntaxError,
        )

        try:
            return convert_from_bytes(
                data, dpi=PDF_DPI, last_page=MAX_PAGES, poppler_path=poppler_path
            )
        except PDFInfoNotInstalledError as exc:
            raise OcrError("poppler_missing") from exc
        except (PDFPageCountError, PDFSyntaxError) as exc:
            raise OcrError("unreadable_file") from exc

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        return [ImageOps.exif_transpose(image).convert("RGB")]
    except Exception as exc:  # PIL raises several types for bad input
        raise OcrError("unsupported_file") from exc


# ---- preprocessing ---------------------------------------------------------


def to_gray(image: Image.Image) -> np.ndarray:
    rgb = np.array(image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    longest = max(gray.shape)
    if longest > MAX_SIDE_PX:
        scale = MAX_SIDE_PX / longest
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return gray


def estimate_skew(gray: np.ndarray) -> float:
    """Rotation (degrees, cv2 convention) that best aligns text rows horizontally.

    Maximises the variance of the horizontal projection profile: aligned text rows give
    sharp peaks. Returns the correction to APPLY with ``rotate``.
    """
    h, w = gray.shape
    if max(h, w) > 800:
        s = 800 / max(h, w)
        gray = cv2.resize(gray, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
        h, w = gray.shape
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    if cv2.countNonZero(ink) < 50:
        return 0.0

    best_angle, best_score = 0.0, -1.0
    center = (w / 2, h / 2)
    for angle in np.arange(-MAX_SKEW_DEG, MAX_SKEW_DEG + SKEW_STEP_DEG, SKEW_STEP_DEG):
        matrix = cv2.getRotationMatrix2D(center, float(angle), 1.0)
        rotated = cv2.warpAffine(ink, matrix, (w, h), flags=cv2.INTER_NEAREST)
        score = float(np.var(rotated.sum(axis=1, dtype=np.float64)))
        if score > best_score:
            best_angle, best_score = float(angle), score
    return best_angle


def rotate(gray: np.ndarray, angle: float) -> np.ndarray:
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(
        gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
    )


def deskew(gray: np.ndarray) -> np.ndarray:
    angle = estimate_skew(gray)
    return gray if abs(angle) < MIN_SKEW_TO_FIX else rotate(gray, angle)


def denoise(gray: np.ndarray) -> np.ndarray:
    return cv2.fastNlMeansDenoising(gray, None, h=DENOISE_STRENGTH, templateWindowSize=7, searchWindowSize=15)


def binarize(gray: np.ndarray) -> np.ndarray:
    return cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, THRESHOLD_BLOCK, THRESHOLD_C
    )


def preprocess(image: Image.Image) -> np.ndarray:
    """grayscale -> deskew -> denoise -> adaptive threshold."""
    return binarize(denoise(deskew(to_gray(image))))


# ---- recognition -----------------------------------------------------------


def _configure(langs: str, tesseract_cmd: str | None) -> None:
    cmd = _tools.find_tesseract(tesseract_cmd)
    if cmd is None:
        raise OcrError("tesseract_missing")
    pytesseract.pytesseract.tesseract_cmd = cmd
    _tools.ensure_tessdata()
    try:
        available = set(pytesseract.get_languages(config=""))
    except pytesseract.TesseractError as exc:
        raise OcrError("tesseract_missing") from exc
    missing = set(langs.split("+")) - available
    if missing:
        raise OcrError("language_missing:" + ",".join(sorted(missing)))


def _page_words(binary: np.ndarray, langs: str, page: int) -> list[WordBox]:
    data = pytesseract.image_to_data(
        binary, lang=langs, config=f"--psm {PSM}", output_type=Output.DICT
    )
    words: list[WordBox] = []
    for i, raw in enumerate(data["text"]):
        text = (raw or "").strip()
        conf = float(data["conf"][i])  # OCR confidence, not money
        if not text or conf < 0:
            continue
        words.append(
            WordBox(
                text=text,
                conf=min(conf, 100.0) / 100.0,
                left=int(data["left"][i]),
                top=int(data["top"][i]),
                width=int(data["width"][i]),
                height=int(data["height"][i]),
                page=page,
                block=int(data["block_num"][i]),
                par=int(data["par_num"][i]),
                line=int(data["line_num"][i]),
            )
        )
    return words


_ARABIC_LETTER = re.compile("[\u0621-\u064a\u066e-\u06ef\u06fa-\u06ff\u0750-\u077f]")
_LATIN_LETTER = re.compile("[A-Za-z]")


def logical_line(texts: list[str]) -> str:
    """Visual (left-to-right) word order -> logical reading order for one line.

    Tesseract emits words left to right even for Arabic, so an Arabic phrase comes out
    reversed ("INV-88 الفاتورة رقم"). Arabic runs are reversed back; when the line is
    mostly Arabic, the order of the runs is mirrored too. Digits/Latin stay left-to-right.
    """
    arabic = [bool(_ARABIC_LETTER.search(t)) for t in texts]
    latin_words = sum(1 for t, a in zip(texts, arabic) if not a and _LATIN_LETTER.search(t))
    runs: list[tuple[bool, list[str]]] = []
    for text, is_ar in zip(texts, arabic):
        if runs and runs[-1][0] == is_ar:
            runs[-1][1].append(text)
        else:
            runs.append((is_ar, [text]))
    runs = [(is_ar, ts[::-1] if is_ar else ts) for is_ar, ts in runs]
    if sum(arabic) > latin_words:  # right-to-left base direction
        runs.reverse()
    return " ".join(" ".join(ts) for _, ts in runs)


def words_to_text(words: list[WordBox]) -> str:
    """Rebuild reading-order text from word boxes (page, then top-to-bottom lines)."""
    groups: dict[tuple[int, int, int, int], list[WordBox]] = defaultdict(list)
    for w in words:
        groups[(w.page, w.block, w.par, w.line)].append(w)
    ordered = sorted(groups.values(), key=lambda g: (g[0].page, min(w.top for w in g), min(w.left for w in g)))
    return "\n".join(
        logical_line([w.text for w in sorted(g, key=lambda w: w.left)]) for g in ordered
    )


def run_ocr(
    data: bytes,
    *,
    langs: str = "eng+ara",
    tesseract_cmd: str | None = None,
    poppler_path: str | None = None,
) -> OcrResult:
    _configure(langs, tesseract_cmd)
    pages = load_pages(data, _tools.find_poppler(poppler_path))
    words: list[WordBox] = []
    for index, image in enumerate(pages):
        words.extend(_page_words(preprocess(image), langs, index))
    mean = sum(w.conf for w in words) / len(words) if words else 0.0
    return OcrResult(
        text=words_to_text(words),
        words=words,
        pages=len(pages),
        mean_confidence=round(mean, 4),
        lang=langs,
    )
