from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
import json
import re
from typing import Any
import pymupdf as fitz

from app.services import pii_ner
from app.services.ocr import MAX_OCR_PAGES, ocr_image_bytes, ocr_pdf_page, page_needs_ocr


@dataclass
class ScrubResult:
    scrubbed_text: str
    redacted_count: int = 0
    redacted_types: list[str] = field(default_factory=list)
    detected_birth_year: int | None = None
    matched_spans: list[str] = field(default_factory=list)
    # Сколько страниц/картинок пришлось распознавать (скан без текстового слоя)
    ocr_pages: int = 0
    # Второе прочтение скана для сверки цифр. Не обезличено: только в памяти, не сохранять и не отправлять
    ocr_check_text: str | None = field(default=None, repr=False)


# Словарь стоп-слов, чтобы медицинские термины из 3 слов с заглавной не путались с ФИО
MEDICAL_NON_NAME_WORDS = {
    "Общий",
    "Клинический",
    "Анализ",
    "Крови",
    "Мочи",
    "Биохимический",
    "Тиреотропный",
    "Гормон",
    "Витамин",
    "Железо",
    "Ферритин",
    "Глюкоза",
    "Холестерин",
    "Инвитро",
    "Гемотест",
    "Хеликс",
    "Ситилаб",
    "Лаборатория",
    "Медицинский",
    "Центр",
    "Клиника",
    "Результат",
    "Исследования",
    "Референсные",
    "Значения",
}


# Частые русские имена (именительный падеж): «Анна Виртанен», «Соколова Мария» в свободном тексте.
# Слова, которые чаще значат не имя (Вера, Надежда, Любовь, Слава, Роза, Лилия), не включены:
# их ловят шаблоны с отчеством или «меня зовут».
_FIRST_NAMES = (
    "Александр|Алексей|Анатолий|Андрей|Антон|Аркадий|Арсений|Артём|Артем|Борис|Вадим|Валентин|Валерий|"
    "Василий|Виктор|Виталий|Владимир|Владислав|Всеволод|Вячеслав|Геннадий|Георгий|Глеб|Григорий|Данил|Даниил|"
    "Денис|Дмитрий|Евгений|Егор|Захар|Иван|Игорь|Илья|Кирилл|Константин|Лев|Леонид|Макар|Максим|Марк|"
    "Матвей|Михаил|Никита|Николай|Олег|Павел|Пётр|Петр|Роман|Руслан|Савелий|Святослав|Семён|Семен|Сергей|"
    "Станислав|Степан|Тимофей|Тимур|Фёдор|Федор|Филипп|Юрий|Ярослав|"
    "Александра|Алёна|Алена|Алина|Алиса|Алла|Анастасия|Ангелина|Анна|Антонина|Арина|Валентина|Валерия|"
    "Варвара|Василиса|Вероника|Виктория|Галина|Дарья|Диана|Ева|Евгения|Екатерина|Елена|Елизавета|Жанна|"
    "Зинаида|Злата|Зоя|Инна|Ирина|Карина|Кира|Кристина|Ксения|Лариса|Людмила|Майя|Маргарита|Марина|Мария|"
    "Милана|Наталья|Наталия|Нина|Оксана|Олеся|Ольга|Полина|Раиса|Светлана|София|Софья|Таисия|Тамара|"
    "Татьяна|Ульяна|Юлия|Яна"
)


