"""The model performance page compares a baseline and a transformer side by side."""

from __future__ import annotations

import json

import pytest
from django.test import Client

from adapters import clear_settings_cache
from adapters.evaluation import Confusion
from adapters.performance import agreement, mcnemar_p, normalized_rows


@pytest.fixture
def client(full_root, monkeypatch):
    monkeypatch.setenv("CHOPCAST_DASHBOARD_ROOT", str(full_root))
    clear_settings_cache()
    return Client()


def _predictions(full_root, model_dir, rows):
    path = full_root / "models" / "registry" / model_dir / "predictions.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _complexity(full_root, model_dir, **values):
    path = full_root / "models" / "registry" / model_dir / "lineage.json"
    lineage = json.loads(path.read_text()) if path.exists() else {}
    lineage["complexity"] = values
    path.write_text(json.dumps(lineage), encoding="utf-8")


def test_mcnemar_matches_textbook_values():
    assert mcnemar_p(0, 0) == 1.0
    assert mcnemar_p(10, 10) == pytest.approx(0.8231, abs=1e-4)  # chi2 = 0.05
    assert mcnemar_p(1732, 1529) < 0.001  # last week's baseline vs transformer split


def test_agreement_counts_only_shared_test_reports():
    a = {"h1": ("Light", "Light", "test"), "h2": ("None", "Light", "test"),
         "h3": ("Light", "Light", "train"), "h4": ("Severe", "Severe", "test")}
    b = {"h1": ("Light", "Light", "test"), "h2": ("Light", "Light", "test"),
         "h3": ("None", "Light", "train")}  # h4 missing from b
    result = agreement(a, b)
    assert (result.both_right, result.only_a, result.only_b, result.both_wrong) == (1, 0, 1, 0)


def test_confusion_rows_add_up_to_one_in_severity_order():
    matrix = Confusion(labels=("Light", "None"), matrix=((3, 1), (0, 4)))
    rows = normalized_rows(matrix, ["None", "Light"])
    assert [r["actual"] for r in rows] == ["None", "Light"]
    assert [c["share"] for c in rows[1]["cells"]] == [0.25, 0.75]
    assert rows[0]["cells"][0]["correct"] is True


def test_page_compares_baseline_with_transformer(client, full_root):
    rows = [
        {"hash": "h1", "actual": "Light", "predicted": "Light", "split": "test"},
        {"hash": "h2", "actual": "None", "predicted": "Light", "split": "test"},
    ]
    _predictions(full_root, "demo-baseline", rows)
    _predictions(full_root, "demo-transformer", [{**r, "predicted": r["actual"]} for r in rows])
    _complexity(full_root, "demo-baseline", parameters=1000, fit_seconds=2.0, predict_seconds=0.01, predict_count=100)
    _complexity(full_root, "demo-transformer", parameters=66_000_000, fit_seconds=2800.0, predict_seconds=5.0, predict_count=100)

    page = client.get("/evaluation/").content.decode()

    assert "Model performance" in page
    assert "Baseline demo-baseline" in page and "Transformer demo-transformer" in page
    assert "66,000× the parameters" in page  # plain-language verdict
    assert "66.0M" in page and "1.0K" in page  # complexity table
    assert "Only Demo-transformer right" in page  # head to head; no "Transformer demo-transformer"


def test_page_without_complexity_says_how_to_get_it(client):
    page = client.get("/evaluation/").content.decode()
    assert "retrain to measure" in page


def test_model_name_does_not_repeat_the_kind():
    from adapters.performance import ModelSummary, Complexity
    from adapters.types import ModelRecord

    def name(kind, version):
        record = ModelRecord(1, version, kind, "v2", "", None, "", "", True, None)
        return ModelSummary(record, None, None, None, None, (), None, Complexity(None, None, None, None, None)).name

    assert name("baseline", "v2") == "Baseline v2"
    assert name("transformer", "demo-transformer") == "Demo-transformer"


def test_summary_calls_out_a_model_that_misses_severe_reports():
    from adapters.evaluation import ClassRow
    from adapters.performance import Complexity, ModelSummary
    from adapters.types import ModelRecord
    from apps.pipeline.performance import verdict

    def summary(kind, macro, severe):
        record = ModelRecord(1, "v2", kind, "v2", "", None, "", "", True, None)
        rows = (ClassRow("Severe", 0.5, severe, 0.5, 110),)
        return ModelSummary(record, 0.5, macro, 0.5, 100, rows, None, Complexity(None, None, None, None, None))

    lines = verdict(summary("baseline", 0.459, 0.49), summary("transformer", 0.415, 0.0), None)
    assert "Baseline v2 catches 49% of severe reports; Transformer v2 catches 0%." in lines
