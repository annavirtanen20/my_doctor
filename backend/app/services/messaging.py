"""Отправка одноразовых кодов: почта (SMTP) и SMS (SMS.ru). Адрес и номер нигде не сохраняются."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from app.core.config import settings

log = logging.getLogger("auth.messaging")


class DeliveryError(RuntimeError):
    pass


def email_configured() -> bool:
    return bool(settings.smtp_host.strip() and settings.smtp_from.strip())


def sms_configured() -> bool:
    return settings.sms_provider.strip().lower() == "smsru" and bool(settings.smsru_api_id.strip())


def dev_mode() -> bool:
    """В разработке без настроенной почты/SMS код показывается прямо в ответе API (и в интерфейсе)."""
    return settings.app_env.strip().lower() == "development"


def send_email_code(email: str, code: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = f"Код входа: {code}"
    msg["From"] = settings.smtp_from
    msg["To"] = email
    msg.set_content(
        f"Ваш код для входа в «{settings.app_name}»: {code}\n\n"
        "Код действует 10 минут. Если вы не запрашивали код, просто удалите это письмо.\n"
    )
    try:
        if settings.smtp_starttls:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
                s.starttls(context=ssl.create_default_context())
                if settings.smtp_username:
                    s.login(settings.smtp_username, settings.smtp_password)
                s.send_message(msg)
        else:
            with smtplib.SMTP_SSL(
                settings.smtp_host, settings.smtp_port, timeout=15, context=ssl.create_default_context()
            ) as s:
                if settings.smtp_username:
                    s.login(settings.smtp_username, settings.smtp_password)
                s.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        log.warning("email delivery failed: %s", type(exc).__name__)
        raise DeliveryError("Не удалось отправить письмо. Попробуйте ещё раз чуть позже.") from exc


def send_sms_code(phone: str, code: str) -> None:
    params = {
        "api_id": settings.smsru_api_id,
        "to": phone.lstrip("+"),
        "msg": f"Код входа: {code}. Никому его не сообщайте.",
        "json": 1,
    }
    if settings.sms_sender.strip():
        params["from"] = settings.sms_sender.strip()
    try:
        r = httpx.post("https://sms.ru/sms/send", data=params, timeout=15)
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        log.warning("sms delivery failed: %s", type(exc).__name__)
        raise DeliveryError("Не удалось отправить SMS. Попробуйте ещё раз чуть позже.") from exc
    per_number = (data.get("sms") or {}).get(params["to"], {})
    if data.get("status") != "OK" or per_number.get("status", "OK") != "OK":
        log.warning("sms.ru refused: %s", data.get("status_code"))
        raise DeliveryError("SMS-сервис не принял сообщение. Попробуйте позже или войдите другим способом.")
