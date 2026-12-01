"""Plain-language view of one report, shared by the report page and its downloads."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from adapters.types import ReportDetail, ReportRow

TITLES = {
    "None": "No turbulence",
    "Light": "Light turbulence",
    "Moderate": "Moderate turbulence",
    "Severe": "Severe turbulence",
    "Unlabelled": "Turbulence not reported",
}

# Pilot shorthand spelled out. Keep in step with WORDS in static/js/map.js (map popups).
WORDS = {
    "NEG": "none", "SMTH": "smooth", "SMOOTH": "smooth", "LGT": "light", "LT": "light",
    "MOD": "moderate", "MDT": "moderate", "SEV": "severe", "EXTM": "extreme", "EXTRM": "extreme",
    "CONS": "constant", "CONT": "continuous", "OCNL": "occasional", "INTMT": "intermittent",
    "CHOP": "chop", "TURB": "turbulence", "CAT": "clear-air turbulence",
}

_TB_FIELD = re.compile(r"/TB\s*([^/]*)", re.IGNORECASE)
_TOKENS = re.compile(r"(\s+|-)")


def pilot_said(raw_text: str | None) -> str | None:
    match = _TB_FIELD.search(raw_text or "")
    if not match or not match.group(1).strip():
        return None
    words = _TOKENS.split(match.group(1).strip())
    text = "".join(WORDS.get(w.upper(), w.lower()) for w in words)
    return text[:1].upper() + text[1:]


def when(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        moment = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso
    return f"{moment:%b} {moment.day}, {moment:%Y} · {moment:%H:%M} UTC"


def where(lat: float | None, lon: float | None) -> str | None:
    if lat is None or lon is None:
        return None
    return f"{abs(lat):.2f}° {'N' if lat >= 0 else 'S'}, {abs(lon):.2f}° {'E' if lon >= 0 else 'W'}"


def report_kind(report_type: str | None) -> str | None:
    kind = (report_type or "").upper()
    if "URGENT" in kind:
        return "Urgent pilot report"
    if "PIREP" in kind:
        return "Pilot report"
    if kind == "AIREP":
        return "Airline position report"
    return report_type


def severity(row: ReportRow, rules: Any) -> str:
    raw = row.turbulence or row.turbulence_2  # the page's stored-label rule
    if not raw or rules is None:
        return "Unlabelled"
    try:
        return rules.map(raw)[0]
    except Exception:
        return "Unlabelled"


def with_severity(rows: Any, rules: Any) -> list[dict[str, Any]]:
    """Pair each row with its severity, for the shared reports table."""
    return [{"row": row, "severity": severity(row, rules)} for row in rows or ()]


def summarize(row: ReportRow, rules: Any) -> dict[str, Any]:
    level = severity(row, rules)
    altitude = f"{row.altitude:,.0f} ft" if row.altitude is not None else None
    facts = [
        ("When", when(row.obs_time)),
        ("Altitude", altitude),
        ("Aircraft", row.aircraft),
        ("Location", where(row.lat, row.lon)),
        ("Report type", report_kind(row.report_type)),
        ("Pilot said", pilot_said(row.raw_text)),
    ]
    title = TITLES.get(level, level)
    return {
        "severity": level,
        "title": title,
        "facts": [(label, value) for label, value in facts if value],
        "share_text": " · ".join(v for v in (title, row.aircraft, altitude, when(row.obs_time)) if v),
    }


def export_record(detail: ReportDetail, rules: Any) -> dict[str, Any]:
    """One report as a flat record for CSV; JSON adds the parsed raw_json."""
    row = detail.row
    return {
        "hash": row.hash,
        "severity": severity(row, rules),
        "observed_utc": row.obs_time,
        "report_type": row.report_type,
        "aircraft": row.aircraft,
        "altitude_ft": int(row.altitude) if row.altitude is not None else None,
        "latitude": row.lat,
        "longitude": row.lon,
        "pilot_said": pilot_said(row.raw_text),
        "turbulence": row.turbulence,
        "turbulence_2": row.turbulence_2,
        "raw_text": row.raw_text,
        "fetched_utc": row.fetched_at,
    }


def raw_json_value(detail: ReportDetail) -> Any:
    if not detail.raw_json or detail.raw_json_error:
        return detail.raw_json
    return json.loads(detail.raw_json)