# Паттерны прямых персональных данных РФ (ФИО, дата рождения, телефон, СНИЛС, ОМС, паспорт, адрес, ИНЗ заказа)
PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "birth_date",
        re.compile(
            r"(?:Дата\s*рождения|Д\.?\s*Р\.?)\s*[:\-–]?\s*(\d{2})[./\-](\d{2})[./\-](19\d{2}|20\d{2})",
            re.IGNORECASE,
        ),
        r"Год рождения: \3 [ДЕНЬ И МЕСЯЦ СКРЫТЫ]",
    ),
    (
        "labeled_fio",
        re.compile(
            r"((?:Пациент|ФИО|Ф\.И\.О\.|Заказчик|Плательщик|Обследуемый|Больной|Врач)\s*[:\-–]\s*)"
            r"([А-ЯЁ][а-яё\-]+(?:\s+[А-ЯЁ][а-яё\-]+){1,2}|[А-ЯЁ]{2,}(?:\s+[А-ЯЁ]{2,}){1,2})",
        ),
        r"\1[ФИО СКРЫТО]",
    ),
    (
        # «Пациент: Иванов И И Год р.: 1950»: инициалы без точек, рядом другие поля шапки
        "labeled_fio_initials",
        re.compile(
            r"((?:Пациент(?:ка)?|ФИО|Ф\.И\.О\.|Заказчик|Плательщик|Обследуемый|Больной|Врач)[ \t]*[:;\-–][ \t]*)"
            r"((?:[А-ЯЁ][а-яё\-]{2,}|[А-ЯЁ][А-ЯЁ\-]{2,})[ \t]+[А-ЯЁ]\.?[ \t]?(?:[А-ЯЁ]\.?)?)(?![А-Яа-яЁё])",
        ),
        r"\1[ФИО СКРЫТО]",
    ),
    (
        "patronymic_fio_mixed",
        re.compile(
            r"\b([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]*(?:ович|евич|ич|овна|евна|ична|инична))\b"
        ),
        "[ФИО СКРЫТО]",
    ),
    (
        "patronymic_fio_caps",
        re.compile(
            r"\b([А-ЯЁ]{2,}(?:-[А-ЯЁ]{2,})?\s+[А-ЯЁ]{2,}\s+[А-ЯЁ]{2,}(?:ОВИЧ|ЕВИЧ|ИЧ|ОВНА|ЕВНА|ИЧНА|ИНИЧНА))\b"
        ),
        "[ФИО СКРЫТО]",
    ),
    (
        "fio_with_initials",
        re.compile(
            # «Иванова А. А.», «ПЕТРОВ В.В.», «А.А. Иванова». После точки инициала \b не работает,
            # поэтому граница слова проверяется только у фамилии.
            r"(?<![\w])(?:[А-ЯЁ][а-яё]{2,}(?:-[А-ЯЁ][а-яё]{2,})?|[А-ЯЁ]{3,})[ \t]+[А-ЯЁ]\.[ \t]*[А-ЯЁ]\."
            r"|\b[А-ЯЁ]\.[ \t]*[А-ЯЁ]\.[ \t]*(?:[А-ЯЁ][а-яё]{2,}|[А-ЯЁ]{3,})\b"
        ),
        "[ФИО СКРЫТО]",
    ),
    (
        "birth_date_words",
        re.compile(
            r"(?:Дата\s*рождения|Д\.?\s*Р\.?|родил(?:ся|ась))\s*[:\-–]?\s*\d{1,2}\s+"
            r"(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+(19\d{2}|20\d{2})(?:\s*г(?:ода|\.)?)?",
            re.IGNORECASE,
        ),
        r"Год рождения: \1 [ДЕНЬ И МЕСЯЦ СКРЫТЫ]",
    ),
    (
        "intro_name",
        re.compile(
            r"((?:[Мм]еня\s+зовут|[Зз]овут|[Мм]о[её]\s+имя|[Мм]оя\s+фамилия|[Пп]ациент(?:ка)?|[Бб]ольн(?:ой|ая)|[Рр]еб[её]нок|[Сс]ын|[Дд]очь|[Мм]ама|[Пп]апа|[Мм]уж|[Жж]ена)\s+)"
            r"([А-ЯЁ][а-яё\-]+(?:\s+[А-ЯЁ][а-яё\-]+){0,2})"
        ),
        r"\1[ФИО СКРЫТО]",
    ),
    (
        "known_first_name",
        re.compile(
            r"(?<![\wА-Яа-яЁё])(?:(?:" + _FIRST_NAMES + r")\s+[А-ЯЁ][а-яё]{2,}(?:-[А-ЯЁ][а-яё]+)?"
            r"|[А-ЯЁ][а-яё]{2,}(?:-[А-ЯЁ][а-яё]+)?\s+(?:" + _FIRST_NAMES + r"))(?![\wА-Яа-яЁё])"
        ),
        "[ФИО СКРЫТО]",
    ),
    (
        "name_with_patronymic_any_case",
        re.compile(
            r"(?<![\wА-Яа-яЁё])[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]*(?:ович|евич|ьич|овн|евн|ичн|инич)[а-яё]{0,3}(?![\wА-Яа-яЁё])"
        ),
        "[ФИО СКРЫТО]",
    ),
    (
        "snils",
        re.compile(r"\b\d{3}-\d{3}-\d{3}[\s\-]?\d{2}\b|СНИЛС\s*[:№\-]?\s*\d{3}[\s\-]?\d{3}[\s\-]?\d{3}[\s\-]?\d{2}\b", re.IGNORECASE),
        "[СНИЛС СКРЫТ]",
    ),
    (
        "oms_policy",
        re.compile(r"(?:Полис\w*(?:\s*ОМС)?\s*[:№\-]?\s*)?\b\d{16}\b|(?<!\d)\d{4}(?:[ \-]\d{4}){3}(?!\d)|Полис\w*(?:\s*ОМС)?\s*[:№\-]?\s*(?:\d[\s\-]?){15}\d\b", re.IGNORECASE),
        "[ПОЛИС СКРЫТ]",
    ),
    (
        "passport_rf",
        re.compile(
            r"(?:Паспорт(?:\s*РФ)?\s*[:№\-]?\s*)\d{2}\s?\d{2}\s*(?:№\s*)?\d{6}",
            re.IGNORECASE,
        ),
        "[ПАСПОРТ СКРЫТ]",
    ),
    (
        "phone",
        re.compile(
            r"(?:\+7|8)[\s\-()]*\d{3}[\s\-()]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}\b"
            # мобильный без +7/8: «912 345 67 89», «(912) 345-67-89», «9123456789»
            r"|(?<![\d.,])\(?9\d{2}\)?[\s\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?![\d.,]\d)"
        ),
        "[ТЕЛЕФОН СКРЫТ]",
    ),
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        "[EMAIL СКРЫТ]",
    ),
    (
        "address",
        re.compile(
            r"(?:Адрес(?:\s*проживания|\s*регистрации)?\s*[:\-–]\s*[^\n]+|"
            r"\b(?:г\.|город)\s*[А-ЯЁ][а-яё\-]+,\s*(?:ул\.|улица|пр-т|проспект|пер\.|бул\.|ш\.)\s*[^\n,;]+(?:,\s*(?:д\.|дом|корп\.|кв\.)\s*[^\n,;]+){1,3})",
            re.IGNORECASE,
        ),
        "[АДРЕС СКРЫТ]",
    ),
    (
        "street_address",
        re.compile(
            # «ул. Ленина 5 кв 3», «на улице Мира, д. 12» — улица с заглавной буквы и номер дома
            # «ул Садовая» без точки — так пишут в табличных бланках
            r"(?<![\wА-Яа-яЁё])(?i:ул\.?(?=\s)|ул\.|улиц[аеуы]|пр-т|просп(?:ект|\.)|пер\.|переул(?:ок|ке)|бул\.|бульвар[ае]?|шоссе|наб\.|набережн(?:ая|ой))\s*"
            r"[А-ЯЁ0-9][А-Яа-яЁё0-9\-.]*(?:\s+[А-ЯЁ][а-яё\-]+)?"
            r"(?:[\s,]*(?i:д\.?|дом|корп\.?|к\.?|стр\.?|кв\.?|квартир[аеы])?\s*\d+[а-яА-Я]?(?:[/\-]\d+)?){1,4}"
        ),
        "[АДРЕС СКРЫТ]",
    ),
    (
        "lab_order_id",
        re.compile(
            r"(?<![\wА-Яа-яЁё])(?:ИНЗ|Заказ|Номер\s*заказа|Штрих-?код|Заявка)(?![а-яё])\s*[№:\-–]?\s*[A-ZА-Я0-9\-]{5,20}",
            re.IGNORECASE,
        ),
        "[НОМЕР ЗАКАЗА СКРЫТ]",
    ),
]


