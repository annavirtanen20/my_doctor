"""
Извлечение показателей из бланка анализов внешней моделью (OpenRouter).

Модель получает только обезличенный текст: он уже прошёл локальную модель ПДн (контейнер pii)
и правила при загрузке, а перед отправкой ещё раз проходит финальный шлюз
assert_outbound_payload_has_no_pii. Если шлюз недоступен — текст наружу не уходит.

Модель только читает таблицу и отдаёт строгий JSON. Всё, что влияет на цифры, делает Python:
сопоставление с каталогом, пересчёт единиц, флаг относительно нормы бланка. Каждое число
модели сверяется с текстом бланка и с регулярным разбором: расхождение — «Проверьте цифры».
Регулярный разбор остаётся запасным путём, если модель недоступна или ответила мусором.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from typing import Any

import httpx

from app.core.config import settings
from app.services.lab_parser import (
    BiomarkerSpec,
    ParsedBiomarker,
    _qualitative_result,
    build_parsed_biomarker,
    detect_document_date_or_none,
    match_biomarker_spec,
    parse_lab_biomarkers,
    resolve_percent_variant,
    status_for_value,
)

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 30_000

SYSTEM_PROMPT = """Ты извлекаешь результаты лабораторных анализов из текста бланка российской лаборатории.
Текст получен из PDF или фото: ячейки таблицы могут стоять на отдельных строках, шапка повторяется на каждой странице,
встречаются коды номенклатуры (A09.05.020), «(Приказ МЗ РФ № 804н)», пояснения лаборатории и заглушки вида [ФИО СКРЫТО].

Верни ТОЛЬКО JSON-объект:
{
  "study_date": "ГГГГ-ММ-ДД или null — дата исследования / взятия биоматериала (не дата лицензии, печати, рождения)",
  "items": [
    {
      "name": "название показателя как в бланке, без кодов и «Приказ МЗ»",
      "value": число или null,
      "value_text": "текст результата для качественных тестов («отрицательный») или когда значение не число («1:15-1:40»), иначе null",
      "unit": "единица как в бланке («x10*9/л», «г/л», «%») или \"\"",
      "ref_low": число или null,
      "ref_high": число или null,
      "ref_text": "норма как в бланке («132 - 172», «< 41», «отрицательный»)",
      "flag": "high | low | abnormal | null — только если бланк сам отметил отклонение (+, ↑, *, H, L)"
    }
  ]
}

