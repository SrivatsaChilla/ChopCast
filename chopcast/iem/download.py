"""Download archived PIREPs from the Iowa Environmental Mesonet (IEM).

One request per UTC day, saved as `pireps_YYYY-MM-DD.csv`. Days already on
disk are skipped, so an interrupted run picks up where it stopped.

    python -m chopcast.iem.download --start 2024-07-01 --end 2025-01-01

Archive docs: https://mesonet.agron.iastate.edu/request/gis/pireps.php
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests  # uses certifi's CA bundle; this Mac's python.org build has none of its own

URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/gis/pireps.py"
HEADER = "VALID,URGENT,AIRCRAFT,REPORT,ICING,TURBULENCE,ATRCC,PRODUCT_ID,FL,LAT,LON"
USER_AGENT = "chopcast-research/0.1"
PAUSE_SECONDS = 1.0  # be polite to a free public archive
TIMEOUT_SECONDS = 60
RETRIES = 5
RETRY_STATUSES = {429, 500, 502, 503, 504}  # the archive answers 503 when it is busy


def day_url(day: date) -> str:
    """Archive URL for one UTC day, [day 00:00Z, next day 00:00Z)."""
    end = day + timedelta(days=1)
    return f"{URL}?sts={day:%Y-%m-%d}T00:00Z&ets={end:%Y-%m-%d}T00:00Z&fmt=csv"


def fetch(url: str) -> bytes:
    """GET with a timeout; waits and retries on busy (429/5xx) or network errors."""
    for attempt in range(1, RETRIES + 1):
        try:
            response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_SECONDS)
            if response.status_code not in RETRY_STATUSES:
                response.raise_for_status()
                return response.content
            problem = f"HTTP {response.status_code}"
        except (requests.ConnectionError, requests.Timeout) as exc:
            problem = str(exc)
        if attempt == RETRIES:
            raise RuntimeError(f"giving up on {url} after {RETRIES} tries: {problem}")
        print(f"  {problem}; retry {attempt}/{RETRIES - 1}", file=sys.stderr)
        time.sleep(PAUSE_SECONDS * 5 * attempt)
    raise AssertionError("unreachable")


def download(start: date, end: date, out_dir: Path, *, pause: float = PAUSE_SECONDS) -> list[Path]:
    """Save each day in [start, end) to out_dir; returns the files written this run."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    day = start
    while day < end:
        path = out_dir / f"pireps_{day:%Y-%m-%d}.csv"
        if path.is_file() and path.stat().st_size > 0:
            day += timedelta(days=1)
            continue
        body = fetch(day_url(day))
        if not body.decode("utf-8", errors="replace").startswith(HEADER):
            raise ValueError(f"{day}: unexpected response, starts {body[:80]!r}")
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(path)  # never leave a half-written day behind
        written.append(path)
        print(f"{day}: {body.count(b'\n') - 1:,} reports")
        day += timedelta(days=1)
        time.sleep(pause)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="first UTC day, YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="day after the last, YYYY-MM-DD")
    parser.add_argument("--out", type=Path, default=Path("data/raw/iem"), help="output folder")
    args = parser.parse_args(argv)
    if args.end <= args.start:
        parser.error("--end must be after --start")
    written = download(args.start, args.end, args.out)
    print(f"done: {len(written)} new day(s) in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
