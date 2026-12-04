import pytest

from bdagent.settings import Settings


@pytest.fixture
def settings_with_tests():
    return Settings(
        _env_file=None,
        test_email="me@test.com",
        test_linkedin_url="https://www.linkedin.com/in/me-test",
        test_phone="+919999999999",
    )


from typing import Any

from pydantic import BaseModel


class FakeLLM:
    """Returns canned responses keyed by schema class name (json) or "text"."""

    def __init__(self, responses: dict[str, Any] | None = None):
        self.responses = responses or {}
        self.calls: list[tuple[str, str]] = []
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def json(self, system: str, prompt: str, schema: type[BaseModel]) -> BaseModel:
        self.calls.append((schema.__name__, prompt))
        r = self.responses[schema.__name__]
        r = r(prompt) if callable(r) else r
        return r if isinstance(r, BaseModel) else schema.model_validate(r)

    def text(self, system: str, prompt: str) -> str:
        self.calls.append(("text", prompt))
        r = self.responses.get("text", "ok")
        return r(prompt) if callable(r) else r


@pytest.fixture
def fake_llm():
    return FakeLLM


@pytest.fixture
def store(tmp_path):
    from bdagent.db import Store

    return Store(str(tmp_path / "t.db"))
