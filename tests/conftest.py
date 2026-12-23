import socket
from datetime import date, datetime, timezone

import pytest

from backend import services
from utils.config import load_settings

TODAY = date(2027, 1, 4)  # a Monday
NOW = datetime(2027, 1, 4, 6, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def demo():
    return services.demo_services(load_settings({}), today=TODAY)
