import pytest

from bdagent.llm import ClaudeLLM, ConfigError, GeminiLLM, get_llm
from bdagent.settings import Settings


def test_get_llm_without_keys_points_to_doctor():
    with pytest.raises(ConfigError) as e:
        get_llm(Settings(_env_file=None))
    assert "bdagent doctor" in str(e.value)


def test_get_llm_prefers_claude():
    assert isinstance(get_llm(Settings(_env_file=None, anthropic_api_key="a", gemini_api_key="g")), ClaudeLLM)


def test_get_llm_falls_back_to_gemini():
    assert isinstance(get_llm(Settings(_env_file=None, gemini_api_key="g")), GeminiLLM)
