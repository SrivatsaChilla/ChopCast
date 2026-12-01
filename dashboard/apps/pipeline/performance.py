"""Context for the model performance page: two models side by side, in plain language."""

from __future__ import annotations

from typing import Any

from adapters.performance import (
    Agreement,
    ModelSummary,
    agreement,
    chart_payload,
    class_order,
    normalized_rows,
    summarize,
)
from adapters.types import EvaluationRecord

SIGNIFICANCE = 0.05  # McNemar p below this counts as a real difference
SEVERE_GAP = 0.10  # severe-recall difference worth a sentence of its own


def pick_pair(records: list[EvaluationRecord], a_id: int | None, b_id: int | None) -> list[EvaluationRecord]:
    """The two models to compare: the ones asked for, else newest baseline vs newest transformer."""
    scored = sorted((r for r in records if r.metrics), key=lambda r: r.model_id, reverse=True)
    by_id = {r.model_id: r for r in scored}
    if a_id in by_id and b_id in by_id and a_id != b_id:
        return [by_id[a_id], by_id[b_id]]

    def newest(kind: str) -> EvaluationRecord | None:
        return next((r for r in scored if (r.model_kind or "").startswith(kind)), None)

    pair = [r for r in (newest("baseline"), newest("transformer")) if r]
    for record in scored:  # top up with whatever else exists
        if len(pair) == 2:
            break
        if record not in pair:
            pair.append(record)
    return pair


def _ratio(big: float | None, small: float | None) -> str | None:
    if not big or not small:
        return None
    ratio = big / small
    return f"{ratio:,.0f}×" if ratio >= 10 else f"{ratio:.1f}×"


def _per_1000(s: ModelSummary) -> float | None:
    ms = s.complexity.ms_per_1000
    return ms / 1000 if ms is not None else None


def complexity_rows(a: ModelSummary, b: ModelSummary) -> list[dict[str, Any]]:
    """One row per complexity measure, with how many times bigger the larger side is."""
    measures = [
        ("Parameters", "Learned numbers inside the model", "count",
         a.complexity.parameters, b.complexity.parameters),
        ("Size on disk", "Saved model files", "bytes",
         a.complexity.size_bytes, b.complexity.size_bytes),
        ("Training time", "Fitting on the training reports", "seconds",
         a.complexity.fit_seconds, b.complexity.fit_seconds),
        ("Prediction time", "Per 1,000 reports", "seconds",
         _per_1000(a), _per_1000(b)),
    ]
    rows = []
    for label, hint, unit, av, bv in measures:
        both = bool(av) and bool(bv)
        rows.append({
            "label": label, "hint": hint, "unit": unit, "a": av, "b": bv,
            "larger": (a.name if av > bv else b.name) if both else None,
            "ratio": _ratio(max(av, bv), min(av, bv)) if both else None,
        })
    return rows


def verdict(a: ModelSummary, b: ModelSummary, agree: Agreement | None) -> list[str]:
    """Two or three sentences a non-specialist can act on."""
    lines = []
    if a.macro_f1 is not None and b.macro_f1 is not None:
        if abs(a.macro_f1 - b.macro_f1) < 0.01:
            lines.append(
                f"{a.name} and {b.name} are about equally accurate: macro-F1 "
                f"{a.macro_f1:.3f} vs {b.macro_f1:.3f}."
            )
        else:
            best, other = (a, b) if a.macro_f1 > b.macro_f1 else (b, a)
            lines.append(
                f"{best.name} is more accurate: macro-F1 {best.macro_f1:.3f} vs {other.macro_f1:.3f}."
            )
    # Catching severe turbulence is the research question, so a big gap there is said outright.
    sa, sb = a.severe_recall, b.severe_recall
    if sa is not None and sb is not None and abs(sa - sb) >= SEVERE_GAP:
        best, other = (a, b) if sa > sb else (b, a)
        lines.append(
            f"{best.name} catches {max(sa, sb):.0%} of severe reports; {other.name} catches {min(sa, sb):.0%}."
        )
    if agree:
        if agree.p_value < SIGNIFICANCE and agree.only_a != agree.only_b:
            winner = a.name if agree.only_a > agree.only_b else b.name
            lines.append(
                f"Report by report, {winner} is right more often "
                f"({max(agree.only_a, agree.only_b):,} vs {min(agree.only_a, agree.only_b):,} "
                f"reports where only one model is right; p = {agree.p_value:.4f}, a real difference)."
            )
        else:
            lines.append(f"Report by report, neither model is reliably better (p = {agree.p_value:.2f}).")
    params = (a.complexity.parameters, b.complexity.parameters)
    if all(params):
        big, small = (a, b) if params[0] > params[1] else (b, a)
        if max(params) / min(params) < 2:
            lines.append(f"Both are about the same size ({min(params):,} vs {max(params):,} parameters).")
        else:
            lines.append(
                f"{big.name} is far more complex: {_ratio(max(params), min(params))} "
                f"the parameters of {small.name}."
            )
    return lines


def build(records: list[EvaluationRecord], registry: Any, a_id: int | None, b_id: int | None) -> dict[str, Any]:
    summaries = []
    for record in pick_pair(records, a_id, b_id):
        model = registry.get(record.model_id).data
        if model is not None:
            summaries.append(summarize(model, record.metrics))
    order = class_order(summaries)
    context: dict[str, Any] = {
        "summaries": summaries,
        "chart": chart_payload(summaries),
        "matrices": [{"summary": s, "rows": normalized_rows(s.confusion, order), "labels": order} for s in summaries],
        "selectable": sorted((r for r in records if r.metrics), key=lambda r: -r.model_id),
    }
    if len(summaries) != 2:
        return context
    a, b = summaries
    found_a = registry.predictions(a.record.id)
    found_b = registry.predictions(b.record.id)
    agree = None
    # predictions() falls back to another model when one has no file; use exact matches only.
    if found_a and found_b and found_a[0].id == a.record.id and found_b[0].id == b.record.id:
        agree = agreement(found_a[1], found_b[1])
    context.update({
        "a": a,
        "b": b,
        "agreement": agree,
        "verdict": verdict(a, b, agree),
        "complexity_rows": complexity_rows(a, b),
    })
    return context
