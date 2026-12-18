"""
Сервис поиска персональных данных в русском тексте.

POST /detect {"text": "..."} -> {"entities": [{"start", "end", "label", "score"}]}
Текст обрабатывается только в памяти, ничего не пишется в журнал и на диск.
"""
from __future__ import annotations

import os
import threading

import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from transformers import pipeline

MODEL = os.environ.get("PII_MODEL", "redmadrobot-rnd/rubert-base-pii-ner")
REVISION = os.environ.get("PII_MODEL_REVISION") or None
MIN_SCORE = float(os.environ.get("PII_MIN_SCORE", "0.3"))
MAX_CHARS = int(os.environ.get("PII_MAX_CHARS", "200000"))

torch.set_num_threads(int(os.environ.get("PII_THREADS", "4")))

# Длинный бланк режется на окна по 512 токенов с перекрытием 128 (как советует автор модели)
_nlp = pipeline(
    "token-classification",
    model=MODEL,
    revision=REVISION,
    aggregation_strategy="first",
    stride=128,
    device=-1,
)
# Один запрос за раз: модель занимает все ядра, параллельные вызовы только мешают друг другу
_lock = threading.Lock()

app = FastAPI(title="pii", docs_url=None, redoc_url=None, openapi_url=None)


class DetectIn(BaseModel):
    text: str = Field(max_length=MAX_CHARS)


class Entity(BaseModel):
    start: int
    end: int
    label: str
    score: float


class DetectOut(BaseModel):
    entities: list[Entity]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/detect", response_model=DetectOut)
def detect(payload: DetectIn) -> DetectOut:
    if not payload.text.strip():
        return DetectOut(entities=[])
    try:
        with _lock:
            raw = _nlp(payload.text)
    except Exception as exc:  # текст в ответ не попадает
        raise HTTPException(status_code=500, detail=type(exc).__name__) from exc
    entities = [
        Entity(start=int(e["start"]), end=int(e["end"]), label=str(e["entity_group"]), score=float(e["score"]))
        for e in raw
        if float(e["score"]) >= MIN_SCORE and e.get("start") is not None
    ]
    return DetectOut(entities=entities)
