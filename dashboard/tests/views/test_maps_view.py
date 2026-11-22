"""The maps page offers a 3D globe (default) and the 2D Leaflet map."""

from __future__ import annotations

import re

import pytest
from django.test import Client

from adapters import clear_settings_cache


@pytest.fixture
def client(full_root, monkeypatch):
    monkeypatch.setenv("CHOPCAST_DASHBOARD_ROOT", str(full_root))
    clear_settings_cache()
    return Client()


def _hidden(html: str, element_id: str) -> bool:
    tag = re.search(rf'<div id="{element_id}"[^>]*>', html).group(0)
    return " hidden" in tag


def test_globe_is_the_default_view(client):
    html = client.get("/maps/").content.decode()
    assert not _hidden(html, "globe")
    assert _hidden(html, "map")
    assert "js/map3d.js" in html
    assert 'name="view" id="map-view" value="3d"' in html


def test_2d_view_is_kept_across_filter_submits(client):
    html = client.get("/maps/?view=2d").content.decode()
    assert _hidden(html, "globe")
    assert not _hidden(html, "map")
    assert 'value="2d"' in html


def test_unknown_view_falls_back_to_globe(client):
    html = client.get("/maps/?view=vr").content.decode()
    assert not _hidden(html, "globe")
