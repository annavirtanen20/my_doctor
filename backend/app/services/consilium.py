from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any
import uuid

import httpx

logger = logging.getLogger("consilium")

from app.core.config import settings
from app.services.clinical_knowledge import (
    check_medication_and_history_warnings,
    retrieve_relevant_guidelines,
)
from app.services.pii_scrubber import assert_outbound_payload_has_no_pii
from app.services.red_flags import check_consult_red_flags, check_red_flags


URGENCY_RANK = {
    "routine_planned": 1,
    "soon_days": 2,
    "urgent_24h": 3,
    "emergency_103": 4,
}
# Ни одна модель не дала допустимой срочности. Честно показываем «не удалось определить»,
# а не плановый уровень: неизвестное не должно выглядеть как «можно не спешить».
URGENCY_UNDETERMINED = "undetermined"


def normalize_urgency(value: Any) -> str | None:
    """Допустимый уровень срочности или None (опечатка, пусто, чужое значение)."""
    if not isinstance(value, str):
        return None
    lvl = value.strip().lower()
    return lvl if lvl in URGENCY_RANK else None


# Регуляторный пост-фильтр (Письмо Росздравнадзора № 02И-297/20):
# блокирует случайную выдачу конкретных схем назначения дозировок ("принимайте по 500 мг 2 раза в день")
PRESCRIPTION_DOSAGE_PATTERN = re.compile(
    r"(?:принимайте|назначить|начните\s+при[её]м|пейте\s+курс\w*)\s+[^.!?\n]{2,55}\b\d+\s*(?:мг|мкг|мл|таб|капс)\b[^.!?\n]*",
    re.IGNORECASE,
)


def apply_regulatory_post_filter(synthesis: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """
    Проверяет итоговый JSON синтезатора на отсутствие прямых врачебных назначений с дозировками.
    """
    modified = False

    def clean_str(val: str) -> str:
        nonlocal modified
        if PRESCRIPTION_DOSAGE_PATTERN.search(val):
            modified = True
            return PRESCRIPTION_DOSAGE_PATTERN.sub(
                "[конкретные препараты и дозировки подбираются только очным врачом]", val
            )
        return val

    for key in ("calm_summary", "recommended_specialist", "urgency_explanation"):
        if isinstance(synthesis.get(key), str):
            synthesis[key] = clean_str(synthesis[key])

    for list_key in ("likely_explanations", "consensus_points", "divergence_points", "do_not_do", "questions_for_doctor", "self_care_now", "call_emergency_if"):
        if isinstance(synthesis.get(list_key), list):
            synthesis[list_key] = [clean_str(str(item)) for item in synthesis[list_key]]

    if isinstance(synthesis.get("differential_hypotheses"), list):
        cleaned_hyps = []
        for item in synthesis["differential_hypotheses"]:
            if isinstance(item, dict):
                item_copy = dict(item)
                if isinstance(item_copy.get("rationale"), str):
                    item_copy["rationale"] = clean_str(item_copy["rationale"])
                cleaned_hyps.append(item_copy)
        synthesis["differential_hypotheses"] = cleaned_hyps

    return synthesis, modified


# «Чем помочь себе сейчас» — только безлекарственные меры (положение, покой, питьё, что отслеживать).
# Любой пункт с упоминанием лекарств, доз или приёма препаратов отбрасывается детерминированно.
MEDICATION_MENTION_PATTERN = re.compile(
    r"(?:таблет|капсул|препарат|лекарств|антибиот|обезбол|жаропониж|анальгет|спрей|капл[ияе]|мазь|мази|укол|инъекц|"
    r"\bдоз|\d+\s*(?:мг|мкг|мл|г|ед)\b|принима|ибупрофен|парацетамол|аспирин|нурофен|но-шп|анальгин|нитроглиц|прим[иеё]т?е?\s)",
    re.IGNORECASE,
)

DEFAULT_SELF_CARE = [
    "Устройтесь удобно и отдохните, отложите физическую нагрузку до осмотра врача.",
    "Пейте воду небольшими порциями, если врач не ограничивал вам жидкость.",
    "Записывайте, как меняется самочувствие: время, температура, что усиливает или ослабляет симптомы. Это поможет врачу.",
]

DEFAULT_CALL_EMERGENCY_IF = [
    "Резко усилилась боль или появилась новая сильная боль.",
    "Стало трудно дышать, появилась боль или давление в груди.",
    "Онемела рука, нога или половина лица, стала невнятной речь.",
    "Появились спутанность сознания, обморок или сильная сонливость.",
    "Температура выше 39 °C не снижается или появилась сыпь, которая не бледнеет при надавливании.",
]


def sanitize_self_care(synthesis: dict[str, Any]) -> dict[str, Any]:
    """Оставляет в self_care_now только безлекарственные советы и гарантирует непустые блоки безопасности."""
    raw = synthesis.get("self_care_now")
    items = [str(x).strip() for x in raw] if isinstance(raw, list) else []
    safe = [x for x in items if x and not MEDICATION_MENTION_PATTERN.search(x)]
    synthesis["self_care_now"] = safe[:5] or list(DEFAULT_SELF_CARE)

    raw_em = synthesis.get("call_emergency_if")
    em_items = [str(x).strip() for x in raw_em] if isinstance(raw_em, list) else []
    em_items = [x for x in em_items if x]
    synthesis["call_emergency_if"] = em_items[:6] or list(DEFAULT_CALL_EMERGENCY_IF)
    return synthesis


def normalize_and_sort_hypotheses(items: Any) -> list[dict[str, Any]]:
    """
    Нормализует список вероятных состояний с процентами и гарантирует строгую сортировку
    от наиболее вероятного к наименее вероятному.
    """
    if not isinstance(items, list):
        return []
    parsed: list[dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        condition = str(raw.get("condition") or raw.get("name") or "").strip()
        if not condition:
            continue
        try:
            prob = int(round(float(raw.get("probability_percent", 0))))
        except (TypeError, ValueError):
            prob = 0
        prob = max(1, min(99, prob))
        parsed.append(
            {
                "condition": condition,
                "probability_percent": prob,
                "rationale": str(raw.get("rationale") or "").strip(),
                "models_agreement": str(raw.get("models_agreement") or "").strip(),
            }
        )
    parsed.sort(key=lambda x: x["probability_percent"], reverse=True)
    return parsed


PHOTOS_NOTE = (
    "К обращению приложены фото пациента (например, кожа, отёк, рана, сыпь или кадры из видео). "
    "Опиши, что на них видно, и учитывай это осторожно: фото не заменяет очный осмотр. "
    "Если на фото есть лицо, документ или чужие данные, не пересказывай их."
)
PHOTOS_UNAVAILABLE_NOTE = (
    "[Пациент приложил фото, но этой модели они не переданы. Опирайся только на текст "
    "и не делай выводов о том, что могло быть на фото.]"
)


def _build_messages(
    system_prompt: str, user_payload: str, images_base64: list[str] | None
) -> list[dict[str, Any]]:
    if not images_base64:
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_payload},
        ]
    content: list[dict[str, Any]] = [{"type": "text", "text": user_payload + "\n\n" + PHOTOS_NOTE}]
    for img in images_base64:
        content.append(
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img}"}}
        )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": content},
    ]


