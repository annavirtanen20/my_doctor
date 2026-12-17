from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import re
from typing import Any

from app.services.profile_fields import normalize_blood_type, normalize_sex


@dataclass(frozen=True)
class BiomarkerSpec:
    code: str
    display_name: str
    canonical_unit: str
    min_plausible: float
    max_plausible: float
    aliases: tuple[str, ...]
    # unit_lower -> multiplier to convert raw_value * multiplier = canonical_value
    unit_multipliers: dict[str, float]


BIOMARKER_CATALOG: tuple[BiomarkerSpec, ...] = (
    BiomarkerSpec(
        code="FERRITIN",
        display_name="Ферритин",
        canonical_unit="нг/мл",
        min_plausible=0.5,
        max_plausible=5000.0,
        aliases=("ферритин", "ferritin"),
        unit_multipliers={"нг/мл": 1.0, "мкг/л": 1.0, "ng/ml": 1.0, "ug/l": 1.0, "пмоль/л": 0.445},
    ),
    BiomarkerSpec(
        code="HGB",
        display_name="Гемоглобин (HGB)",
        canonical_unit="г/л",
        min_plausible=35.0,
        max_plausible=245.0,
        aliases=("гемоглобин", "гемоглобин общий", "hgb", "hemoglobin"),
        unit_multipliers={"г/л": 1.0, "g/l": 1.0, "г/дл": 10.0, "g/dl": 10.0},
    ),
    BiomarkerSpec(
        code="IRON",
        display_name="Железо сывороточное",
        canonical_unit="мкмоль/л",
        min_plausible=1.0,
        max_plausible=120.0,
        aliases=("железо сывороточное", "железо в сыворотке", "железо", "serum iron"),
        unit_multipliers={"мкмоль/л": 1.0, "umol/l": 1.0, "мкг/дл": 0.1791},
    ),
    BiomarkerSpec(
        code="TSH",
        display_name="ТТГ (Тиреотропный гормон)",
        canonical_unit="мЕд/л",
        min_plausible=0.002,
        max_plausible=200.0,
        aliases=("ттг", "тиреотропный гормон", "тиротропин", "tsh"),
        unit_multipliers={"мед/л": 1.0, "мкме/мл": 1.0, "мме/л": 1.0, "uiu/ml": 1.0, "miu/l": 1.0},
    ),
    BiomarkerSpec(
        code="FT4",
        display_name="Т4 свободный",
        canonical_unit="пмоль/л",
        min_plausible=1.0,
        max_plausible=120.0,
        aliases=("т4 свободный", "тироксин свободный", "т4 св.", "т4 св", "ft4"),
        unit_multipliers={"пмоль/л": 1.0, "pmol/l": 1.0, "нг/дл": 12.87, "ng/dl": 12.87},
    ),
    BiomarkerSpec(
        code="FT3",
        display_name="Т3 свободный",
        canonical_unit="пмоль/л",
        min_plausible=0.5,
        max_plausible=50.0,
        aliases=("т3 свободный", "трийодтиронин свободный", "т3 св.", "ft3"),
        unit_multipliers={"пмоль/л": 1.0, "pmol/l": 1.0, "пг/мл": 1.536},
    ),
    BiomarkerSpec(
        code="VIT_D",
        display_name="Витамин D (25-OH)",
        canonical_unit="нг/мл",
        min_plausible=1.0,
        max_plausible=250.0,
        aliases=("витамин d", "25-oh витамин d", "витамин 25(oh)d", "25-гидроксикальциферол", "витамин д"),
        unit_multipliers={"нг/мл": 1.0, "ng/ml": 1.0, "нмоль/л": 1.0 / 2.496, "nmol/l": 1.0 / 2.496},
    ),
    BiomarkerSpec(
        code="VIT_B12",
        display_name="Витамин B12",
        canonical_unit="пг/мл",
        min_plausible=30.0,
        max_plausible=5000.0,
        aliases=("витамин b12", "витамин в12", "цианокобаламин", "b12"),
        unit_multipliers={"пг/мл": 1.0, "pg/ml": 1.0, "пмоль/л": 1.355, "pmol/l": 1.355},
    ),
    BiomarkerSpec(
        code="GLUCOSE",
        display_name="Глюкоза",
        canonical_unit="ммоль/л",
        min_plausible=1.2,
        max_plausible=45.0,
        aliases=("глюкоза", "глюкоза в плазме", "сахар крови", "glucose"),
        unit_multipliers={"ммоль/л": 1.0, "mmol/l": 1.0, "мг/дл": 0.0555, "mg/dl": 0.0555},
    ),
    BiomarkerSpec(
        code="HBA1C",
        display_name="Гликированный гемоглобин (HbA1c)",
        canonical_unit="%",
        min_plausible=2.5,
        max_plausible=22.0,
        aliases=("гликированный гемоглобин", "гликозилированный гемоглобин", "hba1c"),
        unit_multipliers={"%": 1.0},
    ),
    BiomarkerSpec(
        code="CHOL_TOTAL",
        display_name="Холестерин общий",
        canonical_unit="ммоль/л",
        min_plausible=1.0,
        max_plausible=25.0,
        aliases=("холестерин общий", "холестерол общий", "холестерин", "total cholesterol"),
        unit_multipliers={"ммоль/л": 1.0, "mmol/l": 1.0, "мг/дл": 0.02586, "mg/dl": 0.02586},
    ),
    BiomarkerSpec(
        code="LDL",
        display_name="Холестерин ЛПНП",
        canonical_unit="ммоль/л",
        min_plausible=0.2,
        max_plausible=20.0,
        aliases=("холестерин лпнп", "лпнп", "холестерол-лпнп", "ldl"),
        unit_multipliers={"ммоль/л": 1.0, "mmol/l": 1.0, "мг/дл": 0.02586},
    ),
    BiomarkerSpec(
        code="HDL",
        display_name="Холестерин ЛПВП",
        canonical_unit="ммоль/л",
        min_plausible=0.2,
        max_plausible=10.0,
        aliases=("холестерин лпвп", "лпвп", "холестерол-лпвп", "hdl"),
        unit_multipliers={"ммоль/л": 1.0, "mmol/l": 1.0, "мг/дл": 0.02586},
    ),
    BiomarkerSpec(
        code="CREATININE",
        display_name="Креатинин",
        canonical_unit="мкмоль/л",
        min_plausible=15.0,
        max_plausible=2000.0,
        aliases=("креатинин", "creatinine"),
        unit_multipliers={"мкмоль/л": 1.0, "umol/l": 1.0, "мг/дл": 88.4, "mg/dl": 88.4},
    ),
    BiomarkerSpec(
        code="ALT",
        display_name="АЛТ (Аланинаминотрансфераза)",
        canonical_unit="Ед/л",
        min_plausible=1.0,
        max_plausible=5000.0,
        aliases=("алт", "алат", "аланинаминотрансфераза", "alt"),
        unit_multipliers={"ед/л": 1.0, "u/l": 1.0, "ме/л": 1.0},
    ),
    BiomarkerSpec(
        code="AST",
        display_name="АСТ (Аспартатаминотрансфераза)",
        canonical_unit="Ед/л",
        min_plausible=1.0,
        max_plausible=5000.0,
        aliases=("аст", "асат", "аспартатаминотрансфераза", "ast"),
        unit_multipliers={"ед/л": 1.0, "u/l": 1.0, "ме/л": 1.0},
    ),
    BiomarkerSpec(
        code="CRP",
        display_name="С-реактивный белок (СРБ)",
        canonical_unit="мг/л",
        min_plausible=0.05,
        max_plausible=600.0,
        aliases=("с-реактивный белок", "срб", "crp"),
        unit_multipliers={"мг/л": 1.0, "mg/l": 1.0, "мг/дл": 10.0},
    ),
    BiomarkerSpec(
        code="WBC",
        display_name="Лейкоциты (WBC)",
        canonical_unit="10^9/л",
        min_plausible=0.3,
        max_plausible=200.0,
        aliases=("лейкоциты", "wbc", "лейкоциты (wbc)"),
        unit_multipliers={"10^9/л": 1.0, "тыс/мкл": 1.0, "*10^9/л": 1.0, "x10^9/л": 1.0},
    ),
    BiomarkerSpec(
        code="PLT",
        display_name="Тромбоциты (PLT)",
        canonical_unit="10^9/л",
        min_plausible=5.0,
        max_plausible=2000.0,
        aliases=("тромбоциты", "plt", "тромбоциты (plt)"),
        unit_multipliers={"10^9/л": 1.0, "тыс/мкл": 1.0, "*10^9/л": 1.0, "x10^9/л": 1.0},
    ),
    BiomarkerSpec(
        code="ESR",
        display_name="СОЭ",
        canonical_unit="мм/ч",
        min_plausible=0.0,
        max_plausible=180.0,
        aliases=("соэ", "скорость оседания эритроцитов", "esr"),
        unit_multipliers={"мм/ч": 1.0, "мм/час": 1.0, "mm/h": 1.0},
    ),
    BiomarkerSpec(
        code="BILIRUBIN_TOTAL",
        display_name="Билирубин общий",
        canonical_unit="мкмоль/л",
        min_plausible=0.5,
        max_plausible=800.0,
        aliases=("билирубин общий", "общий билирубин", "total bilirubin"),
        unit_multipliers={"мкмоль/л": 1.0, "umol/l": 1.0, "мг/дл": 17.1},
    ),
)

