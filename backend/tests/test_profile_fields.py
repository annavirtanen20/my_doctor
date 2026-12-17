from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite:///./test_medvault.db"
os.environ["OPENROUTER_API_KEY"] = ""

from fastapi.testclient import TestClient
import pytest

from app.db.database import Base, SessionLocal, engine, init_db
from app.db.models import Account
from app.main import app
from app.services.profile_fields import BLOOD_TYPES, normalize_blood_type


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


client = TestClient(app)


def new_user() -> tuple[dict[str, str], str]:
    r = client.post("/api/v1/auth/anonymous", json={})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["account_id"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("O(I) Rh+", "O(I) Rh+"),
        ("0(I) Rh+", "O(I) Rh+"),
        ("I+", "O(I) Rh+"),
        ("А(II) Rh−", "A(II) Rh-"),  # кириллическая А и типографский минус
        ("2 положительная", "2 положительная"),  # арабские цифры не угадываем
        ("III отрицательная", "B(III) Rh-"),
        ("AB(IV) Rh-", "AB(IV) Rh-"),
        ("ab rh+", "AB(IV) Rh+"),
        ("Не знаю", None),
        ("  ", None),
        ("вторая", "вторая"),
    ],
)
def test_normalize_blood_type(raw, expected):
    assert normalize_blood_type(raw) == expected


def test_all_canonical_values_are_stable():
    for v in BLOOD_TYPES:
        assert normalize_blood_type(v) == v


def test_profile_blood_type_set_and_clear():
    h, acc = new_user()
    r = client.post("/api/v1/profile", headers=h, json={"blood_type": "A(II) Rh-", "sex": "male"})
    assert r.status_code == 200, r.text
    assert r.json()["blood_type"] == "A(II) Rh-"

    # Поле не передано — значение остаётся.
    r = client.post("/api/v1/profile", headers=h, json={"birth_year": 1990})
    assert r.json()["blood_type"] == "A(II) Rh-"
    assert r.json()["sex"] == "male"

    # «Не знаю» (null) сбрасывает.
    r = client.post("/api/v1/profile", headers=h, json={"blood_type": None, "sex": None})
    assert r.json()["blood_type"] is None
    assert r.json()["sex"] is None


def test_sex_other_is_treated_as_unset():
    h, acc = new_user()
    r = client.post("/api/v1/profile", headers=h, json={"sex": "other"})
    assert r.status_code == 200, r.text
    assert r.json()["sex"] is None

    # Старая запись в БД: init_db переводит «other» в «не указан».
    with SessionLocal() as db:
        db.get(Account, acc).sex = "other"
        db.commit()
    assert client.get(f"/api/v1/profile/{acc}", headers=h).json()["sex"] is None
    init_db()
    with SessionLocal() as db:
        assert db.get(Account, acc).sex is None