def _attachments_case_fields(
    documents: list[dict[str, str]] | None, photos_count: int
) -> dict[str, Any]:
    """Поля обезличенного кейса про вложения. Сами фото в кейс не кладём (только их число)."""
    fields: dict[str, Any] = {}
    if documents:
        fields["attached_documents"] = [
            {"name": d.get("name", ""), "text": d.get("text", "")} for d in documents
        ]
    if photos_count:
        fields["attached_photos_count"] = photos_count
    return fields


async def _call_openrouter_json(
    client: httpx.AsyncClient,
    model: str,
    system_prompt: str,
    user_payload: str,
    timeout_sec: float,
    max_tokens: int = 4096,
    reasoning_effort: str | None = "low",
    images_base64: list[str] | None = None,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://myanamnez.ru",
        "X-Title": "MyAnamnez-ZeroPII-Consilium",
    }
    body: dict[str, Any] = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": _build_messages(system_prompt, user_payload, images_base64),
    }
    if reasoning_effort:
        body["reasoning"] = {"effort": reasoning_effort}
    if settings.openrouter_enforce_zdr:
        body["provider"] = {"data_collection": "deny"}

    t0 = time.monotonic()
    resp = await client.post(
        f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
        headers=headers,
        json=body,
        timeout=timeout_sec,
    )
    # Если модель не поддерживает reasoning или response_format (400/404), повторяем без них.
    # Запрет на хранение данных у провайдера (ZDR) не снимаем никогда: если модель без него
    # недоступна, запрос падает, и консилиум берёт резервную модель.
    if resp.status_code in (400, 404):
        print(
            f"[consilium] {model} returned HTTP {resp.status_code}: {resp.text[:220]} -> retrying with compatible params",
            flush=True,
        )
        fallback_body = {
            "model": model,
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "messages": body["messages"],
        }
        if "provider" in body:
            fallback_body["provider"] = body["provider"]
        resp = await client.post(
            f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers=headers,
            json=fallback_body,
            timeout=timeout_sec,
        )
        # Модель не принимает картинки: отвечаем по тексту и честно говорим ей, что фото не видно
        if resp.status_code in (400, 404) and images_base64:
            print(f"[consilium] {model} rejected images -> retrying text-only", flush=True)
            fallback_body["messages"] = _build_messages(
                system_prompt,
                user_payload + "\n\n" + PHOTOS_UNAVAILABLE_NOTE,
                None,
            )
            resp = await client.post(
                f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=fallback_body,
                timeout=timeout_sec,
            )

    resp.raise_for_status()
    elapsed = round(time.monotonic() - t0, 1)
    print(f"[consilium] OK model={model} elapsed={elapsed}s", flush=True)
    data = resp.json()
    content = (data["choices"][0]["message"].get("content") or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.MULTILINE).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Извлекаем JSON-объект, если модель добавила пояснительный текст до/после скобок
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def _build_smart_local_questions(complaints: str, snapshot: dict[str, Any]) -> list[str]:
    """
    Контекстно-зависимый подбор уточняющих вопросов: анализирует, что пользователь УЖЕ сообщил
    (время начала, температуру, конкретные симптомы, лекарства), и никогда не переспрашивает это повторно.
    """
    text = complaints.lower()

    has_onset = bool(
        re.search(
            r"\b(?:утр\w*|вечер\w*|ноч\w*|вчера|сегодня|позавчера|дн\w*|час\w*|недел\w*|месяц\w*|недавно|давно)\b",
            text,
        )
    )
    has_temp = bool(
        re.search(r"(?:температур\w*|\b3[5-9][.,]\d\b|\b4[0-2][.,]\d\b|жар\b|лихорадк\w*)", text)
    )
    has_meds_taken = bool(
        re.search(r"(?:выпил\w*|принял\w*|принима\w*|таблетк\w*|парацетамол|ибупрофен|антибиотик|спрей)", text)
    )
    has_resp = bool(
        re.search(r"(?:горл\w*|каш\w*|нос\w*|насморк|першен\w*|чихан\w*|сустав\w*|ломот\w*)", text)
    )
    has_cough = bool(re.search(r"каш\w*", text))
    has_headache = bool(re.search(r"(?:головн\w*\s*бол|болит\s*голов|мигрен)", text))

    candidates: list[str] = []

    if has_resp:
        if has_cough:
            candidates.append(
                "Кашель сухой или с мокротой? Есть ли одышка, свисты или боль в груди при глубоком вдохе?"
            )
        candidates.append(
            "Есть ли сильная боль при глотании, налёт на миндалинах или увеличение лимфоузлов на шее?"
        )
        candidates.append(
            "Был ли за последние 3–5 дней контакт с людьми, у которых были симптомы ОРВИ, гриппа или COVID-19?"
        )
        if not has_meds_taken:
            candidates.append(
                "Принимали ли вы уже какие-либо жаропонижающие, обезболивающие или противовирусные препараты сегодня?"
            )
        if has_headache:
            candidates.append(
                "Есть ли светобоязнь, тошнота или затруднение при наклоне подбородка к груди?"
            )
    else:
        if not has_onset:
            candidates.append(
                "Как давно появились эти симптомы и менялась ли их интенсивность со временем?"
            )
        if not has_temp:
            candidates.append(
                "Повышалась ли температура тела, менялось ли артериальное давление или пульс?"
            )
        candidates.append(
            "Что усиливает или, наоборот, облегчает самочувствие (еда, время суток, физическая нагрузка, положение тела)?"
        )
        if not has_meds_taken:
            candidates.append(
                "Принимали ли вы уже какие-либо лекарства или добавки по поводу этого состояния за последние дни?"
            )

    if not has_onset and not any("давно" in q.lower() for q in candidates):
        candidates.append("Когда именно появились первые симптомы и развивались ли они резко или постепенно?")
    if not has_temp and not any("температур" in q.lower() for q in candidates):
        candidates.append("Измеряли ли вы температуру тела и артериальное давление?")
    if snapshot.get("current_medications") and len(candidates) < 4:
        candidates.append("Меняли ли вы режим приёма своих постоянных препаратов из медкарты в последние дни?")

    # Добираем до 4 уникальных вопросов при необходимости
    extras = [
        "Есть ли сопутствующие симптомы: выраженная слабость, озноб, потеря обоняния/вкуса или сыпь на коже?",
        "Нарушен ли сейчас сон, аппетит или способность пить достаточно жидкости?",
    ]
    for ex in extras:
        if len(candidates) >= 4:
            break
        candidates.append(ex)

    return candidates[:4]


