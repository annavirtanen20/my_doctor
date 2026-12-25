from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import re
from typing import Any

from app.services.text_norms import TIME_UNIT, find_sukharev, format_time
from app.services.profile_fields import answer_statuses, normalize_blood_type, normalize_sex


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
    # Качественный тест («отрицательный» / «положительный»), а не число
    qualitative: bool = False


_COUNT_UNITS_9 = {"10^9/л": 1.0, "тыс/мкл": 1.0, "10^3/мкл": 1.0, "g/l": 1.0}
_PCT = {"%": 1.0}
_SECONDS = {"сек": 1.0, "с": 1.0, "sec": 1.0, "s": 1.0}
_ENZYME = {"ед/л": 1.0, "u/l": 1.0, "ме/л": 1.0}


def _spec(code, name, unit, lo, hi, aliases, mults, qualitative=False) -> BiomarkerSpec:
    return BiomarkerSpec(code, name, unit, lo, hi, tuple(aliases), dict(mults), qualitative)


# Лейкоцитарная формула: у каждой клетки есть абсолютное число (10^9/л) и доля (%).
# Доли не ищутся по названию напрямую: строка «Эозинофилы % 1.5 %» сначала находит EOS,
# а потом по единице «%» переключается на EOS_PCT.
_LEUKO_FORMULA: tuple[tuple[str, str, tuple[str, ...], float], ...] = (
    ("NEUT", "Нейтрофилы", ("нейтрофилы", "neut", "нейтрофилы общие"), 50.0),
    ("NEUT_SEG", "Нейтрофилы сегментоядерные", ("нейтрофилы сегментоядерные", "сегментоядерные нейтрофилы", "сегментоядерные"), 50.0),
    ("NEUT_BAND", "Нейтрофилы палочкоядерные", ("нейтрофилы палочкоядерные", "палочкоядерные нейтрофилы", "палочкоядерные"), 20.0),
    ("LYMPH", "Лимфоциты", ("лимфоциты", "lymph", "lym"), 100.0),
    ("MONO", "Моноциты", ("моноциты", "mono", "mon"), 20.0),
    ("EOS", "Эозинофилы", ("эозинофилы", "eos"), 20.0),
    ("BASO", "Базофилы", ("базофилы", "baso", "bas"), 5.0),
    ("IG", "Незрелые гранулоциты", ("незрелые гранулоциты",), 10.0),
)

PERCENT_VARIANT: dict[str, str] = {code: f"{code}_PCT" for code, *_ in _LEUKO_FORMULA}
# Ширину распределения тромбоцитов лаборатории дают либо в фл, либо в %: это разные величины,
# пересчитать одну в другую нельзя, поэтому у каждой свой код и своя динамика
PERCENT_VARIANT["PDW"] = "PDW_PCT"

