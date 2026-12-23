"""Live mode assembled with fake Google clients, so no account is needed."""

import pytest

from backend import services
from backend.errors import ConfigError
from backend.simple_email_sender import GmailSender, SmtpSender
from backend.style_memory import LocalStore
from utils.config import load_settings


class FakeGmail:
    def users(self):
        return self

    def getProfile(self, userId):
        return type("R", (), {"execute": lambda _: {"emailAddress": "me@example.com"}})()


@pytest.mark.parametrize("smtp, sender, address", [
    ({}, GmailSender, "me@example.com"),
    ({"SMTP_USERNAME": "alias@example.com", "SMTP_PASSWORD": "x"}, SmtpSender, "alias@example.com")])
def test_live_services(monkeypatch, smtp, sender, address):
    monkeypatch.setattr("googleapiclient.discovery.build", lambda name, *a, **k: FakeGmail())
    settings = load_settings({"APP_MODE": "live", "GEMINI_API_KEY": "not-a-real-key", **smtp})
    live = services.live_services(settings, credentials=None)
    assert isinstance(live.sender, sender) and live.me == address
    assert isinstance(live.memory.store, LocalStore)


@pytest.mark.parametrize("env", [
    {"APP_MODE": "live"}, {"APP_MODE": "prod"}, {"SMTP_PORT": "abc"},
    {"TIMEZONE": "Mars/Base"}, {"MAX_THREADS_TO_FETCH": "0"}])
def test_bad_settings_are_explained(env):
    with pytest.raises(ConfigError):
        load_settings(env)


def test_demo_needs_no_settings():
    assert load_settings({}).live is False