KNOWN_LABS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Инвитро", ("инвитро", "invitro")),
    ("Гемотест", ("гемотест", "gemotest")),
    ("Хеликс", ("хеликс", "helix")),
    ("KDL", ("kdl", "кдл")),
    ("Ситилаб", ("ситилаб", "citilab")),
    ("CMD", ("cmd", "цмд")),
    ("ДНКОМ", ("днком", "dnkom")),
    ("ЕМИАС / Госуслуги", ("емиас", "госуслуги", "егисз")),
)


@dataclass
class ParsedBiomarker:
    canonical_code: str
    display_name: str
    raw_name: str
    raw_value: float
    raw_unit: str
    normalized_value: float
    normalized_unit: str
    ref_low: float | None
    ref_high: float | None
    status_flag: str
    needs_confirmation: bool


def detect_lab_name(text: str) -> str | None:
    lowered = text.lower()
    for canonical, tokens in KNOWN_LABS:
        if any(tok in lowered for tok in tokens):
            return canonical
    return None


def detect_document_date(text: str) -> str:
    # Ищем дату взятия биоматериала / исследования (ДД.ММ.ГГГГ или ГГГГ-ММ-ДД)
    labeled = re.search(
        r"(?:Дата\s*(?:взятия|исследования|сдачи|выдачи|регистрации)|От)\s*[:\-–]?\s*(\d{2})[./](\d{2})[./](20\d{2})",
        text,
        re.IGNORECASE,
    )
    if labeled:
        d, m, y = labeled.group(1), labeled.group(2), labeled.group(3)
        return f"{y}-{m}-{d}"

    iso_match = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b", text)
    if iso_match:
        return iso_match.group(0)

    any_ru_date = re.search(r"\b(0[1-9]|[12]\d|3[01])[./](0[1-9]|1[0-2])[./](20\d{2})\b", text)
    if any_ru_date:
        return f"{any_ru_date.group(3)}-{any_ru_date.group(2)}-{any_ru_date.group(1)}"

    return date.today().isoformat()


