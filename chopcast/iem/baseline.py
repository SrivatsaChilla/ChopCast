"""TF-IDF + logistic regression baseline on the IEM archive, with a time-based split.

    python -m chopcast.iem.baseline --data data/raw/iem --out runs/iem-baseline

Trains on the earlier reports and tests on the latest ones (no shuffling, so the
model never sees the future). Prints macro-F1 and a confusion matrix and writes
`metrics.json` and `report.md` to --out. Writes to runs/, not the model registry,
so the dashboard's model list is unchanged.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd
import structlog
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline

from chopcast.iem.dataset import SEVERITY_ORDER, SEVERITY_WORD_RE, labeled, load_reports

LABELS = list(SEVERITY_ORDER)  # pass everywhere, or sklearn sorts the classes alphabetically


def time_split(frame: pd.DataFrame, test_fraction: float = 0.2) -> tuple[pd.DataFrame, pd.DataFrame, pd.Timestamp]:
    """Earlier reports train, the latest `test_fraction` test; returns the cutoff time too."""
    cutoff = frame["time"].quantile(1 - test_fraction)
    return frame[frame["time"] < cutoff], frame[frame["time"] >= cutoff], cutoff


def make_model():
    return make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True),
        # balanced: Severe is ~1% of reports and macro-F1 weighs it like the rest
        LogisticRegression(max_iter=2000, class_weight="balanced"),
    )


def evaluate(y_true, y_pred) -> dict:
    precision, recall, f1, support = precision_recall_fscore_support(y_true, y_pred, labels=LABELS, zero_division=0)
    return {
        "macro_f1": f1_score(y_true, y_pred, labels=LABELS, average="macro", zero_division=0),
        "accuracy": accuracy_score(y_true, y_pred),
        "per_class": [
            {"label": label, "precision": p, "recall": r, "f1": f, "support": int(n)}
            for label, p, r, f, n in zip(LABELS, precision, recall, f1, support)
        ],
        "confusion": {"labels": LABELS, "matrix": confusion_matrix(y_true, y_pred, labels=LABELS).tolist()},
    }


def run(data_dir: Path, test_fraction: float = 0.2) -> dict:
    frame = labeled(load_reports(data_dir))
    if frame.empty:
        raise SystemExit(f"no labeled reports in {data_dir}; run chopcast.iem.download first")
    leaks = frame["text"].str.contains(SEVERITY_WORD_RE).sum()
    if leaks:  # structural guarantee, checked on the real data every run
        raise SystemExit(f"{leaks} model texts still contain a severity word")
    train, test, cutoff = time_split(frame, test_fraction)
    model = make_model().fit(train["text"], train["severity"])
    floor = DummyClassifier(strategy="most_frequent").fit(train["text"], train["severity"])
    result = evaluate(test["severity"], model.predict(test["text"]))
    result["majority_class_macro_f1"] = evaluate(test["severity"], floor.predict(test["text"]))["macro_f1"]
    result["split"] = {
        "train": int(len(train)), "test": int(len(test)), "cutoff_utc": cutoff.isoformat(),
        "train_from": frame["time"].min().isoformat(), "test_to": frame["time"].max().isoformat(),
    }
    return result


def confusion_table(result: dict) -> str:
    """Markdown table: rows are what the pilot reported, columns what the model said."""
    head = "| actual \\ predicted | " + " | ".join(LABELS) + " |\n|---|" + "---:|" * len(LABELS)
    rows = [f"| {label} | " + " | ".join(f"{n:,}" for n in row) + " |"
            for label, row in zip(LABELS, result["confusion"]["matrix"])]
    return "\n".join([head, *rows])


def report(result: dict) -> str:
    split = result["split"]
    lines = [
        "# IEM baseline: TF-IDF + logistic regression",
        "",
        f"Train {split['train']:,} reports ({split['train_from'][:10]} to {split['cutoff_utc'][:10]}), "
        f"test {split['test']:,} reports ({split['cutoff_utc'][:10]} to {split['test_to'][:10]}).",
        "",
        f"- **Macro-F1: {result['macro_f1']:.3f}** (always guessing the most common class: "
        f"{result['majority_class_macro_f1']:.3f})",
        f"- Accuracy: {result['accuracy']:.3f}",
        "",
        "| Class | Precision | Recall | F1 | Test reports |",
        "|---|---:|---:|---:|---:|",
        *[f"| {c['label']} | {c['precision']:.3f} | {c['recall']:.3f} | {c['f1']:.3f} | {c['support']:,} |"
          for c in result["per_class"]],
        "",
        "Confusion matrix (rows: pilot's label, columns: model):",
        "",
        confusion_table(result),
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data/raw/iem"), help="folder of downloaded CSVs")
    parser.add_argument("--out", type=Path, default=Path("runs/iem-baseline"), help="where to write results")
    parser.add_argument("--test-fraction", type=float, default=0.2, help="share of the latest reports to test on")
    args = parser.parse_args(argv)
    # The shared label mapper logs every unrecognised wording; only errors matter here.
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.ERROR))
    result = run(args.data, args.test_fraction)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    text = report(result)
    (args.out / "report.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"wrote {args.out / 'metrics.json'} and {args.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
