from __future__ import annotations

import asyncio
import base64

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from app.db.database import Base, engine
from app.main import app
from app.services import consilium

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def new_user() -> dict[str, str]:
    r = client.post("/api/v1/auth/anonymous", json={})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def make_jpeg_with_exif(width: int = 3200, height: int = 2400) -> bytes:
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, width, height), False)
    pix.clear_with(180)
    jpeg = pix.tobytes("jpg", jpg_quality=80)
    # Вставляем APP1/EXIF-сегмент с «геометкой» сразу после SOI
    exif_payload = b"Exif\x00\x00MM\x00*GPSLatitude=55.7558;Model=iPhone"
    app1 = b"\xff\xe1" + (len(exif_payload) + 2).to_bytes(2, "big") + exif_payload
    return jpeg[:2] + app1 + jpeg[2:]


def make_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), text, fontname="helv")
    data = doc.tobytes()
    doc.close()
    return data


def test_photo_is_reencoded_without_exif_and_downscaled():
    headers = new_user()
    raw = make_jpeg_with_exif()
    assert b"GPSLatitude" in raw
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("IMG_0001.jpg", raw, "image/jpeg")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["kind"] == "image"
    assert data["mime"] == "image/jpeg"
    clean = base64.b64decode(data["data_base64"])
    assert b"GPSLatitude" not in clean
    assert b"iPhone" not in clean
    assert max(data["width"], data["height"]) <= 2240


def test_text_attachment_is_scrubbed():
    headers = new_user()
    raw = "Пациент: Иванова Мария Сергеевна\nТелефон: +7 (916) 555-12-34\nСыпь на руке 3 дня".encode()
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("vypiska.txt", raw, "text/plain")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["kind"] == "document"
    assert "Иванова" not in data["text"]
    assert "555-12-34" not in data["text"]
    assert "Сыпь на руке" in data["text"]
    assert data["pii_redacted_count"] >= 2


def test_pdf_attachment_returns_text():
    headers = new_user()
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("report.pdf", make_pdf("Hemoglobin 114 g/L"), "application/pdf")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert "Hemoglobin 114" in r.json()["text"]


def test_unsupported_and_unauthenticated_attachments_are_rejected():
    headers = new_user()
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("x.exe", b"MZ....", "application/octet-stream")},
        headers=headers,
    )
    assert r.status_code == 400
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("x.jpg", b"not an image", "image/jpeg")},
        headers=headers,
    )
    assert r.status_code == 400
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 401


def test_run_with_attachments_does_not_store_photo_and_keeps_doc_text_scrubbed():
    headers = new_user()
    img = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("rash.jpg", make_jpeg_with_exif(800, 600), "image/jpeg")},
        headers=headers,
    ).json()
    r = client.post(
        "/api/v1/consilium/run",
        json={
            "complaints": "Сыпь на предплечье, чешется третий день",
            "attachments": [
                img,
                # Клиент мог подменить текст: сервер обязан пропустить его через фильтр ещё раз
                {"kind": "document", "name": "note.txt", "text": "Телефон: +7 (916) 555-12-34. Зуд сильнее ночью"},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert any("вложения получены" in p for p in body["synthesis"].get("consensus_points", []))

    export = client.get(f"/api/v1/account/{client.get('/api/v1/auth/me', headers=headers).json()['account_id']}/export", headers=headers)
    assert export.status_code == 200
    dump = export.text
    assert img["data_base64"][:200] not in dump
    assert "555-12-34" not in dump


def test_too_many_or_broken_images_rejected_on_run():
    headers = new_user()
    r = client.post(
        "/api/v1/consilium/run",
        json={
            "complaints": "Болит колено",
            "attachments": [{"kind": "image", "data_base64": "!!!notbase64"}],
        },
        headers=headers,
    )
    assert r.status_code == 400


def test_images_are_sent_to_experts_and_synthesizer(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "openrouter_api_key", "sk-test")
    seen: dict[str, int] = {}

    async def fake_call(client, model, system_prompt, payload, timeout_sec, max_tokens=4096,
                        reasoning_effort="low", images_base64=None):
        seen[model] = len(images_base64 or [])
        assert "data_base64" not in payload  # фото не попадают в текстовую часть кейса
        return {"urgency_level": "soon_days", "differential_hypotheses": []}

    monkeypatch.setattr(consilium, "_call_openrouter_json", fake_call)
    result = asyncio.run(
        consilium.run_blind_consilium(
            "Отёк лодыжки", {}, {}, documents=[{"name": "a", "text": "УЗИ: без патологии"}],
            images_base64=["AAAA", "BBBB"],
        )
    )
    assert seen[settings.model_expert_1] == 2
    assert seen[settings.model_synthesizer] == 2
    assert result["anonymized_case"]["attached_photos_count"] == 2
    assert result["anonymized_case"]["attached_documents"][0]["text"] == "УЗИ: без патологии"


def test_build_messages_shapes():
    plain = consilium._build_messages("sys", "case", None)
    assert plain[1]["content"] == "case"
    multi = consilium._build_messages("sys", "case", ["QUJD"])
    parts = multi[1]["content"]
    assert parts[0]["type"] == "text"
    assert parts[1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"


def test_model_rejecting_images_gets_text_only_retry():
    import httpx
    import json as _json

    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _json.loads(request.content)
        bodies.append(body)
        user = body["messages"][1]["content"]
        if isinstance(user, list):
            return httpx.Response(400, json={"error": "No endpoints support image input"})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await consilium._call_openrouter_json(
                c, "deepseek/x", "sys", '{"complaints": "x"}', 5.0, images_base64=["QUJD"]
            )

    assert asyncio.run(go()) == {"ok": True}
    assert len(bodies) == 3
    assert consilium.PHOTOS_UNAVAILABLE_NOTE in bodies[-1]["messages"][1]["content"]
