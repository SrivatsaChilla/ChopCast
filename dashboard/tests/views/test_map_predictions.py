"""The map can show the production model's prediction next to the actual label."""

from __future__ import annotations

import json

import pytest
from django.test import Client

from adapters import clear_settings_cache

LIGHT = "1".zfill(64)


@pytest.fixture
def client(full_root, monkeypatch):
    monkeypatch.setenv("CHOPCAST_DASHBOARD_ROOT", str(full_root))
    clear_settings_cache()
    return Client()


def _features(client):
    return {f["properties"]["hash"]: f["properties"] for f in client.get("/maps/data/").json()["features"]}


def test_points_carry_the_production_models_prediction(client, full_root):
    predictions = full_root / "models" / "registry" / "demo-baseline" / "predictions.jsonl"
    predictions.write_text(
        json.dumps({"hash": LIGHT, "actual": "Light", "predicted": "Moderate", "split": "test"}) + "\n"
    )
    point = _features(client)[LIGHT]
    assert point["predicted"] == "Moderate"
    assert point["predicted_split"] == "test"
    assert "demo-baseline" in client.get("/maps/").content.decode()


def test_without_a_predictions_file_the_map_still_works(client):
    point = _features(client)[LIGHT]
    assert point["predicted"] is None
    assert "Train a model" in client.get("/maps/").content.decode()