# Дата рождения без подписи «Дата рождения»: «Иванова М. П., 14.05.1984 г.р.», «родилась 14.05.1984».
# Год оставляем, как и в остальных правилах: он нужен для возраста.
_MONTHS = "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
_ANY_DATE = (
    r"(?<!\d)\d{1,2}(?:[ \t]*[./\-][ \t]*\d{1,2}[ \t]*[./\-][ \t]*|[ \t]+(?:" + _MONTHS + r")[ \t]+)((?:19|20)\d{2}|\d{2})(?!\d)"
)
_BIRTH_BEFORE_MARK = re.compile(
    _ANY_DATE + r"[ \t]*,?[ \t]*\(?(?:г(?:од[а]?)?\.?[ \t]*/?[ \t]*р(?:ожд\w*)?(?![а-яё])\.?|рожд\w*)", re.IGNORECASE
)
_BIRTH_AFTER_MARK = re.compile(
    r"(?<![а-яё])((?:родил(?:ся|ась)|рожд[её]н(?:а|ия)?|рожд\.|д/р|г\.?[ \t]*р\.)[ \t]*[:\-–]?[ \t]*)" + _ANY_DATE, re.IGNORECASE
)
# Сразу после скрытого ФИО. Там бывает и дата подписи врача, поэтому только давний год
_BIRTH_AFTER_NAME = re.compile(
    r"(\[ФИО СКРЫТО\](?:[ \t]*[,;|(][ \t]*|[ \t]+)(?:(?:муж|жен|м|ж)(?![а-яё])\.?[ \t,;|]*)?)" + _ANY_DATE, re.IGNORECASE
)
_MIN_AGE_WITHOUT_MARK = 12


