# Calibration: linecare.choice_unclear

Model `qwen3.8-27b`, prompt `122d98888038`, 38 labelled cases, fitted temperature **T = 1.0** (2026-12-03).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 0.974 | 0.044 | 0.047 |
| calibrated, 5-fold cross-validated | 0.974 | 0.045 | 0.047 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 0.974 | 38 |
| 0.6 | 1.00 | 0.974 | 38 |
| 0.7 | 0.97 | 0.973 | 37 |
| 0.8 | 0.97 | 0.973 | 37 |
| 0.85 | 0.97 | 0.973 | 37 |
| 0.9 | 0.95 | 1.000 | 36 |
| 0.95 | 0.92 | 1.000 | 35 |
| 0.99 | 0.63 | 1.000 | 24 |

![Reliability diagram](linecare.choice_unclear.svg)
