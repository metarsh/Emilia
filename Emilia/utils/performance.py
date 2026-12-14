from bisect import bisect_left
from collections import Counter
from threading import Lock
from time import time

from pymongo.monitoring import CommandListener

_LIMITS = (
    1,
    2,
    5,
    10,
    25,
    50,
    100,
    150,
    250,
    500,
    750,
    1000,
    1500,
    2500,
    5000,
    10000,
    30000,
    60000,
)
_counts = Counter()
_lock = Lock()


def count(name, value=1):
    with _lock:
        _counts[int(time()) // 86400, name] += value


def duration(name, ms):
    if ms is not None:
        count(f"{name}:{bisect_left(_LIMITS, ms)}")


def snapshot():
    with _lock:
        result = _counts.copy()
        _counts.clear()
    return result


def percentiles(values, prefix):
    """Nearest rank, reported as histogram bucket upper bounds in milliseconds."""
    buckets = [int(values.get(f"{prefix}:{i}", 0)) for i in range(len(_LIMITS) + 1)]
    total = sum(buckets)
    if not total:
        return None
    result = {"n": total}
    seen = 0
    for limit, n in zip((*_LIMITS, ">60000"), buckets, strict=True):
        seen += n
        for rank in (50, 95, 99):
            if seen * 100 >= total * rank:
                result.setdefault(f"p{rank}", limit)
    return result


class MongoTimings(CommandListener):
    def started(self, event):
        pass

    def succeeded(self, event):
        duration(f"mongo:{event.command_name}", event.duration_micros / 1000)

    def failed(self, event):
        count(f"mongo_failed:{event.command_name}")
        self.succeeded(event)


def summary(values):
    """Convert a daily Redis hash into aggregate counters and latency distributions."""
    latency = {}
    counters = {}
    for key, value in values.items():
        if key.startswith(("reply_ms:", "command_ms:", "mongo:", "interaction_ms:")):
            prefix = key.rsplit(":", 1)[0]
            if prefix not in latency:
                latency[prefix] = percentiles(values, prefix)
        else:
            counters[key] = int(value)
    return {"latency_ms": latency, "counts": counters}
