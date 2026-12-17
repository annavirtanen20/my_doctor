import os

# Изолируем автотесты от боевой БД, реальных трат OpenRouter и реальных SMS/писем из .env
os.environ["DATABASE_URL"] = "sqlite:///./test_medvault.db"
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["APP_ENV"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMS_PROVIDER"] = ""
os.environ["AUTH_PEPPER"] = "test-pepper-not-for-production-0123456789"
