# IEM data and baseline stage

Historical pilot reports (PIREPs) from the
[Iowa Environmental Mesonet archive](https://mesonet.agron.iastate.edu/request/gis/pireps.php),
turned into labeled turbulence reports and scored with a TF-IDF + logistic regression baseline.
Unlike the live AWC collector (a 90-minute window), the archive goes back years.

## Run it

From the repo root, with the virtual environment active:

```bash
python -m chopcast.iem.download --start 2024-07-01 --end 2025-01-01   # one file per UTC day, resumable
python -m chopcast.iem.baseline                                        # trains, tests, prints results
pytest tests/unit/iem
```

Downloads go to `data/raw/iem/pireps_YYYY-MM-DD.csv` (about 0.4 MB a day). Results go to
`runs/iem-baseline/metrics.json` and `report.md`. Both folders are gitignored. Re-running the
downloader skips days already on disk.

## What each step does

| Step | File | What it does |
|---|---|---|
| Download | `download.py` | One request per day, a 1 s pause between requests, retries when the archive is busy (HTTP 503) |
| Parse | `dataset.py` | Time, latitude, longitude and altitude from the archive's columns; location, aircraft type, turbulence and remarks from the report text with the project parser (`chopcast/parser/pirep.py`). The archive sends some reports twice from two bulletins, so rows with the same minute, aircraft, place and altitude are kept once |
| Labels | `dataset.py` | The turbulence wording maps to ordered classes **None < Light < Moderate < Severe** with the project rules (`configs/labeling.yaml`). A range takes the higher class (`LGT-MOD` is Moderate). Reports with no turbulence field, icing written in it (`LT RIME`) or wording no rule knows are left out, not called "None" |
| Baseline | `baseline.py` | Sorts by time; the latest 20% is the test set, so the model never sees the future. TF-IDF (words and word pairs) + logistic regression with balanced class weights. Macro-F1, per-class scores and a confusion matrix, next to a guess-the-most-common-class floor |

## Keeping the label out of the input

The model sees the report text with the turbulence field, the `UA`/`UUA` report type (urgent
reports are mostly Severe) and every severity word (NEG, LGT, MOD, SEV, …) removed, including
where pilots repeat them in remarks. Every run checks the real data for leftover severity words and
stops if it finds one. The archive's `URGENT` and `TURBULENCE` columns are never used as features.

## Results (July–December 2024)

516,662 archive rows → 494,454 after parsing and removing duplicates → 269,621 with a usable label
(None 88,344 · Light 90,895 · Moderate 87,619 · Severe 2,763). Train: July 1 – December 5;
test: December 5 – 31 (53,925 reports). Training takes about 35 seconds.

| | Macro-F1 | Accuracy |
|---|---:|---:|
| TF-IDF + logistic regression | **0.443** | 0.531 |
| Always guess the most common class | 0.119 | — |

| Class | Precision | Recall | F1 |
|---|---:|---:|---:|
| None | 0.578 | 0.548 | 0.563 |
| Light | 0.441 | 0.396 | 0.417 |
| Moderate | 0.601 | 0.636 | 0.618 |
| Severe | 0.117 | 0.324 | 0.172 |

Severe is the hard class: 32% of severe reports are caught, and most of the rest are called
Moderate. Re-run `python -m chopcast.iem.baseline` for the full confusion matrix.

## Known gaps

- About 0.1% of turbulence fields use wording no rule knows yet (`CONS CHOP`, `OCNL CHOP`, `SM`
  for smooth); they are left out of training rather than guessed. A plain "chop means Light" rule
  would also catch `NEG CHOP`, so these need a careful rule change.
- A remark glued to its tag (`/RMDURD`) stays inside the turbulence text. The label is still right,
  but that remark is not extracted.
- The model leans on rare time-and-altitude pairs (`/TM 2226/FL360`) for Severe: noise from having
  few severe reports, not a leak (those are unrelated reports). Dropping the time from the text or
  raising `min_df` are the first things to try.
