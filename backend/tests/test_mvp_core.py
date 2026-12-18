from __future__ import annotations

import os

# Изолируем автотесты от боевой БД и реальных трат OpenRouter из .env
os.environ["OPENROUTER_API_KEY"] = ""

import pymupdf as fitz
from fastapi.testclient import TestClient
import pytest

from app.db.database import Base, engine
from app.main import app
from app.services.consilium import apply_regulatory_post_filter, enforce_max_urgency_rule
from app.services.lab_parser import parse_lab_biomarkers
from app.services.pii_scrubber import scrub_pdf_bytes_in_memory, scrub_text_pii
from app.services.red_flags import check_red_flags


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


client = TestClient(app)


def new_user(legacy_account_id: str | None = None) -> tuple[dict[str, str], str]:
    """Анонимная сессия устройства: заголовок Authorization и id аккаунта."""
    r = client.post("/api/v1/auth/anonymous", json={"legacy_account_id": legacy_account_id})
    assert r.status_code == 200, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['token']}"}, data["account_id"]


def test_zero_pii_text_scrubber_removes_russian_fio_phone_and_order():
    raw = (
        "ООО ИНВИТРО\n"
        "ИНЗ: 774123990\n"
        "Пациент: Иванова Мария Сергеевна\n"
        "Дата рождения: 14.05.1988\n"
        "Телефон: +7 (916) 555-12-34\n"
        "СНИЛС: 123-456-789 01\n"
        "Адрес: г. Москва, ул. Профсоюзная, д. 42, кв. 15\n"
        "Ферритин: 8.4 нг/мл (15.0 - 150.0)\n"
    )
    res = scrub_text_pii(raw)
    assert "Иванова" not in res.scrubbed_text
    assert "Мария" not in res.scrubbed_text
    assert "Сергеевна" not in res.scrubbed_text
    assert "555-12-34" not in res.scrubbed_text
    assert "123-456-789" not in res.scrubbed_text
    assert "Профсоюзная" not in res.scrubbed_text
    assert "774123990" not in res.scrubbed_text
    assert "14.05.1988" not in res.scrubbed_text
    assert res.detected_birth_year == 1988
    assert "Ферритин: 8.4 нг/мл" in res.scrubbed_text
    assert res.redacted_count >= 5


def test_in_memory_pdf_redaction_physically_strips_pii():
    doc = fitz.open()
    page = doc.new_page()
    # Use ASCII/Cyrillic-compatible built-in font via insert_htmlbox for full Unicode PDF text layer
    page.insert_htmlbox(
        fitz.Rect(40, 40, 550, 400),
        (
            "<p>ООО ГЕМОТЕСТ</p>"
            "<p>Пациент: Петров Алексей Владимирович</p>"
            "<p>Телефон: +7 926 111-22-33</p>"
            "<p>Дата взятия: 11.12.2026</p>"
            "<p>ТТГ: 6.4 мЕд/л (0.4 - 4.0)</p>"
            "<p>25-OH витамин D: 49.92 нмоль/л (75.0 - 250.0)</p>"
        ),
    )
    raw_pdf = doc.tobytes()
    doc.close()

    clean_pdf, scrub = scrub_pdf_bytes_in_memory(raw_pdf)
    assert "Петров" not in scrub.scrubbed_text
    assert "111-22-33" not in scrub.scrubbed_text

    # Verify the redacted binary PDF itself no longer contains the patient's surname in its text stream
    reopened = fitz.open(stream=clean_pdf, filetype="pdf")
    extracted_after = reopened[0].get_text("text")
    reopened.close()
    assert "Петров" not in extracted_after
    assert "111-22-33" not in extracted_after
    assert "6.4" in extracted_after


def test_deterministic_biomarker_unit_conversion_and_outlier_flag():
    sample = (
        "25-OH витамин D: 49.92 нмоль/л (75.0 - 250.0)\n"
        "Ферритин: 9.2 нг/мл (15 - 150)\n"
        "Гемоглобин: 1450 г/л (120 - 160)\n"
    )
    parsed = {b.canonical_code: b for b in parse_lab_biomarkers(sample)}

    # 49.92 nmol/L / 2.496 == 20.0 ng/mL
    vit_d = parsed["VIT_D"]
    assert vit_d.normalized_unit == "нг/мл"
    assert abs(vit_d.normalized_value - 20.0) < 0.05
    assert vit_d.status_flag == "low"

    ferr = parsed["FERRITIN"]
    assert ferr.normalized_value == 9.2
    assert ferr.status_flag == "low"
    assert ferr.needs_confirmation is False

    # Implausible HGB 1450 g/L must require manual user confirmation
    hgb = parsed["HGB"]
    assert hgb.needs_confirmation is True


