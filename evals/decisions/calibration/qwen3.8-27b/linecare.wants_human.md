# Calibration: linecare.wants_human

Model `qwen3.8-27b`, prompt `821ecb04d3ca`, 34 labelled cases, fitted temperature **T = 1.1224** (2026-12-03).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 0.882 | 0.061 | 0.157 |
| calibrated, 5-fold cross-validated | 0.882 | 0.066 | 0.163 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 0.882 | 34 |
| 0.6 | 0.91 | 0.903 | 31 |
| 0.7 | 0.85 | 0.931 | 29 |
| 0.8 | 0.82 | 0.929 | 28 |
| 0.85 | 0.68 | 1.000 | 23 |
| 0.9 | 0.65 | 1.000 | 22 |
| 0.95 | 0.50 | 1.000 | 17 |
| 0.99 | 0.44 | 1.000 | 15 |

![Reliability diagram](linecare.wants_human.svg)
