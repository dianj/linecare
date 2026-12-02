# Calibration: linecare.confirm_action

Model `qwen3.8-27b`, prompt `c42396a7747b`, 39 labelled cases, fitted temperature **T = 1.0** (2026-12-01).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 1.000 | 0.020 | 0.009 |
| calibrated, 5-fold cross-validated | 1.000 | 0.020 | 0.009 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 1.000 | 39 |
| 0.6 | 1.00 | 1.000 | 39 |
| 0.7 | 0.97 | 1.000 | 38 |
| 0.8 | 0.95 | 1.000 | 37 |
| 0.85 | 0.95 | 1.000 | 37 |
| 0.9 | 0.95 | 1.000 | 37 |
| 0.95 | 0.95 | 1.000 | 37 |
| 0.99 | 0.85 | 1.000 | 33 |

Cases labelled *unclear* (graded by action, not label): 6.

![Reliability diagram](linecare.confirm_action.svg)
