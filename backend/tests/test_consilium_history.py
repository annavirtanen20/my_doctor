"""«Мои разборы»: список, просмотр, удаление, «для кого» и «Чем закончилось?»."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, text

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


def run(h: dict[str, str], complaints: str, subject: str | None = None) -> dict:
    body: dict = {"complaints": complaints, "clarifications": {}}
    if subject:
        body["subject"] = subject
    r = client.post("/api/v1/consilium/run", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_history_lists_own_sessions_newest_first_with_subject():
    h = new_user()
    first = run(h, "Две недели болит голова к вечеру")
    second = run(h, "У мамы кашель третий день", subject="other")
    assert first["subject"] == "self"
    assert second["subject"] == "other"

    items = client.get("/api/v1/consilium/history", headers=h).json()
    assert [i["session_id"] for i in items] == [second["session_id"], first["session_id"]]
    assert items[0]["subject"] == "other"
    assert items[1]["complaints_preview"].startswith("Две недели болит голова")
    assert items[1]["urgency_level"]
    assert items[1]["has_outcome"] is False


def test_history_item_returns_full_result_and_is_private():
    h = new_user()
    res = run(h, "Слабость, мёрзнут руки")
    full = client.get(f"/api/v1/consilium/history/{res['session_id']}", headers=h)
    assert full.status_code == 200
    data = full.json()
    assert data["synthesis"] == res["synthesis"]
    assert data["complaints"].startswith("Слабость")

    stranger = new_user()
    assert client.get(f"/api/v1/consilium/history/{res['session_id']}", headers=stranger).status_code == 404
    assert client.delete(f"/api/v1/consilium/history/{res['session_id']}", headers=stranger).status_code == 404
    assert client.get("/api/v1/consilium/history", headers=stranger).json() == []


def test_delete_removes_session():
    h = new_user()
    res = run(h, "Боль в спине после тренировки")
    assert client.delete(f"/api/v1/consilium/history/{res['session_id']}", headers=h).status_code == 200
    assert client.get("/api/v1/consilium/history", headers=h).json() == []
    assert client.get(f"/api/v1/consilium/history/{res['session_id']}", headers=h).status_code == 404


def test_outcome_is_scrubbed_before_saving_and_can_be_cleared():
    h = new_user()
    res = run(h, "Болит горло, температура 38")
    sid = res["session_id"]
    note = "Была у лора, Иванова Мария Сергеевна, тел. +7 916 555-12-34. Сказали: ангина, назначили антибиотик."
    r = client.put(f"/api/v1/consilium/history/{sid}/outcome", headers=h, json={"note": note})
    assert r.status_code == 200, r.text
    saved = r.json()["outcome_note"]
    assert "Иванова" not in saved and "555-12-34" not in saved
    assert "ангина" in saved
    assert r.json()["redacted_count"] >= 2

    data = client.get(f"/api/v1/consilium/history/{sid}", headers=h).json()
    assert data["outcome_note"] == saved and data["outcome_updated_at"]
    assert client.get("/api/v1/consilium/history", headers=h).json()[0]["has_outcome"] is True

    export = client.get(f"/api/v1/account/{client.get('/api/v1/auth/me', headers=h).json()['account_id']}/export", headers=h)
    assert export.json()["consilium_history"][0]["outcome_note"] == saved

    cleared = client.put(f"/api/v1/consilium/history/{sid}/outcome", headers=h, json={"note": "  "}).json()
    assert cleared["outcome_note"] is None and cleared["outcome_updated_at"] is None

    stranger = new_user()
    assert client.put(f"/api/v1/consilium/history/{sid}/outcome", headers=stranger, json={"note": "x"}).status_code == 404


def test_outcome_not_saved_when_pii_model_is_down(monkeypatch):
    from app.services import pii_ner

    def broken(_text):
        raise pii_ner.PiiServiceUnavailable("ConnectError")

    h = new_user()
    sid = run(h, "Болит живот справа")["session_id"]
    monkeypatch.setattr(pii_ner, "detect", broken)
    r = client.put(f"/api/v1/consilium/history/{sid}/outcome", headers=h, json={"note": "Был у хирурга"})
    assert r.status_code == 503
    assert client.get(f"/api/v1/consilium/history/{sid}", headers=h).json()["outcome_note"] is None


def test_init_db_adds_history_columns_to_old_table(tmp_path, monkeypatch):
    """На боевой базе таблица уже есть: init_db должен дописать новые колонки сам."""
    from app.db import database

    old = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(bind=old)
    with old.begin() as conn:
        for col in ("subject", "outcome_note", "outcome_updated_at"):
            conn.execute(text(f"ALTER TABLE consilium_sessions DROP COLUMN {col}"))
    assert "subject" not in {c["name"] for c in inspect(old).get_columns("consilium_sessions")}

    monkeypatch.setattr(database, "engine", old)
    database.init_db()
    cols = {c["name"] for c in inspect(old).get_columns("consilium_sessions")}
    assert {"subject", "outcome_note", "outcome_updated_at"} <= cols


def test_other_person_session_does_not_use_owner_medical_card(monkeypatch):
    from app.api import routes

    h = new_user()
    client.post(
        "/api/v1/profile",
        headers=h,
        json={"birth_year": 1990, "sex": "female", "allergies": ["пенициллин"], "chronic_conditions": ["гипотиреоз"]},
    )
    seen: list[dict] = []

    async def fake_run(complaints, clarifications, snapshot, documents=None, images_base64=None):
        seen.append(snapshot)
        return {
            "request_uuid": "00000000-0000-0000-0000-000000000000",
            "red_flag_triggered": False,
            "red_flag_payload": None,
            "anonymized_case": {},
            "expert_opinions": [],
            "synthesis": {"urgency_level": "soon_days"},
            "models_used": [],
            "post_filter_modified": False,
        }

    monkeypatch.setattr(routes, "run_blind_consilium", fake_run)
    run(h, "У папы болит колено", subject="other")
    run(h, "У меня болит колено")
    assert seen[0] == {}
    assert "пенициллин" in seen[1]["allergies"]
