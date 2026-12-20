"""«Не заполнено / нет / не знаю» для аллергий, хронических болезней и лекарств вплоть до листа врача."""

from __future__ import annotations

import os

os.environ["OPENROUTER_API_KEY"] = ""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.db.database import Base, engine
from app.main import app
from app.services.profile_fields import effective_answer_status, resolve_answer_status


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


def facts(h: dict[str, str]) -> dict:
    r = client.get("/api/v1/doctor-sheet", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["patient_facts"]


def test_new_account_is_unknown_not_none():
    h = new_user()
    pf = facts(h)
    assert pf["allergies"] == []
    assert pf["allergies_status"] == "unknown"
    assert pf["chronic_status"] == "unknown"
    assert pf["medications_status"] == "unknown"


def test_explicit_none_and_dont_know_reach_sheet_and_profile():
    h = new_user()
    r = client.post(
        "/api/v1/profile",
        headers=h,
        json={"allergies_status": "none", "chronic_status": "dont_know", "medications_status": "none"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["allergies_status"], body["chronic_status"], body["medications_status"]) == ("none", "dont_know", "none")
    pf = facts(h)
    assert (pf["allergies_status"], pf["chronic_status"], pf["medications_status"]) == ("none", "dont_know", "none")
    # Консилиум тоже видит, что «нет» — это ответ, а не пропуск
    snap = r.json()["snapshot_json"]
    assert snap["profile_answers"]["allergies_status"] == "none"


def test_list_wins_over_status_and_clearing_list_returns_unknown():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"allergies_status": "none"})
    r = client.post("/api/v1/profile", headers=h, json={"allergies": ["Пенициллин"], "allergies_status": "none"})
    assert r.json()["allergies_status"] == "listed"
    r = client.post("/api/v1/profile", headers=h, json={"allergies": [], "allergies_status": "unknown"})
    assert r.json()["allergies_status"] == "unknown"


def test_status_kept_when_old_client_does_not_send_it():
    h = new_user()
    client.post("/api/v1/profile", headers=h, json={"allergies_status": "dont_know"})
    r = client.post("/api/v1/profile", headers=h, json={"birth_year": 1980, "allergies": []})
    assert r.json()["allergies_status"] == "dont_know"


def test_typed_net_means_none():
    h = new_user()
    r = client.post("/api/v1/profile", headers=h, json={"allergies": ["нет"], "chronic_conditions": ["Не знаю"]})
    body = r.json()
    assert body["allergies"] == []
    assert body["allergies_status"] == "none"
    assert body["chronic_status"] == "dont_know"


def test_bad_status_rejected():
    h = new_user()
    r = client.post("/api/v1/profile", headers=h, json={"allergies_status": "listed"})
    assert r.status_code == 422


def test_helpers():
    assert effective_answer_status([], None) == "unknown"
    assert effective_answer_status([], "none") == "none"
    assert effective_answer_status(["x"], "none") == "listed"
    assert resolve_answer_status(["x"], "none", None) is None
    assert resolve_answer_status([], None, "none") == "none"
    assert resolve_answer_status([], "unknown", "none") is None


def test_init_db_adds_status_columns_to_old_table(tmp_path, monkeypatch):
    """Старая база без колонок статуса: init_db дописывает их, старые аккаунты остаются «не заполнено»."""
    import app.db.database as database

    old = create_engine(f"sqlite:///{tmp_path / 'old.db'}", future=True)
    Base.metadata.create_all(bind=old)
    with old.begin() as conn:
        for col in ("allergies_status", "chronic_status", "medications_status"):
            conn.execute(text(f"ALTER TABLE accounts DROP COLUMN {col}"))
        conn.execute(text("INSERT INTO accounts (id, allergies, chronic_conditions, surgeries, current_medications, family_history, snapshot_json, created_at, updated_at) VALUES ('a1', '[]', '[]', '[]', '[]', '[]', '{}', '2026-01-01', '2026-01-01')"))
    monkeypatch.setattr(database, "engine", old)
    database.init_db()
    cols = {c["name"] for c in inspect(old).get_columns("accounts")}
    assert {"allergies_status", "chronic_status", "medications_status"} <= cols
    with old.connect() as conn:
        assert conn.execute(text("SELECT allergies_status FROM accounts WHERE id='a1'")).scalar() is None
