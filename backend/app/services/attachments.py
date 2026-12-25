"""
Вложения к жалобе («+» под полем симптомов): фото, кадры из видео, PDF и текст.

Принципы приватности:
- Ничего не пишем на диск и в базу: файл обрабатывается в памяти и возвращается клиенту
  в обезличенном виде, а клиент присылает его обратно вместе с запросом консилиума.
- Фото перекодируются заново (PyMuPDF → JPEG): EXIF, геометки, модель камеры и прочие
  метаданные при этом теряются, большие снимки уменьшаются.
- Из PDF и текста извлекается только текст и прогоняется через PII-фильтр.
  Скан без текстового слоя распознаётся на нашем сервере (Tesseract), см. app/services/ocr.py.
- Видео на сервер не приходит: браузер сам вынимает несколько кадров и шлёт их как фото.
"""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

import pymupdf as fitz

import re

from app.core.config import is_local_dev
from app.services.ocr import OcrBusy, decode_image, ocr_available, ocr_image_bytes, ocr_image_plain
from app.services.pii_ner import PiiServiceUnavailable
from app.services.pii_scrubber import scrub_document_text, scrub_ocr_text, scrub_pdf_bytes_in_memory

# Фото считается снимком документа, если OCR нашёл в нём столько слов (от 3 букв).
# На фото сыпи или горла OCR находит 0–3 «слова» мусора, на бланке — десятки.
DOCUMENT_PHOTO_MIN_WORDS = 12
_WORD_RE = re.compile(r"[А-Яа-яЁёA-Za-z]{3,}")


def _photo_document_text(raw: bytes) -> str | None:
    """Если на фото документ (бланк, выписка, рецепт), возвращает его текст; иначе None."""
    if not ocr_available():
        return None
    # OcrBusy не гасим: без прочтения не узнать, есть ли на фото ФИО, и картинку отправлять нельзя
    plain = ocr_image_plain(raw)
    if len(_WORD_RE.findall(plain)) < DOCUMENT_PHOTO_MIN_WORDS:
        return None
    # Это документ: читаем ещё раз, с выравниванием фона и увеличением
    return ocr_image_bytes(raw).text.strip() or plain

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_IMAGE_SIDE = 1600
JPEG_QUALITY = 82
MAX_DOC_TEXT_CHARS = 6000
MAX_ATTACHMENTS = 5
# Ограничение на уже обработанный снимок, который клиент присылает обратно
MAX_PREPARED_IMAGE_BYTES = 2 * 1024 * 1024

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
TEXT_EXTENSIONS = (".txt",)


class AttachmentError(ValueError):
    """Понятная пользователю причина, почему файл не принят."""


@dataclass
class PreparedImage:
    data_base64: str
    width: int
    height: int


def sanitize_image_bytes(raw: bytes) -> PreparedImage:
    """Декодирует картинку, уменьшает и перекодирует в JPEG без метаданных."""
    try:
        img = decode_image(raw)
    except ValueError as exc:
        raise AttachmentError(
            "Не получилось открыть фото. Подойдут JPEG, PNG или WebP."
        ) from exc

    height, width = img.shape[:2]
    pix = fitz.Pixmap(fitz.csRGB, width, height, img[:, :, ::-1].tobytes(), 0)

    # shrink уменьшает в 2^n раз — грубо, но достаточно, чтобы влезть в лимит
    n = 0
    while max(pix.width, pix.height) / (2 ** n) > MAX_IMAGE_SIDE * 1.4 and n < 5:
        n += 1
    if n:
        pix.shrink(n)

    jpeg = pix.tobytes("jpg", jpg_quality=JPEG_QUALITY)
    return PreparedImage(
        data_base64=base64.b64encode(jpeg).decode("ascii"),
        width=pix.width,
        height=pix.height,
    )


