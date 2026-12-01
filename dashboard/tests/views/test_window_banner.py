"""When the dashboard is running on a recent-days copy it says so."""

from __future__ import annotations

import pytest
from django.test import Client

from adapters import clear_settings_cache


@pytest.fixture
def client(full_root, monkeypatch):
    monkeypatch.setenv("CHOPCAST_DASHBOARD_ROOT", str(full_root))
    clear_settings_cache()
    return Client()


def test_banner_appears_with_a_window(client, monkeypatch):
    monkeypatch.setenv("CHOPCAST_DASHBOARD_WINDOW_DAYS", "3")
    clear_settings_cache()
    page = client.get("/").content.decode()
    assert "Showing only the newest 3 days" in page
    assert "last 3 days" in page  # the overview tiles name the window too


def test_no_banner_on_the_full_database(client):
    assert "Showing only the newest" not in client.get("/").content.decode()
