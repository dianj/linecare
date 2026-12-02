# Calibration: linecare.confirm_action

Model `gemma-4-26b-a4b-it`, prompt `c42396a7747b`, 38 labelled cases, fitted temperature **T = 3.705** (2026-12-01).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 0.947 | 0.052 | 0.102 |
| calibrated, 5-fold cross-validated | 0.947 | 0.045 | 0.073 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 0.947 | 38 |
| 0.6 | 1.00 | 0.947 | 38 |
| 0.7 | 1.00 | 0.947 | 38 |
| 0.8 | 0.97 | 0.973 | 37 |
| 0.85 | 0.95 | 0.972 | 36 |
| 0.9 | 0.89 | 1.000 | 34 |
| 0.95 | 0.84 | 1.000 | 32 |
| 0.99 | 0.71 | 1.000 | 27 |

Cases labelled *unclear* (graded by action, not label): 6.

![Reliability diagram](linecare.confirm_action.svg)
