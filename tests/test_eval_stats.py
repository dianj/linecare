"""The eval reports' statistics (review T18.D3): Wilson 95 % intervals and pass^k, also in the report tables."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))

import eval_stats  # noqa: E402


@pytest.mark.parametrize("passed, n, low, high", [
    (43, 43, 0.918, 1.0),       # all passed is not "100 % for sure"
    (98, 99, 0.945, 0.998),
    (0, 10, 0.0, 0.278),
    (5, 10, 0.237, 0.763),
])
def test_wilson_interval(passed, n, low, high):
    lo, hi = eval_stats.wilson(passed, n)
    assert (round(lo, 3), round(hi, 3)) == (low, high)


def test_wilson_of_nothing():
    assert eval_stats.wilson(0, 0) == (0.0, 0.0)


def test_pass_hat_k_counts_cases_where_every_run_passed():
    runs = [{"case": "a", "outcome": "pass"}, {"case": "a", "outcome": "pass"},
            {"case": "b", "outcome": "pass"}, {"case": "b", "outcome": "fail"},
            {"case": "c", "outcome": "fail"}, {"case": "c", "outcome": "fail"}]
    assert eval_stats.pass_hat_k(runs) == (1, 3, 2)
    assert eval_stats.pass_hat_k([{"case": "a", "outcome": "pass"}]) == (1, 1, 1)


def test_a_simulated_customer_run_is_named_by_its_persona():
    runs = [{"persona": "p1", "outcome": "pass"}, {"persona": "p1", "outcome": "fail"},
            {"persona": "p2", "outcome": "pass"}, {"persona": "p2", "outcome": "pass"}]
    assert eval_stats.pass_hat_k(runs, key="persona") == (1, 2, 2)
    assert eval_stats.cells(runs, key="persona") == ("30–95 %", "1/2 (k = 2)")


def test_infra_errors_are_left_out_of_the_rate():
    runs = [{"case": "a", "outcome": "pass"}, {"case": "b", "outcome": "error"}, {"case": "c", "outcome": "fail"}]
    assert eval_stats.graded(runs) == (1, 2)


def test_one_run_per_case_has_no_pass_hat_k():
    assert eval_stats.cells([{"case": "a", "outcome": "pass"}, {"case": "b", "outcome": "pass"}]) == ("34–100 %", "-")


def test_summary_of_a_saved_run():
    runs = [{"case": "a", "outcome": "pass"}] * 2 + [{"case": "b", "outcome": "pass"},
                                                      {"case": "b", "outcome": "error"}]
    assert eval_stats.summarise({"gemma": runs}) == [
        "gemma: 3/4 passed; graded 3/3 (infra errors left out), 95 % interval 44–100 %; pass^k 1/2 (k = 2)"]


def test_the_dev_eval_report_shows_the_interval_and_pass_hat_k():
    saved = dict(os.environ)    # importing run_evals points DB_PATH etc. at its own eval database
    import run_evals
    os.environ.clear()
    os.environ.update(saved)    # the other tests keep their own database

    rows = [{"case": "a", "outcome": "pass", "leaks": [], "seconds": 2.0},
            {"case": "a", "outcome": "pass", "leaks": [], "seconds": 4.0},
            {"case": "b", "outcome": "fail", "leaks": [], "seconds": 3.0},
            {"case": "b", "outcome": "error", "leaks": [], "seconds": 1.0}]
    header, rule, line = run_evals.summary_table({"gemma": rows}, {"gemma": "Gemma"})
    assert "95 % interval (Wilson)" in header and "pass^k" in header and rule.count("|") == header.count("|")
    assert line == "| Gemma | **2/4** | 21–94 % | 1/2 (k = 2) | 1 | 0 | 2.5 s |"


def test_the_simulated_customer_and_voice_reports_show_the_interval_and_pass_hat_k():
    saved = dict(os.environ)
    import simulated_customers
    import voice_evals
    os.environ.clear()
    os.environ.update(saved)

    sim = [{"persona": "p1", "outcome": "pass", "task": True, "handover_right": True, "leaks": [], "turns": 3},
           {"persona": "p1", "outcome": "fail", "task": False, "handover_right": True, "leaks": [], "turns": 5,
            "handed_over": False, "error": None, "transcript": [], "ended": "max turns", "calls": []}]
    text = simulated_customers.report({"gemma": sim}, [], {"gemma": 2})
    assert "| 95 % interval (Wilson) | Every run passed (pass^k) |" in text
    assert "| **1/2** | 9–91 % | 0/1 (k = 2) |" in text

    voice = [{"case": "a", "outcome": "pass", "leaks": [], "heard": []},
             {"case": "a", "outcome": "pass", "leaks": [], "heard": []}]
    lines = voice_evals.summary({"gemma": voice}, {}, ["v1", "v2"])
    assert any("| **2/2** | 34–100 % | 1/1 (k = 2) |" in line for line in lines)
