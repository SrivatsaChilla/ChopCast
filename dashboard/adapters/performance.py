"""Side-by-side model performance: accuracy, per-class scores, complexity, agreement.

Read-only like the rest of the dashboard: everything comes from files the trainer
wrote (metrics.json, lineage.json, predictions.jsonl). No model is loaded here.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from adapters.evaluation import ClassRow, Confusion, class_rows, confusion
from adapters.types import ModelRecord

# predictions.jsonl is per-report output, not part of the model itself.
NOT_MODEL_FILES = {"predictions.jsonl"}


@dataclass(frozen=True)
class Complexity:
    parameters: int | None
    size_bytes: int | None
    fit_seconds: float | None
    predict_seconds: float | None
    predict_count: int | None

    @property
    def ms_per_1000(self) -> float | None:
        """Prediction time for 1,000 reports, in milliseconds."""
        if not self.predict_seconds or not self.predict_count:
            return None
        return self.predict_seconds / self.predict_count * 1000 * 1000


@dataclass(frozen=True)
class ModelSummary:
    record: ModelRecord
    accuracy: float | None
    macro_f1: float | None
    weighted_f1: float | None
    test_count: int | None
    classes: tuple[ClassRow, ...]
    confusion: Confusion | None
    complexity: Complexity

    @property
    def name(self) -> str:
        kind = self.record.model_kind or "model"
        version = self.record.model_version or ""
        if kind.lower() in version.lower():  # the version already names the kind
            return version[:1].upper() + version[1:]
        return f"{kind.capitalize()} {version}".strip()

    @property
    def severe_recall(self) -> float | None:
        """Share of truly severe reports the model labelled Severe."""
        return next((row.recall for row in self.classes if row.label == "Severe"), None)


@dataclass(frozen=True)
class Agreement:
    both_right: int
    only_a: int
    only_b: int
    both_wrong: int

    @property
    def total(self) -> int:
        return self.both_right + self.only_a + self.only_b + self.both_wrong

    @property
    def p_value(self) -> float:
        return mcnemar_p(self.only_a, self.only_b)


def mcnemar_p(only_a: int, only_b: int) -> float:
    """McNemar's test with continuity correction (chi-square, 1 degree of freedom).

    Only reports where exactly one model is right carry information about which
    model is better; if those split roughly evenly, the difference is noise.
    """
    disagreements = only_a + only_b
    if disagreements == 0:
        return 1.0
    chi2 = (abs(only_a - only_b) - 1) ** 2 / disagreements
    return math.erfc(math.sqrt(max(chi2, 0.0) / 2))


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _read_lineage(artifact: Path) -> dict[str, Any]:
    try:
        data = json.loads((artifact / "lineage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _model_size(artifact: Path) -> int | None:
    try:
        return sum(
            p.stat().st_size
            for p in artifact.rglob("*")
            if p.is_file() and p.name not in NOT_MODEL_FILES
        )
    except OSError:
        return None


def complexity(record: ModelRecord) -> Complexity:
    if not record.artifact_resolved:
        return Complexity(None, None, None, None, None)
    artifact = Path(record.artifact_resolved)
    info = _read_lineage(artifact).get("complexity")
    info = info if isinstance(info, dict) else {}
    count = _num(info.get("predict_count"))
    parameters = _num(info.get("parameters"))
    return Complexity(
        parameters=int(parameters) if parameters is not None else None,
        size_bytes=_model_size(artifact),
        fit_seconds=_num(info.get("fit_seconds")),
        predict_seconds=_num(info.get("predict_seconds")),
        predict_count=int(count) if count is not None else None,
    )


def summarize(record: ModelRecord, metrics: dict[str, Any] | None) -> ModelSummary:
    metrics = metrics or {}
    count = _num(metrics.get("n_samples"))
    return ModelSummary(
        record=record,
        accuracy=_num(metrics.get("accuracy")),
        macro_f1=_num(metrics.get("macro_f1")),
        weighted_f1=_num(metrics.get("weighted_f1")),
        test_count=int(count) if count is not None else None,
        classes=class_rows(metrics),
        confusion=confusion(metrics),
        complexity=complexity(record),
    )


def agreement(
    a: dict[str, tuple[str, str, str]], b: dict[str, tuple[str, str, str]]
) -> Agreement | None:
    """Compare two models report by report on the test reports both scored."""
    counts = [0, 0, 0, 0]  # both right, only a, only b, both wrong
    for report_hash, (a_pred, actual, split) in a.items():
        if split != "test" or report_hash not in b:
            continue
        b_pred, b_actual, b_split = b[report_hash]
        if b_split != "test" or b_actual != actual:
            continue
        a_right, b_right = a_pred == actual, b_pred == actual
        counts[0 if a_right and b_right else 1 if a_right else 2 if b_right else 3] += 1
    if not any(counts):
        return None
    return Agreement(*counts)


def class_order(summaries: list[ModelSummary]) -> list[str]:
    """Severity order when the labels are the usual four, else first-seen order."""
    preferred = ["None", "Light", "Moderate", "Severe"]
    seen = list(dict.fromkeys(row.label for s in summaries for row in s.classes))
    if set(seen) <= set(preferred):
        return [label for label in preferred if label in seen]
    return seen


def chart_payload(summaries: list[ModelSummary]) -> dict[str, Any]:
    """Per-class precision/recall/F1 for the grouped bar chart."""
    labels = class_order(summaries)
    series = []
    for s in summaries:
        rows = {row.label: row for row in s.classes}
        series.append(
            {
                "name": s.name,
                **{
                    metric: [getattr(rows.get(label), metric, None) for label in labels]
                    for metric in ("f1", "precision", "recall")
                },
            }
        )
    first = {row.label: row.support for row in summaries[0].classes} if summaries else {}
    return {"labels": labels, "support": [first.get(label) for label in labels], "series": series}


def normalized_rows(matrix: Confusion | None, order: list[str]) -> list[dict[str, Any]]:
    """Confusion rows in `order`, each cell with its count and share of the row."""
    if matrix is None:
        return []
    index = {label: i for i, label in enumerate(matrix.labels)}
    labels = [label for label in order if label in index] or list(matrix.labels)
    rows = []
    for actual in labels:
        row = matrix.matrix[index[actual]]
        total = sum(row)
        cells = []
        for predicted in labels:
            count = row[index[predicted]]
            share = count / total if total else 0.0
            cells.append(
                {"predicted": predicted, "count": count, "share": share, "correct": actual == predicted}
            )
        rows.append({"actual": actual, "total": total, "cells": cells})
    return rows