_EXTRA_SPECS: tuple[BiomarkerSpec, ...] = (
    # Общий анализ крови
    _spec("RBC", "Эритроциты (RBC)", "10^12/л", 0.5, 12.0, ("эритроциты", "rbc"),
          {"10^12/л": 1.0, "млн/мкл": 1.0, "10^6/мкл": 1.0, "t/l": 1.0}),
    _spec("HCT", "Гематокрит (HCT)", "%", 5.0, 80.0, ("гематокрит", "hct"), _PCT),
    _spec("MCV", "Средний объём эритроцита (MCV)", "фл", 40.0, 160.0,
          ("средний объем эритроцитов", "средний объём эритроцитов", "средний объем эритроцита",
           "средний объём эритроцита", "mcv"), {"фл": 1.0, "fl": 1.0, "мкм^3": 1.0}),
    _spec("MCH", "Среднее содержание гемоглобина в эритроците (MCH)", "пг", 10.0, 60.0,
          ("среднее содержание hb в эритроците", "среднее содержание гемоглобина в эритроците",
           "среднее содержание гемоглобина", "mch", "мсн"), {"пг": 1.0, "pg": 1.0}),
    _spec("MCHC", "Средняя концентрация гемоглобина в эритроцитах (MCHC)", "г/л", 200.0, 450.0,
          ("средняя концентрация hb в эритроцитах", "средняя концентрация гемоглобина в эритроцитах",
           "средняя концентрация гемоглобина", "mchc", "мснс"), {"г/л": 1.0, "g/l": 1.0, "г/дл": 10.0, "g/dl": 10.0}),
    # «PCT» без слова «тромбокрит» не ищем: так же сокращают прокальцитонин
    _spec("PLATELETCRIT", "Тромбокрит (PCT)", "%", 0.01, 2.0, ("тромбокрит",), _PCT),
    _spec("MPV", "Средний объём тромбоцита (MPV)", "фл", 3.0, 25.0,
          ("средний объем тромбоцитов", "средний объем тромбоцита", "ср.объем тромбоцита", "ср.объем тромбоцитов",
           "ср. объем тромбоцитов", "ср. объем тромбоцита", "mpv"), {"фл": 1.0, "fl": 1.0, "мкм^3": 1.0}),
    _spec("PDW", "Ширина распределения тромбоцитов (PDW)", "фл", 3.0, 40.0,
          ("ширина распределения тромбоцитов", "распределение тромбоцитов", "распред.тромбоцитов",
           "распред. тромбоцитов", "pdw"), {"фл": 1.0, "fl": 1.0}),
    _spec("PDW_PCT", "Ширина распределения тромбоцитов (PDW), %", "%", 3.0, 80.0, (), _PCT),
    _spec("COLOR_INDEX", "Цветовой показатель", "", 0.3, 2.0, ("цветовой показатель",), {"": 1.0}),
    _spec("RDW", "Ширина распределения эритроцитов (RDW)", "%", 5.0, 40.0,
          ("ширина распределения эритроцитов", "rdw", "rdw-cv"), _PCT),
    *(
        _spec(code, name, "10^9/л", 0.0, hi, aliases, _COUNT_UNITS_9)
        for code, name, aliases, hi in _LEUKO_FORMULA
    ),
    *(_spec(f"{code}_PCT", f"{name}, %", "%", 0.0, 100.0, (), _PCT) for code, name, *_ in _LEUKO_FORMULA),
    _spec("ATHEROGENIC_INDEX", "Коэффициент атерогенности", "", 0.1, 20.0,
          ("коэффициент атерогенности", "коэф. атерогенности", "коэф.атерогенности", "индекс атерогенности"), {"": 1.0}),
    # Коагулограмма
    # Находит их только find_sukharev и разбор модели: одно название даёт два показателя
    _spec("CLOT_SUKHAREV_START", "Время свёртывания по Сухареву, начало", TIME_UNIT, 1, 1800, (), {TIME_UNIT: 1.0}),
    _spec("CLOT_SUKHAREV_END", "Время свёртывания по Сухареву, конец", TIME_UNIT, 1, 3600, (), {TIME_UNIT: 1.0}),
    _spec("INR", "МНО", "", 0.5, 15.0, ("мно", "inr", "международное нормализованное отношение"), {"": 1.0}),
    _spec("PT", "Протромбиновое время", "сек", 5.0, 150.0, ("протромбиновое время", "птв"), _SECONDS),
    _spec("PTI", "Протромбиновый индекс по Квику", "%", 5.0, 200.0,
          ("протромбиновый индекс по квику", "протромбиновый индекс", "протромбин по квику", "пти"), _PCT),
    _spec("APTT", "АЧТВ", "сек", 10.0, 200.0,
          ("ачтв", "aptt", "активированное частичное тромбопластиновое время"), _SECONDS),
    _spec("FIBRINOGEN", "Фибриноген", "г/л", 0.3, 15.0, ("фибриноген",), {"г/л": 1.0, "g/l": 1.0, "мг/дл": 0.01}),
    # Биохимия
    _spec("PROTEIN_TOTAL", "Общий белок", "г/л", 20.0, 150.0, ("общий белок", "белок общий"),
          {"г/л": 1.0, "g/l": 1.0, "г/дл": 10.0}),
    # Мочевина: 1 мг/дл = 1/60,06 × 10 ммоль/л ≈ 0,1665 (молярная масса мочевины 60,06 г/моль).
    _spec("UREA", "Мочевина", "ммоль/л", 0.5, 80.0, ("мочевина", "urea"), {"ммоль/л": 1.0, "mmol/l": 1.0, "мг/дл": 0.1665, "mg/dl": 0.1665}),
    # Азот мочевины (BUN, американские бланки) — отдельный показатель: 1 мг/дл азота = 0,357 ммоль/л мочевины
    # (в молекуле два атома азота, 28 г азота на моль). Не смешиваем с мочевиной в одной динамике.
    _spec("BUN", "Азот мочевины (BUN), в пересчёте на мочевину", "ммоль/л", 0.5, 80.0,
          ("азот мочевины", "bun", "urea nitrogen", "blood urea nitrogen"),
          {"ммоль/л": 1.0, "mmol/l": 1.0, "мг/дл": 0.357, "mg/dl": 0.357}),
    _spec("URIC_ACID", "Мочевая кислота", "мкмоль/л", 30.0, 1500.0, ("мочевая кислота",),
          {"мкмоль/л": 1.0, "umol/l": 1.0, "мг/дл": 59.48}),
    _spec("GGT", "ГГТ (гамма-глутамилтрансфераза)", "Ед/л", 1.0, 3000.0,
          ("ггт", "ггтп", "гамма-гт", "гамма-глутамилтрансфераза", "гамма-глутамилтранспептидаза"), _ENZYME),
    _spec("ALP", "Щелочная фосфатаза", "Ед/л", 5.0, 3000.0, ("щелочная фосфатаза", "щф"), _ENZYME),
    _spec("BILIRUBIN_DIRECT", "Билирубин прямой", "мкмоль/л", 0.0, 500.0,
          ("билирубин прямой", "прямой билирубин", "билирубин связанный"), {"мкмоль/л": 1.0, "мг/дл": 17.1}),
    _spec("TRIG", "Триглицериды", "ммоль/л", 0.1, 50.0, ("триглицериды",), {"ммоль/л": 1.0, "мг/дл": 0.01129}),
    # Инфекционный скрининг (качественные тесты)
    _spec("HIV", "ВИЧ 1/2 (антитела и антиген p24)", "", 0, 0, ("вич", "hiv"), {}, qualitative=True),
    _spec("HCV_AB", "Гепатит C (anti-HCV)", "", 0, 0, ("anti-hcv", "гепатит c", "гепатит с", "hcv"), {}, qualitative=True),
    _spec("HBSAG", "Гепатит B (HBsAg)", "", 0, 0, ("hbsag", "hbs ag", "hbs-ag", "гепатит b", "гепатит в"), {}, qualitative=True),
    _spec("SYPHILIS", "Сифилис (суммарные антитела)", "", 0, 0, ("сифилис", "rw", "treponema"), {}, qualitative=True),
)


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
) + _EXTRA_SPECS

