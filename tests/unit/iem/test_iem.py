"""The IEM stage: parsing archive rows, labels, leak-free text, the time split, the downloader."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from chopcast.iem import baseline, download
from chopcast.iem.dataset import (
    SEVERITY_ORDER,
    SEVERITY_WORD_RE,
    labeled,
    load_reports,
    model_text,
    parse_row,
    severity_of,
)
from chopcast.labeling.rules import load_rules

HEADER = download.HEADER


@pytest.fixture(scope="module")
def rules():
    return load_rules(Path("configs/labeling.yaml"))


def _row(report, valid="202501150000", aircraft="B738", fl="35000", lat="37.2", lon="-87.1"):
    return {"VALID": valid, "URGENT": "F", "AIRCRAFT": aircraft, "REPORT": report, "ICING": "None",
            "TURBULENCE": "None", "ATRCC": "ZME", "PRODUCT_ID": "x", "FL": fl, "LAT": lat, "LON": lon}


# --- parser: the archive's two report layouts ---------------------------------
def test_parses_compact_report(rules):
    r = parse_row(_row("EVV UA /OV OWB180030/TM 0000/FL350/TP B738/TB OCNL LGT/RM ZME"), rules)
    assert r["location"] == "OWB180030"
    assert r["aircraft"] == "B738"
    assert r["turbulence"] == "OCNL LGT"
    assert r["remarks"] == "ZME"
    assert r["altitude_ft"] == 35000.0
    assert (r["lat"], r["lon"]) == (37.2, -87.1)
    assert r["time"] == "202501150000"  # the date comes from VALID, not /TM


def test_parses_spaced_report_with_remarks(rules):
    r = parse_row(_row("JNU UA /OV JNU /TM 0000 /FL030 /TP PC12 /SK BKN030 /TB OCNL LGT /RM DURD RWY 08",
                       aircraft="PC12", fl="3000"), rules)
    assert (r["location"], r["aircraft"], r["turbulence"]) == ("JNU", "PC12", "OCNL LGT")
    assert r["remarks"] == "DURD RWY 08"
    assert r["severity"] == "Light"


def test_report_without_turbulence_has_no_label(rules):
    r = parse_row(_row("PDX UA /OV KPDX280002/TM 0000/FL008/TP B38M/SK SCT-BKN008"), rules)
    assert r["turbulence"] is None and r["severity"] is None


def test_aircraft_falls_back_to_the_archive_column(rules):
    r = parse_row(_row("XYZ UA /OV XYZ/TM 0000/FL100/TB LGT", aircraft="C172"), rules)
    assert r["aircraft"] == "C172"


def test_text_without_any_pirep_field_is_skipped(rules):
    assert parse_row(_row("garbage with no fields"), rules) is None


# --- severity: ordered classes ------------------------------------------------
@pytest.mark.parametrize(("raw", "want"), [
    ("NEG", "None"), ("SMOOTH", "None"),
    ("OCNL LGT", "Light"), ("LGT CHOP", "Light"), ("CHOP", "Light"),
    ("MOD", "Moderate"), ("LGT-MOD", "Moderate"),  # a range takes the higher class
    ("MOD-SEV", "Severe"), ("SEV", "Severe"), ("EXTREME", "Severe"),
])
def test_severity_classes(rules, raw, want):
    assert severity_of(raw, rules) == want


@pytest.mark.parametrize("raw", [None, "", "LT RIME", "XYZZY"])
def test_unlabelable_values_get_no_class(rules, raw):
    # icing written in the turbulence field, or wording no rule knows, is dropped
    # rather than called "no turbulence"
    assert severity_of(raw, rules) is None


def test_classes_are_ordered():
    assert SEVERITY_ORDER == ("None", "Light", "Moderate", "Severe")


# --- leakage ------------------------------------------------------------------
def test_model_text_has_no_label_left():
    text = model_text("DEN UUA /OV DEN/TM 1332/FL120/TP B737/TB SEV/IC LGT RIME/RM MOD CHOP DURD")
    assert "/tb" not in text and "uua" not in text.split()
    assert not SEVERITY_WORD_RE.search(text)
    assert "b737" in text and "durd" in text  # the rest of the report stays


# --- loading the archive files -------------------------------------------------
def _write_day(folder: Path, day: str, rows: list[dict]) -> None:
    lines = [HEADER] + [",".join(r[c] for c in HEADER.split(",")) for r in rows]
    (folder / f"pireps_{day}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_load_dedupes_reports_sent_in_two_bulletins_and_sorts_by_time(tmp_path):
    first = _row("JNU UA /OV JNU /TM 0000 /FL030 /TP PC12 /TB OCNL LGT /RM DURD (AKFSS)", "202501150005", "PC12", "3000")
    twin = {**first, "REPORT": first["REPORT"].replace("(AKFSS)", "(AKFSS"), "PRODUCT_ID": "y"}
    earlier = _row("EVV UA /OV OWB/TM 0000/FL350/TP B738/TB NEG", "202501150000")
    _write_day(tmp_path, "2025-01-15", [first, twin, earlier])
    frame = load_reports(tmp_path)
    assert len(frame) == 2
    assert list(frame["severity"]) == ["None", "Light"]  # sorted by time
    assert frame["time"].dt.tz is not None


# --- the baseline ---------------------------------------------------------------
def test_time_split_never_tests_on_the_past():
    frame = pd.DataFrame({"time": pd.date_range("2024-07-01", periods=10, freq="D", tz="UTC")})
    train, test, cutoff = baseline.time_split(frame, 0.2)
    assert train["time"].max() < cutoff <= test["time"].min()
    assert len(train) + len(test) == 10


def test_confusion_matrix_uses_severity_order():
    result = baseline.evaluate(["Severe", "None"], ["Severe", "Light"])
    assert result["confusion"]["labels"] == ["None", "Light", "Moderate", "Severe"]
    assert result["confusion"]["matrix"][0] == [0, 1, 0, 0]  # actual None, predicted Light


def test_baseline_runs_end_to_end_on_a_small_archive(tmp_path):
    words = {"None": "NEG", "Light": "LGT", "Moderate": "MOD", "Severe": "SEV"}
    rows = []
    for i in range(80):
        level = SEVERITY_ORDER[i % 4]
        hour = f"{i // 4:02d}"
        rows.append(_row(f"ABC UA /OV ABC/TM {hour}00/FL{100 + i}/TP T{level[:3]}/TB {words[level]}",
                         f"20250115{hour}00", f"T{level[:3]}", str((100 + i) * 100), str(30 + i), "-90"))
    _write_day(tmp_path, "2025-01-15", rows)
    result = baseline.run(tmp_path, 0.25)
    assert 0 <= result["macro_f1"] <= 1
    assert result["split"]["train"] + result["split"]["test"] == len(labeled(load_reports(tmp_path)))
    assert "| actual" in baseline.report(result)


# --- the downloader -------------------------------------------------------------
def test_day_url_covers_one_utc_day():
    url = download.day_url(date(2024, 12, 31))
    assert "sts=2024-12-31T00:00Z" in url and "ets=2025-01-01T00:00Z" in url and "fmt=csv" in url


def test_download_skips_days_on_disk_and_rejects_non_csv(tmp_path, monkeypatch):
    (tmp_path / "pireps_2024-07-01.csv").write_text(HEADER + "\n")
    calls = []
    monkeypatch.setattr(download, "fetch", lambda url: calls.append(url) or (HEADER + "\n").encode())
    written = download.download(date(2024, 7, 1), date(2024, 7, 3), tmp_path, pause=0)
    assert [p.name for p in written] == ["pireps_2024-07-02.csv"] and len(calls) == 1

    monkeypatch.setattr(download, "fetch", lambda url: b"<html>busy</html>")
    with pytest.raises(ValueError, match="unexpected response"):
        download.download(date(2024, 7, 3), date(2024, 7, 4), tmp_path, pause=0)
    assert not (tmp_path / "pireps_2024-07-03.csv").exists()


def test_quote_marks_in_remarks_do_not_break_reading(tmp_path):
    # the archive writes them literally: /RM "SMOOTH" FAP ... an opening quote
    # used to swallow the rest of the file into one field
    rows = [_row('DEN UA /OV DEN/TM 0339/FL070/TP B737/TB NEG/RM "SMOOTH FAP RY16R', "202407010339"),
            _row("EVV UA /OV OWB/TM 0400/FL350/TP B738/TB MOD", "202407010400")]
    _write_day(tmp_path, "2024-07-01", rows)
    frame = load_reports(tmp_path)
    assert list(frame["severity"]) == ["None", "Moderate"]
    assert frame["remarks"].iloc[0] == '"SMOOTH FAP RY16R'
