"""
Определение типа медицинского документа и выделение заключения.

Лабораторные бланки разбираются на показатели (lab_parser). УЗИ, МРТ, КТ, ЭКГ,
эндоскопия и выписки показателями не являются: для них сохраняем заключение
врача (и диагноз / рекомендации), а не ищем в тексте «биомаркеры».
Работает только с уже очищенным от ПДн текстом.
"""

from __future__ import annotations

import re

LAB_REPORT = "lab_report"
IMAGING = "imaging_text"
DISCHARGE = "discharge"
DOC_TYPES = (LAB_REPORT, IMAGING, DISCHARGE)

# (подпись для пользователя, шаблон). Порядок важен: более узкие раньше общих.
_STUDY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("ЭхоКГ", r"\bэхо\s*-?\s*кг\b|эхокардиограф"),
        ("УЗИ", r"\bузи\b|ультразвуков|\bуздг\b|допплер|дуплексн|ультрасонограф"),
        ("МРТ", r"\bмрт\b|магнитно\s*-?\s*резонанс"),
        ("КТ", r"\bмскт\b|\bкт\b|компьютерн\w*\s+томограф"),
        ("Маммография", r"маммограф"),
        ("Флюорография", r"флюорограф"),
        ("Рентген", r"рентген"),
        ("Холтер", r"холтер"),
        ("ЭКГ", r"\bэкг\b|электрокардиограф"),
        ("ЭЭГ", r"\bээг\b|электроэнцефалограф"),
        ("Денситометрия", r"денситометр"),
        ("Эндоскопия", r"\bфгдс\b|\bэгдс\b|гастроскоп|колоноскоп|эндоскоп|бронхоскоп"),
    )
)

_DISCHARGE_STRONG = re.compile(
    r"эпикриз|выписка\s+из\s+(?:медицинской|амбулаторной|истории)|история\s+болезни|"
    r"медицинская\s+карта\s+стационарного",
    re.IGNORECASE,
)
_DISCHARGE_WEAK = re.compile(
    r"консультаци\w+\s+(?:врача|специалиста)|осмотр\s+врача|приём\s+врача|прием\s+врача|"
    r"(?:клинический|основной|заключительный)\s+диагноз|медицинское\s+заключение|"
    r"заключение\s+(?:врача|специалиста)",
    re.IGNORECASE,
)

# Заголовки разделов. Что попадает в «заключение», а что лишь ограничивает раздел.
_KEEP_HEADINGS = (
    r"заключение(?:\s+врача|\s+специалиста|\s+исследования)?",
    r"выводы?",
    r"(?:клинический|основной|заключительный|сопутствующий|предварительный)?\s*диагноз(?:\s+основной)?",
    r"рекомендации|рекомендовано",
    r"impression|conclusion",
)
_STOP_HEADINGS = (
    r"описание",
    r"протокол(?:\s+исследования)?",
    r"жалобы",
    r"анамнез(?:\s+\w+)?",
    r"объективно",
    r"проведено(?:\s+лечение)?",
    r"лечение",
    r"результаты(?:\s+\w+)?",
    r"дата(?:\s+\w+)?",
    r"техника(?:\s+исследования)?",
)

_HEADING_RE = re.compile(
    r"(?im)^[ \t]*(?P<head>"
    + "|".join(f"(?P<k{i}>{h})" for i, h in enumerate(_KEEP_HEADINGS))
    + "|"
    + "|".join(f"(?:{h})" for h in _STOP_HEADINGS)
    + r")[ \t]*(?::|\.|-|—|\n|$)"
    # подпись врача закрывает раздел, как бы ни была оформлена строка
    + r"|^[ \t]*(?:врач|подпись|исследование\s+(?:выполнил|провел|провёл))\w*\b"
)

_STUDY_LABELS = frozenset(label for label, _ in _STUDY_PATTERNS) | {"Обследование"}

MAX_CONCLUSION_CHARS = 900


def detect_study_label(text: str, title: str = "") -> str | None:
    """Короткая подпись исследования: «УЗИ», «МРТ», «ЭКГ»... или None."""
    head = f"{title}\n{text[:1500]}"
    for label, pattern in _STUDY_PATTERNS:
        if pattern.search(head):
            return label
    for label, pattern in _STUDY_PATTERNS:
        if pattern.search(text):
            return label
    return None


# Где в протоколе названа область исследования.
_AREA_FIELD_RE = re.compile(
    r"(?im)^[ \t]*(?:область|зона|объект|орган)\w*\s+исследовани\w*\s*[:\-—]\s*(?P<area>[^\n]{3,90})"
)
# «МРТ пояснично-крестцового отдела…», «Ультразвуковое исследование органов брюшной полости…»
_STUDY_WORDS = (
    r"мрт|мскт|кт|узи|уздг|магнитно\s*-?\s*резонансн\w+\s+томограф\w+|"
    r"компьютерн\w+\s+томограф\w+|ультразвуков\w+\s+исследовани\w+|"
    r"рентгенограф\w+|рентген\w*|дуплексн\w+\s+сканировани\w+"
)
_STUDY_AREA_RE = re.compile(
    rf"(?i)(?<![а-яё])(?:{_STUDY_WORDS})(?![а-яё])[ \t]+(?P<area>[а-яё][а-яё\- \t]{{2,90}})"
)
# Первое слово области: прилагательное или анатомическое существительное в родительном падеже.
_AREA_START_RE = re.compile(
    r"(?i)^(?:[\w\-]+(?:ого|его|ой|ей|ых|их)|органов|сосудов|суставов|позвоночника|мозга|"
    r"железы|желез|почек|сердца|печени|лёгких|легких|груди|шеи|головы|таза|малого|"
    r"брюшной|щитовидной|молочных|коленного|плечевого|тазобедренного|голеностопного)(?![а-яё])"
)
# Слова, после которых идёт уже не область: «с контрастом», «на аппарате», «от 12.03…».
_AREA_STOP_RE = re.compile(
    r"(?i)(?<![а-яё])(?:с|со|без|на|от|в|во|по|и|при|аппарат\w*|режим\w*|контраст\w*|"
    r"заключение|описание|протокол|дата)(?![а-яё])"
)