SPEC_BY_CODE: dict[str, BiomarkerSpec] = {s.code: s for s in BIOMARKER_CATALOG}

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
    # Качественный результат («отрицательный») — тогда raw_value/normalized_value = 0
    value_text: str | None = None


def detect_lab_name(text: str) -> str | None:
    lowered = text.lower()
    for canonical, tokens in KNOWN_LABS:
        if any(tok in lowered for tok in tokens):
            return canonical
    return None


_DATE_RE = r"(0?[1-9]|[12]\d|3[01])[./](0[1-9]|1[0-2])[./](20\d{2})"

# Строки, где стоят даты, не относящиеся к самому анализу: лицензии, сертификаты,
# дата печати и версии бланка, согласие на обработку ПДн, дата рождения
_NOT_STUDY_DATE_LINE = re.compile(
    r"лиценз|л\d{3}-\d|гост|сертификат|ооо|ао\s|пао|печать|версия|согласие|рожден|"
    r"действителен|выдан[аоы]?\s|полис",
    re.IGNORECASE,
)


def _iso(d: str, m: str, y: str) -> str:
    return f"{y}-{m}-{int(d):02d}"


def detect_document_date_or_none(text: str) -> str | None:
    """
    Дата исследования (взятия биоматериала), или None, если её не удалось найти.
    Сначала ищем дату рядом с подписью («Дата исследования: …», «Дата регистрации заказа\\n…»),
    потом — любую дату, кроме лицензий, сертификатов, даты печати и даты рождения.
    """
    labeled = re.search(
        r"Дата\s*(?:взятия(?:\s+(?:биоматериала|образца|материала))?|исследования|сдачи|забора(?:\s+\S+)?|"
        r"регистрации(?:\s+заказа)?|получения\s+(?:биоматериала|образца)|выполнения)"
        r"\s*[:\-–]?\s*" + _DATE_RE,
        text,
        re.IGNORECASE,
    )
    if labeled:
        return _iso(*labeled.groups())

    # «Дата: 23.12.26» внизу бланка: год двумя цифрами, на фото точка бывает прочитана как двоеточие
    for short in re.finditer(
        r"\bДата\s*[:\-–]?\s*(0?[1-9]|[12]\d|3[01])[.:,/](0[1-9]|1[0-2])[.:,/](\d{2})(?![\d.:,/]*\d)", text
    ):
        d, m, y = short.groups()
        try:
            found = date(2000 + int(y), int(m), int(d))
        except ValueError:
            continue
        if found <= date.today():
            return found.isoformat()

    for line in text.splitlines():
        if _NOT_STUDY_DATE_LINE.search(line):
            continue
        iso_match = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b", line)
        if iso_match:
            return iso_match.group(0)
        ru = re.search(r"\b" + _DATE_RE + r"\b", line)
        if ru:
            return _iso(*ru.groups())
    return None