def _hide_bare_birth_dates(text: str) -> tuple[str, list[str], int | None]:
    fragments: list[str] = []
    years: list[int] = []

    def hidden(year: str, date_text: str) -> str:
        fragments.append(date_text)
        if len(year) != 4:
            return "[ДАТА РОЖДЕНИЯ СКРЫТА]"
        years.append(int(year))
        return f"Год рождения: {year} [ДЕНЬ И МЕСЯЦ СКРЫТЫ]"

    def after_name(m: re.Match[str]) -> str:
        year = m.group(2)
        if len(year) != 4 or int(year) > date.today().year - _MIN_AGE_WITHOUT_MARK:
            return m.group(0)
        return m.group(1) + hidden(year, m.group(0)[len(m.group(1)) :])

    text = _BIRTH_BEFORE_MARK.sub(lambda m: hidden(m.group(1), m.group(0)), text)
    text = _BIRTH_AFTER_MARK.sub(lambda m: m.group(1) + hidden(m.group(2), m.group(0)[len(m.group(1)) :]), text)
    text = _BIRTH_AFTER_NAME.sub(after_name, text)
    return text, fragments, years[0] if years else None


# Модель иногда закрывает только середину длинного номера: «7700 [ПОЛИС СКРЫТ] 4455»
_NUMBER_MARK = r"\[(?:ПОЛИС|СНИЛС|ПАСПОРТ|ДОКУМЕНТ|НОМЕР ДОКУМЕНТА|ТЕЛЕФОН) СКРЫТ\]"
_NUMBER_TAILS = re.compile(
    r"(?:(?<![\d.,])\d{3,}[ \t\-]*)*(" + _NUMBER_MARK + r")(?:[ \t\-]*(?:" + _NUMBER_MARK + r"|\d{3,}(?![\d.,]*\d|[ \t]*[а-яёa-z/%])))*", re.IGNORECASE
)


