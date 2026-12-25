"""Turn IEM archive CSVs into one clean, labeled row per pilot report.

Reuses the project's PIREP parser, label rules and leakage-safe cleaner:

- fields (location, aircraft type, turbulence, remarks) come from `parse_pirep`;
- time, latitude, longitude and altitude come from the archive's own columns
  (`VALID` carries the date; the report's /TM field has only HHMM);
- severity comes from `configs/labeling.yaml` and is kept as an ordered class;
- the model text has the turbulence field, the UA/UUA report type and every
  severity word removed, so the label cannot leak into the input.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pandas as pd

from chopcast.config import CleanerConfig
from chopcast.labeling.mapper import map_to_severity
from chopcast.labeling.rules import LabelingRules, load_rules
from chopcast.parser.pirep import parse_pirep
from chopcast.processing.cleaner import clean_text

# Ordered classes: the position is the severity rank (0 = no turbulence).
SEVERITY_ORDER = ("None", "Light", "Moderate", "Severe")

# Intensity words pilots use, removed from the model text wherever they appear
# (remarks often repeat the turbulence, e.g. "RM MOD CHOP DURD").
SEVERITY_WORDS = (
    "NEG", "NIL", "NONE", "SMOOTH", "SMTH", "SM",
    "LGT", "LIGHT", "LITE", "LIT", "LT", "LGHT", "LHT",
    "MOD", "MDT", "MODERATE",
    "SEV", "SVR", "SEVR", "SEVERE", "EXTM", "EXTRM", "EXTREME",
)
SEVERITY_WORD_RE = re.compile(r"(?<![a-z])(?:" + "|".join(w.lower() for w in SEVERITY_WORDS) + r")(?![a-z])")

RULES_PATH = Path("configs/labeling.yaml")
COLUMNS = (
    "time", "lat", "lon", "altitude_ft", "aircraft", "location",
    "turbulence", "remarks", "severity", "severity_rank", "text",
)


def severity_of(turbulence: str | None, rules: LabelingRules) -> str | None:
    """The ordered class for a raw turbulence value, or None when it can't be labeled.

    Unlabeled: no turbulence field, icing written in it ("LT RIME"), or wording
    that matches no rule. The shared mapper calls unknown wording "None"
    (no turbulence), which would be a wrong label here, so check for that.
    """
    if not turbulence or not turbulence.strip():
        return None
    level = map_to_severity(turbulence, rules)
    if level == "None" and not any(p.search(turbulence.upper()) for _, p in rules.none_patterns):
        return None  # matched nothing: unknown, not "no turbulence"
    return level


def model_text(report: str) -> str:
    """Report text with the label removed: no turbulence field, report type or severity words."""
    text = clean_text(report, CleanerConfig())  # strips the turbulence field and UA/UUA, lowercases
    text = SEVERITY_WORD_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _number(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_row(row: dict[str, str], rules: LabelingRules) -> dict | None:
    """One archive row -> one record, or None when the report text has no PIREP fields."""
    report = (row.get("REPORT") or "").strip()
    try:
        fields = parse_pirep(report)
    except ValueError:
        return None
    severity = severity_of(fields.turbulence, rules)
    return {
        "time": row["VALID"],
        "lat": _number(row.get("LAT")),
        "lon": _number(row.get("LON")),
        "altitude_ft": _number(row.get("FL")),
        "aircraft": fields.aircraft_type or row.get("AIRCRAFT") or None,
        "location": fields.location,
        "turbulence": fields.turbulence,
        "remarks": fields.remarks,
        "severity": severity,
        "severity_rank": SEVERITY_ORDER.index(severity) if severity else None,
        "text": model_text(report),
    }


def read_csv(path: Path) -> list[dict[str, str]]:
    # The archive never quotes its fields but keeps pilots' quote marks
    # (/RM "SMOOTH RIDE"), so a quote is ordinary text here.
    with path.open(newline="", encoding="utf-8", errors="replace") as fh:
        return list(csv.DictReader(fh, quoting=csv.QUOTE_NONE))


def load_reports(folder: Path, rules_path: Path = RULES_PATH) -> pd.DataFrame:
    """Every report in folder's pireps_*.csv files: parsed, deduplicated, time-sorted."""
    rules = load_rules(rules_path)
    records = []
    for path in sorted(folder.glob("pireps_*.csv")):
        for row in read_csv(path):
            record = parse_row(row, rules)
            if record:
                records.append(record)
    frame = pd.DataFrame.from_records(records, columns=COLUMNS)
    if frame.empty:
        return frame
    frame["time"] = pd.to_datetime(frame["time"], format="%Y%m%d%H%M", utc=True)
    # The archive carries some reports twice, from two bulletins with slightly
    # different text; the same minute, aircraft, place and altitude is one report.
    key = frame[["time", "aircraft", "altitude_ft"]].assign(
        lat=frame["lat"].round(2), lon=frame["lon"].round(2)
    )
    frame = frame[~key.duplicated()]
    return frame.sort_values("time", kind="stable").reset_index(drop=True)


def labeled(frame: pd.DataFrame) -> pd.DataFrame:
    """Only the reports with a usable severity label."""
    return frame[frame["severity"].notna()].reset_index(drop=True)