def status_for_value(value: float, ref_low: float | None, ref_high: float | None) -> str:
    """low | normal | high, либо unknown, если норма неизвестна (не «В норме» по умолчанию)."""
    if ref_low is None and ref_high is None:
        return "unknown"
    if ref_low is not None and value < ref_low:
        return "low"
    if ref_high is not None and value > ref_high:
        return "high"
    return "normal"


ABNORMAL_STATUSES = ("low", "high", "critical")

_CELL_TOKEN_RE = re.compile(
    r"^(?:[<>]?\d+(?:[.,]\d+)?"  # значение
    r"|\d+(?:[.,]\d+)?[-–—]\d+(?:[.,]\d+)?"  # диапазон 117-155
    r"|[-–—]\d*(?:[.,]\d+)?|\d+(?:[.,]\d+)?[-–—]"  # «0.4 - 4.0», «4.1 -5.9», «4.1- 5.9»
    r"|\S{0,10}/\S{1,6}"  # единица со слэшем: г/л, Hr/Mn, 10^9/л
    r"|%|\*)$"
)


def _looks_like_cell(line: str) -> bool:
    """Ячейка таблицы, которую OCR вынес на отдельную строку: число, единица или диапазон."""
    tokens = line.split()
    return bool(tokens) and all(_CELL_TOKEN_RE.match(t) for t in tokens)


