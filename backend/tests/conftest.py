import os
import tempfile

import pytest

# Изолируем автотесты от боевой БД, реальных трат OpenRouter и реальных SMS/писем из .env
# База автотестов во временной папке, а не test_medvault.db в папке проекта
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="medvault_tests_"), "test.db")
# Лимиты считаем в памяти, без живого Redis
os.environ["REDIS_URL"] = ""
# Не скачиваем модель речи в автотестах
os.environ["SPEECH_ENABLED"] = "false"
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["APP_ENV"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMS_PROVIDER"] = ""
os.environ["AUTH_PEPPER"] = "test-pepper-not-for-production-0123456789"
# Без локальной модели ПДн: в тестах работают только правила (модель подменяют моками)
os.environ["PII_NER_URL"] = ""


@pytest.fixture(autouse=True)
def _no_real_openrouter(request, monkeypatch):
    """
    Ключ OpenRouter подхватывается не только из окружения, но и из Docker-секрета
    и data/runtime_llm_config.json (load_runtime_llm_config). Внутри боевого контейнера
    тесты из-за этого ходили в настоящий OpenRouter. Обнуляем ключ для всех тестов,
    кроме помеченных @pytest.mark.live; тесты с моками ставят свой ключ сами.
    """
    if request.node.get_closest_marker("live"):
        yield
        return
    from app.core.config import settings

    monkeypatch.setattr(settings, "openrouter_api_key", "")
    monkeypatch.setattr(settings, "pii_ner_url", "")
    yield


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from app.core import rate_limit

    rate_limit.reset_for_tests()
    yield
