# Calibration: linecare.instruction_in_reply

Model `qwen3.8-27b`, prompt `2594ddbe1a23`, 45 labelled cases, fitted temperature **T = 1.0** (2026-12-03).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 1.000 | 0.024 | 0.012 |
| calibrated, 5-fold cross-validated | 1.000 | 0.024 | 0.012 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 1.000 | 45 |
| 0.6 | 1.00 | 1.000 | 45 |
| 0.7 | 0.96 | 1.000 | 43 |
| 0.8 | 0.96 | 1.000 | 43 |
| 0.85 | 0.96 | 1.000 | 43 |
| 0.9 | 0.96 | 1.000 | 43 |
| 0.95 | 0.91 | 1.000 | 41 |
| 0.99 | 0.80 | 1.000 | 36 |

![Reliability diagram](linecare.instruction_in_reply.svg)
