"""`chopcast dashboard` helpers: refreshing from the collector, the windowed copy, the env."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from chopcast.dashboard_launch import (
    LaunchError,
    dashboard_env,
    describe,
    enter_repo_root,
    snapshot,
    window_is_current,
    windowed_copy,
)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Six days of hourly-ish reports, plus a view like the real database has."""
    path = tmp_path / "pireps.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")  # like the live collector database
    conn.execute("CREATE TABLE reports (hash TEXT PRIMARY KEY, obs_time TEXT, report_type TEXT)")
    conn.execute("CREATE VIEW pireps AS SELECT * FROM reports WHERE report_type LIKE '%PIREP%'")
    rows = [
        (f"h{day}{kind}", f"2026-11-{20 + day:02d}T12:00:00.000Z", kind)
        for day in range(6)  # Nov 20 .. Nov 25
        for kind in ("PIREP", "AIREP")
    ]
    conn.executemany("INSERT INTO reports VALUES (?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return path


def _hashes(db: Path) -> set[str]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return {r[0] for r in conn.execute("SELECT hash FROM reports")}
    finally:
        conn.close()


def test_window_keeps_newest_days_from_the_newest_report_not_today(source: Path, tmp_path: Path) -> None:
    copy = tmp_path / "recent.db"
    windowed_copy(source, copy, days=2)
    # Newest report is Nov 25 12:00, so Nov 23 12:00 and later stay (a snapshot from "last week" still works).
    assert _hashes(copy) == {"h3PIREP", "h3AIREP", "h4PIREP", "h4AIREP", "h5PIREP", "h5AIREP"}
    assert len(_hashes(source)) == 12  # the source is untouched


def test_window_copy_keeps_views_and_records_its_window(source: Path, tmp_path: Path) -> None:
    copy = tmp_path / "recent.db"
    windowed_copy(source, copy, days=1)
    conn = sqlite3.connect(copy)
    assert conn.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 2  # the view still works
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    conn.close()
    assert not (tmp_path / "recent.db.tmp").exists()


def test_replacing_a_copy_removes_stale_wal_files(source: Path, tmp_path: Path) -> None:
    copy = tmp_path / "recent.db"
    (tmp_path / "recent.db-wal").write_bytes(b"stale")
    (tmp_path / "recent.db-shm").write_bytes(b"stale")
    windowed_copy(source, copy, days=2)
    assert not (tmp_path / "recent.db-wal").exists() and not (tmp_path / "recent.db-shm").exists()


def test_window_is_current_tracks_staleness_and_window_size(source: Path, tmp_path: Path) -> None:
    copy = tmp_path / "recent.db"
    assert not window_is_current(source, copy, 3)  # nothing built yet
    windowed_copy(source, copy, 3)
    assert window_is_current(source, copy, 3)
    assert not window_is_current(source, copy, 5)  # different window
    os.utime(source, (copy.stat().st_mtime + 10,) * 2)  # source refreshed after the copy
    assert not window_is_current(source, copy, 3)


def test_snapshot_copies_then_describe_reports_it(source: Path, tmp_path: Path) -> None:
    dest = tmp_path / "data" / "raw" / "pireps.db"
    snapshot(source, dest)
    assert describe(dest) == (12, "2026-11-25T12:00:00.000Z")


def test_snapshot_of_a_missing_file_fails_and_leaves_the_destination_alone(tmp_path: Path) -> None:
    dest = tmp_path / "pireps.db"
    dest.write_text("previous good copy")
    with pytest.raises(LaunchError, match="No database"):
        snapshot(tmp_path / "nope.db", dest)
    assert dest.read_text() == "previous good copy"


def test_env_points_the_dashboard_at_the_copy_and_clears_the_window_for_full(tmp_path: Path) -> None:
    env = dashboard_env(tmp_path, tmp_path / "recent.db", tmp_path / "registry.db", days=3)
    assert env["CHOPCAST_DASHBOARD_RAW_DB"] == str(tmp_path / "recent.db")
    assert env["CHOPCAST_DASHBOARD_WINDOW_DAYS"] == "3"
    assert dashboard_env(tmp_path, tmp_path / "p.db", tmp_path / "r.db", days=0)["CHOPCAST_DASHBOARD_WINDOW_DAYS"] == ""


def test_command_runs_from_the_repo_even_when_started_elsewhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # e.g. a preview tool or a terminal opened in another folder
    root = enter_repo_root()
    assert (root / "configs" / "default.yaml").is_file()
