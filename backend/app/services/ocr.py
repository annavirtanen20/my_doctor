"""
Распознавание текста на сканах и фото бланков (Tesseract, русский + английский).

Всё происходит на нашем сервере и в памяти: картинка никуда не уходит, а распознанный
текст потом проходит тот же PII-фильтр, что и обычный PDF. Наружу (в модели) попадает
только очищенный текст.

Если Tesseract не установлен (например, при локальном запуске без Docker),
распознавание просто выключено, и скан без текстового слоя не принимается, как раньше.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
import logging
import os
import re
import shutil
import subprocess
import threading
from typing import Iterator

# Защита от картинок-«бомб»: читается при импорте cv2, поэтому стоит до него
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(100_000_000))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pymupdf as fitz  # noqa: E402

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


@dataclass(frozen=True)
class Recognized:
    """Два независимых прочтения одной картинки. Расхождение в цифрах = человек проверяет сам."""

    text: str = ""
    # Второе прочтение нужно только для сверки чисел: его не храним и никуда не отправляем
    check_text: str = ""


# Длинная сторона картинки перед распознаванием. На фото бланка 1440×1920 строчные буквы
# слишком мелкие для Tesseract (запятая терялась: «4,85» читалось как «485»), после увеличения вдвое читаются верно.
_MAIN_LONG_SIDE = 3840
_CHECK_LONG_SIDE = 4800
_TESSERACT_TIMEOUT_SECONDS = 60


def decode_image(raw: bytes) -> np.ndarray:
    """
    Открывает JPEG, PNG, WebP, BMP, GIF в BGR и поворачивает по EXIF. PyMuPDF не умеет WebP,
    поэтому основной декодер — OpenCV. ValueError, если это не картинка.
    """
    data = np.frombuffer(raw, np.uint8)
    img = None
    if data.size:
        try:
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if img is not None:
                full = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
                if full is not None and full.dtype == np.uint8 and full.ndim == 3 and full.shape[2] == 4:
                    # Прозрачный фон считаем белым, иначе чёрный текст окажется на чёрном
                    alpha = full[:, :, 3:].astype(np.float32) / 255
                    img = (full[:, :, :3] * alpha + 255 * (1 - alpha)).astype(np.uint8)
        except cv2.error:
            img = None
    if img is None:
        try:
            pix = fitz.Pixmap(raw)
            if pix.alpha or pix.colorspace is None or pix.colorspace.n != 3:
                pix = fitz.Pixmap(fitz.csRGB, pix, 0)
        except Exception as exc:
            raise ValueError("Не удалось открыть картинку") from exc
        img = _pixmap_to_bgr(pix)
    return img


def _pixmap_to_bgr(pix: "fitz.Pixmap") -> np.ndarray:
    rows = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)
    rgb = rows[:, : pix.width * 3].reshape(pix.height, pix.width, 3)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _prepare(gray: np.ndarray, long_side: int) -> np.ndarray:
    """Увеличивает снимок и выравнивает фон: тень и серая бумага становятся белыми."""
    scale = long_side / max(gray.shape)
    # Мелкие картинки не раздуваем больше чем втрое: чётче они не станут
    scale = min(scale, 3.0)
    interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    img = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=interp)
    background = cv2.medianBlur(cv2.dilate(img, np.ones((15, 15), np.uint8)), 41)
    return cv2.normalize(255 - cv2.absdiff(img, background), None, 0, 255, cv2.NORM_MINMAX)


def _without_table_lines(img: np.ndarray) -> np.ndarray:
    """Стирает линейки таблицы: у края строки они сливаются с буквами."""
    ink = cv2.adaptiveThreshold(255 - img, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 31, -10)
    length = max(20, img.shape[1] // 25)
    lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, length), np.uint8)) | cv2.morphologyEx(
        ink, cv2.MORPH_OPEN, np.ones((length, 1), np.uint8)
    )
    out = img.copy()
    out[cv2.dilate(lines, np.ones((3, 3), np.uint8)) > 0] = 255
    return out


def _tesseract(img: np.ndarray, psm: int) -> str:
    """Картинка передаётся через stdin: на диск ничего не пишем."""
    ok, png = cv2.imencode(".png", img)
    if not ok:
        return ""
    done = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", OCR_LANGUAGE, "--psm", str(psm), "--dpi", str(OCR_DPI)],
        input=png.tobytes(),
        capture_output=True,
        timeout=_TESSERACT_TIMEOUT_SECONDS,
        # Два прочтения идут одновременно: каждому по половине ядер
        env={**os.environ, "OMP_THREAD_LIMIT": "2"},
        check=True,
    )
    return done.stdout.decode("utf-8", errors="replace")


# Степени и «/л» Tesseract читает латиницей или теряет: «*10°9/n», «*10412/n», «г/п», «ммольл»
_UNIT_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<![\d.,])[*xх×]?\s?10[°^\"'`*4]{0,2}(9|12)\s?/\s?[nпл](?!\w)"), r"*10^\1/л"),
    (re.compile(r"(?<!\w)[га]/п(?!\w)"), "г/л"),
    (re.compile(r"(?<!\w)(мк|м)г/п(?!\w)"), r"\1г/л"),
    (re.compile(r"(?<!\w)(мк|м|н|п)мол[ьы]/?[лпnм](?!\w)"), r"\1моль/л"),
    (re.compile(r"(?<!\w)(н|п|м)г/?мл(?!\w)"), r"\1г/мл"),
    # «0, 1-0,85»: лишний пробел после запятой в начале диапазона
    (re.compile(r"(?<![\d.,])(\d),\s(\d+\s?[-–—]\s?\d)"), r"\1,\2"),
    # Графическая шкала «(*--)», «(-*-)», «*(---)» рядом со значением: это не часть числа
    (re.compile(r"(?<!\S)\*?\(?[-–—*=]{2,4}\)?\*?(?=\s|\*10|$)"), " "),
    # «% «6-159», «= 3,1-9»: мусор от линеек перед нормой
    (re.compile(r"(?<=\s)[«=_]+\s*(?=\d+(?:[.,]\d+)?\s?[-–—]\s?\d)"), ""),
]


def _tidy(text: str) -> str:
    for pattern, repl in _UNIT_FIXES:
        text = pattern.sub(repl, text)
    return text


def recognize(img: np.ndarray) -> Recognized:
    """Дважды читает картинку: основное прочтение и независимое, для сверки цифр."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    with ThreadPoolExecutor(max_workers=2) as pool:
        main = pool.submit(lambda: _tesseract(_prepare(gray, _MAIN_LONG_SIDE), 4))
        check = pool.submit(lambda: _tesseract(_without_table_lines(_prepare(gray, _CHECK_LONG_SIDE)), 6))
        return Recognized(_tidy(main.result()), _tidy(check.result()))