def scrub_text_pii(raw_text: str) -> ScrubResult:
    """
    Удаляет прямые персональные данные (ФИО, телефон, email, паспорт, СНИЛС, полис, адрес, заказ)
    в оперативной памяти до сохранения текста в БД или передачи в ИИ.
    """
    text = raw_text
    total_count = 0
    types_seen: list[str] = []
    matched_spans: list[str] = []
    birth_year: int | None = None

    for pii_type, pattern, replacement in PII_PATTERNS:
        matches = list(pattern.finditer(text))
        if not matches:
            continue

        valid_matches = 0
        for m in matches:
            full_match = m.group(0)
            if pii_type in ("patronymic_fio_mixed", "patronymic_fio_caps"):
                words = {w.capitalize() for w in full_match.split()}
                if words & MEDICAL_NON_NAME_WORDS:
                    continue
            if pii_type == "birth_date" and len(m.groups()) >= 3:
                try:
                    birth_year = int(m.group(3))
                except ValueError:
                    pass
                matched_spans.append(full_match)
            elif pii_type in ("labeled_fio", "labeled_fio_initials") and len(m.groups()) >= 2:
                matched_spans.append(m.group(2))
            else:
                matched_spans.append(full_match)
            valid_matches += 1

        if valid_matches > 0:
            text, count = pattern.subn(replacement, text)
            total_count += count
            if pii_type not in types_seen:
                types_seen.append(pii_type)

    text, birth_fragments, bare_year = _hide_bare_birth_dates(text)
    if birth_fragments:
        total_count += len(birth_fragments)
        matched_spans.extend(birth_fragments)
        birth_year = birth_year or bare_year
        if "birth_date" not in types_seen:
            types_seen.append("birth_date")
    text = _NUMBER_TAILS.sub(r"\1", text)

    return ScrubResult(
        scrubbed_text=text,
        redacted_count=total_count,
        redacted_types=types_seen,
        detected_birth_year=birth_year,
        matched_spans=matched_spans,
    )


# === Бланк-таблица: подпись на одной строке, значение — на следующей ===
# «Фамилия пациента\nПетренко», «Дата рождения пациента\n14.06.1975», «№ заказа\n555666777».
# Так текст выходит из PDF табличных бланков (Гемотест и др.), и шаблоны «Подпись: значение» его не видят.
_L_NAME = r"Пациент(?:ка)?|Ф\.?\s*И\.?\s*О\.?(?:\s*пациента)?|Фамилия(?:,?\s*имя(?:,?\s*отчество)?)?(?:\s*пациента)?|Имя(?:\s*пациента)?|Отчество(?:\s*пациента)?|Направляющий\s+врач|Лечащий\s+врач|Заказчик|Плательщик"
_L_BIRTH = r"Дата\s+рождения(?:\s*пациента)?|Д\.\s*р\.?|Год\s+рождения"
_L_ADDRESS = r"Адрес(?:\s*пациента|\s*проживания|\s*регистрации)?"
_L_ORDER = r"(?:№|Номер)\s*заказа|ИНЗ|Штрих-?код|(?:№|Номер)\s*(?:пробы|направления|заявки)"
_L_DOC = r"(?:№|Номер)\s*(?:страхового\s+)?полиса|Полис(?:\s*ОМС|\s*ДМС)?|СНИЛС|Паспорт|ИНН|(?:№|Номер)\s*(?:истории\s+болезни|медицинской\s+карты|карты)(?:\s*пациента)?|Медицинская\s+карта(?:\s*№)?"
_L_CONTACT = r"Телефон(?:\s*пациента)?|Тел\.?|E-?mail|Эл\.?\s*почта|Электронная\s+почта"

_LABEL_LINE_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (kind, re.compile(r"^\s*(?:" + pat + r")\s*[:№]?\s*$", re.IGNORECASE), placeholder)
    for kind, pat, placeholder in (
        ("label_birth_date", _L_BIRTH, ""),  # особый случай: оставляем год
        ("label_fio", _L_NAME, "[ФИО СКРЫТО]"),
        ("label_address", _L_ADDRESS, "[АДРЕС СКРЫТ]"),
        ("label_order_id", _L_ORDER, "[НОМЕР СКРЫТ]"),  # «ЗАКАЗА СКРЫТ» снова поймал бы шаблон заказа
        ("label_document", _L_DOC, "[НОМЕР ДОКУМЕНТА СКРЫТ]"),
        ("label_contact", _L_CONTACT, "[КОНТАКТ СКРЫТ]"),
    )
]
# Продолжение подписи, перенесённое на свою строку: «Номер истории болезни\nпациента»
_LABEL_TAIL = re.compile(r"^\s*(?:пациента|пациентки|больного|больной)\s*:?\s*$", re.IGNORECASE)
_DATE_WITH_YEAR = re.compile(r"\b\d{1,2}[./\-]\d{1,2}[./\-]((?:19|20)\d{2})\b")
_LONG_NUMBER = re.compile(r"\d[\d\s\-]{4,}\d")
_MAX_VALUE_LINE = 160
# Слова заголовков таблицы: такая строка — следующая подпись, а не ФИО
_HEADER_WORDS = re.compile(
    r"пациент|дата|номер|№|пол\b|отделени|палат|диагноз|исследовани|результат|значени|направлени|регистрац",
    re.IGNORECASE,
)


