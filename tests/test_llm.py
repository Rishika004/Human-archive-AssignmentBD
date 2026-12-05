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


class _Resp:
    text = "Blue"
    parsed = None
    usage_metadata = None


class _FlakyModels:
    def __init__(self, failures):
        self.failures, self.calls = list(failures), 0

    def generate_content(self, **kw):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return _Resp()


def _gemini(failures):
    from bdagent.llm import GeminiLLM

    llm = GeminiLLM.__new__(GeminiLLM)
    llm.client = type("C", (), {"models": _FlakyModels(failures)})()
    llm.model, llm.usage, llm.sleep = "m", {"input_tokens": 0, "output_tokens": 0}, lambda s: None
    return llm


def test_gemini_retries_busy_and_rate_limit_errors():
    from google.genai import errors

    busy = errors.ServerError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
    rate = errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    llm = _gemini([busy, rate])
    assert llm.text("s", "p") == "Blue" and llm.client.models.calls == 3


def test_gemini_does_not_retry_bad_request():
    import pytest
    from google.genai import errors

    bad = errors.ClientError(400, {"error": {"code": 400, "message": "bad", "status": "INVALID_ARGUMENT"}})
    llm = _gemini([bad])
    with pytest.raises(errors.ClientError):
        llm.text("s", "p")
    assert llm.client.models.calls == 1


def test_throttled_llm_spaces_live_calls():
    from bdagent.llm import Throttled

    clock = {"t": 0.0}
    waits = []

    class Inner:
        usage = {}

        def text(self, s, p):
            return "ok"

    def sleep(sec):
        waits.append(sec)
        clock["t"] += sec

    t = Throttled(Inner(), rpm=12, clock=lambda: clock["t"], sleep=sleep)  # one call every 5 s
    for _ in range(3):
        assert t.text("s", "p") == "ok"
    assert waits == [5.0, 5.0]
