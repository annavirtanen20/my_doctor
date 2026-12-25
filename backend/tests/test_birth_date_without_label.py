"""Дата рождения рядом с ФИО и номер полиса кусками. Все данные придуманы."""
import pytest

from app.services.pii_scrubber import scrub_document_text, scrub_text_pii

LAB = "\nДата исследования: 03.02.2025\nГемоглобин 131 г/л 115-155"


@pytest.mark.parametrize(
    "line",
    [
        "Пациент: Коваленко Мария Петровна, 14.05.1984 г.р.", "Пациент: Коваленко Мария Петровна 14.05.1984",
        "Коваленко М. П., 14.05.1984 года рождения", "14.05.1984 г. р.", "Коваленко М.П. (14.05.1984)",
        "Пациент: Коваленко Мария Петровна, Ж, 14.05.1984", "родилась 14.05.1984", "Мария Коваленко, 14 мая 1984 г.р.", "г.р. 14.05.1984",
    ],
)
def test_birth_date_is_hidden_and_year_is_kept(line):
    res = scrub_document_text(line + LAB)
    assert "14.05" not in res.scrubbed_text and "14 мая" not in res.scrubbed_text
    assert "1984" in res.scrubbed_text and res.detected_birth_year == 1984
    assert LAB in res.scrubbed_text


def test_short_year_is_hidden_completely():
    assert "84" not in scrub_text_pii("Коваленко М.П., 14.05.84 г.р.").scrubbed_text


@pytest.mark.parametrize(
    "text",
    ["Врач: Коваленко М.П. 03.02.2025", "Дата исследования: 03.02.2025 г. Результат готов", "УЗИ от 12.03.2010 г. Размеры в норме",
     "Операция 14.05.1999 г. Без осложнений", "12.03.2010 г. рекомендовано наблюдение", "Гемоглобин 131 г/л 115-155"],
)
def test_other_dates_and_results_stay(text):
    out = scrub_text_pii(text).scrubbed_text
    for part in ("03.02.2025", "12.03.2010", "14.05.1999", "131 г/л 115-155"):
        assert (part in out) == (part in text)


@pytest.mark.parametrize("text", ["7700 [ПОЛИС СКРЫТ] 4455", "Полис 7700 [НОМЕР ДОКУМЕНТА СКРЫТ] 4455", "7700 1234 5678 4455", "7700-[ТЕЛЕФОН СКРЫТ]-4455"])
def test_no_pieces_of_policy_number_left(text):
    out = scrub_text_pii(text).scrubbed_text
    assert "7700" not in out and "4455" not in out and "СКРЫТ" in out


def test_result_next_to_hidden_number_stays():
    assert "131 г/л" in scrub_text_pii("[ТЕЛЕФОН СКРЫТ] 131 г/л").scrubbed_text
