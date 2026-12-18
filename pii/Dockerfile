# Локальный поиск персональных данных в тексте бланков (rubert-base-pii-ner, Apache-2.0).
# Модель скачивается при сборке образа и лежит внутри него: в работе контейнер
# не ходит в интернет (сеть pii_net в docker-compose закрыта наружу).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/opt/hf \
    HF_HUB_DISABLE_TELEMETRY=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

ARG PII_MODEL=redmadrobot-rnd/rubert-base-pii-ner
ARG PII_MODEL_REVISION=c802e8cd26f85d1cf920973ea6f83965a0618d63
ENV PII_MODEL=${PII_MODEL} PII_MODEL_REVISION=${PII_MODEL_REVISION}
# Права на чтение выдаём в том же слое, что и скачивание: отдельный RUN chmod удвоил бы слой с моделью.
# Без них процесс pii (не root) не может открыть служебные файлы кэша и пишет «Permission denied».
RUN python -c "import os; from huggingface_hub import snapshot_download as s; s(os.environ['PII_MODEL'], revision=os.environ['PII_MODEL_REVISION'])" \
    && chmod -R a+rX /opt/hf

# После сборки — только локальные файлы
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

COPY app.py .
# Файлы модели только читаются (права a+rX выданы выше)
RUN useradd --create-home --uid 10001 pii
USER pii

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
