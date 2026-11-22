"""The trainer saves one prediction per report so the dashboard can map actual vs predicted."""

from __future__ import annotations

import json
from types import SimpleNamespace

from chopcast.training.orchestrator import write_predictions


def test_one_line_per_report_with_its_split(tmp_path):
    features = [SimpleNamespace(hash="a", severity_label="Light"), SimpleNamespace(hash="b", severity_label="None")]
    path = tmp_path / "predictions.jsonl"

    written = write_predictions(path, features, ["Moderate", "None"], test_hashes={"b"})

    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert written == 2
    assert rows == [
        {"hash": "a", "actual": "Light", "predicted": "Moderate", "split": "train"},
        {"hash": "b", "actual": "None", "predicted": "None", "split": "test"},
    ]
