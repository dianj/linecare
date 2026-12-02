# Calibration: linecare.choice_unclear

Model `gemma-4-26b-a4b-it`, prompt `122d98888038`, 38 labelled cases, fitted temperature **T = 4.1191** (2026-12-02).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 0.921 | 0.078 | 0.155 |
| calibrated, 5-fold cross-validated | 0.921 | 0.024 | 0.123 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 0.921 | 38 |
| 0.6 | 1.00 | 0.921 | 38 |
| 0.7 | 1.00 | 0.921 | 38 |
| 0.8 | 0.92 | 0.943 | 35 |
| 0.85 | 0.84 | 0.969 | 32 |
| 0.9 | 0.82 | 0.968 | 31 |
| 0.95 | 0.68 | 1.000 | 26 |
| 0.99 | 0.26 | 1.000 | 10 |

![Reliability diagram](linecare.choice_unclear.svg)