async def generate_interview_questions(
    complaints: str,
    snapshot: dict[str, Any],
    documents: list[dict[str, str]] | None = None,
    images_base64: list[str] | None = None,
) -> dict[str, Any]:
    """
    Шаг 1: Проверка «красных флагов», а если их нет — генерация 4 уточняющих вопросов анамнеза,
    которые строго НЕ повторяют факты, уже указанные пациентом в жалобе.
    """
    rf = check_red_flags(complaints)
    if rf is not None:
        return {"red_flag_triggered": True, "red_flag": rf, "questions": []}

    clean_payload = await asyncio.to_thread(
        assert_outbound_payload_has_no_pii,
        json.dumps(
            {
                "complaints": complaints,
                "patient_snapshot": snapshot,
                **_attachments_case_fields(documents, len(images_base64 or [])),
            },
            ensure_ascii=False,
        ),
    )

    if settings.openrouter_api_key:
        sys_prompt = (
            "Ты — бережный и внимательный медицинский ассистент сбора анамнеза перед визитом к врачу. "
            "Не ставь диагноз и не пугай пациента. "
            "ВНИМАТЕЛЬНО прочитай complaints: КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО переспрашивать то, что пациент уже написал "
            "(например, если уже указана температура 37.5 — НЕ спрашивай про температуру; если указано «утром» — НЕ спрашивай, когда началось; "
            "не переспрашивай то, что уже есть в patient_snapshot). "
            + UNVERIFIED_LABS_RULE
            + " Сформулируй ровно 4 новых, клинически полезных уточняющих вопроса на русском языке. "
            'Верни строго JSON: {"questions": ["вопрос 1", "вопрос 2", "вопрос 3", "вопрос 4"]}.'
        )
        try:
            async with httpx.AsyncClient() as client:
                parsed = await _call_openrouter_json(
                    client,
                    settings.model_interviewer,
                    sys_prompt,
                    clean_payload,
                    timeout_sec=20.0 if images_base64 else 12.0,
                    images_base64=images_base64,
                )
                qs = [str(q) for q in parsed.get("questions", []) if str(q).strip()][:4]
                if qs:
                    return {"red_flag_triggered": False, "red_flag": None, "questions": qs}
        except Exception:
            pass

    return {
        "red_flag_triggered": False,
        "red_flag": None,
        "questions": _build_smart_local_questions(complaints, snapshot),
    }


