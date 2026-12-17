"""Нормализация полей анкеты: группа крови и пол."""

from __future__ import annotations

import re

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