def _match_biomarker_spec(name_part: str) -> BiomarkerSpec | None:
    cleaned = re.sub(r"\s+", " ", name_part.strip().lower()).strip(":-– ")
    best_spec: BiomarkerSpec | None = None
    best_len = 0
    for spec in BIOMARKER_CATALOG:
        for alias in spec.aliases:
            if cleaned == alias or cleaned.startswith(alias + " ") or cleaned.startswith(alias + "(") or alias in cleaned:
                # Избегаем путаницы "гликированный гемоглобин" vs просто "гемоглобин"
                if spec.code == "HGB" and "гликирован" in cleaned:
                    continue
                if spec.code == "CHOL_TOTAL" and ("лпнп" in cleaned or "лпвп" in cleaned):
                    continue
                if len(alias) > best_len:
                    best_spec = spec
                    best_len = len(alias)
    return best_spec


def _normalize_unit_and_value(spec: BiomarkerSpec, raw_val: float, raw_unit: str) -> tuple[float, str, bool]:
    """
    Детерминированный пересчёт единиц измерения в Python (без участия LLM!).
    Возвращает (normalized_value, normalized_unit, needs_confirmation).
    """
    unit_clean = raw_unit.strip().lower().replace(" ", "")
    # Сопоставляем единицу со словарём спецификации
    for known_unit, mult in spec.unit_multipliers.items():
        if unit_clean == known_unit.replace(" ", ""):
            norm_val = round(raw_val * mult, 3)
            out_of_plausible = not (spec.min_plausible <= norm_val <= spec.max_plausible)
            return norm_val, spec.canonical_unit, out_of_plausible

    # Если единица не указана или нестандартна — требуем подтверждения пользователя
    out_of_plausible = not (spec.min_plausible <= raw_val <= spec.max_plausible)
    return round(raw_val, 3), raw_unit.strip() or spec.canonical_unit, True or out_of_plausible


_UNIT_PATTERN = (
    r"(?:мкМЕ/мл|мЕд/л|мМЕ/л|пмоль/л|нмоль/л|мкмоль/л|ммоль/л|нг/мл|нг/дл|пг/мл|мкг/л|мкг/дл|мг/л|мг/дл|г/л|г/дл|"
    r"Ед/л|МЕ/л|10\^9/л|\*10\^9/л|тыс/мкл|мм/час|мм/ч|%|[A-Za-z]+/[A-Za-z]+)"
)

LINE_REGEX = re.compile(
    r"^\s*(?P<name>[А-Яа-яЁёA-Za-z0-9\-\s()/.,]{2,65}?)"
    # Число не должно быть частью названия: «Витамин D, 25-ОН 28,5» — значение 28,5, а не 25
    r"[\s:\t]+(?P<val>[<>]?\s*\d+(?:[.,]\d+)?)(?!\d|[.,]\d)(?!\s*[-–]?\s*\(?\s*(?:ОН|OH|0H|ОH|OН)\b)\s*\*?\s*"
    r"(?P<unit>" + _UNIT_PATTERN + r")?"
    r"(?:[\s|;,(]*(?:реф(?:еренс(?:ные)?)?\.?\s*[:\-]?\s*)?(?P<ref_low>\d+(?:[.,]\d+)?)\s*[\-–—]\s*(?P<ref_high>\d+(?:[.,]\d+)?))?",
    re.IGNORECASE,
)

# Единица перед значением: «ТТГ, мкМЕ/мл 2,31 0,4-4,0» (так пишут Инвитро и Гемотест)
_UNIT_AT_END_OF_NAME = re.compile(r"[,\s]+(?P<unit>" + _UNIT_PATTERN + r")\s*$", re.IGNORECASE)

