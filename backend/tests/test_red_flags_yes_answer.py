"""«Да» на опасный вопрос открывает экран 103. Вопросы и ответы придуманы."""
import pytest

from app.services.red_flags import check_consult_red_flags

CHEST = "Есть ли у вас боль или давление в груди?"
MANY = "Есть ли кашель, одышка или боль в груди?"
SPEECH = "Замечали ли вы онемение или слабость в руке или ноге с одной стороны, нарушение речи?"


def code(question, answer):
    res = check_consult_red_flags("Второй день слабость", {"Когда началось?": "вчера", question: answer})
    return res and res["code"]


@pytest.mark.parametrize("question,answer,expected", [
    (CHEST, "да", "ACS_CHEST_PAIN"), (CHEST, "Да.", "ACS_CHEST_PAIN"), (CHEST, "да, со вчерашнего дня", "ACS_CHEST_PAIN"),
    (CHEST, "да, не проходит", "ACS_CHEST_PAIN"), (CHEST, "иногда", "ACS_CHEST_PAIN"), (CHEST, "есть немного", "ACS_CHEST_PAIN"),
    (CHEST, "угу", "ACS_CHEST_PAIN"), (CHEST, "+", "ACS_CHEST_PAIN"),
    (MANY, "да", "ACS_CHEST_PAIN"), (MANY, "да, боль", "ACS_CHEST_PAIN"), (MANY, "да, всё сразу", "ACS_CHEST_PAIN"),
    (SPEECH, "да", "STROKE_FAST"), ("Есть ли нарушение речи или асимметрия лица?", "да", "STROKE_FAST"),
    ("Были ли судороги или потеря сознания?", "да", "UNCONSCIOUS_SEIZURE"), ("Был ли обморок?", "да", "UNCONSCIOUS_SEIZURE"),
    ("Есть ли затруднение дыхания?", "да", "ANAPHYLAXIS_DYSPNEA"), ("Чувствуете ли вы нехватку воздуха?", "да", "ANAPHYLAXIS_DYSPNEA"),
    ("Есть ли кровь в рвоте или чёрный стул?", "да", "GI_OR_SEVERE_BLEEDING"),
    ("Появилась ли боль в груди, которой раньше не было?", "да", "ACS_CHEST_PAIN"),
    ("Возникают ли мысли о самоубийстве?", "да", "ACUTE_SELF_HARM_CRISIS"),
])
def test_yes_opens_emergency_screen(question, answer, expected):
    assert code(question, answer) == expected


@pytest.mark.parametrize("question,answer", [
    *[(q, a) for q in (CHEST, MANY, SPEECH) for a in (
        "нет", "Нет, не было", "не знаю", "да нет", "да нет, не было", "да вроде нет", "не уверена", "", "затрудняюсь ответить", "никогда")],
    (MANY, "да, кашель"), (MANY, "да, кашель, а боли в груди нет"), (MANY, "кашель есть, боли в груди нет"),
    ("Были ли у вас раньше судороги?", "да"), ("Был ли инсульт или потеря сознания у родственников?", "да"),
    ("Были ли судороги?", "да, в детстве"), ("Бывают ли судороги в икрах ночью?", "да"),
    ("Есть ли у вас насморк?", "да"), ("Температура поднималась выше 38?", "да"), ("Заложен ли нос, трудно ли дышать носом?", "да"),
])
def test_other_answers_do_not(question, answer):
    assert code(question, answer) is None


def test_run_returns_emergency_without_models():
    import asyncio

    from app.services.consilium import run_blind_consilium

    res = asyncio.run(run_blind_consilium("слабость", {CHEST: "да"}, {}))
    assert res["red_flag_triggered"] and res["models_used"] == ["deterministic_red_flag_guard_v1"]