def detect_document_date(text: str) -> str:
    return detect_document_date_or_none(text) or date.today().isoformat()


def status_for_value(value: float, ref_low: float | None, ref_high: float | None) -> str:
    """low | normal | high, либо unknown, если норма неизвестна (не «В норме» по умолчанию)."""
    if ref_low is None and ref_high is None:
        return "unknown"
    if ref_low is not None and value < ref_low:
        return "low"
    if ref_high is not None and value > ref_high:
        return "high"
    return "normal"


# abnormal — положительный качественный тест (например, «обнаружено»)
ABNORMAL_STATUSES = ("low", "high", "critical", "abnormal")

_NEGATIVE_RE = re.compile(r"отрицат|не\s*обнаруж|не\s*выявл|negative|not\s*detected|отсутству", re.IGNORECASE)
_POSITIVE_RE = re.compile(r"положит|обнаруж|выявл|positive|detected|\+{1,4}$", re.IGNORECASE)
_QUALITATIVE_VALUE_RE = re.compile(
    r"^(отрицательн\w*|положительн\w*|не\s+обнаружен\w*|обнаружен\w*|сомнительн\w*|не\s+выявлен\w*|выявлен\w*|"
    r"negative|positive)\b",
    re.IGNORECASE,
)


def qualitative_status(value_text: str) -> str:
    """normal — отрицательный / не обнаружено; abnormal — положительный; unknown — сомнительный и прочее."""
    if _NEGATIVE_RE.search(value_text):
        return "normal"
    if _POSITIVE_RE.search(value_text.strip()):
        return "abnormal"
    return "unknown"


def unit_key(unit: str) -> str:
    """
    Единица в одном написании для сравнения: «x10*9/л», «х10^9/л», «×10⁹/л», «10*9/л» → «10^9/л»,
    «сек.» → «сек», «мм/час» → «мм/ч».
    """
    u = unit.strip().lower().replace(" ", "")
    u = u.replace("⁹", "^9").replace("¹²", "^12").replace("µ", "мк").replace("μ", "мк")
    u = re.sub(r"^[xх×*]", "", u)
    u = re.sub(r"10[*^](\d+)", r"10^\1", u)
    u = re.sub(r"\.$", "", u)
    if u == "мм/час":
        u = "мм/ч"
    return u


_CELL_TOKEN_RE = re.compile(
    r"^(?:[<>≤≥]=?|до|менее|более|не"
    r"|[<>≤≥]?\d+(?:[.,]\d+)?[*+↑↓]?"  # значение, в т.ч. с отметкой отклонения «6.58+»
    r"|\d+(?:[.,]\d+)?[-–—]\d+(?:[.,]\d+)?"  # диапазон 117-155
    r"|[-–—]\d*(?:[.,]\d+)?|\d+(?:[.,]\d+)?[-–—]"  # «0.4 - 4.0», «4.1 -5.9», «4.1- 5.9»
    r"|\S{0,10}/\S{1,6}"  # единица со слэшем: г/л, Hr/Mn, 10^9/л, x10*9/л
    r"|фл|fl|пг|pg|сек\.?|с\.?|мин\.?"
    r"|%|\*)$",
    re.IGNORECASE,
)


