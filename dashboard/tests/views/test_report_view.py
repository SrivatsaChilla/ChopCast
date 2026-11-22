"""The report page reads as plain language and can be shared and downloaded."""

from __future__ import annotations

import csv
import io
import json

import pytest
from django.test import Client

from adapters import clear_settings_cache
from apps.pipeline.report_summary import pilot_said, when, where

LIGHT = "1".zfill(64)  # fixture row: PIREP, LGT, 34,000 ft


@pytest.fixture
def client(full_root, monkeypatch):
    monkeypatch.setenv("CHOPCAST_DASHBOARD_ROOT", str(full_root))
    clear_settings_cache()
    return Client()


def test_page_leads_with_a_plain_summary(client):
    html = client.get(f"/data/reports/{LIGHT}/").content.decode()
    assert "Light turbulence" in html
    assert "34,000 ft" in html
    assert "Pilot report" in html
    assert "Technical details" in html  # hash, raw text and JSON move here


def test_share_button_carries_the_page_link(client):
    html = client.get(f"/data/reports/{LIGHT}/").content.decode()
    assert f'data-share-url="http://testserver/data/reports/{LIGHT}/"' in html


def test_download_json(client):
    response = client.get(f"/data/reports/{LIGHT}/?download=json")
    assert response.status_code == 200
    assert response["Content-Disposition"] == f'attachment; filename="report-{LIGHT[:12]}.json"'
    record = json.loads(response.content)
    assert record["severity"] == "Light"
    assert record["altitude_ft"] == 34000
    assert record["raw_json"] == {"index": 1}


def test_download_csv(client):
    response = client.get(f"/data/reports/{LIGHT}/?download=csv")
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.content.decode())))
    assert len(rows) == 1 and rows[0]["severity"] == "Light"


def test_downloads_respect_the_switch(client, monkeypatch):
    monkeypatch.setenv("CHOPCAST_DASHBOARD_ALLOW_DOWNLOADS", "0")
    clear_settings_cache()
    assert client.get(f"/data/reports/{LIGHT}/?download=json").status_code == 403
    assert "?download=json" not in client.get(f"/data/reports/{LIGHT}/").content.decode()


def test_pilot_shorthand_is_spelled_out():
    assert pilot_said("UA /OV DEN/TP B738/TB CONS LGT OCNL MOD/RM ZDV") == "Constant light occasional moderate"
    assert pilot_said("UA /OV DEN/TP B738") is None


def test_time_and_place_read_plainly():
    assert when("2026-11-22T16:45:00Z") == "Nov 22, 2026 · 16:45 UTC"
    assert when("not a time") == "not a time"
    assert where(40.919, -72.3167) == "40.92° N, 72.32° W"
    assert where(None, -72.0) is None
