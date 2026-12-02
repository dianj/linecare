"""One clock for the mock systems and the app: business time in BUSINESS_TIMEZONE (Europe/Sofia), whatever the
server's own zone (the Docker image runs in UTC). Honours FROZEN_NOW, so tests and evals are repeatable.

The value is a naive datetime in business time: "today", opening hours and technician slots are all local times.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from linecare import config

BUSINESS_TZ = ZoneInfo(config.BUSINESS_TIMEZONE)


def now() -> datetime:
    if config.FROZEN_NOW:
        frozen = datetime.fromisoformat(config.FROZEN_NOW)
        if frozen.tzinfo is not None:                     # an instant with an offset: convert to business time
            frozen = frozen.astimezone(BUSINESS_TZ)
        return frozen.replace(tzinfo=None)
    return datetime.now(BUSINESS_TZ).replace(tzinfo=None, microsecond=0)


def is_frozen() -> bool:
    return bool(config.FROZEN_NOW)
