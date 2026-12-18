"""Локальная модель поиска ПДн + правило «значение под подписью». Все данные выдуманные."""
from __future__ import annotations

import httpx
import pytest

from app.core.config import settings
from app.services import pii_ner
from app.services.pii_scrubber import assert_outbound_payload_has_no_pii, scrub_document_text

# Табличный бланк в том виде, как его отдаёт PDF: подпись и значение на разных строках
TABLE_BLANK = """Пациент
Петренко Олег Игоревич | М | 14.06.1975
г Тверь ул Садовая, д 12, к 2, кв 45
Пол пациента
мужской
Дата рождения пациента
14.06.1975
Номер истории болезни
пациента
Направляющий врач
-
Адрес пациента
г Тверь ул Садовая, д 12, к 2, кв 45
№ страхового полиса
Дата регистрации заказа
15.04.2025
Имя пациента
Олег Игоревич
№ заказа
555666777
Фамилия пациента
Петренко
Гемоглобин
166
г/л
132 - 172
Время свертывания по Сухареву  A12.05.016
1:15-1:40
"""


def _fake_model(monkeypatch, words_by_label: dict[str, list[str]]):
    """Подменяет HTTP-вызов модели: находит заданные слова везде, где они встречаются."""
    monkeypatch.setattr(settings, "pii_ner_url", "http://pii:8000")

    def fake_post(url, json, timeout):  # noqa: A002
        text = json["text"]
        ents = []
        for label, words in words_by_label.items():
            for w in words:
                start = 0
                while (i := text.find(w, start)) != -1:
                    ents.append({"start": i, "end": i + len(w), "label": label, "score": 0.9})
                    start = i + len(w)
        return httpx.Response(200, json={"entities": ents}, request=httpx.Request("POST", url))

    monkeypatch.setattr(pii_ner.httpx, "post", fake_post)


def test_label_rule_without_model_hides_table_values(monkeypatch):
    monkeypatch.setattr(settings, "pii_ner_url", "")
    res = scrub_document_text(TABLE_BLANK)
    out = res.scrubbed_text
    for leaked in ("Петренко", "Олег", "14.06.1975", "кв 45", "555666777"):
        assert leaked not in out, leaked
    # Год рождения оставляем (нужен для возраста), показатели целы
    assert res.detected_birth_year == 1975
    assert "Год рождения: 1975" in out
    assert "Гемоглобин\n166\nг/л\n132 - 172" in out
    assert "Дата регистрации заказа\n15.04.2025" in out
    assert "мужской" in out
    # Пустое значение («№ страхового полиса» без номера) не съедает следующую подпись
    assert "Дата регистрации заказа" in out


def test_model_spans_are_masked_and_merged(monkeypatch):
    _fake_model(
        monkeypatch,
        {"LAST_NAME": ["Петренко"], "FIRST_NAME": ["Олег"], "MIDDLE_NAME": ["Игоревич"],
         "STREET": ["Садовая"], "HOUSE": ["д 12", "кв 45"], "CITY": ["Тверь"]},
    )
    res = scrub_document_text("Обследуемый Петренко Олег Игоревич, живёт: Тверь, Садовая, д 12, кв 45. Глюкоза 5.2")
    out = res.scrubbed_text
    assert "Петренко" not in out and "Олег" not in out and "Садовая" not in out and "кв 45" not in out
    assert out.count("[ФИО СКРЫТО]") == 1  # три куска имени слились в один
    assert "Тверь" in out  # город сам по себе человека не выдаёт
    assert "Глюкоза 5.2" in out
    assert "ner_name" in res.redacted_types and "ner_address" in res.redacted_types
    assert "Петренко Олег Игоревич" in res.matched_spans


def test_eponym_in_method_name_is_kept_but_patient_surname_is_not(monkeypatch):
    _fake_model(monkeypatch, {"LAST_NAME": ["Сухареву", "Сухарева"]})
    out = scrub_document_text("Время свертывания по Сухареву 1:15\nОбследуемая Сухарева").scrubbed_text
    assert "по Сухареву" in out
    assert "Сухарева" not in out.replace("Сухареву", "")


def test_full_blank_with_model(monkeypatch):
    _fake_model(monkeypatch, {"LAST_NAME": ["Петренко", "Сухареву"], "FIRST_NAME": ["Олег"],
                              "MIDDLE_NAME": ["Игоревич"], "HOUSE": ["д 12, к 2", "кв 45"]})
    out = scrub_document_text(TABLE_BLANK).scrubbed_text
    for leaked in ("Петренко", "Олег", "14.06.1975", "кв 45", "555666777"):
        assert leaked not in out, leaked
    assert "по Сухареву" in out


def test_model_down_blocks_the_text(monkeypatch):
    monkeypatch.setattr(settings, "pii_ner_url", "http://pii:8000")

    def boom(*_a, **_k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(pii_ner.httpx, "post", boom)
    with pytest.raises(pii_ner.PiiServiceUnavailable):
        scrub_document_text("Пациент\nПетренко")
    with pytest.raises(pii_ner.PiiServiceUnavailable):
        assert_outbound_payload_has_no_pii('{"complaints": "болит голова"}')


def test_outbound_gate_keeps_json_valid(monkeypatch):
    import json

    payload = json.dumps({"complaints": "Меня беспокоит Петренко Олег, сосед", "x": "Петренко"}, ensure_ascii=False)
    # Модель «ошибается» и захватывает кавычку — такую замену пропускаем, JSON не ломаем
    _fake_model(monkeypatch, {"LAST_NAME": ['Петренко"', "Петренко Олег"]})
    out = assert_outbound_payload_has_no_pii(payload)
    data = json.loads(out)
    assert "Петренко Олег" not in data["complaints"]


def test_ingest_returns_503_and_saves_nothing_when_model_down(monkeypatch):
    from fastapi.testclient import TestClient

    from app.db.database import Base, engine
    from app.main import app

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    client = TestClient(app)
    r = client.post("/api/v1/auth/anonymous", json={"legacy_account_id": None})
    data = r.json()
    h = {"Authorization": f"Bearer {data['token']}"}

    monkeypatch.setattr(settings, "pii_ner_url", "http://pii:8000")

    def boom(*_a, **_k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(pii_ner.httpx, "post", boom)
    r = client.post(
        "/api/v1/documents/ingest-text",
        headers=h,
        json={"account_id": data["account_id"], "title": "Анализ", "raw_text": "Пациент\nПетренко\nФерритин: 7.5 нг/мл"},
    )
    assert r.status_code == 503
    assert "Петренко" not in r.text
    monkeypatch.setattr(settings, "pii_ner_url", "")
    docs = client.get(f"/api/v1/documents/{data['account_id']}", headers=h)
    if docs.status_code == 200:
        assert "Петренко" not in docs.text
