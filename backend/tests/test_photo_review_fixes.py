"""Замечания отзыва на распознавание фото: цифра в фамилии, обычные слова, очередь, второе прочтение.

Все имена и значения придуманы."""
from __future__ import annotations

import logging
import subprocess
import threading
import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text as sql

from app.api import routes
from app.db.database import Base, engine
from app.main import app
from app.services import attachments, lab_extractor, ocr, pii_scrubber

client = TestClient(app)
BODY = "Отделение гематологических исследований\nГемоглобин (HGB) 131 г/л 115-155\nОбщий белок 71 г/л 64-83"


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {client.post('/api/v1/auth/anonymous', json={}).json()['token']}"}


def png() -> bytes:
    return cv2.imencode(".png", np.full((60, 60, 3), 255, np.uint8))[1].tobytes()


@pytest.mark.parametrize(
    "name", ["К0валенко А Б", "Кова1енко А Б", "3ахарченко А Б", "Мель6ниченко Вера", "Коваленко А 6", "Выгод А Б"]
)
@pytest.mark.parametrize("tail", ["", " Год р.: 1950 Пол: Ж Код: 7"])
def test_digit_inside_surname_does_not_reveal_the_rest(name, tail):
    out = pii_scrubber.scrub_ocr_text(f"Пациент: {name}{tail}\n{BODY}").scrubbed_text
    assert out.split("\n")[0] == f"Пациент: [ФИО СКРЫТО]{tail}"
    assert BODY in out


@pytest.mark.parametrize("junk", ["Гемоглобин", "Общий анализ крови", "Коваленко А Б Общий Белок", "Коваленко Отделение"])
def test_form_words_on_patient_line_stay_in_the_document(junk):
    out = pii_scrubber.scrub_ocr_text(f"Пациент: {junk}\n{BODY}\nВыдано: Коваленко").scrubbed_text
    assert BODY in out
    if "Коваленко" in junk:
        assert "Коваленко" not in out


def test_eponym_surname_is_not_protected():
    assert "сухареву" not in pii_scrubber._protected_words()
    assert "гемоглобин" in pii_scrubber._protected_words()


def test_photos_are_read_one_at_a_time(monkeypatch):
    running, peak, lock = 0, 0, threading.Lock()

    def slow(_img):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.02)
        with lock:
            running -= 1
        return ocr.Recognized("текст", "текст")

    monkeypatch.setattr(ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(ocr, "recognize", slow)
    done: list[str] = []
    threads = [threading.Thread(target=lambda: done.append(ocr.ocr_image_bytes(png()).text)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 1 and done == ["текст"] * 8


def test_full_queue_and_timeout_are_not_a_bad_photo(monkeypatch):
    monkeypatch.setattr(ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(routes, "ocr_available", lambda: True)
    headers = auth()

    def upload():
        return client.post("/api/v1/documents/upload", files={"file": ("a.png", png(), "image/png")}, headers=headers)

    def timeout(_img):
        raise subprocess.TimeoutExpired("tesseract", 60)

    monkeypatch.setattr(ocr, "recognize", timeout)
    r = upload()
    assert r.status_code == 503 and "переснимать не нужно" in r.json()["detail"]

    monkeypatch.setattr(ocr, "OCR_QUEUE_WAIT_SECONDS", 0.01)
    with ocr._ocr_slot:
        assert upload().status_code == 503
    assert ocr._ocr_slot.acquire(blocking=False)  # после ошибок место освобождено
    ocr._ocr_slot.release()


def test_unread_photo_from_complaint_is_never_returned_as_picture(monkeypatch):
    """Не прочитали — значит, не знаем, есть ли на фото ФИО: картинку отдавать нельзя."""
    for module in (ocr, attachments):
        monkeypatch.setattr(module, "ocr_available", lambda: True)

    for error in (subprocess.TimeoutExpired("tesseract", 60), subprocess.CalledProcessError(1, "tesseract")):

        def fail(*_args, _error=error):
            raise _error

        monkeypatch.setattr(ocr, "_tesseract", fail)
        r = client.post(
            "/api/v1/consilium/attachments", files={"file": ("a.png", png(), "image/png")}, headers=auth()
        )
        assert r.status_code == 503 and "data_base64" not in r.text


def test_second_reading_never_leaves_memory(monkeypatch, caplog):
    """Второе прочтение не обезличено: его не должно быть в ответе, базе, журнале и запросе к модели."""
    secret = "Секретова"
    main = f"Пациент: Тестова А Б Год р.: 1950\n{BODY}"
    monkeypatch.setattr(routes, "ocr_available", lambda: True)
    monkeypatch.setattr(
        pii_scrubber, "ocr_image_bytes", lambda _raw: ocr.Recognized(main, f"Пациент: {secret} А Б\n{BODY}")
    )
    sent: list[str] = []

    def fake_model(outbound: str):
        sent.append(outbound)
        return {"study_date": None, "items": [{"name": "Гемоглобин", "value": 131, "unit": "г/л"}]}

    monkeypatch.setattr(lab_extractor.settings, "openrouter_api_key", "test-key")
    monkeypatch.setattr(lab_extractor, "call_model", fake_model)
    seen: list[str] = []
    real = routes.reconcile_ocr_readings
    monkeypatch.setattr(routes, "reconcile_ocr_readings", lambda items, check: (seen.append(check), real(items, check))[1])

    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/v1/documents/upload", files={"file": ("a.png", b"img", "image/png")}, headers=auth())
    assert r.status_code == 200, r.text
    assert secret in seen[0]  # прочтение действительно дошло до сверки
    assert sent and secret not in "".join(sent)
    assert secret not in r.text and secret not in caplog.text
    with engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            rows = conn.execute(sql(f'SELECT * FROM "{table.name}"')).fetchall()
            assert secret not in str(rows), table.name
    assert secret not in repr(pii_scrubber.ScrubResult("", ocr_check_text=secret))
