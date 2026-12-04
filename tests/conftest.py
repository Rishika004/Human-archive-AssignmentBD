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