def test_red_flags_intercept_life_threatening_cases():
    acs = check_red_flags("Сильная давящая боль за грудиной, отдает в левую руку и холодный пот")
    assert acs is not None
    assert acs["code"] == "ACS_CHEST_PAIN"
    assert acs["urgency_level"] == "emergency_103"

    abdomen = check_red_flags("Резкая острая боль в животе справа полчаса назад")
    assert abdomen is not None
    assert abdomen["code"] == "ACUTE_ABDOMEN"
    assert any("обезболивающие" in item.lower() for item in abdomen["strictly_do_not"])

    stroke = check_red_flags("У мамы внезапно перекосило лицо и нарушилась речь")
    assert stroke is not None
    assert stroke["code"] == "STROKE_FAST"

    calm = check_red_flags("Небольшая сухость кожи и ломкость ногтей последние два месяца")
    assert calm is None


def test_consilium_max_urgency_escalation_and_roszdravnadzor_post_filter():
    experts = [
        {"urgency_level": "routine_planned"},
        {"urgency_level": "urgent_24h"},
        {"urgency_level": "soon_days"},
    ]
    synth = {
        "urgency_level": "routine_planned",
        "calm_summary": "Начните приём амоксициллина 500 мг 3 раза в день.",
        "likely_explanations": ["Тест"],
    }
    escalated = enforce_max_urgency_rule(experts, synth)
    assert escalated["urgency_level"] == "urgent_24h"

    filtered, modified = apply_regulatory_post_filter(escalated)
    assert modified is True
    assert "500 мг" not in filtered["calm_summary"]


def test_end_to_end_api_flow_doctor_view_isolation_and_account_wipe():
    h, acc_id = new_user()

    # 1. Save profile with anticoagulant medication
    r_prof = client.post(
        "/api/v1/profile",
        headers=h,
        json={
            "account_id": acc_id,
            "birth_year": 1985,
            "sex": "female",
            "allergies": ["Пенициллин"],
            "chronic_conditions": ["Язвенная болезнь желудка в ремиссии"],
            "current_medications": [{"name": "Эликвис", "dosage": "5 мг", "schedule": "2 раза в день"}],
        },
    )
    assert r_prof.status_code == 200

    # 2. Ingest lab text with FIO
    r_doc = client.post(
        "/api/v1/documents/ingest-text",
        headers=h,
        json={
            "account_id": acc_id,
            "title": "Анализ крови Иванова Анна Петровна",
            "raw_text": "Пациент: Иванова Анна Петровна\nФерритин: 7.5 нг/мл (15 - 150)\nТТГ: 5.9 мЕд/л (0.4 - 4.0)",
        },
    )
    assert r_doc.status_code == 200
    doc_json = r_doc.json()
    assert "Иванова" not in doc_json["title"]
    assert "Иванова" not in doc_json["scrubbed_text_preview"]
    assert len(doc_json["biomarkers"]) == 2

    # 3. Run Consilium (demo fallback without API key) and verify NSAID bleeding warning is injected
    r_cons = client.post(
        "/api/v1/consilium/run",
        headers=h,
        json={
            "account_id": acc_id,
            "complaints": "Болит колено и слабость последние две недели",
            "clarifications": {"Температура?": "36.6"},
        },
    )
    assert r_cons.status_code == 200
    cons_data = r_cons.json()
    assert cons_data["red_flag_triggered"] is False
    hyps = cons_data["synthesis"]["differential_hypotheses"]
    assert len(hyps) >= 3
    probs = [h["probability_percent"] for h in hyps]
    assert probs == sorted(probs, reverse=True)
    assert all(1 <= p <= 99 for p in probs)
    for exp in cons_data["expert_opinions"]:
        exp_probs = [h["probability_percent"] for h in exp["differential_hypotheses"]]
        assert exp_probs == sorted(exp_probs, reverse=True)
    do_not_joined = " ".join(cons_data["synthesis"]["do_not_do"]).lower()
    assert "нпвс" in do_not_joined or "ибупрофен" in do_not_joined

    # 4. Create Doctor View link and verify ZERO AI consilium opinions leak into Doctor View
    r_share = client.post(
        "/api/v1/doctor-share",
        headers=h,
        json={"account_id": acc_id, "mode": "doctor_view", "ttl_minutes": 30},
    )
    assert r_share.status_code == 200
    token = r_share.json()["token"]

    r_doc_view = client.get(f"/api/v1/doctor-share/{token}")
    assert r_doc_view.status_code == 200
    dv = r_doc_view.json()
    assert "synthesis" not in dv
    assert "expert_opinions" not in dv
    assert "Пенициллин" in dv["patient_facts"]["allergies"]
    assert len(dv["all_latest_biomarkers"]) == 2

    # 5. Revoke link -> 404
    client.delete(f"/api/v1/doctor-share/{token}", headers=h)
    assert client.get(f"/api/v1/doctor-share/{token}").status_code == 404

    # 6. Permanent account wipe -> 404
    assert client.delete(f"/api/v1/account/{acc_id}", headers=h).status_code == 200
    # аккаунт удалён вместе с сессиями: старый токен больше не работает
    assert client.get(f"/api/v1/profile/{acc_id}", headers=h).status_code == 401