def resanitize_image_base64(data_base64: str) -> PreparedImage:
    """Снимок пришёл обратно от клиента: не доверяем ему и ещё раз чистим."""
    try:
        raw = base64.b64decode(data_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AttachmentError("Повреждённое вложение") from exc
    if len(raw) > MAX_PREPARED_IMAGE_BYTES:
        raise AttachmentError("Фото слишком большое")
    return sanitize_image_bytes(raw)


def detect_kind(filename: str, content_type: str | None) -> str:
    name = filename.lower()
    ctype = (content_type or "").lower()
    if name.endswith(".pdf") or "pdf" in ctype:
        return "pdf"
    if ctype.startswith("image/") or name.endswith(IMAGE_EXTENSIONS):
        if name.endswith((".heic", ".heif")) or "heic" in ctype or "heif" in ctype:
            raise AttachmentError(
                "Формат HEIC пока не поддерживается. Выберите фото через «Фото и видео» "
                "или сохраните его как JPEG."
            )
        return "image"
    if ctype.startswith("video/"):
        raise AttachmentError("Видео обрабатывается прямо в браузере: обновите страницу и попробуйте ещё раз.")
    if name.endswith(TEXT_EXTENSIONS) or ctype.startswith("text/"):
        return "text"
    raise AttachmentError("Можно приложить фото, PDF или текстовый файл.")


def prepare_attachment(filename: str, content_type: str | None, raw: bytes) -> dict:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise AttachmentError("Файл больше 15 МБ")
    if not raw:
        raise AttachmentError("Файл пустой")

    kind = detect_kind(filename, content_type)
    # Имя файла не показываем и не отправляем моделям: в нём бывает фамилия («Иванова_анализы.pdf»)

    if kind == "image":
        if not ocr_available() and not is_local_dev():
            # Без OCR не отличить фото сыпи от фото бланка с ФИО: картинку моделям не отправляем
            raise AttachmentError(
                "Фото сейчас нельзя приложить: на сервере не работает распознавание текста. "
                "Опишите словами, что на снимке, или приложите PDF."
            )
        img = sanitize_image_bytes(raw)
        # Фото документа: на нём ФИО и дата рождения, а с картинки их не вырезать.
        # Поэтому моделям уходит только распознанный и очищенный текст, без самой картинки.
        doc_text = _photo_document_text(base64.b64decode(img.data_base64))
        if doc_text is not None:
            scrub = scrub_ocr_text(doc_text)
            text = scrub.scrubbed_text.strip()
            return {
                "kind": "document",
                "name": "Фото документа (только текст)",
                "text": text[:MAX_DOC_TEXT_CHARS],
                "truncated": len(text) > MAX_DOC_TEXT_CHARS,
                "pii_redacted_count": scrub.redacted_count,
                "ocr_used": True,
                "from_photo": True,
            }
        return {
            "kind": "image",
            "name": "Фото",
            "mime": "image/jpeg",
            "data_base64": img.data_base64,
            "width": img.width,
            "height": img.height,
        }

    if kind == "pdf":
        try:
            _clean, scrub = scrub_pdf_bytes_in_memory(raw)
        except (PiiServiceUnavailable, OcrBusy):
            raise
        except Exception as exc:
            raise AttachmentError("Не получилось прочитать PDF") from exc
    else:
        scrub = scrub_document_text(raw.decode("utf-8", errors="replace"))

    text = scrub.scrubbed_text.strip()
    if not text:
        raise AttachmentError(
            "Не получилось распознать текст в файле. Если это скан, сфотографируйте нужный фрагмент без ФИО."
            if ocr_available()
            else "В файле не нашлось текста. Если это скан, сфотографируйте нужный фрагмент без ФИО."
        )
    return {
        "kind": "document",
        "name": "PDF-документ" if kind == "pdf" else "Текстовый файл",
        "text": text[:MAX_DOC_TEXT_CHARS],
        "truncated": len(text) > MAX_DOC_TEXT_CHARS,
        "pii_redacted_count": scrub.redacted_count,
        "ocr_used": scrub.ocr_pages > 0,
    }