# Частые ошибки распознавания на фото бланков
_OCR_FIXES: list[tuple[re.Pattern[str], str]] = [
    # «ТТГ» → «TIT», «TTГ», «ТТT»…
    (re.compile(r"(?<![\wА-Яа-яЁё])[TТ][IlТT1|][TТГr](?![\wА-Яа-яЁё])"), "ТТГ"),
    # «Витамин D» → «Витамин О», «Витамин 0»
    (re.compile(r"(витамин)\s+[ОO0](?=[\s,(]|$)", re.IGNORECASE), r"\1 D"),
]


def _fix_ocr_confusions(line: str) -> str:
    for pattern, repl in _OCR_FIXES:
        line = pattern.sub(repl, line)
    return line


def parse_lab_biomarkers(scrubbed_text: str) -> list[ParsedBiomarker]:
    """
    Извлекает биомаркеры из очищенного текста лабораторного бланка,
    нормализует единицы измерения и проверяет физиологическую достоверность цифр.
    """
    results: list[ParsedBiomarker] = []
    seen_codes: set[str] = set()

    # Поддержка многострочных таблиц PDF (Инвитро / Гемотест часто разбивают ячейки на отдельные строки)
    raw_lines = [ln.strip() for ln in scrubbed_text.splitlines() if ln.strip()]
    merged_lines: list[str] = []
    for idx, line in enumerate(raw_lines):
        # Скан/фото: OCR разносит ячейки строки таблицы (название, значение, единица,
        # референс) по отдельным строкам. Склеиваем их обратно, чтобы не потерять норму.
        # Название может содержать цифры («Витамин D, 25-ОН»), поэтому смотрим, нет ли в строке
        # своего значения, а не просто цифр.
        if (
            idx + 1 < len(raw_lines)
            and re.search(r"[А-Яа-яЁёA-Za-z]{2}", line)
            and not LINE_REGEX.search(line)
            and re.search(r"\d", raw_lines[idx + 1])
        ):
            parts = [line]
            for nxt in raw_lines[idx + 1 : idx + 5]:
                if not _looks_like_cell(nxt):
                    break
                parts.append(nxt)
            merged_lines.append(" ".join(parts))
        merged_lines.append(line)

    for line in merged_lines:
        line = _fix_ocr_confusions(line)
        if any(skip in line.lower() for skip in ("год рождения", "дата взятия", "дата выдачи", "телефон", "страница")):
            continue
        m = LINE_REGEX.search(line)
        if not m:
            continue

        raw_name = m.group("name").strip(" :-–\t")
        spec = _match_biomarker_spec(raw_name)
        if not spec or spec.code in seen_codes:
            continue

        val_str = m.group("val").replace("<", "").replace(">", "").strip().replace(",", ".")
        try:
            raw_val = float(val_str)
        except ValueError:
            continue

        raw_unit = (m.group("unit") or "").strip()
        if not raw_unit:
            unit_in_name = _UNIT_AT_END_OF_NAME.search(raw_name)
            if unit_in_name:
                raw_unit = unit_in_name.group("unit")
                raw_name = raw_name[: unit_in_name.start()].strip(" :-–,\t")
        ref_low_str = m.group("ref_low")
        ref_high_str = m.group("ref_high")

        ref_low = float(ref_low_str.replace(",", ".")) if ref_low_str else None
        ref_high = float(ref_high_str.replace(",", ".")) if ref_high_str else None

        norm_val, norm_unit, needs_conf = _normalize_unit_and_value(
            spec, raw_val, raw_unit or spec.canonical_unit
        )
        if not raw_unit:
            needs_conf = True

        # Определяем флаг отклонения относительно референса бланка (в оригинальных единицах бланка!)
        status_flag = status_for_value(raw_val, ref_low, ref_high)

        # Если референс также конвертируется в канонические единицы (при совпадении масштаба или пересчёте)
        mult = norm_val / raw_val if raw_val != 0 else 1.0
        norm_ref_low = round(ref_low * mult, 3) if ref_low is not None else None
        norm_ref_high = round(ref_high * mult, 3) if ref_high is not None else None

        seen_codes.add(spec.code)
        results.append(
            ParsedBiomarker(
                canonical_code=spec.code,
                display_name=spec.display_name,
                raw_name=raw_name,
                raw_value=raw_val,
                raw_unit=raw_unit or spec.canonical_unit,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                ref_low=norm_ref_low,
                ref_high=norm_ref_high,
                status_flag=status_flag,
                needs_confirmation=needs_conf,
            )
        )

    return results