Правила:
- Каждый показатель один раз. Не выдумывай: только то, что есть в тексте. Значения переписывай точно, с точкой вместо запятой.
- Норма «< 41», «до 41», «менее 41» → ref_low null, ref_high 41. Норма «> 30» → ref_low 30, ref_high null.
- Отметка у значения («6.58+», «6.58↑») — это флаг, а не часть числа: value 6.58.
- Абсолютное число и процент одной клетки («Эозинофилы» и «Эозинофилы %») — два разных показателя; у процента unit «%».
- Качественные тесты (ВИЧ, гепатиты, сифилис и т.п.): value null, value_text — результат.
- Заголовки разделов, названия панелей («ОАК + МНО»), подписи, лицензии, комментарии лаборатории — не показатели.
"""


def enabled() -> bool:
    return bool(settings.openrouter_api_key.strip()) and bool(settings.model_lab_extractor.strip())


def _numbers_in_text(text: str) -> set[float]:
    nums: set[float] = set()
    for m in re.finditer(r"(?<![\d.,])\d+(?:[.,]\d+)?", text):
        try:
            nums.add(round(float(m.group(0).replace(",", ".")), 6))
        except ValueError:
            pass
    return nums


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:[.,]\d+)?", str(v))
    return float(m.group(0).replace(",", ".")) if m else None


def _other_code(name: str) -> str:
    """Показатель вне каталога: свой стабильный код, чтобы одинаковые названия складывались в динамику."""
    key = re.sub(r"[^a-zа-яё0-9%]+", " ", name.lower()).strip()
    return "X_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16].upper()


def call_model(text: str) -> dict[str, Any]:
    """Запрос к OpenRouter. Текст должен быть уже обезличен и пройти финальный шлюз."""
    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://web-doctor.online",
        "X-Title": "web-doctor-lab-extractor",
    }
    body: dict[str, Any] = {
        "model": settings.model_lab_extractor,
        "temperature": 0,
        "max_tokens": 8000,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
    }
    if settings.openrouter_enforce_zdr:
        body["provider"] = {"data_collection": "deny"}
    url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
    t0 = time.monotonic()
    with httpx.Client(timeout=settings.lab_extractor_timeout_seconds) as client:
        resp = client.post(url, headers=headers, json=body)
        if resp.status_code in (400, 404):
            body.pop("response_format", None)
            resp = client.post(url, headers=headers, json=body)
        resp.raise_for_status()
    logger.info("lab extractor: model=%s %.1fs", settings.model_lab_extractor, time.monotonic() - t0)
    content = (resp.json()["choices"][0]["message"].get("content") or "").strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.MULTILINE).strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start != -1 and end > start:
            return json.loads(content[start : end + 1])
        raise


def _from_model_item(item: dict[str, Any], text_numbers: set[float]) -> ParsedBiomarker | None:
    name = str(item.get("name") or "").strip()
    if not name or len(name) > 200:
        return None
    unit = str(item.get("unit") or "").strip()[:48]
    value = _num(item.get("value"))
    value_text = str(item.get("value_text") or "").strip() or None
    ref_low, ref_high = _num(item.get("ref_low")), _num(item.get("ref_high"))

    spec: BiomarkerSpec | None = match_biomarker_spec(name)
    if spec is not None:
        spec = resolve_percent_variant(spec, name, unit)

    # Качественный результат или значение-не-число («1:15-1:40»)
    if value is None:
        if not value_text:
            return None
        if spec is not None and spec.qualitative:
            return _qualitative_result(spec, name, value_text)
        res = _qualitative_result(_adhoc_spec(name), name, value_text)
        res.raw_unit = res.normalized_unit = unit
        return res

    if spec is not None and not spec.qualitative:
        res = build_parsed_biomarker(spec, name, value, unit, ref_low, ref_high)
    else:
        # Показатель не из каталога: показываем как есть, без пересчёта единиц
        res = ParsedBiomarker(
            canonical_code=_other_code(name),
            display_name=name[:160],
            raw_name=name[:200],
            raw_value=value,
            raw_unit=unit,
            normalized_value=value,
            normalized_unit=unit,
            ref_low=ref_low,
            ref_high=ref_high,
            status_flag=status_for_value(value, ref_low, ref_high),
            needs_confirmation=False,
        )

    # Защита от выдуманных цифр: значение и норма должны быть в самом бланке
    for n in (value, ref_low, ref_high):
        if n is not None and round(n, 6) not in text_numbers:
            res.needs_confirmation = True
    return res


def _adhoc_spec(name: str) -> BiomarkerSpec:
    return BiomarkerSpec(_other_code(name), name[:160], "", 0, 0, (), {}, True)


def merge_with_regex(model_items: list[ParsedBiomarker], regex_items: list[ParsedBiomarker]) -> list[ParsedBiomarker]:
    """
    Перекрёстная проверка: если регулярный разбор нашёл тот же показатель с другим числом —
    просим человека проверить. Чего модель не нашла, а регулярный разбор нашёл — добавляем.
    """
    by_code = {r.canonical_code: r for r in regex_items}
    out: list[ParsedBiomarker] = []
    seen: set[str] = set()
    for m in model_items:
        if m.canonical_code in seen:
            continue
        seen.add(m.canonical_code)
        r = by_code.get(m.canonical_code)
        if r is not None:
            if r.value_text is None and m.value_text is None:
                if abs(r.raw_value - m.raw_value) > 1e-6 * max(1.0, abs(r.raw_value)):
                    m.needs_confirmation = True
                # Нормы нет у модели, но есть в регулярном разборе — берём её
                if m.ref_low is None and m.ref_high is None and (r.ref_low is not None or r.ref_high is not None):
                    m.ref_low, m.ref_high = r.ref_low, r.ref_high
                    m.status_flag = r.status_flag
            elif (r.value_text or "").lower() != (m.value_text or "").lower():
                m.needs_confirmation = True
        out.append(m)
    for r in regex_items:
        if r.canonical_code not in seen:
            seen.add(r.canonical_code)
            out.append(r)
    return out


def extract_lab_results(scrubbed_text: str) -> tuple[list[ParsedBiomarker], str | None, str]:
    """
    Показатели и дата исследования из обезличенного текста бланка.
    Возвращает (показатели, дата или None, источник: "model" | "regex").
    """
    regex_items = parse_lab_biomarkers(scrubbed_text)
    regex_date = detect_document_date_or_none(scrubbed_text)
    if not enabled():
        return regex_items, regex_date, "regex"

    try:
        from app.services.pii_scrubber import assert_outbound_payload_has_no_pii

        outbound = assert_outbound_payload_has_no_pii(scrubbed_text[:MAX_TEXT_CHARS])
        data = call_model(outbound)
    except Exception as exc:  # сеть, шлюз ПДн, формат ответа — остаёмся на регулярном разборе
        logger.warning("lab extractor failed, using regex parser: %s", type(exc).__name__)
        return regex_items, regex_date, "regex"

    raw_items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(raw_items, list):
        return regex_items, regex_date, "regex"

    text_numbers = _numbers_in_text(scrubbed_text)
    model_items = [p for p in (_from_model_item(i, text_numbers) for i in raw_items if isinstance(i, dict)) if p]
    if not model_items:
        return regex_items, regex_date, "regex"

    doc_date = regex_date
    model_date = str(data.get("study_date") or "")
    if doc_date is None and re.fullmatch(r"20\d{2}-\d{2}-\d{2}", model_date):
        y, m, d = model_date.split("-")
        # Дата тоже должна быть в бланке, а не придумана
        if re.search(rf"\b0?{int(d)}[./]{m}[./]{y}\b", scrubbed_text) or model_date in scrubbed_text:
            doc_date = model_date

    return merge_with_regex(model_items, regex_items), doc_date, "model"
