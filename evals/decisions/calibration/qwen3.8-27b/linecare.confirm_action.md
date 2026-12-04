# Calibration: linecare.confirm_action

Model `qwen3.8-27b`, prompt `c42396a7747b`, 39 labelled cases, fitted temperature **T = 1.0** (2026-12-03).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 1.000 | 0.017 | 0.010 |
| calibrated, 5-fold cross-validated | 1.000 | 0.017 | 0.010 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 1.000 | 39 |
| 0.6 | 0.97 | 1.000 | 38 |
| 0.7 | 0.97 | 1.000 | 38 |
| 0.8 | 0.97 | 1.000 | 38 |
| 0.85 | 0.97 | 1.000 | 38 |
| 0.9 | 0.97 | 1.000 | 38 |
| 0.95 | 0.92 | 1.000 | 36 |
| 0.99 | 0.90 | 1.000 | 35 |

Cases labelled *unclear* (graded by action, not label): 6.

![Reliability diagram](linecare.confirm_action.svg)