def compute_age_range(birth_year: int | None) -> str:
    if not birth_year:
        return "не указан"
    age = datetime.now().year - birth_year
    low = (age // 5) * 5
    return f"{low}-{low + 4} лет"


def compute_bmi(height_cm: float | None, weight_kg: float | None) -> float | None:
    if not height_cm or not weight_kg or height_cm <= 0:
        return None
    meters = height_cm / 100.0
    return round(weight_kg / (meters * meters), 1)


def _display_num(val: float | None) -> float | None:
    """Для листа врача: хвосты после пересчёта единиц (14.984, 30.048) округляем, значения с бланка не трогаем."""
    if val is None or round(val, 2) == val:
        return val
    return round(val, 1) if abs(val) >= 10 else round(val, 2)


def _num_str(val: float | None) -> str:
    shown = _display_num(val)
    return f"{shown:g}" if shown is not None else ""


def build_patient_snapshot(account: Any, biomarkers: list[Any], documents: list[Any]) -> dict[str, Any]:
    """
    Формирует сжатый клинический срез пациента (Patient State Snapshot < 1500 токенов),
    чтобы ИИ-консилиум видел всю историю в динамике без пересылки десятков сырых PDF.
    """
    from app.services.document_kind import auto_title, looks_like_filename

    by_code: dict[str, list[Any]] = {}
    for b in sorted(biomarkers, key=lambda x: x.observed_date):
        by_code.setdefault(b.canonical_code, []).append(b)

    abnormal_trends: list[dict[str, Any]] = []
    latest_biomarkers: list[dict[str, Any]] = []

    for code, series in by_code.items():
        latest = series[-1]
        history_str = " -> ".join(f"{_num_str(item.normalized_value)} ({item.observed_date})" for item in series[-4:])
        # Норма: из самого бланка, иначе из последнего бланка того же показателя, где она есть
        with_ref = [x for x in series if x.ref_low is not None or x.ref_high is not None]
        ref_src = latest if (latest.ref_low is not None or latest.ref_high is not None) else (
            with_ref[-1] if with_ref else None
        )
        ref_low = ref_src.ref_low if ref_src else None
        ref_high = ref_src.ref_high if ref_src else None
        status = status_for_value(latest.normalized_value, ref_low, ref_high)
        entry = {
            "code": code,
            "name": latest.display_name,
            "latest_value": _display_num(latest.normalized_value),
            "unit": latest.normalized_unit,
            "status": status,
            "ref_range": (
                f"{_num_str(ref_low)}-{_num_str(ref_high)}" if ref_low is not None and ref_high is not None else None
            ),
            "trend": history_str,
        }
        latest_biomarkers.append(entry)
        if status in ABNORMAL_STATUSES:
            abnormal_trends.append(entry)

    recent_docs_notes = [
        {
            "date": d.doc_date,
            "type": d.doc_type,
            "title": (
                auto_title(d.doc_type, [b.display_name for b in d.biomarkers])
                if looks_like_filename(d.title)
                else d.title
            ),
            "summary": (d.clinical_summary or d.scrubbed_text[:280]).strip()[:600],
        }
        for d in sorted(documents, key=lambda x: x.doc_date, reverse=True)
        if d.doc_type != "lab_report" or not d.biomarkers
    ][:5]

    return {
        "sex": normalize_sex(account.sex) or "unknown",
        "age_range": compute_age_range(account.birth_year),
        "bmi": compute_bmi(account.height_cm, account.weight_kg),
        "blood_type": normalize_blood_type(account.blood_type),
        "chronic_conditions": account.chronic_conditions or [],
        "allergies": account.allergies or [],
        "surgeries": account.surgeries or [],
        "current_medications": account.current_medications or [],
        "family_history": account.family_history or [],
        "abnormal_biomarker_trends": abnormal_trends,
        "all_latest_biomarkers": latest_biomarkers,
        "recent_clinical_notes": recent_docs_notes,
    }
