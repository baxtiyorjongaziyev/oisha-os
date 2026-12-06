from src.services.utils import free_ai_router


def test_groq_default_model_is_not_retired():
    from src.settings import AppSettings

    assert AppSettings.model_fields["GROQ_TEXT_MODEL"].default == "openai/gpt-oss-120b"


def test_groq_body_lowers_reasoning_for_gpt_oss():
    msgs = [{"role": "user", "content": "salom"}]
    assert free_ai_router._groq_body("openai/gpt-oss-120b", msgs, 100, 0.3)["reasoning_effort"] == "low"
    assert "reasoning_effort" not in free_ai_router._groq_body("other-model", msgs, 100, 0.3)
