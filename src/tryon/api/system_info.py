"""Process and machine figures for the admin console, from the standard library only (no psutil): CPU used by this
process, its memory, the machine's load and the storage folder's size (cached, walking a big folder is slow)."""
from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

_cpu_last: tuple[float, float] | None = None
_size_cache: dict[str, tuple[float, int]] = {}
_lock = threading.Lock()


def process_stats() -> dict:
    """CPU % of this process since the previous call (100 = one full core), resident memory, threads."""
    global _cpu_last
    now, cpu = time.monotonic(), time.process_time()
    with _lock:
        pct = None
        if _cpu_last is not None and now - _cpu_last[0] > 0.2:
            pct = round(100 * (cpu - _cpu_last[1]) / (now - _cpu_last[0]), 1)
        _cpu_last = (now, cpu)
    rss = None
    try:
        with open("/proc/self/statm") as f:
            rss = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):          # not Linux
        pass
    load = None
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        pass
    return {"pid": os.getpid(), "cpu_percent": pct, "rss_bytes": rss, "threads": threading.active_count(), "load_average": load,
            "cpus": os.cpu_count()}


def folder_size(path: Path, ttl: float = 60.0) -> int | None:
    """Bytes in a folder tree, cached for `ttl` seconds."""
    key = str(path)
    hit = _size_cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    if not Path(path).is_dir():
        return None
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    _size_cache[key] = (time.monotonic(), total)
    return total


def disk(path: Path) -> dict | None:
    try:
        u = shutil.disk_usage(path)
        return {"total_bytes": u.total, "free_bytes": u.free, "used_bytes": u.used}
    except OSError:
        return None