def _looks_like_cell(line: str) -> bool:
    """Ячейка таблицы, которую OCR вынес на отдельную строку: число, единица или диапазон."""
    tokens = line.split()
    return bool(tokens) and all(_CELL_TOKEN_RE.match(t) for t in tokens)


def _alias_in(alias: str, cleaned: str) -> bool:
    # Целым словом: «аст» не должен находиться в «частота», «ig» — в «IgG»
    return re.search(r"(?<![а-яёa-z0-9])" + re.escape(alias) + r"(?![а-яёa-z0-9])", cleaned) is not None


def match_biomarker_spec(name_part: str) -> BiomarkerSpec | None:
    cleaned = re.sub(r"\s+", " ", name_part.strip().lower().replace("ё", "е")).strip(":-– ")
    best_spec: BiomarkerSpec | None = None
    best_len = 0
    for spec in BIOMARKER_CATALOG:
        for alias in spec.aliases:
            alias_norm = alias.replace("ё", "е")
            if _alias_in(alias_norm, cleaned):
                # Избегаем путаницы "гликированный гемоглобин" vs просто "гемоглобин"
                if spec.code == "HGB" and "гликирован" in cleaned:
                    continue
                if spec.code == "CHOL_TOTAL" and ("лпнп" in cleaned or "лпвп" in cleaned):
                    continue
                if len(alias_norm) > best_len:
                    best_spec = spec
                    best_len = len(alias_norm)
    return best_spec


_match_biomarker_spec = match_biomarker_spec


def resolve_percent_variant(spec: BiomarkerSpec, raw_name: str, raw_unit: str) -> BiomarkerSpec:
    """«Эозинофилы %» или единица «%» у клетки лейкоформулы → доля (EOS_PCT), а не абсолютное число."""
    pct_code = PERCENT_VARIANT.get(spec.code)
    if pct_code and ("%" in raw_name or unit_key(raw_unit) == "%"):
        return SPEC_BY_CODE[pct_code]
    return spec


def normalize_unit_and_value(spec: BiomarkerSpec, raw_val: float, raw_unit: str) -> tuple[float, str, bool]:
    """
    Детерминированный пересчёт единиц измерения в Python (без участия LLM!).
    Возвращает (normalized_value, normalized_unit, needs_confirmation).
    """
    unit_clean = unit_key(raw_unit)
    for known_unit, mult in spec.unit_multipliers.items():
        if unit_clean == unit_key(known_unit):
            norm_val = round(raw_val * mult, 3)
            out_of_plausible = not (spec.min_plausible <= norm_val <= spec.max_plausible)
            return norm_val, spec.canonical_unit, out_of_plausible

    # Если единица не указана или нестандартна — требуем подтверждения пользователя
    return round(raw_val, 3), raw_unit.strip() or spec.canonical_unit, True


_normalize_unit_and_value = normalize_unit_and_value


_UNIT_PATTERN = (
    r"(?:[xх×*]?\s?10\s?[*^]\s?(?:9|12|6|3)\s?/\s?(?:л|мкл)|"
    r"мкМЕ/мл|мЕд/л|мМЕ/л|пмоль/л|нмоль/л|мкмоль/л|ммоль/л|нг/мл|нг/дл|пг/мл|мкг/л|мкг/дл|мг/л|мг/дл|г/л|г/дл|"
    r"Ед/л|МЕ/л|тыс/мкл|млн/мкл|мм/час|мм/ч|%|"
    r"(?:фл|пг|сек\.?|мин\.?)(?![А-Яа-яЁёA-Za-z/])|"
    r"[A-Za-z]+/[A-Za-z]+)"
)