def _fmt_num(val: Any) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return str(val)
    text = f"{num:.1f}" if abs(num) < 100 else f"{num:.0f}"
    return text.rstrip("0").rstrip(".").replace(".", ",") if "." in text else text


def _build_demo_consilium(
    request_uuid: str,
    anonymized_case: dict[str, Any],
    med_warnings: list[str],
    guidelines: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """
    Демо-режим (когда OPENROUTER_API_KEY пуст): формирует клинически аккуратный пример консилиума
    с опорой на реальные отклонения биомаркеров и лекарства из карты пациента, чтобы интерфейс
    можно было сразу протестировать локально и показать врачам-валидаторам.
    """
    snapshot = anonymized_case.get("patient_snapshot", {})
    abnormal = snapshot.get("abnormal_biomarker_trends", [])
    abnormal_codes = {b.get("code") for b in abnormal}
    status_ru = {"low": "ниже нормы", "high": "выше нормы", "critical": "критичное значение", "abnormal": "положительный результат"}
    abnormal_names = [
        f"{b['name']}: {_fmt_num(b['latest_value'])} {b['unit']}, {status_ru.get(b['status'], b['status'])}"
        for b in abnormal
    ]
    abnormal_text = (
        f"с учётом выявленных в карте отклонений ({'; '.join(abnormal_names)})"
        if abnormal_names
        else "на основании описанных жалоб (лабораторные отклонения в карте пока не загружены)"
    )

    # Формируем реалистичные ранжированные вероятности в % на основе жалоб и карты пациента
    complaints_lower = str(anonymized_case.get("complaints", "")).lower()
    is_acute_viral = bool(
        re.search(r"(?:температур|37\.|38\.|39\.|горл|першен|каш|насморк|сухость в носу|сустав|озноб)", complaints_lower)
    )
    has_iron_issue = "FERRITIN" in abnormal_codes or "HGB" in abnormal_codes
    has_thyroid_issue = "TSH" in abnormal_codes or "FT4" in abnormal_codes
    has_vit_d_issue = "VIT_D" in abnormal_codes

    if is_acute_viral:
        synth_hyps = [
            {
                "condition": "Острая респираторная вирусная инфекция (ОРВИ) верхних дыхательных путей",
                "probability_percent": 58,
                "rationale": "Типичное острое начало: субфебрильная температура, першение в горле, сухость в носу, несильный кашель и ломота в суставах.",
                "models_agreement": "3 из 3 моделей",
            },
            {
                "condition": "Грипп или COVID-19 на ранней стадии",
                "probability_percent": 26,
                "rationale": "Головная боль и ломота в суставах на фоне температуры характерны для первых суток гриппа или коронавирусной инфекции.",
                "models_agreement": "3 из 3 моделей",
            },
            {
                "condition": "Острый вирусный фарингит / ларинготрахеит",
                "probability_percent": 11,
                "rationale": "Першение в горле и несильный кашель указывают на вовлечение слизистой глотки/трахеи.",
                "models_agreement": "2 из 3 моделей",
            },
            {
                "condition": "Бактериальная инфекция верхних дыхательных путей (менее вероятно в первые сутки)",
                "probability_percent": 5,
                "rationale": "Оценивается врачом при сохранении или нарастании лихорадки свыше 3–5 дней.",
                "models_agreement": "1 из 3 моделей",
            },
        ]
    else:
        synth_hyps = [
            {
                "condition": (
                    "Железодефицитная анемия / латентный дефицит железа"
                    if has_iron_issue
                    else "Функциональное астеническое состояние / дефицитный синдром"
                ),
                "probability_percent": 54 if has_iron_issue else 45,
                "rationale": (
                    "Подтверждается снижением ферритина/гемоглобина в загруженных анализах и типичной клиникой."
                    if has_iron_issue
                    else "Наиболее частая неэкстренная причина описанных симптомов в амбулаторной практике."
                ),
                "models_agreement": "3 из 3 моделей",
            },
            {
                "condition": (
                    "Субклинический или манифестный гипотиреоз"
                    if has_thyroid_issue
                    else "Эндокринно-обменные нарушения (дисфункция щитовидной железы)"
                ),
                "probability_percent": 28 if has_thyroid_issue else 25,
                "rationale": (
                    "В карте отмечено отклонение ТТГ, что может усиливать утомляемость и зябкость."
                    if has_thyroid_issue
                    else "Требует лабораторного исключения (ТТГ, Т4 свободный) на очном приёме."
                ),
                "models_agreement": "3 из 3 моделей",
            },
            {
                "condition": (
                    "Выраженный дефицит витамина D (сопутствующий фактор)"
                    if has_vit_d_issue
                    else "Нарушение всасывания микроэлементов на фоне патологии ЖКТ"
                ),
                "probability_percent": 12 if has_vit_d_issue else 18,
                "rationale": (
                    "Сниженный уровень 25(OH)D часто сопутствует слабости и мышечной утомляемости."
                    if has_vit_d_issue
                    else "При хронических состояниях ЖКТ усвоение железа и витаминов группы B может быть снижено."
                ),
                "models_agreement": "2 из 3 моделей",
            },
            {
                "condition": "Хронический стресс, нарушение сна или постинфекционная астения",
                "probability_percent": 6 if (has_iron_issue and has_thyroid_issue) else 12,
                "rationale": "Рассматривается как диагноз исключения после проверки объективных лабораторных причин.",
                "models_agreement": "2 из 3 моделей",
            },
        ]
    synth_hyps = normalize_and_sort_hypotheses(synth_hyps)

    experts = [
        {
            "expert_slot": "Эксперт 1 (Семейство GPT — демо)",
            "model": f"{settings.model_expert_1} [DEMO]",
            "urgency_level": "soon_days",
            "recommended_specialist": "Терапевт / врач общей практики (при необходимости — эндокринолог)",
            "differential_hypotheses": normalize_and_sort_hypotheses([
                {"condition": synth_hyps[0]["condition"], "probability_percent": 55, "rationale": "Ведущая гипотеза по совокупности жалоб и карты."},
                {"condition": synth_hyps[1]["condition"], "probability_percent": 30, "rationale": "Высокая вероятность вклада тиреоидного фактора."},
                {"condition": synth_hyps[2]["condition"], "probability_percent": 15, "rationale": "Сопутствующий дефицитный фактор."},
            ]),
            "hypotheses": [
                f"Состояние требует очной оценки {abnormal_text}.",
                "Необходимо сопоставить симптомы с дефицитными состояниями и функцией щитовидной железы.",
            ],
            "do_not_do": ["Не начинать приём рецептурных препаратов или высоких доз добавок до очного осмотра."],
            "missing_data": ["Актуальный общий анализ крови, СРБ и контроль динамики ключевых показателей."],
        },
        {
            "expert_slot": "Эксперт 2 (Семейство Claude — демо)",
            "model": f"{settings.model_expert_2} [DEMO]",
            "urgency_level": "soon_days",
            "recommended_specialist": "Терапевт (первичная маршрутизация)",
            "differential_hypotheses": normalize_and_sort_hypotheses([
                {"condition": synth_hyps[0]["condition"], "probability_percent": 50, "rationale": "Соответствует ведущей клинической картине."},
                {"condition": synth_hyps[1]["condition"], "probability_percent": 30, "rationale": "Необходима оценка функции щитовидной железы."},
                {"condition": "Гастроэнтерологическая причина нарушения всасывания", "probability_percent": 20, "rationale": "Важно уточнить первопричину дефицитов."},
            ]),
            "hypotheses": [
                f"Вероятна связь самочувствия с системными/обменными факторами {abnormal_text}.",
                "Следует исключить скрытый воспалительный или гастроэнтерологический фактор нарушения всасывания.",
            ],
            "do_not_do": ["Не отменять самостоятельно базисную постоянную терапию из медкарты."],
            "missing_data": ["Уточнение дневника симптомов за 7–14 дней и очный физикальный осмотр."],
        },
        {
            "expert_slot": "Эксперт 3 (Семейство Gemini — демо)",
            "model": f"{settings.model_expert_3} [DEMO]",
            "urgency_level": "routine_planned",
            "recommended_specialist": "Терапевт / профильный специалист по ведущему симптому",
            "differential_hypotheses": normalize_and_sort_hypotheses([
                {"condition": synth_hyps[0]["condition"], "probability_percent": 58, "rationale": "Наиболее вероятное объяснение симптомов."},
                {"condition": synth_hyps[1]["condition"], "probability_percent": 24, "rationale": "Возможный параллельный эндокринный фактор."},
                {"condition": synth_hyps[3]["condition"], "probability_percent": 18, "rationale": "Функциональное переутомление / стресс."},
            ]),
            "hypotheses": [
                f"Клиническая картина укладывается в неэкстренное амбулаторное состояние {abnormal_text}.",
            ],
            "do_not_do": ["Не сдавать избыточные дорогостоящие панели анализов без назначения врача."],
            "missing_data": ["Сверка совместимости текущих препаратов и добавок на очном приёме."],
        },
    ]

    do_not_list = list(med_warnings) + [
        "Не начинайте самостоятельный приём рецептурных препаратов и не меняйте дозировки постоянной терапии без врача.",
        "Не ориентируйтесь на изолированный показатель анализа в отрыве от очного осмотра.",
    ]

    synthesis = {
        "demo_mode": True,
        "request_uuid": request_uuid,
        "calm_summary": (
            "Признаков жизнеугрожающего экстренного состояния по описанию не выявлено. "
            f"Три независимых профиля анализа рекомендуют спокойную подготовку к очному приёму врача {abnormal_text}."
        ),
        "urgency_level": "soon_days",
        "urgency_explanation": (
            "Планово-ускоренный визит в ближайшие несколько дней (при резком ухудшении самочувствия — раньше)."
        ),
        "recommended_specialist": "Терапевт (при отклонениях ТТГ/ферритина/витамина D — совместно с эндокринологом)",
        "differential_hypotheses": synth_hyps,
        "likely_explanations": [
            f"Влияние выявленных лабораторных и анамнестических факторов {abnormal_text}.",
            "Функциональные или дефицитные изменения, которые хорошо поддаются коррекции после очного уточнения причины.",
        ],
        "consensus_points": [
            "Все 3 модели согласны, что ситуация амбулаторная и не требует экстренной госпитализации при текущих симптомах.",
            "Единая рекомендация — показать врачу динамику загруженных анализов на одном листе (Doctor View).",
        ],
        "divergence_points": [
            "Две модели рекомендуют визит в ближайшие дни и проверку маркеров воспаления/всасывания, третья оценивает срочность как стандартную плановую — по правилу безопасности выбрана более внимательная оценка (в ближайшие дни)."
        ],
        "do_not_do": do_not_list,
        "self_care_now": [
            "Высыпайтесь и по возможности снизьте нагрузку на ближайшие дни.",
            "Ешьте регулярно, добавьте в рацион продукты, богатые железом: мясо, печень, гречку, бобовые.",
            "Записывайте, когда усталость сильнее всего и что помогает. Покажите эти записи врачу.",
        ],
        "call_emergency_if": list(DEFAULT_CALL_EMERGENCY_IF),
        "suggested_tests_to_discuss": [
            "Обсудить с врачом необходимость контроля ОАК, СРБ и профильных биомаркеров в одной лаборатории.",
        ],
        "questions_for_doctor": [
            "Могут ли мои текущие симптомы объясняться динамикой показателей в моей сводке анализов?",
            "Нужно ли искать первопричину выявленных отклонений (например, со стороны ЖКТ или щитовидной железы)?",
            "Совместимы ли между собой препараты и добавки, которые я сейчас принимаю по графику?",
            "Какие симптомы должны стать поводом прийти на повторный приём раньше планового срока?",
            "Какие дополнительные исследования действительно необходимы сейчас, а какие можно отложить?",
        ],
        "guidelines_referenced": [g["title"] for g in guidelines],
        "disclaimer": (
            "Справочно-информационный материал для подготовки к визиту к врачу. "
            "Не является медицинским диагнозом, клиническим заключением или назначением лечения."
        ),
    }
    models_used = [e["model"] for e in experts] + [f"{settings.model_synthesizer} [DEMO]"]
    return experts, synthesis, models_used


def enforce_max_urgency_rule(experts: list[dict[str, Any]], synthesis: dict[str, Any]) -> dict[str, Any]:
    """
    Правило клинической безопасности: Председатель консилиума НЕ ИМЕЕТ ПРАВА понизить срочность,
    если хотя бы 1 независимая модель аргументированно указала на более высокую срочность.
    Недопустимые значения не считаются ни плановыми, ни какими-либо ещё: они просто не участвуют.
    Если допустимой срочности нет ни у кого, уровень — «undetermined».
    """
    levels = [normalize_urgency(synthesis.get("urgency_level"))]
    levels += [normalize_urgency(exp.get("urgency_level")) for exp in experts]
    valid = [lvl for lvl in levels if lvl]
    synthesis["urgency_level"] = (
        max(valid, key=lambda lvl: URGENCY_RANK[lvl]) if valid else URGENCY_UNDETERMINED
    )
    return synthesis


# Одно правило для всех ролей: цифру могли прочитать с фото с ошибкой
UNVERIFIED_LABS_RULE = (
    "Показатели в patient_snapshot с пометкой unverified или «не проверено» программа могла прочитать с бланка с ошибкой, "
    "пациент их ещё не подтвердил. Не делай по ним выводов о состоянии и срочности; если такой показатель важен, "
    "попроси сверить его с бланком."
)


EXPERT_SYSTEM_PROMPT = """Ты — независимый участник информационного ИИ-консилиума, помогающего пациенту спокойно подготовиться к очному приёму врача в РФ.
""" + UNVERIFIED_LABS_RULE + """
СТРОГИЕ ПРАВИЛА:
1. Ты НЕ выписываешь схемы лечения и НЕ назначаешь дозировки препаратов.
2. Сформируй дифференциальный список из 3–5 наиболее вероятных предварительных состояний (гипотез) с ориентировочной оценкой вероятности в процентах (целое число от 1 до 99, сумма примерно 100%), строго отсортированный от НАИБОЛЕЕ вероятного к НАИМЕНЕЕ вероятному.
3. Не пугай пациента редкими фатальными болезнями без веских оснований, пиши спокойно и бережно.
4. Учитывай историю из patient_snapshot, список лекарств, аллергии и выдержки из клинических рекомендаций.
5. Верни СТРОГО валидный JSON со следующими полями:
{
  "urgency_level": "routine_planned" | "soon_days" | "urgent_24h" | "emergency_103",
  "recommended_specialist": "какой врач нужен в первую очередь",
  "differential_hypotheses": [
    {
      "condition": "название вероятного состояния / предварительной гипотезы",
      "probability_percent": 55,
      "rationale": "краткое обоснование с опорой на жалобы и анализы"
    }
  ],
  "hypotheses": ["краткий вывод 1", "краткий вывод 2"],
  "do_not_do": ["чего категорически не делать до осмотра врача"],
  "missing_data": ["каких данных/обследований не хватает для полной картины"]
}"""


SYNTHESIZER_SYSTEM_PROMPT = """Ты — Председатель мультимодельного ИИ-консилиума (ведущая медицинская рассуждающая модель).
""" + UNVERIFIED_LABS_RULE + """
Тебе переданы обезличенный кейс пациента, предупреждения по его лекарствам, выдержки из клинических рекомендаций Минздрава РФ и независимые мнения 3 ИИ-моделей.
СТРОГИЕ ПРАВИЛА:
1. Сервис информационно-справочный: НЕ назначай схемы лечения и дозировки препаратов.
2. Объедини оценки 3 моделей в единый ранжированный список предварительных вероятных состояний (differential_hypotheses) с ориентировочной вероятностью в процентах (сумма ~100%), СТРОГО от наиболее вероятного к наименее вероятному, указав сколько моделей поддержали каждую гипотезу.
3. Подача должна СНИЖАТЬ тревожность пациента: спокойный, ясный, поддерживающий тон без запугивания.
4. Честно покажи, в чём мнения моделей сошлись (consensus_points) и в чём разошлись (divergence_points).
5. Если хотя бы одна модель указала более высокую срочность (urgent_24h / emergency_103), сохрани высокий уровень осторожности.
6. Верни СТРОГО валидный JSON:
{
  "calm_summary": "спокойное резюме ситуации в 2-3 предложениях",
  "urgency_level": "routine_planned" | "soon_days" | "urgent_24h" | "emergency_103",
  "urgency_explanation": "понятное объяснение срочности визита",
  "recommended_specialist": "к какому профильному врачу обратиться",
  "differential_hypotheses": [
    {
      "condition": "название вероятного состояния",
      "probability_percent": 55,
      "rationale": "почему это вероятно с учётом медкарты",
      "models_agreement": "3 из 3 моделей"
    }
  ],
  "likely_explanations": ["объяснение 1", "объяснение 2"],
  "consensus_points": ["в чём модели едины"],
  "divergence_points": ["где мнения или акценты моделей разделились и что уточнить у врача"],
  "do_not_do": ["чего категорически НЕ делать до визита к врачу"],
  "self_care_now": ["2-4 безопасных безлекарственных совета, чем помочь себе прямо сейчас: положение тела, покой, питьё, проветривание, что отслеживать. БЕЗ названий лекарств, таблеток и доз"],
  "call_emergency_if": ["3-5 конкретных признаков, при которых нужно сразу вызвать скорую 103"],
  "suggested_tests_to_discuss": ["какие анализы/обследования обсудить с врачом"],
  "questions_for_doctor": ["5 конкретных вопросов врачу на очном приёме"]
}"""


async def run_blind_consilium(
    complaints: str,
    clarifications: dict[str, str],
    snapshot: dict[str, Any],
    documents: list[dict[str, str]] | None = None,
    images_base64: list[str] | None = None,
) -> dict[str, Any]:
    """
    Полный цикл мультимодельного консилиума:
    1) Проверка «красных флагов» по жалобам + уточнениям.
    2) Локальная проверка лекарств/аллергий и подбор КР Минздрава РФ.
    3) Строгий шлюз анонимизации (Zero-PII + одноразовый request_uuid без account_id).
    4) Слепой параллельный опрос 3 моделей разных вендоров через OpenRouter (+ fallback 4-й модели).
    5) Синтез Председателем + правило максимальной срочности + регуляторный пост-фильтр.
    """
    request_uuid = str(uuid.uuid4())
    # ВАЖНО: слова вопроса сами по себе не считаются (иначе «Есть ли боль в груди?» — «Нет» дало бы ложное
    # срабатывание). Из вопроса признак берётся, только когда пациент ответил на него «да».
    combined_symptom_text = complaints + "\n" + "\n".join(f"{k}: {v}" for k, v in clarifications.items())

    # Слой 1: Красные флаги ДО вызова LLM (строго по словам пациента)
    rf = check_consult_red_flags(complaints, clarifications)
    if rf is not None:
        return {
            "request_uuid": request_uuid,
            "red_flag_triggered": True,
            "red_flag_payload": rf,
            "anonymized_case": {},
            "expert_opinions": [],
            "synthesis": {
                "calm_summary": rf["immediate_message"],
                "urgency_level": "emergency_103",
                "urgency_explanation": f"Требуется экстренный вызов скорой помощи ({rf['emergency_phone']}).",
                "recommended_specialist": f"Бригада скорой медицинской помощи ({rf['emergency_phone']})",
                "do_not_do": rf["strictly_do_not"],
            },
            "models_used": ["deterministic_red_flag_guard_v1"],
            "post_filter_modified": False,
        }

    guidelines = retrieve_relevant_guidelines(combined_symptom_text, snapshot)
    med_warnings = check_medication_and_history_warnings(snapshot, combined_symptom_text)

    raw_case = {
        "request_uuid": request_uuid,
        "complaints": complaints,
        "clarifications": clarifications,
        "patient_snapshot": snapshot,
        "medication_safety_notes": med_warnings,
        "minzdrav_guidelines_context": guidelines,
        **_attachments_case_fields(documents, len(images_base64 or [])),
    }
    # Шлюз анонимизации перед внешним миром
    scrubbed_case_str = await asyncio.to_thread(
        assert_outbound_payload_has_no_pii, json.dumps(raw_case, ensure_ascii=False)
    )
    anonymized_case = json.loads(scrubbed_case_str)

    # Демо-режим, если пользователь ещё не вставил OPENROUTER_API_KEY
    if not settings.openrouter_api_key.strip():
        experts, synthesis, models_used = _build_demo_consilium(
            request_uuid, anonymized_case, med_warnings, guidelines
        )
        if documents or images_base64:
            synthesis.setdefault("consensus_points", []).append(
                "Демо-режим: вложения получены ("
                + ", ".join(
                    part
                    for part in (
                        f"фото: {len(images_base64)}" if images_base64 else "",
                        f"документы: {len(documents)}" if documents else "",
                    )
                    if part
                )
                + "), но разбирать их будут только настоящие модели после подключения ключа."
            )
        synthesis = enforce_max_urgency_rule(experts, synthesis)
        synthesis = sanitize_self_care(synthesis)
        synthesis, modified = apply_regulatory_post_filter(synthesis)
        return {
            "request_uuid": request_uuid,
            "red_flag_triggered": False,
            "red_flag_payload": None,
            "anonymized_case": anonymized_case,
            "expert_opinions": experts,
            "synthesis": synthesis,
            "models_used": models_used,
            "post_filter_modified": modified,
        }

    # Боевой режим OpenRouter: 3 независимых запроса параллельно
    expert_models = [
        ("Эксперт 1", settings.model_expert_1),
        ("Эксперт 2", settings.model_expert_2),
        ("Эксперт 3", settings.model_expert_3),
    ]

    errors_collected: list[str] = []

    async with httpx.AsyncClient() as client:
        async def query_one(slot_label: str, model_id: str) -> dict[str, Any] | None:
            try:
                # Модели иногда возвращают обрезанный или битый JSON. Одна повторная попытка
                # обычно даёт корректный ответ и сохраняет независимое мнение эксперта.
                for attempt in (1, 2):
                    try:
                        res = await _call_openrouter_json(
                            client,
                            model_id,
                            EXPERT_SYSTEM_PROMPT,
                            scrubbed_case_str,
                            timeout_sec=settings.consilium_timeout_seconds,
                            images_base64=images_base64,
                        )
                        break
                    except json.JSONDecodeError as exc:
                        if attempt == 2:
                            raise
                        print(
                            f"[consilium] RETRY {model_id}: invalid JSON ({exc.msg}), asking once more",
                            flush=True,
                        )
                # Ответ без допустимой срочности в кворум не идёт: иначе он тянул бы итог к «плановой»
                lvl = normalize_urgency(res.get("urgency_level"))
                if lvl is None:
                    print(
                        f"[consilium] FAIL {model_id}: invalid urgency_level {str(res.get('urgency_level'))[:40]!r}",
                        flush=True,
                    )
                    errors_collected.append(f"{model_id}: некорректная срочность")
                    return None
                res["urgency_level"] = lvl
                res["expert_slot"] = slot_label
                res["model"] = model_id
                res["differential_hypotheses"] = normalize_and_sort_hypotheses(
                    res.get("differential_hypotheses", [])
                )
                return res
            except httpx.HTTPStatusError as exc:
                msg = f"{model_id}: HTTP {exc.response.status_code} ({exc.response.text[:140]})"
                print(f"[consilium] FAIL {msg}", flush=True)
                errors_collected.append(f"{model_id}: HTTP {exc.response.status_code}")
                return None
            except Exception as exc:
                print(f"[consilium] FAIL {model_id}: {type(exc).__name__}: {exc}", flush=True)
                errors_collected.append(f"{model_id}: {type(exc).__name__}")
                return None

        raw_results = await asyncio.gather(*(query_one(lbl, mdl) for lbl, mdl in expert_models))
        valid_experts = [r for r in raw_results if r is not None]

        # Автоматический fallback на 4-ю независимую модель, если один из 3 провайдеров не ответил
        if len(valid_experts) < 3 and settings.model_expert_fallback:
            fb = await query_one("Эксперт (Резервный слот)", settings.model_expert_fallback)
            if fb is not None:
                valid_experts.append(fb)

        if len(valid_experts) < 2:
            err_hint = "; ".join(errors_collected[:4]) if errors_collected else "таймаут"
            raise RuntimeError(
                f"Недостаточный кворум моделей консилиума (ответило менее 2 независимых провайдеров). "
                f"Причина: {err_hint}. Проверьте ключ, баланс OpenRouter или названия моделей."
            )

        synth_input = json.dumps(
            {
                "case": anonymized_case,
                "independent_expert_opinions": valid_experts,
            },
            ensure_ascii=False,
        )
        synthesis = await _call_openrouter_json(
            client,
            settings.model_synthesizer,
            SYNTHESIZER_SYSTEM_PROMPT,
            synth_input,
            timeout_sec=settings.consilium_timeout_seconds + 25.0,
            max_tokens=5000,
            reasoning_effort="medium",
            images_base64=images_base64,
        )

    # Обязательное добавление детерминированных лекарственных предупреждений и дисклеймера
    existing_do_not = synthesis.get("do_not_do", [])
    if not isinstance(existing_do_not, list):
        existing_do_not = []
    for warn in reversed(med_warnings):
        if warn not in existing_do_not:
            existing_do_not.insert(0, warn)
    synthesis["do_not_do"] = existing_do_not
    synthesis["differential_hypotheses"] = normalize_and_sort_hypotheses(
        synthesis.get("differential_hypotheses", [])
    )
    synthesis["demo_mode"] = False
    synthesis["request_uuid"] = request_uuid
    synthesis["guidelines_referenced"] = [g["title"] for g in guidelines]
    synthesis["quorum_count"] = len(valid_experts)
    synthesis["disclaimer"] = (
        "Справочно-информационный материал для подготовки к визиту к врачу. "
        "Не является медицинским диагнозом, клиническим заключением или назначением лечения."
    )

    synthesis = enforce_max_urgency_rule(valid_experts, synthesis)
    synthesis = sanitize_self_care(synthesis)
    synthesis, modified = apply_regulatory_post_filter(synthesis)
    models_used = [e["model"] for e in valid_experts] + [settings.model_synthesizer]

    return {
        "request_uuid": request_uuid,
        "red_flag_triggered": False,
        "red_flag_payload": None,
        "anonymized_case": anonymized_case,
        "expert_opinions": valid_experts,
        "synthesis": synthesis,
        "models_used": models_used,
        "post_filter_modified": modified,
    }
