from __future__ import annotations

import json
import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

RUNTIME_CONFIG_PATH = Path(__file__).resolve().parents[2] / "data" / "runtime_llm_config.json"
DOCKER_SECRET_KEY_PATH = Path("/run/secrets/openrouter_api_key")


class Settings(BaseSettings):
    app_name: str = "web-doctor"
    app_env: str = "development"
    secret_key: str = "change-me-in-production-32-chars-min"

    # Пароль администратора для /api/v1/settings/llm (ключ OpenRouter и модели).
    # Пустой или короче 24 символов — админка выключена, настройки меняются только через .env.
    admin_token: str = ""

    # SQLite fallback for local dev/tests if Postgres is not running
    database_url: str = "sqlite:///./medvault_local.db"
    redis_url: str = "redis://localhost:6379/0"

    # Адреса, от которых доверяем заголовкам X-Forwarded-For / X-Real-IP (nginx, docker-сеть).
    # От остальных клиентов заголовки игнорируются: иначе любой подставит чужой IP и обойдёт лимиты.
    trusted_proxies: list[str] = ["127.0.0.1/32", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
    # Защита баланса OpenRouter: сколько разборов консилиума за сутки на весь сервис
    consilium_daily_cap: int = 500

    # Голосовой ввод жалобы: распознавание на нашем сервере (faster-whisper), аудио не сохраняется
    speech_enabled: bool = True
    # large-v3-turbo заметно точнее small на русской речи (≈1,2 ГБ памяти, ~10 с на фразу на 4 ядрах)
    speech_model: str = "large-v3-turbo"
    # Через сколько секунд простоя выгружать модель из памяти (0 — держать всегда)
    speech_idle_unload_seconds: int = 600

    # Локальная модель поиска ПДн (контейнер pii, см. pii/). Пусто — модель не используется
    # (тесты, разработка без docker); тогда работают только правила.
    # Если адрес задан, а сервис не ответил, текст наружу не уходит (PiiServiceUnavailable).
    pii_ner_url: str = ""
    pii_ner_timeout_seconds: float = 60.0

    # OpenRouter vendor-agnostic gateway
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_enforce_zdr: bool = True

    # Replaceable model roster (4 independent vendor families: OpenAI + Google + DeepSeek -> Anthropic Opus Chair)
    model_interviewer: str = "anthropic/claude-sonnet-5.5"
    model_doc_parser: str = "anthropic/claude-haiku-5.5"
    # Чтение таблицы бланка анализов (обезличенный текст -> строгий JSON). Пусто — только регулярный разбор
    model_lab_extractor: str = "anthropic/claude-sonnet-5.5"
    lab_extractor_timeout_seconds: float = 90.0
    model_expert_1: str = "openai/gpt-6.2-sol"
    model_expert_2: str = "google/gemini-4-neon"
    model_expert_3: str = "deepseek/deepseek-v4-pro"
    model_expert_fallback: str = "anthropic/claude-sonnet-5.5"
    model_synthesizer: str = "anthropic/claude-opus-5.5"
    consilium_timeout_seconds: float = 35.0

    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # === Вход пользователей (см. docs/AUTH-SETUP.md) ===
    # Секрет для HMAC-хэшей идентификаторов (почта, телефон, id в Яндексе/VK).
    # Храните ОТДЕЛЬНО от базы: без него хэши в базе бесполезны. Пусто — берётся SECRET_KEY.
    auth_pepper: str = ""
    session_ttl_days: int = 90
    # Публичный адрес фронтенда: на него провайдеры вернут пользователя (/auth/callback/<provider>)
    public_app_url: str = "http://localhost:3000"

    yandex_client_id: str = ""
    yandex_client_secret: str = ""
    vk_client_id: str = ""
    # Google выключен по умолчанию: с 07.07.2026 вход через иностранные сервисы
    # для пользователей из РФ запрещён (ст. 8 149-ФЗ, штраф по ст. 13.55 КоАП).
    google_login_enabled: bool = False
    google_client_id: str = ""
    google_client_secret: str = ""

    # Почта (любой SMTP: Yandex Cloud Postbox, Unisender Go, Яндекс 360)
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = False

    # SMS (сейчас поддержан SMS.ru; пусто — вход по SMS выключен)
    sms_provider: str = ""  # "smsru"
    smsru_api_id: str = ""
    sms_sender: str = ""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _host_of(url: str) -> str:
    from urllib.parse import urlparse

    return (urlparse(url.strip()).hostname or "").lower()


def is_local_dev() -> bool:
    """
    Режим разработки на своём компьютере: APP_ENV=development И фронтенд на localhost.
    Только тогда код входа показывается в ответе API, а Swagger открыт.
    Если сервер смотрит в интернет (PUBLIC_APP_URL не localhost), режим выключается сам,
    даже если APP_ENV забыли поменять.
    """
    if settings.app_env.strip().lower() != "development":
        return False
    host = _host_of(settings.public_app_url)
    return host in _LOCAL_HOSTS or host.endswith(".localhost")


def allowed_cors_origins() -> list[str]:
    origins = [o.strip().rstrip("/") for o in settings.cors_origins if o.strip() and o.strip() != "*"]
    public = settings.public_app_url.strip().rstrip("/")
    if public and public not in origins:
        origins.append(public)
    return origins


def mask_api_key(key: str) -> str | None:
    cleaned = key.strip()
    if not cleaned:
        return None
    if len(cleaned) <= 10:
        return "***"
    return f"{cleaned[:9]}...{cleaned[-4:]}"


def load_runtime_llm_config() -> None:
    """
    Приоритет загрузки ключа OpenRouter:
    1) Docker Secret (/run/secrets/openrouter_api_key)
    2) Переменная окружения OPENROUTER_API_KEY
    3) Постоянный Docker Volume (/app/data/runtime_llm_config.json — заполняется через окошко в UI)
    """
    if not settings.openrouter_api_key.strip() and DOCKER_SECRET_KEY_PATH.exists():
        try:
            secret_val = DOCKER_SECRET_KEY_PATH.read_text(encoding="utf-8").strip()
            if secret_val:
                settings.openrouter_api_key = secret_val
        except Exception:
            pass

    if not RUNTIME_CONFIG_PATH.exists():
        return
    try:
        data = json.loads(RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
        if not settings.openrouter_api_key.strip() and data.get("openrouter_api_key"):
            settings.openrouter_api_key = str(data["openrouter_api_key"]).strip()
        for field_name in (
            "openrouter_base_url",
            "model_interviewer",
            "model_lab_extractor",
            "model_expert_1",
            "model_expert_2",
            "model_expert_3",
            "model_expert_fallback",
            "model_synthesizer",
        ):
            if data.get(field_name):
                setattr(settings, field_name, str(data[field_name]).strip())
    except Exception:
        pass


def save_runtime_llm_config(updates: dict[str, str]) -> None:
    """Сохраняет ключ и модели в память (мгновенно) и в защищённый Docker Volume (/app/data/runtime_llm_config.json)."""
    existing: dict[str, str] = {}
    if RUNTIME_CONFIG_PATH.exists():
        try:
            existing = json.loads(RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    for k, v in updates.items():
        if hasattr(settings, k):
            setattr(settings, k, v)
            existing[k] = v

    RUNTIME_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME_CONFIG_PATH.write_text(
        json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    try:
        os.chmod(RUNTIME_CONFIG_PATH, 0o600)
    except OSError:
        pass


load_runtime_llm_config()

