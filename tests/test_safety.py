import pytest

from bdagent.safety import LiveSendRefused, check_live_allowed, resolve_recipient
from bdagent.settings import Settings


def test_safe_mode_rewrites_to_test_contact(settings_with_tests):
    assert resolve_recipient("email", "owner@shop.in", settings_with_tests, live=False) == "me@test.com"


def test_safe_mode_rewrites_linkedin_and_phone(settings_with_tests):
    assert resolve_recipient("linkedin", "https://linkedin.com/in/x", settings_with_tests, live=False) == "https://www.linkedin.com/in/me-test"
    assert resolve_recipient("phone", "+919800000000", settings_with_tests, live=False) == "+919999999999"


def test_safe_mode_refuses_when_test_contact_missing():
    s = Settings(_env_file=None, test_email=None)
    with pytest.raises(LiveSendRefused):
        resolve_recipient("email", "owner@shop.in", s, live=False)


def test_live_returns_real_only_when_all_tests_set(settings_with_tests):
    assert resolve_recipient("phone", "+919800000000", settings_with_tests, live=True) == "+919800000000"


def test_live_refused_when_any_test_contact_missing():
    s = Settings(_env_file=None, test_email="me@test.com", test_linkedin_url="x", test_phone=None)
    with pytest.raises(LiveSendRefused):
        resolve_recipient("email", "owner@shop.in", s, live=True)


def test_live_refused_without_confirmation(settings_with_tests):
    with pytest.raises(LiveSendRefused):
        check_live_allowed(settings_with_tests, "yes")


def test_live_allowed_with_exact_confirmation(settings_with_tests):
    check_live_allowed(settings_with_tests, "SEND TO REAL BUSINESSES")
