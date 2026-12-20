"""Нормализация полей анкеты: группа крови и пол."""

from __future__ import annotations

import re
from typing import Callable

BLOOD_TYPES: tuple[str, ...] = (
    "O(I) Rh+",
    "O(I) Rh-",
    "A(II) Rh+",
    "A(II) Rh-",
    "B(III) Rh+",
    "B(III) Rh-",
    "AB(IV) Rh+",
    "AB(IV) Rh-",
)

_GROUP_BY_ROMAN = {"I": "O(I)", "II": "A(II)", "III": "B(III)", "IV": "AB(IV)"}
_GROUP_BY_LETTER = {"O": "O(I)", "A": "A(II)", "B": "B(III)", "AB": "AB(IV)"}
_UNKNOWN_WORDS = ("НЕ ЗНАЮ", "НЕИЗВЕСТ", "UNKNOWN", "НЕ УКАЗ")
# Кириллица, похожая на латиницу, и ноль вместо O.
_LOOKALIKE = str.maketrans({"А": "A", "В": "B", "О": "O", "0": "O", "Ⅰ": "I", "І": "I", "−": "-", "–": "-", "—": "-"})


def normalize_blood_type(value: str | None) -> str | None:
    """Приводит группу крови к виду «A(II) Rh+».

    «Не знаю» и пустое значение дают None. Нераспознанный текст
    (старые записи свободным вводом) возвращается как есть, чтобы не потерять данные.
    """
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    upper = raw.upper()
    if any(w in upper for w in _UNKNOWN_WORDS):
        return None
    # Русские слова («вторая», «положительная») убираем, оставляя одиночные А/В/О как буквы группы.
    text = re.sub(r"[А-ЯЁ]{2,}", " ", upper).translate(_LOOKALIKE)

    rh: str | None = None
    if "ОТРИЦ" in upper or "NEG" in upper:
        rh = "-"
    elif "ПОЛОЖ" in upper or "POS" in upper:
        rh = "+"
    else:
        m = re.search(r"([+-])\s*$", text) or re.search(r"RH\s*([+-])", text)
        if m:
            rh = m.group(1)

    group: str | None = None
    m = re.search(r"\b(IV|III|II|I)\b", text.replace("(", " ").replace(")", " "))
    if m:
        group = _GROUP_BY_ROMAN[m.group(1)]
    else:
        m = re.search(r"(?<![A-Z])(AB|A|B|O)(?![A-Z])", text.replace("RH", " "))
        if m:
            group = _GROUP_BY_LETTER[m.group(1)]

    if group and rh:
        return f"{group} Rh{rh}"
    return raw[:16]


def normalize_sex(value: str | None) -> str | None:
    """Пол: только female/male. Устаревшее «other» и всё прочее считаем «не указан»."""
    return value if value in ("female", "male") else None


# Поля анкеты, у которых пустой список нужно отличать от ответа «нет».
# Ключ — имя списка в Account, значение — имя колонки со статусом.
ANSWER_STATUS_FIELDS: dict[str, str] = {
    "allergies": "allergies_status",
    "chronic_conditions": "chronic_status",
    "current_medications": "medications_status",
}
_STORED_STATUSES = ("none", "dont_know")


def effective_answer_status(items: list | None, stored: str | None) -> str:
    """unknown | none | listed | dont_know. Непустой список всегда «listed»."""
    if items:
        return "listed"
    return stored if stored in _STORED_STATUSES else "unknown"


def resolve_answer_status(items: list | None, requested: str | None, stored: str | None, raw_items: list | None = None) -> str | None:
    """Что сохранить в колонку статуса после правки анкеты.

    requested — статус из запроса (None, если клиент его не прислал);
    raw_items — то, что пациент ввёл до отсева заглушек: одиночное «нет» в поле считаем ответом «нет».
    """
    if items:
        return None  # статус выводится из списка
    if requested in _STORED_STATUSES:
        return requested
    if requested is not None:
        return None  # явно «не заполнено»
    raw = [str(x).strip().lower().strip(".! ") for x in (raw_items or []) if str(x).strip()]
    if raw:
        if all(x == "не знаю" for x in raw):
            return "dont_know"
        return "none"
    return stored if stored in _STORED_STATUSES else None


def answer_statuses(account: object, clean: Callable[[list | None], list] | None = None) -> dict[str, str]:
    """{"allergies_status": ..., "chronic_status": ..., "medications_status": ...} для ответа API и листа врача.

    clean — отсев заглушек вроде «нет» в старых записях, чтобы список из одних заглушек не считался «указано».
    """
    out: dict[str, str] = {}
    for list_field, status_field in ANSWER_STATUS_FIELDS.items():
        items = getattr(account, list_field, None) or []
        if clean is not None and list_field != "current_medications":
            items = clean(items)
        out[status_field] = effective_answer_status(items, getattr(account, status_field, None))
    return out
