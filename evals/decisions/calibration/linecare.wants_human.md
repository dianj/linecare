# Calibration: linecare.wants_human

Model `gemma-4-26b-a4b-it`, prompt `821ecb04d3ca`, 34 labelled cases, fitted temperature **T = 4.7194** (2026-12-03).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 0.971 | 0.029 | 0.059 |
| calibrated, 5-fold cross-validated | 0.971 | 0.021 | 0.065 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 0.971 | 34 |
| 0.6 | 1.00 | 0.971 | 34 |
| 0.7 | 1.00 | 0.971 | 34 |
| 0.8 | 0.97 | 0.970 | 33 |
| 0.85 | 0.94 | 0.969 | 32 |
| 0.9 | 0.94 | 0.969 | 32 |
| 0.95 | 0.85 | 0.966 | 29 |
| 0.99 | 0.21 | 0.857 | 7 |

![Reliability diagram](linecare.wants_human.svg)
