"""
Распознавание текста на сканах и фото бланков (Tesseract, русский + английский).

Всё происходит на нашем сервере и в памяти: картинка никуда не уходит, а распознанный
текст потом проходит тот же PII-фильтр, что и обычный PDF. Наружу (в модели) попадает
только очищенный текст.

Если Tesseract не установлен (например, при локальном запуске без Docker),
распознавание просто выключено, и скан без текстового слоя не принимается, как раньше.
"""
from __future__ import annotations

from functools import lru_cache
import logging
import shutil

import pymupdf as fitz

logger = logging.getLogger("ocr")

OCR_LANGUAGE = "rus+eng"
OCR_DPI = 300
# Страница считается «сканом», если в её текстовом слое меньше стольких букв и цифр
MIN_TEXT_LAYER_CHARS = 25
# Ограничение, чтобы большой скан не занял сервер на минуты (~2–4 с на страницу)
MAX_OCR_PAGES = 10


@lru_cache(maxsize=1)
def tessdata_dir() -> str | None:
    if not shutil.which("tesseract"):
        return None
    try:
        return fitz.get_tessdata() or None
    except Exception:
        return None


def ocr_available() -> bool:
    return tessdata_dir() is not None


def _meaningful_len(text: str) -> int:
    return sum(ch.isalnum() for ch in text)


def page_needs_ocr(text: str) -> bool:
    return _meaningful_len(text) < MIN_TEXT_LAYER_CHARS


def ocr_pdf_page(page: "fitz.Page") -> str:
    """Распознаёт одну страницу PDF. Пустая строка, если OCR недоступен или не удался."""
    tessdata = tessdata_dir()
    if not tessdata:
        return ""
    try:
        tp = page.get_textpage_ocr(language=OCR_LANGUAGE, dpi=OCR_DPI, full=True, tessdata=tessdata)
        return page.get_text("text", textpage=tp)
    except Exception as exc:  # битая страница или сбой tesseract не должны ронять загрузку
        logger.warning("OCR failed on page %s: %s", page.number, type(exc).__name__)
        return ""


def ocr_image_bytes(raw: bytes) -> str:
    """Распознаёт текст на фото (JPEG/PNG/WebP...). Пустая строка, если не получилось."""
    tessdata = tessdata_dir()
    if not tessdata:
        return ""
    try:
        pix = fitz.Pixmap(raw)
        if pix.alpha or pix.colorspace is None or pix.colorspace.n != 3:
            pix = fitz.Pixmap(fitz.csRGB, pix, 0)
        pdf_bytes = pix.pdfocr_tobytes(language=OCR_LANGUAGE, tessdata=tessdata)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            return "\n".join(page.get_text("text") for page in doc)
    except Exception as exc:
        logger.warning("OCR failed on image: %s", type(exc).__name__)
        return ""