def _looks_like_value(kind: str, value: str) -> bool:
    v = value.strip()
    if not v or v in ("-", "—", "–") or len(v) > _MAX_VALUE_LINE or _label_kind(value):
        return False
    if kind in ("label_order_id", "label_document", "label_contact", "label_address", "label_birth_date"):
        # номер, телефон, дом, дата — без цифр это не значение (разве что почта)
        return bool(re.search(r"\d", v)) or (kind == "label_contact" and "@" in v)
    # ФИО: с заглавной буквы (или уже скрыто моделью) и не похоже на заголовок столбца
    return (v[0].isupper() or v.startswith("[")) and not _HEADER_WORDS.search(v)


def _label_kind(line: str) -> tuple[str, str] | None:
    for kind, pattern, placeholder in _LABEL_LINE_RULES:
        if pattern.match(line):
            return kind, placeholder
    return None


def _hide_values_under_labels(text: str) -> tuple[str, int, list[str], list[str], int | None]:
    """Скрывает строку-значение под строкой-подписью. Возвращает
    (текст, сколько скрыто, виды, исходные фрагменты для вырезания из PDF, год рождения)."""
    lines = text.split("\n")
    count = 0
    kinds: list[str] = []
    fragments: list[str] = []
    birth_year: int | None = None
    i = 0
    while i < len(lines):
        found = _label_kind(lines[i])
        if not found:
            i += 1
            continue
        kind, placeholder = found
        j = i + 1
        # Пустые строки и хвост подписи («пациента») пропускаем
        while j < len(lines) and (not lines[j].strip() or _LABEL_TAIL.match(lines[j])):
            j += 1
        if j >= len(lines):
            break
        value = lines[j]
        # Значения нет («№ страхового полиса» без номера): следующая строка — уже другая подпись
        if not _looks_like_value(kind, value):
            i += 1
            continue
        if kind == "label_birth_date":
            m = _DATE_WITH_YEAR.search(value)
            if m:
                birth_year = int(m.group(1))
                lines[j] = f"Год рождения: {m.group(1)} [ДЕНЬ И МЕСЯЦ СКРЫТЫ]"
            elif re.fullmatch(r"\s*(?:19|20)\d{2}\s*(?:г\.?(?:\s*р\.?)?)?\s*", value):
                i = j + 1  # только год — его оставляем
                continue
            else:
                lines[j] = "[ДАТА РОЖДЕНИЯ СКРЫТА]"
        else:
            if kind == "label_fio":
                m = _DATE_WITH_YEAR.search(value)  # «Иванов И. И. | М | 14.06.1975»
                if m and birth_year is None:
                    birth_year = int(m.group(1))
            lines[j] = placeholder
        raw_value = value.strip()
        if "[" not in raw_value and len(raw_value) >= 4:
            fragments.append(raw_value)
        fragments.extend(d.group(0) for d in _DATE_WITH_YEAR.finditer(value))
        fragments.extend(n.group(0).strip() for n in _LONG_NUMBER.finditer(value))
        count += 1
        if kind not in kinds:
            kinds.append(kind)
        i = j + 1
    return "\n".join(lines), count, kinds, fragments, birth_year


# На фото фамилия бывает прочитана с ошибкой («J punyu BB») и на имя не похожа. Поэтому в распознанном
# тексте скрываем после «Пациент:» всё до следующего поля шапки или конца строки. На цифре не
# останавливаемся: «К0валенко» — это тоже фамилия, и её хвост остался бы виден.
_OCR_PATIENT_FIELD = re.compile(
    r"((?<![\wА-Яа-яЁё])(?:Пациент(?:ка)?|Ф\.?\s?И\.?\s?О\.?|Фамилия)[ \t]*[:;][ \t]*)"
    r"(\S[^\n]*?)(?=[ \t]*(?:(?<![\wА-Яа-яЁё])(?:Год|Дата|Пол|Код|Возраст)(?![\wа-яё])|№|$))",
    re.IGNORECASE | re.MULTILINE,
)


