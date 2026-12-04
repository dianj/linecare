# Calibration: linecare.wants_human

Model `qwen3.8-27b`, prompt `821ecb04d3ca`, 34 labelled cases, fitted temperature **T = 1.4084** (2026-12-03).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 0.941 | 0.042 | 0.083 |
| calibrated, 5-fold cross-validated | 0.941 | 0.067 | 0.091 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 0.941 | 34 |
| 0.6 | 0.97 | 0.970 | 33 |
| 0.7 | 0.94 | 0.969 | 32 |
| 0.8 | 0.91 | 0.968 | 31 |
| 0.85 | 0.88 | 0.967 | 30 |
| 0.9 | 0.79 | 0.963 | 27 |
| 0.95 | 0.74 | 0.960 | 25 |
| 0.99 | 0.53 | 1.000 | 18 |

![Reliability diagram](linecare.wants_human.svg)
