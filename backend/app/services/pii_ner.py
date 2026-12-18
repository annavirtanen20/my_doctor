"""
Поиск персональных данных локальной моделью (контейнер pii, rubert-base-pii-ner).

Модель находит имена, улицы с номерами домов, телефоны, почту и номера документов
там, где правила бессильны: «Фамилия пациента\\nПетренко», «г Тверь ул Садовая, д 12».
Даты и номера заказов она не знает — их закрывают правила в pii_scrubber.

Текст уходит только в контейнер pii внутри docker-сети без выхода в интернет.
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import re

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class PiiServiceUnavailable(RuntimeError):
    """Модель задана в настройках, но не ответила. Текст наружу в таком случае не отправляем."""


# Метка модели -> (тип для отчёта, заменитель в тексте).
# Страна, регион, город и район не скрываем: «Москва» или «МЗ РФ» человека не выдают,
# а в медицинском тексте такие слова встречаются постоянно.
_LABELS: dict[str, tuple[str, str]] = {
    "LAST_NAME": ("ner_name", "[ФИО СКРЫТО]"),
    "FIRST_NAME": ("ner_name", "[ФИО СКРЫТО]"),
    "MIDDLE_NAME": ("ner_name", "[ФИО СКРЫТО]"),
    "STREET": ("ner_address", "[АДРЕС СКРЫТ]"),
    "HOUSE": ("ner_address", "[АДРЕС СКРЫТ]"),
    "EMAIL": ("ner_contact", "[EMAIL СКРЫТ]"),
    "PHONE": ("ner_contact", "[ТЕЛЕФОН СКРЫТ]"),
    "PASSPORT": ("ner_document", "[ДОКУМЕНТ СКРЫТ]"),
    "INN": ("ner_document", "[ДОКУМЕНТ СКРЫТ]"),
    "SNILS": ("ner_document", "[СНИЛС СКРЫТ]"),
    "OMS": ("ner_document", "[ПОЛИС СКРЫТ]"),
    "CREDIT_CARD": ("ner_document", "[ДОКУМЕНТ СКРЫТ]"),
    "DRIVER_LICENSE": ("ner_document", "[ДОКУМЕНТ СКРЫТ]"),
    "MILITARY_ID": ("ner_document", "[ДОКУМЕНТ СКРЫТ]"),
    "BIRTH_CERTIFICATE": ("ner_document", "[ДОКУМЕНТ СКРЫТ]"),
}

_NAME_LABELS = {"LAST_NAME", "FIRST_NAME", "MIDDLE_NAME"}

# Фамилии в названиях анализов и методов: «Время свёртывания по Сухареву», «СОЭ по Вестергрену».
# Модель принимает их за фамилию пациента, а скрывать их нельзя — пропадёт название показателя.
# Список узкий нарочно: лишняя фамилия в нём — это утечка, а пропущенная — лишь скрытое слово.
_EPONYM_STEMS = (
    "сухарев",
    "вестергрен",
    "панченков",
    "квик",
    "нечипоренк",
    "зимницк",
    "ли-уайт",
    "ли уайт",
    "фридевальд",
    "кокрофт",
    "реберг",
    "романовск",
    "гимз",
    "папаникола",
    "кумбс",
    "манту",
    "вассерман",
    "дьюк",
    "айви",
)

_METHOD_BEFORE = re.compile(
    r"(?:\bпо|\bметод\w*|\bпроб\w*|\bреакци\w*|\bиндекс\w*|\bформул\w*|\bокраск\w*|\bтест\w*|\bмазок)\s*$",
    re.IGNORECASE,
)



@dataclass
class NerSpan:
    start: int
    end: int
    label: str
    kind: str
    placeholder: str


def enabled() -> bool:
    return bool(settings.pii_ner_url.strip())


def _is_eponym(text: str, start: int, end: int) -> bool:
    """Фамилия из названия метода: из списка и сразу после «по», «метод», «проба»...
    Одной фамилии мало: пациентка может оказаться Сухаревой."""
    word = text[start:end].strip().lower()
    if not any(word.startswith(stem) for stem in _EPONYM_STEMS):
        return False
    line_start = text.rfind("\n", 0, start) + 1
    before = text[max(line_start, start - 30):start]
    return bool(_METHOD_BEFORE.search(before))


def detect(text: str) -> list[NerSpan]:
    """Находит ПДн. Без адреса сервиса — пустой список; при сбое — PiiServiceUnavailable."""
    if not enabled() or not text.strip():
        return []
    url = settings.pii_ner_url.rstrip("/") + "/detect"
    try:
        resp = httpx.post(url, json={"text": text}, timeout=settings.pii_ner_timeout_seconds)
        resp.raise_for_status()
        raw = resp.json().get("entities", [])
    except Exception as exc:
        # Текст в журнал не пишем: только тип ошибки
        logger.warning("PII model unavailable: %s", type(exc).__name__)
        raise PiiServiceUnavailable(type(exc).__name__) from exc

    spans: list[NerSpan] = []
    for e in raw:
        label = str(e.get("label", ""))
        if label not in _LABELS:
            continue
        start, end = int(e["start"]), int(e["end"])
        if not (0 <= start < end <= len(text)):
            continue
        # В ответе модели к слову иногда прилипают пробелы
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start >= end:
            continue
        if label in _NAME_LABELS and _is_eponym(text, start, end):
            continue
        kind, placeholder = _LABELS[label]
        spans.append(NerSpan(start, end, label, kind, placeholder))
    spans.sort(key=lambda s: (s.start, -s.end))
    return spans


def mask(text: str, spans: list[NerSpan], *, forbid_chars: str = "") -> tuple[str, list[str], list[str]]:
    """
    Заменяет найденное заменителями. Соседние куски одного вида («[ФИО] [ФИО] [ФИО]»)
    сливаются в один заменитель. forbid_chars — символы, через которые кусок не может
    проходить (для JSON: кавычка и обратная косая черта).
    Возвращает (текст, исходные фрагменты для вырезания из PDF, виды найденного).
    """
    merged: list[NerSpan] = []
    for s in spans:
        if forbid_chars and any(ch in text[s.start:s.end] for ch in forbid_chars):
            continue
        if merged and s.start < merged[-1].end:
            continue  # перекрытие окон модели
        if (
            merged
            and merged[-1].placeholder == s.placeholder
            and re.fullmatch(r"[\s,.]*", text[merged[-1].end:s.start])
            and "\n" not in text[merged[-1].end:s.start]
        ):
            prev = merged[-1]
            merged[-1] = NerSpan(prev.start, s.end, prev.label, prev.kind, prev.placeholder)
            continue
        merged.append(s)

    out: list[str] = []
    fragments: list[str] = []
    kinds: list[str] = []
    pos = 0
    for s in merged:
        out.append(text[pos:s.start])
        out.append(s.placeholder)
        fragments.append(text[s.start:s.end])
        if s.kind not in kinds:
            kinds.append(s.kind)
        pos = s.end
    out.append(text[pos:])
    return "".join(out), fragments, kinds