class OcrBusy(RuntimeError):
    """
    Фото не прочитано не из-за снимка: очередь слишком длинная или Tesseract не уложился во время.
    Наследуем не ValueError, и ловить как «плохое фото» нельзя: иначе человеку советуют переснять бланк,
    а фото документа из жалобы ушло бы моделям картинкой, вместе с ФИО.
    """


# Одно чтение уже занимает все 4 ядра (два процесса Tesseract по 2 потока). Восемь одновременных
# чтений мешали друг другу так, что ни одно не укладывалось во время, поэтому читаем по одному.
_ocr_slot = threading.BoundedSemaphore(1)
OCR_QUEUE_WAIT_SECONDS = 60.0


@contextmanager
def _ocr_queue() -> Iterator[None]:
    if not _ocr_slot.acquire(timeout=OCR_QUEUE_WAIT_SECONDS):
        logger.warning("OCR queue is full")
        raise OcrBusy("queue")
    try:
        yield
    except subprocess.TimeoutExpired as exc:
        logger.warning("OCR timed out")
        raise OcrBusy("timeout") from exc
    finally:
        _ocr_slot.release()


def ocr_pdf_page(page: "fitz.Page") -> Recognized:
    """Распознаёт одну страницу PDF. Пустой результат, если OCR недоступен или не удался."""
    if not ocr_available():
        return Recognized()
    try:
        with _ocr_queue():
            return recognize(_pixmap_to_bgr(page.get_pixmap(dpi=OCR_DPI, colorspace=fitz.csRGB, alpha=False)))
    except OcrBusy:
        raise
    except Exception as exc:  # битая страница или сбой tesseract не должны ронять загрузку
        logger.warning("OCR failed on page %s: %s", page.number, type(exc).__name__)
        return Recognized()


def ocr_image_bytes(raw: bytes) -> Recognized:
    """Распознаёт текст на фото (JPEG/PNG/WebP...). Пустой результат, если не получилось."""
    if not ocr_available():
        return Recognized()
    try:
        with _ocr_queue():
            return recognize(decode_image(raw))
    except OcrBusy:
        raise
    except Exception as exc:
        logger.warning("OCR failed on image: %s", type(exc).__name__)
        return Recognized()


def ocr_image_plain(raw: bytes) -> str:
    """
    Быстрое чтение без обработки снимка: только чтобы понять, документ ли на фото.
    Выравнивание фона усиливает фактуру кожи, и на фото сыпи появились бы лишние «слова».
    Сбой чтения не означает «это не документ», поэтому здесь OcrBusy, а не пустая строка.
    """
    if not ocr_available():
        return ""
    img = decode_image(raw)
    try:
        with _ocr_queue():
            return _tesseract(img, 3)
    except OcrBusy:
        raise
    except Exception as exc:
        logger.warning("OCR failed on image: %s", type(exc).__name__)
        raise OcrBusy("failed") from exc