def test_interviewer_does_not_repeat_already_stated_temperature_or_onset():
    h, acc_id = new_user()
    r = client.post(
        "/api/v1/consilium/interview",
        headers=h,
        json={
            "account_id": acc_id,
            "complaints": (
                "Утром почувствовал недомогание: головную боль, боль в суставах, сухость в носу. "
                "Измерил температуру -37.5 Легкое першение в горле, несильный кашель."
            ),
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["red_flag_triggered"] is False
    qs_joined = " ".join(data["questions"]).lower()
    assert "как давно" not in qs_joined
    assert "повышалась ли температура" not in qs_joined
    assert "измеряли ли вы температуру" not in qs_joined
    assert len(data["questions"]) == 4

    # Проверяем, что текст вопроса с «боль в груди» при отрицательном ответе НЕ вызывает ложный Red Flag
    r_run = client.post(
        "/api/v1/consilium/run",
        headers=h,
        json={
            "account_id": acc_id,
            "complaints": (
                "Утром почувствовал недомогание: головную боль, боль в суставах, сухость в носу. "
                "Измерил температуру -37.5 Легкое першение в горле, несильный кашель."
            ),
            "clarifications": {
                "Кашель сухой или с мокротой? Есть ли одышка, свисты или боль в груди при глубоком вдохе?": "Кашель сухой, боли в груди нет",
                "Принимали ли вы уже какие-либо жаропонижающие?": "Нет",
            },
        },
    )
    assert r_run.status_code == 200
    run_data = r_run.json()
    assert run_data["red_flag_triggered"] is False
    assert "ОРВИ" in run_data["synthesis"]["differential_hypotheses"][0]["condition"]




def test_llm_settings_require_admin_token(monkeypatch):
    from app.core import security
    from app.core.config import settings

    security.reset_admin_failures()
    monkeypatch.setattr(settings, "openrouter_api_key", "")
    saved_calls: list[dict] = []
    monkeypatch.setattr(
        "app.api.routes.save_runtime_llm_config", lambda updates: saved_calls.append(updates)
    )

    # Без ADMIN_TOKEN админка выключена целиком
    monkeypatch.setattr(settings, "admin_token", "")
    assert client.get("/api/v1/settings/llm").status_code == 503
    assert client.post("/api/v1/settings/llm", json={"openrouter_api_key": "x"}).status_code == 503

    token = "test-admin-token-0123456789abcdef"
    monkeypatch.setattr(settings, "admin_token", token)

    # Без пароля и с неверным паролем — отказ, ключ не меняется
    assert client.get("/api/v1/settings/llm").status_code == 401
    bad = client.post(
        "/api/v1/settings/llm",
        json={"openrouter_base_url": "https://evil.example/api"},
        headers={"X-Admin-Token": "wrong"},
    )
    assert bad.status_code == 401
    assert saved_calls == []

    # С верным паролем — работает
    ok = client.get("/api/v1/settings/llm", headers={"X-Admin-Token": token})
    assert ok.status_code == 200
    assert ok.json()["openrouter_configured"] is False

    # После 5 неверных попыток подряд — временная блокировка
    security.reset_admin_failures()
    for _ in range(5):
        client.get("/api/v1/settings/llm", headers={"X-Admin-Token": "nope"})
    assert client.get("/api/v1/settings/llm", headers={"X-Admin-Token": token}).status_code == 429
    security.reset_admin_failures()


def test_admin_feedback_summary_is_admin_only_and_anonymous(monkeypatch):
    from app.core import security
    from app.core.config import settings
    from app.db.database import SessionLocal
    from app.db.models import ConsiliumSession

    security.reset_admin_failures()
    _, account_id = new_user()
    with SessionLocal() as db:
        for rating, note in [(5, "Очень понятно"), (4, None), (2, "Мало конкретики"), (None, None)]:
            db.add(
                ConsiliumSession(
                    account_id=account_id,
                    complaints="секретная жалоба",
                    user_rating=rating,
                    user_feedback_note=note,
                )
            )
        db.commit()

    monkeypatch.setattr(settings, "admin_token", "")
    assert client.get("/api/v1/admin/feedback").status_code == 503

    token = "test-admin-token-0123456789abcdef"
    monkeypatch.setattr(settings, "admin_token", token)
    assert client.get("/api/v1/admin/feedback").status_code == 401
    assert client.get("/api/v1/admin/feedback", headers={"X-Admin-Token": "wrong"}).status_code == 401
    security.reset_admin_failures()

    r = client.get("/api/v1/admin/feedback", headers={"X-Admin-Token": token})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_ratings"] == 3
    assert data["sessions_total"] == 4
    assert data["average"] == pytest.approx(3.67)
    assert data["distribution"] == {"1": 0, "2": 1, "3": 0, "4": 1, "5": 1}
    assert sorted(c["note"] for c in data["comments"]) == ["Мало конкретики", "Очень понятно"]
    assert set(data["comments"][0]) == {"rating", "date", "note"}
    # Никаких идентификаторов и текста жалоб в ответе
    assert account_id not in r.text
    assert "секретная жалоба" not in r.text


def test_self_care_block_has_no_medications_and_safety_defaults():
    from app.services.consilium import DEFAULT_CALL_EMERGENCY_IF, sanitize_self_care

    synth = sanitize_self_care(
        {
            "self_care_now": [
                "Примите таблетку ибупрофена 400 мг.",
                "Отдохните в тихой затемнённой комнате.",
                "Пейте больше воды небольшими порциями.",
            ]
        }
    )
    assert synth["self_care_now"] == [
        "Отдохните в тихой затемнённой комнате.",
        "Пейте больше воды небольшими порциями.",
    ]
    assert synth["call_emergency_if"] == DEFAULT_CALL_EMERGENCY_IF

    only_drugs = sanitize_self_care({"self_care_now": ["Выпейте парацетамол"]})
    assert only_drugs["self_care_now"], "при пустом безопасном списке подставляются общие советы"


def test_red_flag_payload_has_while_waiting_steps():
    rf = check_red_flags("Сильная давящая боль за грудиной, отдаёт в левую руку")
    assert rf is not None
    assert rf["while_waiting"] and all("мг" not in step for step in rf["while_waiting"])


def test_demo_consilium_returns_self_care_and_emergency_signs():
    h, _ = new_user()
    acc = client.post("/api/v1/profile", headers=h, json={"birth_year": 1990, "sex": "female"}).json()["account_id"]
    res = client.post(
        "/api/v1/consilium/run",
        headers=h,
        json={"account_id": acc, "complaints": "Две недели устаю к обеду, мёрзнут руки", "clarifications": {}},
    )
    assert res.status_code == 200
    synth = res.json()["synthesis"]
    assert synth["self_care_now"] and synth["call_emergency_if"]
    assert "статус: low" not in synth["calm_summary"]


def test_expert_with_broken_json_is_retried_once(monkeypatch):
    import asyncio
    import json as _json

    from app.core.config import settings
    from app.services import consilium

    monkeypatch.setattr(settings, "openrouter_api_key", "sk-test")
    calls: dict[str, int] = {}

    async def fake_call(client, model, system_prompt, payload, timeout_sec, max_tokens=2500, reasoning_effort="low", images_base64=None):
        calls[model] = calls.get(model, 0) + 1
        if model == settings.model_synthesizer:
            return {"urgency_level": "soon_days", "differential_hypotheses": []}
        if model == settings.model_expert_3 and calls[model] == 1:
            raise _json.JSONDecodeError("Expecting ',' delimiter", "{", 1)
        return {"urgency_level": "soon_days", "differential_hypotheses": []}

    monkeypatch.setattr(consilium, "_call_openrouter_json", fake_call)
    result = asyncio.run(consilium.run_blind_consilium("Устаю к обеду", {}, {}))
    assert calls[settings.model_expert_3] == 2
    assert len(result["expert_opinions"]) == 3
    assert calls.get(settings.model_expert_fallback, 0) == 0  # резерв не понадобился
