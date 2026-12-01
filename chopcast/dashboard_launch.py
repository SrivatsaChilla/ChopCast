"""Everything `chopcast dashboard` needs: refresh the data, build a fast copy, start the server.

The raw database grows by ~30,000 reports a day and queries on the full file take tens of
seconds, so the dashboard is pointed at a copy of just the newest days. The window is cut from
the newest report in the data, not from today's date, so an old snapshot is never empty.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from typing import Callable

DEFAULT_DAYS = 3


class LaunchError(Exception):
    """A problem the user can fix; the message says how."""


def enter_repo_root() -> Path:
    """Run from the checkout this code lives in, so the command works from any directory.

    Settings still resolve `configs/` and `data/` relative to the working directory (ISS-037);
    this is the narrow fix for the commands that need to be run from anywhere.
    """
    root = Path(__file__).resolve().parents[1]
    if (root / "configs" / "default.yaml").is_file():
        os.chdir(root)
    return Path.cwd()


def _backup(source: Path, dest: Path) -> None:
    """Consistent read-only copy via SQLite's backup API (safe while a collector is writing)."""
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _replace_atomically(build: Callable[[Path], None], dest: Path) -> None:
    """Run `build(tmp_path)` then move the result over `dest`; a failure leaves `dest` alone."""
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.unlink(missing_ok=True)
    try:
        build(tmp)
        # A stale -wal next to a replaced file can be replayed onto it, so drop the sidecars.
        for suffix in ("-wal", "-shm"):
            Path(str(dest) + suffix).unlink(missing_ok=True)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def _quick_check(path: Path) -> None:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        result = conn.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        conn.close()
    if result != "ok":
        raise LaunchError(f"{path} failed the SQLite integrity check: {result}")


def snapshot(source: Path, dest: Path) -> None:
    """Copy a live collector database to `dest`, checking the copy before it replaces anything."""
    if not source.is_file():
        raise LaunchError(f"No database at {source}.")
    dest.parent.mkdir(parents=True, exist_ok=True)

    def build(tmp: Path) -> None:
        _backup(source, tmp)
        _quick_check(tmp)

    _replace_atomically(build, dest)


def windowed_copy(source: Path, dest: Path, days: int) -> None:
    """Copy `source` to `dest` keeping reports from the newest `days` days (views are kept)."""

    def build(tmp: Path) -> None:
        _backup(source, tmp)
        conn = sqlite3.connect(tmp, isolation_level=None)
        try:
            # The temp file is disposable (a failure discards it), so skip logging and syncing.
            conn.execute("PRAGMA synchronous=OFF")
            conn.execute("PRAGMA journal_mode=OFF")
            conn.execute(
                "DELETE FROM reports WHERE obs_time < "
                "(SELECT strftime('%Y-%m-%dT%H:%M:%S', MAX(obs_time), ?) FROM reports)",
                (f"-{days} days",),
            )
            conn.execute("VACUUM")
            conn.execute(f"PRAGMA user_version = {int(days)}")  # remembers the window it holds
        finally:
            conn.close()

    _replace_atomically(build, dest)


def window_is_current(source: Path, copy: Path, days: int) -> bool:
    """True when `copy` was built from the current `source` with the same window."""
    if not copy.is_file() or copy.stat().st_mtime < source.stat().st_mtime:
        return False
    conn = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0] == days
    finally:
        conn.close()


def describe(db: Path) -> tuple[int, str | None]:
    """(number of reports, newest observation time) for a one-line status message."""
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return conn.execute("SELECT COUNT(*), MAX(obs_time) FROM reports").fetchone()
    finally:
        conn.close()


def dashboard_env(root: Path, raw_db: Path, registry_db: Path, days: int) -> dict[str, str]:
    """Environment for the dashboard process (existing variables are kept)."""
    env = dict(os.environ)
    env["CHOPCAST_DASHBOARD_ROOT"] = str(root)
    env["CHOPCAST_DASHBOARD_RAW_DB"] = str(raw_db)
    env["CHOPCAST_DASHBOARD_REGISTRY_DB"] = str(registry_db)
    env["CHOPCAST_DASHBOARD_WINDOW_DAYS"] = str(days) if days else ""
    return env


def exec_server(root: Path, env: dict[str, str], host: str, port: int) -> None:
    """Replace this process with Django's server, so Ctrl+C and a stop button both end it."""
    manage = root / "dashboard" / "manage.py"
    if not manage.is_file():
        raise LaunchError(f"Dashboard code not found at {manage.parent}.")
    try:
        import django  # noqa: F401
    except ImportError as exc:
        raise LaunchError("Django is not installed. Run: pip install -e dashboard") from exc
    os.chdir(manage.parent)
    os.execve(
        sys.executable,
        [sys.executable, "manage.py", "runserver", f"{host}:{port}", "--insecure", "--noreload"],
        env,
    )