LINE_REGEX = re.compile(
    r"^\s*(?P<name>[А-Яа-яЁёA-Za-z0-9\-\s()/.,%]{2,80}?)"
    # Число не должно быть частью названия: «Витамин D, 25-ОН 28,5» — значение 28,5, а не 25
    r"[\s:\t]+(?P<val>[<>]?\s*\d+(?:[.,]\d+)?)(?!\d|[.,]\d)(?!\s*[-–]?\s*\(?\s*(?:ОН|OH|0H|ОH|OН)\b)"
    # Отметка отклонения сразу за числом: «6.58+», «6.58 ↑», «6.58*»
    r"\s*[*+↑↓]?\s*"
    r"(?P<unit>" + _UNIT_PATTERN + r")?"
    r"(?:[\s|;,(]*(?:реф(?:еренс(?:ные)?)?\.?\s*[:\-]?\s*)?"
    r"(?:(?P<ref_low>\d+(?:[.,]\d+)?)\s*[\-–—]\s*(?P<ref_high>\d+(?:[.,]\d+)?)"
    # Односторонняя норма: «< 41», «<= 5», «до 40», «менее 5», «> 30», «более 1»
    r"|(?P<ref_op><=?|≤|>=?|≥|до|менее|не\s+более|более|не\s+менее)\s*(?P<ref_one>\d+(?:[.,]\d+)?)))?",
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

# Служебные вставки в названиях исследований, которые мешают найти значение:
# коды номенклатуры Минздрава (A09.05.020, B03.016.003), «(Приказ МЗ РФ № 804н)», «(венозная кровь)»
_LINE_NOISE: list[re.Pattern[str]] = [
    re.compile(r"\(?\s*Приказ\s+МЗ\s+РФ[^)\n]*\)?", re.IGNORECASE),
    re.compile(r"\b[AB]\d{2}\.\d{2,3}\.\d{3}(?:\.\d{3})?\b"),
    re.compile(r"\((?:венозная|капиллярная|цельная)\s+кровь\)", re.IGNORECASE),
    re.compile(r"\(\+[^)]*\)"),  # «МНО (+ПТВ и ПТИ)»
]


def _fix_ocr_confusions(line: str) -> str:
    for pattern, repl in _OCR_FIXES:
        line = pattern.sub(repl, line)
    return line


def _clean_line(line: str) -> str:
    for pattern in _LINE_NOISE:
        line = pattern.sub(" ", line)
    return re.sub(r"\s+", " ", line).strip()


def _one_sided_ref(op: str | None, num: str | None) -> tuple[float | None, float | None]:
    if not op or not num:
        return None, None
    val = float(num.replace(",", "."))
    op = re.sub(r"\s+", " ", op.lower())
    if op in ("<", "<=", "≤", "до", "менее", "не более"):
        return None, val
    return val, None


_SKIP_LINE_WORDS = (
    "год рождения", "дата взятия", "дата выдачи", "дата исследования", "дата регистрации",
    "телефон", "страница", "стр.", "лиценз", "гост", "сертификат", "версия результата", "печать:",
)


def parse_lab_biomarkers(scrubbed_text: str) -> list[ParsedBiomarker]:
    """
    Извлекает биомаркеры из очищенного текста лабораторного бланка,
    нормализует единицы измерения и проверяет физиологическую достоверность цифр.
    """
    results: list[ParsedBiomarker] = []
    seen_codes: set[str] = set()

    # Поддержка многострочных таблиц PDF (Инвитро / Гемотест часто разбивают ячейки на отдельные строки)
    raw_lines = [c for c in (_clean_line(ln) for ln in scrubbed_text.splitlines()) if c]
    merged_lines: list[tuple[str, int]] = []
    for idx, line in enumerate(raw_lines):
        # Скан/фото/PDF: ячейки строки таблицы (название, значение, единица, референс)
        # идут отдельными строками. Склеиваем их обратно, чтобы не потерять норму.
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
                # «0.8 - 1.14 (Смотри текст)»: пояснение в скобках после нормы отбрасываем
                cell = re.sub(r"\s*\(.*$", "", nxt).strip()
                if not cell or not _looks_like_cell(cell):
                    break
                parts.append(cell)
                if cell != nxt:
                    break
            merged_lines.append((" ".join(parts), idx))
        merged_lines.append((line, idx))

    for line, idx in merged_lines:
        line = _fix_ocr_confusions(line)
        lowered = line.lower()
        if any(skip in lowered for skip in _SKIP_LINE_WORDS):
            continue

        # Качественный тест: название, а под ним (или после него) «отрицательный»
        name_only = line.strip(" :-–\t")
        qual_spec = match_biomarker_spec(name_only) if not re.search(r"\d+[.,]\d", name_only) else None
        if qual_spec and qual_spec.qualitative and qual_spec.code not in seen_codes:
            same_line = re.search(r"[:\s](" + _QUALITATIVE_VALUE_RE.pattern[1:] + r")", line, re.IGNORECASE)
            next_line = raw_lines[idx + 1] if idx + 1 < len(raw_lines) else ""
            q = same_line.group(1) if same_line else (
                _QUALITATIVE_VALUE_RE.match(next_line).group(1) if _QUALITATIVE_VALUE_RE.match(next_line) else None
            )
            if q:
                seen_codes.add(qual_spec.code)
                results.append(_qualitative_result(qual_spec, name_only, q))
            continue

        m = LINE_REGEX.search(line)
        if not m:
            continue

        raw_name = m.group("name").strip(" :-–\t")
        spec = match_biomarker_spec(raw_name)
        if not spec or spec.qualitative:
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

        spec = resolve_percent_variant(spec, raw_name, raw_unit)
        if spec.code in seen_codes:
            continue

        if m.group("ref_low"):
            ref_low: float | None = float(m.group("ref_low").replace(",", "."))
            ref_high: float | None = float(m.group("ref_high").replace(",", "."))
        else:
            ref_low, ref_high = _one_sided_ref(m.group("ref_op"), m.group("ref_one"))

        result = build_parsed_biomarker(spec, raw_name, raw_val, raw_unit, ref_low, ref_high)
        seen_codes.add(spec.code)
        results.append(result)

    return results + sukharev_biomarkers(scrubbed_text)


def sukharev_biomarkers(text: str) -> list[ParsedBiomarker]:
    """«1:10-1:30» с нормой «начало 30 сек-2 мин, конец 3-5 мин» → два показателя со своей нормой."""
    found = find_sukharev(text)
    # Без нормы делить незачем: сравнивать не с чем, строка останется как на бланке
    if found is None or (found.start_ref is None and found.end_ref is None):
        return []
    return [
        build_parsed_biomarker(SPEC_BY_CODE[code], SPEC_BY_CODE[code].display_name, value, TIME_UNIT, *(ref or (None, None)))
        for code, value, ref in (
            ("CLOT_SUKHAREV_START", found.start, found.start_ref),
            ("CLOT_SUKHAREV_END", found.end, found.end_ref),
        )
    ]


def _qualitative_result(spec: BiomarkerSpec, raw_name: str, value_text: str) -> ParsedBiomarker:
    value_text = value_text.strip()
    return ParsedBiomarker(
        canonical_code=spec.code,
        display_name=spec.display_name,
        raw_name=raw_name[:200],
        raw_value=0.0,
        raw_unit="",
        normalized_value=0.0,
        normalized_unit="",
        ref_low=None,
        ref_high=None,
        status_flag=qualitative_status(value_text),
        needs_confirmation=False,
        value_text=value_text[:80],
    )


def build_parsed_biomarker(
    spec: BiomarkerSpec,
    raw_name: str,
    raw_val: float,
    raw_unit: str,
    ref_low: float | None,
    ref_high: float | None,
) -> ParsedBiomarker:
    """Пересчёт в единицы каталога, флаг относительно нормы бланка, проверка правдоподобия."""
    norm_val, norm_unit, needs_conf = normalize_unit_and_value(spec, raw_val, raw_unit or spec.canonical_unit)
    # У безразмерных показателей (МНО, цветовой показатель) единицы и нет
    if not raw_unit and spec.canonical_unit:
        needs_conf = True

    # Флаг отклонения — относительно нормы бланка, в его же единицах
    status_flag = status_for_value(raw_val, ref_low, ref_high)

    # Норма переводится в канонические единицы тем же множителем, что и значение
    mult = normalize_unit_and_value(spec, 1.0, raw_unit or spec.canonical_unit)[0] if raw_val == 0 else norm_val / raw_val
    return ParsedBiomarker(
        canonical_code=spec.code,
        display_name=spec.display_name,
        raw_name=raw_name[:200],
        raw_value=raw_val,
        raw_unit=(raw_unit or spec.canonical_unit)[:48],
        normalized_value=norm_val,
        normalized_unit=norm_unit[:48],
        ref_low=round(ref_low * mult, 3) if ref_low is not None else None,
        ref_high=round(ref_high * mult, 3) if ref_high is not None else None,
        status_flag=status_flag,
        needs_confirmation=needs_conf,
    )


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


def _num_str(val: float | None, unit: str = "") -> str:
    if val is not None and unit == TIME_UNIT:
        return format_time(val)
    shown = _display_num(val)
    return f"{shown:g}" if shown is not None else ""


def _unverified(item: Any) -> bool:
    """Показатель, который ждёт «Верно» или «Исправить» от пациента."""
    return bool(getattr(item, "needs_confirmation", False))


def _trend_point(item: Any, unit: str = "") -> str:
    value = getattr(item, "value_text", None) or _num_str(item.normalized_value, unit)
    return f"{value}{', не проверено' if _unverified(item) else ''} ({item.observed_date})"


def build_patient_snapshot(account: Any, biomarkers: list[Any], documents: list[Any]) -> dict[str, Any]:
    """
    Формирует сжатый клинический срез пациента (Patient State Snapshot < 1500 токенов),
    чтобы ИИ-консилиум видел всю историю в динамике без пересылки десятков сырых PDF.
    """
    from app.services.document_kind import display_title

    by_code: dict[str, list[Any]] = {}
    for b in sorted(biomarkers, key=lambda x: x.observed_date):
        by_code.setdefault(b.canonical_code, []).append(b)

    abnormal_trends: list[dict[str, Any]] = []
    latest_biomarkers: list[dict[str, Any]] = []

    for code, series in by_code.items():
        latest = series[-1]
        latest_text = getattr(latest, "value_text", None)
        if latest_text:
            # Качественный тест: «отрицательный», без чисел и нормы
            entry = {
                "code": code,
                "name": latest.display_name,
                "latest_value": latest_text,
                "unit": "",
                "status": latest.status_flag,
                "ref_range": None,
                "trend": " -> ".join(_trend_point(item) for item in series[-4:]),
            }
            if _unverified(latest):
                entry["unverified"] = True
            latest_biomarkers.append(entry)
            if latest.status_flag in ABNORMAL_STATUSES and not _unverified(latest):
                abnormal_trends.append(entry)
            continue
        unit = latest.normalized_unit
        history_str = " -> ".join(_trend_point(item, unit) for item in series[-4:])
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
            "latest_value": (
                format_time(latest.normalized_value) if unit == TIME_UNIT else _display_num(latest.normalized_value)
            ),
            "unit": latest.normalized_unit,
            "status": status,
            "ref_range": (
                f"{_num_str(ref_low, unit)}-{_num_str(ref_high, unit)}"
                if ref_low is not None and ref_high is not None
                else f"< {_num_str(ref_high, unit)}"
                if ref_high is not None
                else f"> {_num_str(ref_low, unit)}"
                if ref_low is not None
                else None
            ),
            "trend": history_str,
        }
        # Программа не уверена в цифре: врач и ИИ должны это видеть, а в отклонения она не попадает
        if _unverified(latest):
            entry["unverified"] = True
        latest_biomarkers.append(entry)
        if status in ABNORMAL_STATUSES and not _unverified(latest):
            abnormal_trends.append(entry)

    # МРТ, УЗИ, выписки (и бланки без показателей): самые свежие по дате исследования.
    clinical_notes = [
        {
            "date": d.doc_date,
            "type": d.doc_type,
            "title": display_title(
                d.doc_type, d.title, d.scrubbed_text or "", [b.display_name for b in d.biomarkers]
            ),
            "summary": (d.clinical_summary or d.scrubbed_text[:280]).strip()[:600],
        }
        for d in sorted(
            documents,
            key=lambda x: (x.doc_date or "", x.created_at.isoformat() if x.created_at else ""),
            reverse=True,
        )
        if d.doc_type != "lab_report" or not d.biomarkers
    ]
    # Консилиуму хватает пяти (экономим контекст), на листе врача — до пятнадцати.
    recent_docs_notes = clinical_notes[:5]
    doctor_sheet_notes = clinical_notes[:15]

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
        # Пустой список аллергий/болезней/лекарств — это «не заполнено», если пациент не ответил «нет»
        "profile_answers": answer_statuses(account),
        "abnormal_biomarker_trends": abnormal_trends,
        "all_latest_biomarkers": latest_biomarkers,
        "recent_clinical_notes": recent_docs_notes,
        "doctor_sheet_notes": doctor_sheet_notes,
    }
