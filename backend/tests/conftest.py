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


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from app.core import rate_limit

    rate_limit.reset_for_tests()
    yield