# Слова шапки и таблицы бланка: если они попали в строку «Пациент:», по всему документу их не стираем
_FORM_WORDS = {
    "анализы", "белок", "биохимия", "больница", "взятия", "врач", "время", "дата", "диагностика", "единицы",
    "заказ", "заключение", "исследование", "исследований", "кровь", "материал", "моча", "норма", "общая", "общее",
    "отделение", "пациент", "пациентка", "показатель", "поликлиника", "проба", "результаты", "сыворотка",
}


@lru_cache(maxsize=1)
def _protected_words() -> frozenset[str]:
    """Слова бланка и все слова из названий показателей каталога."""
    from app.services.lab_parser import BIOMARKER_CATALOG

    names = [name for spec in BIOMARKER_CATALOG for name in (spec.display_name, *spec.aliases)]
    words = {w for name in names for w in re.findall(r"[а-яё]{4,}", name.lower())}
    # «по Сухареву» в названии анализа не делает эту фамилию обычным словом
    words -= {w for name in names for w in re.findall(r"\bпо ([а-яё]{4,})", name.lower())}
    return frozenset(words | _FORM_WORDS | {w.lower() for w in MEDICAL_NON_NAME_WORDS})


def scrub_ocr_text(raw_text: str) -> ScrubResult:
    """Очистка текста, распознанного с фото или скана: scrub_document_text и строгое правило для ФИО."""
    names: list[str] = []

    def hide(m: re.Match[str]) -> str:
        names.append(m.group(2).strip())
        return m.group(1) + "[ФИО СКРЫТО]"

    text = _OCR_PATIENT_FIELD.sub(hide, raw_text)
    # Та же фамилия может стоять ещё где-то на бланке (подпись, следующая страница)
    for word in {w for name in names for w in re.findall(r"[А-ЯЁ][А-Яа-яЁё]{3,}", name)}:
        if word.lower() in _protected_words():
            continue
        text = re.sub(rf"(?<![А-Яа-яЁё]){re.escape(word)}(?![А-Яа-яЁё])", "[ФИО СКРЫТО]", text, flags=re.IGNORECASE)
    res = scrub_document_text(text)
    if names:
        res.redacted_count += len(names)
        res.matched_spans = names + res.matched_spans
        if "labeled_fio" not in res.redacted_types:
            res.redacted_types = ["labeled_fio", *res.redacted_types]
    return res


def scrub_document_text(raw_text: str) -> ScrubResult:
    """
    Полная очистка текста документа (бланк, выписка, протокол) перед сохранением и отправкой в ИИ:
      1. локальная модель находит имена, адреса, контакты, номера документов (по исходному тексту:
         на уже почищенном правилами она ошибается чаще);
      2. правило «значение под подписью» для табличных бланков;
      3. прежние шаблоны (даты рождения, телефоны, СНИЛС, номера заказов...).
    Если модель задана, но не ответила, — PiiServiceUnavailable: такой текст дальше не идёт.
    """
    spans = pii_ner.detect(raw_text)
    text, ner_fragments, ner_kinds = pii_ner.mask(raw_text, spans)
    text, label_count, label_kinds, label_fragments, label_year = _hide_values_under_labels(text)
    res = scrub_text_pii(text)
    res.redacted_count += len(ner_fragments) + label_count
    res.redacted_types = ner_kinds + [k for k in label_kinds if k not in ner_kinds] + [
        k for k in res.redacted_types if k not in ner_kinds and k not in label_kinds
    ]
    res.matched_spans = ner_fragments + label_fragments + res.matched_spans
    if res.detected_birth_year is None:
        res.detected_birth_year = label_year
    return res