def detect_study_area(text: str) -> str | None:
    """
    Область исследования для заголовка: «пояснично-крестцового отдела позвоночника».
    Ищем поле «Область исследования: …» (тогда результат начинается с «: ») или слова
    сразу после «МРТ/КТ/УЗИ…».
    """
    head = text[:2000]
    m = _AREA_FIELD_RE.search(head)
    if m:
        area = re.split(r"[.;,(]", m.group("area"))[0].strip()
        if 3 <= len(area) <= 80:
            # Поле обычно в именительном падеже («коленный сустав») — отделяем двоеточием.
            return ": " + (area[:1].lower() + area[1:] if not area[:2].isupper() else area)
    for m in _STUDY_AREA_RE.finditer(head):
        candidate = m.group("area").splitlines()[0]
        stop = _AREA_STOP_RE.search(candidate)
        if stop:
            candidate = candidate[: stop.start()]
        words = candidate.split()[:6]
        if not words or not _AREA_START_RE.match(words[0]):
            continue
        area = " ".join(words).lower().strip(" -")
        if len(area) >= 4:
            return area
    return None


def study_title(text: str, title: str = "") -> str | None:
    """«МРТ пояснично-крестцового отдела позвоночника», «УЗИ» или None."""
    label = detect_study_label(text, title)
    if not label:
        return None
    area = detect_study_area(text)
    if not area:
        return label
    return f"{label}{area}" if area.startswith(":") else f"{label} {area}"


def classify_document(text: str, title: str = "", biomarkers_found: int = 0) -> str:
    """
    lab_report | imaging_text | discharge.

    biomarkers_found: сколько показателей lab_parser нашёл бы в тексте. Выписка
    часто содержит таблицу анализов, но остаётся выпиской.
    """
    head = f"{title}\n{text[:1500]}"
    if _DISCHARGE_STRONG.search(head):
        return DISCHARGE
    study = detect_study_label(text, title)
    if study and biomarkers_found < 3:
        return IMAGING
    if biomarkers_found > 0:
        return LAB_REPORT
    if study:
        return IMAGING
    if _DISCHARGE_WEAK.search(text) or re.search(r"(?im)^\s*заключение\b", text):
        return DISCHARGE
    return LAB_REPORT


def _clean(fragment: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in fragment.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()


def extract_conclusion(text: str, max_chars: int = MAX_CONCLUSION_CHARS) -> str:
    """
    Заключение, диагноз и рекомендации из протокола или выписки.
    Если явных разделов нет, возвращает начало текста.
    """
    matches = list(_HEADING_RE.finditer(text))
    parts: list[str] = []
    for idx, m in enumerate(matches):
        keep = any(m.group(f"k{i}") for i in range(len(_KEEP_HEADINGS)))
        if not keep:
            continue
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = _clean(text[m.end():end])
        if not body:
            continue
        heading = _clean(m.group("head")).rstrip(":").strip()
        heading = heading[:1].upper() + heading[1:].lower()
        parts.append(f"{heading}: {body}")

    if parts:
        result = "\n".join(parts)
    else:
        result = _clean(text)

    if len(result) > max_chars:
        result = result[:max_chars].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return result


_FILENAME_RE = re.compile(r"\.(?:pdf|png|jpe?g|webp|gif|bmp|heic|heif|txt)\s*$", re.IGNORECASE)


def looks_like_filename(title: str | None) -> bool:
    return bool(title) and bool(_FILENAME_RE.search(title or ""))


def display_title(
    doc_type: str, title: str | None, text: str, biomarker_names: list[str] | None = None
) -> str:
    """
    Заголовок документа для показа. Имя файла заменяем автоматическим, а голое «МРТ»/«УЗИ»
    (так сохранялись протоколы раньше) дополняем областью исследования.
    """
    title = (title or "").strip()
    if doc_type == IMAGING and (not title or looks_like_filename(title) or title in _STUDY_LABELS):
        return study_title(text, title if not looks_like_filename(title) else "") or title or "Обследование"
    if not title or looks_like_filename(title):
        return auto_title(doc_type, biomarker_names)
    return title


def auto_title(doc_type: str, biomarker_names: list[str] | None = None, study_label: str | None = None) -> str:
    """
    Заголовок карточки без имени файла: в имени часто фамилия («Анализы_Иванова.pdf»),
    и фильтр ПДн её не ловит. «Анализы: ТТГ, Ферритин, Гемоглобин», «УЗИ», «Выписка».
    """
    if doc_type == DISCHARGE:
        return "Выписка"
    if doc_type == IMAGING:
        return study_label or "Обследование"
    short = []
    for name in biomarker_names or []:
        s = name.split(" (")[0].strip()
        if s and s not in short:
            short.append(s)
    if not short:
        return "Бланк анализа"
    head = ", ".join(short[:3])
    return f"Анализы: {head}" + (f" и ещё {len(short) - 3}" if len(short) > 3 else "")
