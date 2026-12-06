from src.services.utils import groq_body


def test_groq_default_model_is_not_retired():
    from src.settings import AppSettings

    assert AppSettings.model_fields["GROQ_TEXT_MODEL"].default == "openai/gpt-oss-120b"


def test_groq_body_lowers_reasoning_for_gpt_oss():
    msgs = [{"role": "user", "content": "salom"}]
    assert groq_body.groq_body("openai/gpt-oss-120b", msgs, 100, 0.3)["reasoning_effort"] == "low"
    assert "reasoning_effort" not in groq_body.groq_body("other-model", msgs, 100, 0.3)


def test_retired_env_model_is_replaced():
    assert groq_body.resolve_model("llama-3.3-70b-versatile") == "openai/gpt-oss-120b"
    assert groq_body.resolve_model("openai/gpt-oss-120b") == "openai/gpt-oss-120b"
