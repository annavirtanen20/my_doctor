"""
Нормы, записанные текстом: «начало 30 сек-2 мин», «конец 3-5 мин.».

Модель только находит в бланке строки, а границы нормы и сравнение считает этот модуль.
Время храним в секундах с единицей «мин:сек» и показываем как на бланке: 75 → «1:15».
"""
from __future__ import annotations

from dataclasses import dataclass
import re

TIME_UNIT = "мин:сек"

_MINUTES = r"мин(?:ут[аы]?)?\.?"
_SECONDS = r"сек(?:унд[аы]?)?\.?"
_DURATION = re.compile(
    rf"^\s*(?:(?P<mm>\d{{1,3}}):(?P<ss>[0-5]\d)\s*(?:{_MINUTES})?"
    rf"|(?P<min>\d+(?:[.,]\d+)?)\s*{_MINUTES}(?:\s*(?P<sec>\d{{1,2}})\s*{_SECONDS})?"
    rf"|(?P<only_sec>\d+(?:[.,]\d+)?)\s*{_SECONDS}"
    r"|(?P<bare>\d+(?:[.,]\d+)?))\s*$",
    re.IGNORECASE,
)
_UPPER = re.compile(r"^\s*(?:до|менее|не\s+более|<=?|≤)\s*", re.IGNORECASE)
_LOWER = re.compile(r"^\s*(?:от|более|не\s+менее|>=?|≥)\s*", re.IGNORECASE)

Range = tuple[float | None, float | None]


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _unit_factor(text: str) -> float | None:
    """Во сколько секунд обходится единица, стоящая в конце текста."""
    if re.search(rf"{_MINUTES}\s*$", text, re.IGNORECASE):
        return 60.0
    if re.search(rf"{_SECONDS}\s*$", text, re.IGNORECASE):
        return 1.0
    return None


def parse_duration(text: str, bare_factor: float | None = None) -> float | None:
    """«1:15», «2 мин», «1 мин 15 сек», «30 сек» → секунды. Число без единицы — только с bare_factor."""
    m = _DURATION.match(text or "")
    if not m:
        return None
    if m["mm"]:
        return int(m["mm"]) * 60.0 + int(m["ss"])
    if m["min"]:
        return _num(m["min"]) * 60 + (int(m["sec"]) if m["sec"] else 0)
    if m["only_sec"]:
        return _num(m["only_sec"])
    return _num(m["bare"]) * bare_factor if bare_factor else None


def parse_duration_range(text: str) -> Range | None:
    """«30 сек-2 мин» → (30, 120), «3-5 мин.» → (180, 300), «до 5 мин» → (None, 300)."""
    text = (text or "").strip()
    for prefix, upper in ((_UPPER, True), (_LOWER, False)):
        m = prefix.match(text)
        rest = text[m.end():] if m else ""
        if m and not re.search(r"[-–—]|\bдо\b", rest):
            val = parse_duration(rest)
            return None if val is None else ((None, val) if upper else (val, None))
    text = re.sub(r"^\s*от\s+", "", text, flags=re.IGNORECASE)
    parts = re.split(r"\s*[-–—]\s*|\s+до\s+", text)
    if len(parts) != 2:
        return None
    high = parse_duration(parts[1])
    # «3-5 мин»: единица стоит один раз, после второго числа
    low = parse_duration(parts[0], _unit_factor(parts[1]))
    if low is None or high is None or low > high:
        return None
    return low, high


def parse_number_range(text: str) -> Range | None:
    """Обычная числовая норма: «0-3», «< 5», «до 41»."""
    text = (text or "").strip()
    number = r"(\d+(?:[.,]\d+)?)"
    m = re.fullmatch(rf"(?:от\s+)?{number}\s*(?:[-–—]|до)\s*{number}", text, re.IGNORECASE)
    if m:
        low, high = _num(m[1]), _num(m[2])
        return (low, high) if low <= high else None
    for prefix, upper in ((_UPPER, True), (_LOWER, False)):
        m = prefix.match(text)
        if m and re.fullmatch(number, text[m.end():].strip()):
            val = _num(text[m.end():].strip())
            return (None, val) if upper else (val, None)
    return None


def format_time(seconds: float) -> str:
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


@dataclass(frozen=True)
class SukharevResult:
    start: float
    end: float
    start_ref: Range | None
    end_ref: Range | None


_SUKHAREV = re.compile(r"сверт\w*[^\n]{0,40}по\s+Сухареву", re.IGNORECASE)
_PAIR = re.compile(r"(?<![\d:])(\d{1,2}:[0-5]\d)\s*(?:мин\.?)?\s*[-–—]\s*(\d{1,2}:[0-5]\d)(?![\d:])")


def is_sukharev(name: str) -> bool:
    return _SUKHAREV.search(name.replace("ё", "е")) is not None


def find_time_pair(text: str) -> tuple[float, float] | None:
    """«1:10-1:30» → (70, 90)."""
    pair = _PAIR.search(text)
    if not pair:
        return None
    start, end = parse_duration(pair[1]), parse_duration(pair[2])
    return None if start is None or end is None or start > end else (start, end)


def find_sukharev(text: str) -> SukharevResult | None:
    """Встроенное правило для времени свёртывания по Сухареву: работает и без внешней модели."""
    text = text.replace("ё", "е")
    name = _SUKHAREV.search(text)
    if not name:
        return None
    # Результат стоит рядом с названием, норма — несколькими строками ниже
    block = text[name.end(): name.end() + 500]
    pair = _PAIR.search(block[:200])
    if not pair:
        return None
    times = find_time_pair(pair[0])
    if times is None:
        return None

    def ref(label: str) -> Range | None:
        m = re.search(rf"\b{label}\w*\s*[:\-–]?\s*([^\n;,]+)", block[pair.end():], re.IGNORECASE)
        # «начало 30 сек-2 мин конец 3-5 мин» в одной строке
        return parse_duration_range(re.split(r"\b(?:начал|кон[еч])", m[1], flags=re.IGNORECASE)[0]) if m else None

    return SukharevResult(*times, ref("начал"), ref("кон[еч]"))
