"""Лист для врача: текущая жалоба и ответы (без выводов ИИ), лист для другого человека, скрытые разделы."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.db.database import Base, engine
from app.main import app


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


def run(h, complaints, subject="self", clarifications=None) -> dict:
    r = client.post(
        "/api/v1/consilium/run",
        headers=h,
        json={"complaints": complaints, "clarifications": clarifications or {}, "subject": subject},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_sheet_without_session_has_no_complaint():
    h = new_user()
    data = client.get("/api/v1/doctor-sheet", headers=h).json()
    assert data["current_complaint"] is None
    assert data["hidden_sections"] == []


def test_self_sheet_has_complaint_answers_and_no_ai_conclusions():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"allergies": ["Пенициллин"]})
    res = run(h, "Второй день болит горло, температура 37,8", clarifications={"Есть ли кашель?": "Да, сухой", "Пили лекарства?": ""})
    data = client.get(f"/api/v1/doctor-sheet?session_id={res['session_id']}", headers=h).json()
    cc = data["current_complaint"]
    assert cc["complaints"].startswith("Второй день болит горло")
    assert cc["answers"] == [{"question": "Есть ли кашель?", "answer": "Да, сухой"}]  # пустые ответы не показываем
    assert data["patient_facts"]["allergies"] == ["Пенициллин"]
    text = str(data)
    for hyp in res["synthesis"].get("differential_hypotheses", []):
        assert hyp["condition"] not in text


def test_other_sheet_has_only_complaint_not_owner_data():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"allergies": ["Пенициллин"], "birth_year": 1990})
    res = run(h, "У мамы кашель третий день", subject="other", clarifications={"Температура?": "38"})
    data = client.get(f"/api/v1/doctor-sheet?session_id={res['session_id']}", headers=h).json()
    assert data["for_other"] is True
    assert data["current_complaint"]["complaints"].startswith("У мамы кашель")
    assert data["patient_facts"] == {}
    assert "Пенициллин" not in str(data)
    assert "1990" not in str(data)
    # Ссылку на лист владельца с чужой жалобой не создаём
    r = client.post("/api/v1/doctor-share", headers=h, json={"consilium_session_id": res["session_id"]})
    assert r.status_code == 400


def test_hidden_sections_are_removed_from_data():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"allergies": ["Пенициллин"], "current_medications": [{"name": "Эутирокс"}]})
    res = run(h, "Болит голова", clarifications={"Давно?": "С утра"})
    data = client.get(
        f"/api/v1/doctor-sheet?session_id={res['session_id']}&hide=allergies,answers,junk", headers=h
    ).json()
    assert data["hidden_sections"] == ["allergies", "answers"]
    assert data["patient_facts"]["allergies"] == []
    assert data["patient_facts"]["allergies_status"] == "hidden"
    assert data["patient_facts"]["current_medications"][0]["name"] == "Эутирокс"
    assert data["current_complaint"]["answers"] == []
    assert data["current_complaint"]["complaints"] == "Болит голова"


def test_share_link_keeps_complaint_and_hidden_sections():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"current_medications": [{"name": "Эутирокс"}]})
    res = run(h, "Болит голова")
    r = client.post(
        "/api/v1/doctor-share",
        headers=h,
        json={"consilium_session_id": res["session_id"], "hidden_sections": ["medications"], "ttl_minutes": 30},
    )
    assert r.status_code == 200, r.text
    doc = client.get(f"/api/v1/doctor-share/{r.json()['token']}").json()
    assert doc["current_complaint"]["complaints"] == "Болит голова"
    assert doc["patient_facts"]["current_medications"] == []
    assert "Эутирокс" not in str(doc)


def test_foreign_session_is_not_shown():
    h1, h2 = new_user(), new_user()
    res = run(h1, "Болит голова")
    assert client.get(f"/api/v1/doctor-sheet?session_id={res['session_id']}", headers=h2).status_code == 404
    r = client.post("/api/v1/doctor-share", headers=h2, json={"consilium_session_id": res["session_id"]})
    assert r.status_code == 404
