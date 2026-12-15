"""Time zones for reporting days. Python's zoneinfo needs a time-zone database; Linux has one, Windows does not (the
`tzdata` package provides it there, see pyproject.toml). UTC never needs one."""
from __future__ import annotations

from datetime import timezone, tzinfo
from functools import lru_cache


@lru_cache(maxsize=32)
def zone(name: str) -> tzinfo:
    if name.upper() in ("UTC", "Z", "ETC/UTC", "GMT"):
        return timezone.utc
    from zoneinfo import ZoneInfo
    return ZoneInfo(name)
