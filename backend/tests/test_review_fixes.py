"""Баги из ревью 20.12: профиль, адрес в жалобе, мочевина, неизвестная срочность."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.database import Base, engine, init_db
from app.main import app
from app.services.consilium import enforce_max_urgency_rule, normalize_urgency
from app.services.lab_parser import match_biomarker_spec, normalize_unit_and_value
from app.services.pii_scrubber import assert_outbound_payload_has_no_pii


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


client = TestClient(app)


def new_user() -> dict[str, str]:
    r = client.post("/api/v1/auth/anonymous", json={})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# 1. Профиль: частичное обновление


def test_profile_save_without_lists_keeps_surgeries_and_family_history():
    h = new_user()
    r = client.post(
        "/api/v1/profile",
        headers=h,
        json={"surgeries": ["Аппендэктомия 2010"], "family_history": ["Диабет у матери"], "birth_year": 1980, "height_cm": 170},
    )
    assert r.status_code == 200, r.text
    # Форма профиля шлёт только свои поля
    r = client.post("/api/v1/profile", headers=h, json={"allergies": ["Пенициллин"], "sex": "female"})
    body = r.json()
    assert body["surgeries"] == ["Аппендэктомия 2010"]
    assert body["family_history"] == ["Диабет у матери"]
    assert body["birth_year"] == 1980
    assert body["height_cm"] == 170
    assert body["allergies"] == ["Пенициллин"]


def test_profile_explicit_empty_or_null_clears():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"surgeries": ["Операция"], "birth_year": 1980, "weight_kg": 70})
    body = client.post(
        "/api/v1/profile", headers=h, json={"surgeries": [], "birth_year": None, "weight_kg": None}
    ).json()
    assert body["surgeries"] == []
    assert body["birth_year"] is None
    assert body["weight_kg"] is None
    body = client.post("/api/v1/profile", headers=h, json={"family_history": None}).json()
    assert body["family_history"] == []


def test_profile_medications_kept_when_not_sent():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"current_medications": [{"name": "Эутирокс"}]})
    body = client.post("/api/v1/profile", headers=h, json={"birth_year": 1990}).json()
    assert body["current_medications"][0]["name"] == "Эутирокс"
    assert body["medications_status"] == "listed"


# 2. Адрес в жалобе


def test_address_in_json_payload_keeps_json_valid():
    case = {
        "complaints": "Адрес: Москва, ул. Тверская, д. 1. Болит голова",
        "clarifications": {"Давно?": "три дня"},
        "patient_snapshot": {"sex": "female"},
    }
    out = assert_outbound_payload_has_no_pii(json.dumps(case, ensure_ascii=False))
    data = json.loads(out)
    assert "Тверская" not in data["complaints"]
    assert data["clarifications"] == {"Давно?": "три дня"}
    assert data["patient_snapshot"] == {"sex": "female"}


def test_plain_text_still_scrubbed():
    out = assert_outbound_payload_has_no_pii("Адрес: Москва, ул. Тверская, д. 1\nГлюкоза 5,1")
    assert "Тверская" not in out
    assert "Глюкоза 5,1" in out


def test_consilium_with_address_in_complaint_does_not_500():
    h = new_user()
    r = client.post(
        "/api/v1/consilium/run",
        headers=h,
        json={"complaints": "Адрес: Москва, ул. Тверская, д. 1. Болит голова третий день", "clarifications": {}},
    )
    assert r.status_code == 200, r.text
    assert "Тверская" not in json.dumps(r.json(), ensure_ascii=False)


# 3. Мочевина


@pytest.mark.parametrize(
    "name,unit,value,expected",
    [
        ("Мочевина", "мг/дл", 28, 4.66),
        ("Мочевина", "mg/dL", 28, 4.66),
        ("Мочевина", "ммоль/л", 5.2, 5.2),
        ("Азот мочевины", "мг/дл", 13, 4.64),
        ("Urea nitrogen (BUN)", "mg/dl", 13, 4.64),
    ],
)
def test_urea_conversion(name, unit, value, expected):
    spec = match_biomarker_spec(name)
    norm, norm_unit, _ = normalize_unit_and_value(spec, value, unit)
    assert norm_unit == "ммоль/л"
    assert norm == pytest.approx(expected, abs=0.01)


def test_bun_is_not_mixed_with_urea():
    assert match_biomarker_spec("Мочевина").code == "UREA"
    assert match_biomarker_spec("Азот мочевины").code == "BUN"


def test_init_db_fixes_stored_urea_once():
    h = new_user()
    acc = client.get("/api/v1/auth/me", headers=h).json()["account_id"]
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO medical_documents (id, account_id, title, doc_type, doc_date, scrubbed_text, pii_redacted_count, pii_redacted_types, user_verified, created_at) "
            "VALUES ('d1', :a, 'x', 'lab_report', '2026-01-01', '', 0, '[]', 0, '2026-01-01')"
        ), {"a": acc})
        conn.execute(text(
            "INSERT INTO biomarker_observations (id, account_id, document_id, canonical_code, display_name, raw_name, raw_value, raw_unit, "
            "normalized_value, normalized_unit, ref_low, ref_high, status_flag, needs_confirmation, confirmed_by_user, observed_date) "
            "VALUES ('b1', :a, 'd1', 'UREA', 'Мочевина', 'Мочевина', 28, 'мг/дл', 9.996, 'ммоль/л', 5.355, 16.779, 'normal', 0, 0, '2026-01-01')"
        ), {"a": acc})
    init_db()
    init_db()  # повторный запуск ничего не меняет
    with engine.connect() as conn:
        v, lo, hi = conn.execute(text("SELECT normalized_value, ref_low, ref_high FROM biomarker_observations WHERE id='b1'")).one()
    assert v == pytest.approx(4.662, abs=0.01)
    assert lo == pytest.approx(2.5, abs=0.01)
    assert hi == pytest.approx(7.83, abs=0.02)


# 4. Срочность


def test_normalize_urgency():
    assert normalize_urgency(" Soon_Days ") == "soon_days"
    assert normalize_urgency("plan") is None
    assert normalize_urgency(None) is None


def test_unknown_urgency_is_not_routine():
    out = enforce_max_urgency_rule([{"urgency_level": "???"}], {"urgency_level": "medium"})
    assert out["urgency_level"] == "undetermined"


def test_invalid_synth_level_falls_back_to_valid_experts():
    out = enforce_max_urgency_rule(
        [{"urgency_level": "soon_days"}, {"urgency_level": "urgent_24h"}], {"urgency_level": "очень срочно"}
    )
    assert out["urgency_level"] == "urgent_24h"


def test_higher_expert_still_wins():
    out = enforce_max_urgency_rule([{"urgency_level": "emergency_103"}], {"urgency_level": "routine_planned"})
    assert out["urgency_level"] == "emergency_103"
