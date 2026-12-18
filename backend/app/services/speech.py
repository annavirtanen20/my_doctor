"""
Голосовой ввод жалобы: распознавание речи на нашем сервере (faster-whisper).

Приватность: запись приходит в память, распознаётся и сразу отбрасывается.
Ни на диск, ни в базу, ни во внешние сервисы аудио не попадает. Модель скачивается
один раз в data/models и дальше работает без сети.
"""
from __future__ import annotations

import gc
import io
import logging
import threading
import time
from pathlib import Path

from app.core.config import settings

log = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MODELS_DIR = Path(__file__).resolve().parents[2] / "data" / "models"

_model = None
_last_used = 0.0
_load_lock = threading.Lock()
# Одна расшифровка за раз: модель занимает все ядра, параллельные запросы только мешают друг другу
_run_lock = threading.Lock()


class SpeechUnavailable(RuntimeError):
    pass


class SpeechError(ValueError):
    """Понятная пользователю причина."""


def speech_installed() -> bool:
    if not settings.speech_enabled:
        return False
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def _get_model():
    global _model
    if _model is not None:
        return _model
    if not speech_installed():
        raise SpeechUnavailable("Голосовой ввод на этом сервере не настроен.")
    with _load_lock:
        if _model is None:
            from faster_whisper import WhisperModel

            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            _model = WhisperModel(
                settings.speech_model,
                device="cpu",
                compute_type="int8",
                download_root=str(MODELS_DIR),
            )
            log.info("Модель распознавания речи %s загружена", settings.speech_model)
    return _model


def _unload_when_idle() -> None:
    """Модель занимает 1–2 ГБ памяти: выгружаем её, если голосом давно не пользовались."""
    global _model
    idle = settings.speech_idle_unload_seconds
    while idle > 0:
        time.sleep(60)
        with _load_lock, _run_lock:
            if _model is not None and time.monotonic() - _last_used > idle:
                _model = None
                gc.collect()
                log.info("Модель распознавания речи выгружена из памяти до следующего использования")


def warm_up_in_background() -> None:
    """При старте только скачивает модель (один раз), чтобы первый пользователь не ждал загрузки из сети."""
    if not speech_installed():
        return

    def _run() -> None:
        try:
            from faster_whisper import download_model

            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            download_model(settings.speech_model, cache_dir=str(MODELS_DIR))
        except Exception as exc:  # сеть, диск: попробуем при первом запросе
            log.warning("Не удалось заранее скачать модель речи: %s", exc)

    threading.Thread(target=_run, name="speech-download", daemon=True).start()
    threading.Thread(target=_unload_when_idle, name="speech-unload", daemon=True).start()


def transcribe(audio: bytes) -> str:
    global _last_used
    if not audio:
        raise SpeechError("Запись пустая. Нажмите на микрофон и говорите.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise SpeechError("Запись слишком длинная. Надиктуйте короче, до двух минут.")
    _last_used = time.monotonic()
    model = _get_model()
    try:
        with _run_lock:
            _last_used = time.monotonic()
            segments, _info = model.transcribe(
                io.BytesIO(audio),
                language="ru",
                beam_size=5,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
    except Exception as exc:
        raise SpeechError("Не получилось разобрать запись. Попробуйте ещё раз.") from exc
    if not text:
        raise SpeechError("Не расслышали слов. Говорите ближе к микрофону и попробуйте ещё раз.")
    return text
