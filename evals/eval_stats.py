"""Statistics for the eval reports (review T18.D3 / T25.S10): how sure a pass rate is (Wilson 95 % interval) and how
consistent (pass^k). The same module as in the other four repositories, plus `key` (a simulated-customer run is
named by its persona, not a case) and a command that reads saved runs:

    python evals/eval_stats.py evals/results/t18-sprint2-2026-12-03.json
    python evals/eval_stats.py evals/results/simulated-customers-2026-12-03.json --key persona
"""
import argparse
import json
import math
import sys
from collections import defaultdict

Z = 1.96   # 95 %


def wilson(passed: int, n: int) -> tuple[float, float]:
    """Wilson score interval: behaves at 0 % and 100 % (43/43 is 0.918-1.0, not "100 %")."""
    if n == 0:
        return 0.0, 0.0
    p = passed / n
    centre = (p + Z * Z / (2 * n)) / (1 + Z * Z / n)
    half = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / (1 + Z * Z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def graded(runs: list[dict]) -> tuple[int, int]:
    """(passed, graded runs): an LM Studio / infrastructure error says nothing about the behaviour."""
    scored = [r for r in runs if r["outcome"] not in ("infra", "error")]
    return sum(r["outcome"] == "pass" for r in scored), len(scored)


def pass_hat_k(runs: list[dict], key: str = "case") -> tuple[int, int, int]:
    """(cases that passed in every run, cases, k): the share a user would see succeed every time, not on average."""
    by_case = defaultdict(list)
    for r in runs:
        by_case[r[key]].append(r["outcome"] == "pass")
    k = max((len(v) for v in by_case.values()), default=0)
    return sum(all(v) for v in by_case.values()), len(by_case), k


def interval_text(passed: int, n: int) -> str:
    low, high = wilson(passed, n)
    return f"{100 * low:.0f}–{100 * high:.0f} %"


def cells(runs: list[dict], key: str = "case") -> tuple[str, str]:
    """The two report cells: the Wilson interval of the graded runs and pass^k ("-" with one run per case)."""
    all_ok, n_cases, k = pass_hat_k(runs, key)
    return interval_text(*graded(runs)), (f"{all_ok}/{n_cases} (k = {k})" if k > 1 else "-")


HEADER = "95 % interval (Wilson) | Every run passed (pass^k)"


def summarise(results: dict, key: str = "case") -> list[str]:
    """One line per model of a saved run: passed / runs, graded, interval, pass^k."""
    lines = []
    for model, runs in results.items():
        passed, n = graded(runs)
        interval, consistent = cells(runs, key)
        lines.append(f"{model}: {sum(r['outcome'] == 'pass' for r in runs)}/{len(runs)} passed; graded {passed}/{n} "
                     f"(infra errors left out), 95 % interval {interval}; pass^k {consistent}")
    return lines


def main(argv=None):  # pragma: no cover  (a thin wrapper around summarise)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+")
    parser.add_argument("--key", default="case", help="what names a case in the runs ('persona' for simulated)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    for path in args.files:
        with open(path, encoding="utf-8") as f:
            print(path)
            print("\n".join("  " + line for line in summarise(json.load(f), args.key)))


if __name__ == "__main__":
    main()
