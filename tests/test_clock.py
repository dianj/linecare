"""T18.A10 / T25.S7: "today" and the technician slots are business time (Europe/Sofia), whatever the server's zone.

The Docker image runs in UTC; with the server's local time, at 23:30 UTC the agent would still say it is the 20th
while in Sofia it is already 01:30 on the 21st, and every slot would move by two hours.
"""
import re
from datetime import UTC, datetime
from pathlib import Path

from linecare import config
from mocks import clock

ROOT = Path(__file__).resolve().parents[1]


def test_a_frozen_time_with_an_offset_is_read_as_business_time(monkeypatch):
    monkeypatch.setattr(config, "FROZEN_NOW", "2026-11-20T23:30:00+00:00")
    assert clock.now() == datetime(2026, 11, 21, 1, 30)


def test_a_frozen_time_without_an_offset_is_already_business_time(monkeypatch):
    monkeypatch.setattr(config, "FROZEN_NOW", "2026-11-20T10:00:00")
    assert clock.now() == datetime(2026, 11, 20, 10, 0)


def test_the_real_clock_uses_the_business_zone_on_a_utc_server(monkeypatch):
    instant = datetime(2026, 11, 20, 23, 30, 5, 123, tzinfo=UTC)

    class UtcServer(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)   # a container in UTC

    monkeypatch.setattr(config, "FROZEN_NOW", "")
    monkeypatch.setattr(clock, "datetime", UtcServer)
    assert clock.now() == datetime(2026, 11, 21, 1, 30, 5)


def test_summer_time_is_followed(monkeypatch):
    monkeypatch.setattr(config, "FROZEN_NOW", "2026-07-01T12:00:00Z")
    assert clock.now() == datetime(2026, 7, 1, 15, 0)                                # UTC+3 in summer


def test_no_naive_server_clock_outside_the_clock_module():
    naive = re.compile(r"\bdatetime\.now\(\s*\)|\bdate\.today\(\s*\)|\bdatetime\.utcnow\(")
    files = [*ROOT.glob("linecare/**/*.py"), *ROOT.glob("mocks/*.py"), ROOT / "server.py"]
    offenders = [f"{f.relative_to(ROOT)}:{n}" for f in files if f.name != "clock.py"
                 for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if naive.search(line)]
    assert offenders == []