def scrub_pdf_bytes_in_memory(pdf_bytes: bytes) -> tuple[bytes, ScrubResult]:
    """
    Открывает PDF исключительно в RAM (без временных файлов на диске),
    извлекает текст, находит координаты ПДн, физически выжигает их из PDF-потока
    чёрными прямоугольниками (apply_redactions) и очищает метаданные документа.
    """
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        pages_text: list[str] = []
        check_text: list[str] = []
        ocr_pages = 0
        for page in doc:
            text = page.get_text("text")
            # Скан без текстового слоя: распознаём на сервере, в памяти
            if page_needs_ocr(text) and ocr_pages < MAX_OCR_PAGES:
                recognized = ocr_pdf_page(page)
                if recognized.text.strip():
                    text = recognized.text
                    check_text.append(recognized.check_text)
                    ocr_pages += 1
                else:
                    check_text.append(text)
            else:
                check_text.append(text)
            pages_text.append(text)
        full_raw_text = "\n".join(pages_text)

        scrub_res = scrub_ocr_text(full_raw_text) if ocr_pages else scrub_document_text(full_raw_text)
        scrub_res.ocr_pages = ocr_pages
        if ocr_pages:
            scrub_res.ocr_check_text = "\n".join(check_text)

        # Выжигаем найденные фрагменты ПДн непосредственно из векторного/текстового слоя PDF
        unique_spans = {s.strip() for s in scrub_res.matched_spans if len(s.strip()) >= 4}
        for page in doc:
            has_redactions = False
            for span in unique_spans:
                rects = page.search_for(span)
                for rect in rects:
                    page.add_redact_annot(rect, text="[СКРЫТО]", fill=(0, 0, 0), text_color=(1, 1, 1))
                    has_redactions = True
            if has_redactions:
                page.apply_redactions()

        # Очищаем встроенные PDF-метаданные (автор, заголовок, создатель)
        doc.set_metadata({})
        clean_pdf_bytes = doc.tobytes(garbage=4, deflate=True)
        return clean_pdf_bytes, scrub_res
    finally:
        doc.close()


def assert_outbound_payload_has_no_pii(text_payload: str) -> str:
    """
    Финальный шлюз безопасности перед отправкой запроса во внешние LLM (OpenRouter):
    повторно прогоняет сериализованный JSON через PII-фильтр.
    """
    # Локальная модель ещё раз ищет имена и адреса (жалоба, уточнения, вложения).
    # В JSON заменяем только куски внутри строк: через кавычку замена не проходит.
    spans = pii_ner.detect(text_payload)
    masked, _fragments, _kinds = pii_ner.mask(text_payload, spans, forbid_chars='"\\')
    # Правила (адрес «до конца строки» и т. п.) применяем к каждой строке JSON отдельно:
    # на однострочном JSON они съедали кавычки и запятые, и json.loads падал (HTTP 500).
    try:
        data = json.loads(masked)
    except ValueError:
        data = None
    if isinstance(data, (dict, list)):
        return json.dumps(_scrub_json_strings(data), ensure_ascii=False)
    return scrub_text_pii(masked).scrubbed_text


def _scrub_json_strings(value: Any) -> Any:
    """Рекурсивно чистит строковые значения и ключи, не трогая структуру JSON."""
    if isinstance(value, str):
        return scrub_text_pii(value).scrubbed_text
    if isinstance(value, list):
        return [_scrub_json_strings(v) for v in value]
    if isinstance(value, dict):
        return {
            (scrub_text_pii(k).scrubbed_text if isinstance(k, str) else k): _scrub_json_strings(v)
            for k, v in value.items()
        }
    return value


class PageNotRecognized(ValueError):
    """На одной из фотографий не нашлось текста. page — номер с единицы."""

    def __init__(self, page: int) -> None:
        super().__init__(f"page {page}")
        self.page = page


def scrub_image_document_in_memory(*images: bytes) -> ScrubResult:
    """
    Фото бланка или выписки, одно или несколько страниц одного документа:
    распознаём текст на сервере, склеиваем страницы по порядку и чистим от ПДн.
    """
    pages = []
    for number, image in enumerate(images, start=1):
        page = ocr_image_bytes(image)
        if not page.text.strip():
            raise PageNotRecognized(number)
        pages.append(page)
    res = scrub_ocr_text("\n".join(p.text for p in pages))
    res.ocr_pages = len(pages)
    res.ocr_check_text = "\n".join(p.check_text for p in pages)
    return res
