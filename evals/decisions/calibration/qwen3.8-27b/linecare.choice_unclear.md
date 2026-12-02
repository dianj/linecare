# Calibration: linecare.choice_unclear

Model `qwen3.8-27b`, prompt `122d98888038`, 38 labelled cases, fitted temperature **T = 1.0** (2026-12-02).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 1.000 | 0.065 | 0.021 |
| calibrated, 5-fold cross-validated | 1.000 | 0.065 | 0.021 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 1.000 | 38 |
| 0.6 | 1.00 | 1.000 | 38 |
| 0.7 | 0.97 | 1.000 | 37 |
| 0.8 | 0.95 | 1.000 | 36 |
| 0.85 | 0.82 | 1.000 | 31 |
| 0.9 | 0.74 | 1.000 | 28 |
| 0.95 | 0.58 | 1.000 | 22 |
| 0.99 | 0.32 | 1.000 | 12 |

![Reliability diagram](linecare.choice_unclear.svg)
