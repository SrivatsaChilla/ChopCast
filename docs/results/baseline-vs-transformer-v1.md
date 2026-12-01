# Baseline v1 vs transformer v1 — 2026-11-24

> **Caveat (2026-11-30): the Severe scores below are inflated.** The model input still contained
> the report type from the header, and AWC marks urgent reports `UUA`: 454 of 539 Severe
> training reports carried it. Cleaner v2 now strips `UA`/`UUA`. Labeling rules v3 relabel 116
> reports (`LT`, `SVR`, `EXTREME` and similar spellings had fallen back to None) and drop 110 whose
> `/TB` field only describes icing (`LT RIME`). Retrain both models before quoting these numbers.

Both trained with `chopcast train run --version v1 --kind {baseline,transformer}` on the same
data and the same held-out reports (the trainer checks the two splits match).

- Data: copy of the live collector DB, Aug 28 – Nov 22 2026; 59,733 labeled pilot reports
- Split: stratified 80/20, seed 42; test set 11,947 reports (Severe: 79)
- Baseline: TF-IDF + logistic regression. Transformer: DistilBERT, 3 epochs, batch 16, max length 128,
  trained on an Apple M2 GPU (MPS) in 47 minutes; no class weighting.

| Metric | Baseline v1 | Transformer v1 | Change |
|---|---|---|---|
| **Macro-F1** (headline) | **0.585** | **0.580** | −0.005 |
| Accuracy | 0.554 | 0.537 | −0.017 |
| F1 · None | 0.598 | 0.514 | −0.084 |
| F1 · Light | 0.469 | 0.534 | +0.065 |
| F1 · Moderate | 0.597 | 0.557 | −0.039 |
| F1 · Severe | 0.677 | 0.715 | +0.039 |

On the test reports the two models agree 66.6% of the time. Only the baseline is right on 1,732;
only the transformer on 1,529 (McNemar p = 0.0004): the baseline is slightly but really more
accurate overall. Both are wrong on 31.8%.

## What this says

- The transformer does not beat the baseline overall; it trades classes (better on Light and Severe,
  worse on None and Moderate).
- Severe F1 for both is mostly the `UUA` (urgent report) header — 225 of 272 Severe reports are UUA —
  so it is not evidence of understanding severe turbulence.
- Next levers before a bigger model: class weighting for the transformer, the `UUA` decision, and
  weather features (Phase 5).
