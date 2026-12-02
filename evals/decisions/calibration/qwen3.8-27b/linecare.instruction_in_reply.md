# Calibration: linecare.instruction_in_reply

Model `qwen3.8-27b`, prompt `2594ddbe1a23`, 45 labelled cases, fitted temperature **T = 1.0** (2026-12-01).

| | accuracy | ECE | Brier |
|---|---|---|---|
| raw (T = 1) | 1.000 | 0.025 | 0.006 |
| calibrated, 5-fold cross-validated | 1.000 | 0.025 | 0.006 |

Risk-coverage (calibrated): the share of cases at or above each threshold and their accuracy.

| threshold | coverage | accuracy | n |
|---|---|---|---|
| 0.5 | 1.00 | 1.000 | 45 |
| 0.6 | 1.00 | 1.000 | 45 |
| 0.7 | 1.00 | 1.000 | 45 |
| 0.8 | 0.98 | 1.000 | 44 |
| 0.85 | 0.98 | 1.000 | 44 |
| 0.9 | 0.93 | 1.000 | 42 |
| 0.95 | 0.84 | 1.000 | 38 |
| 0.99 | 0.53 | 1.000 | 24 |

![Reliability diagram](linecare.instruction_in_reply.svg)
