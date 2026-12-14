import asyncio
import logging
import time
from bisect import bisect_left
from collections import Counter
from datetime import UTC, datetime, timedelta
from threading import Lock

from redis.exceptions import RedisError

from Emilia.application import redis_client
from Emilia.utils import performance

PROCESS_START = time.time()

_PREFIX = "metrics"
# The old cmd keys mix passive listeners and button taps with real commands.
_COMMAND = "metrics:v2:cmd"
_PERF = "metrics:v2:perf"
# Keep daily buckets ~40 days so weekly/monthly rollups always have data.
_DAY_TTL = 40 * 86400

_LEVELS = ("WARNING", "ERROR", "CRITICAL")
_COMMAND_BUFFER_LIMIT = 10_000
_pending_commands: Counter[tuple[str, str]] = Counter()
_pending_total = 0
_dropped_commands = 0
_log_counts = Counter()
_log_lock = Lock()
_last_failure = float("-inf")
LOGGER = logging.getLogger(__name__)
_LATENCY_MS = (5, 10, 25, 50, 100, 250, 500, 1_000, 2_500, 5_000, 15_000, 60_000)
_RPC_COUNTS = (0, 1, 2, 4, 8, 16, 32, 64, 128)
_request_histograms = {
    "handler_ms": (_LATENCY_MS, Counter()),
    "first_reply_ms": (_LATENCY_MS, Counter()),
    "callback_ack_ms": (_LATENCY_MS, Counter()),
    "telegram_rpc_count": (_RPC_COUNTS, Counter()),
}


def _today_key() -> str:
    return datetime.now(UTC).strftime("%Y%m%d")


def _day_keys(n: int) -> list[str]:
    today = datetime.now(UTC)
    return [(today - timedelta(days=i)).strftime("%Y%m%d") for i in range(n)]


# Command usage (async write path)


def track_command(command: str) -> None:
    global _pending_total, _dropped_commands
    if not command:
        return
    if _pending_total >= _COMMAND_BUFFER_LIMIT:
        _dropped_commands += 1
        return
    _pending_commands[_today_key(), command] += 1
    _pending_total += 1


def observe_request(handler_ms, timing) -> None:
    for name, value in {"handler_ms": handler_ms, **timing}.items():
        if name not in _request_histograms or value is None:
            continue
        limits, counts = _request_histograms[name]
        counts[bisect_left(limits, value)] += 1


def take_request_percentiles():
    results = {}
    for name, (limits, counts) in _request_histograms.items():
        if not counts:
            continue
        size = sum(counts.values())
        ranks = [(size * percentile + 99) // 100 for percentile in (50, 95, 99)]
        percentiles = []
        seen = 0
        for bucket in sorted(counts):
            seen += counts[bucket]
            while ranks and seen >= ranks[0]:
                ranks.pop(0)
                percentiles.append(limits[bucket] if bucket < len(limits) else None)
        results[name] = dict(zip(("p50", "p95", "p99"), percentiles, strict=True)) | {"n": size}
        counts.clear()
    return results


async def flush_metrics(*, include_performance=True) -> None:
    global _pending_commands, _pending_total, _dropped_commands, _last_failure
    with _log_lock:
        logs = _log_counts.copy()
        _log_counts.clear()
    observations = performance.snapshot() if include_performance else {}
    if not _pending_total and not logs and not observations:
        return
    pending, total, overflow = _pending_commands, _pending_total, _dropped_commands
    _pending_commands, _pending_total, _dropped_commands = Counter(), 0, 0
    pipe = redis_client.pipeline(transaction=True)
    days = {}
    for (ordinal, field), amount in observations.items():
        if ordinal not in days:
            date = datetime.fromtimestamp(ordinal * 86400, UTC)
            days[ordinal] = f"{_PERF}:{date:%Y%m%d}"
        pipe.hincrby(days[ordinal], field, amount)
    for key in days.values():
        pipe.expire(key, _DAY_TTL)
    if total:
        pipe.incrby(f"{_COMMAND}:total", total)
    for (day, command), count in pending.items():
        pipe.hincrby(f"{_COMMAND}:count", command, count)
        pipe.hincrby(f"{_COMMAND}:day:{day}", command, count)
    for day in {day for day, _ in pending}:
        pipe.expire(f"{_COMMAND}:day:{day}", _DAY_TTL)
    for (day, level), count in logs.items():
        pipe.incrby(f"{_PREFIX}:log:{level}", count)
        pipe.hincrby(f"{_PREFIX}:log:day:{day}", level, count)
    for day in {day for day, _ in logs}:
        pipe.expire(f"{_PREFIX}:log:day:{day}", _DAY_TTL)
    try:
        await pipe.execute()
    except RedisError:
        now = time.monotonic()
        if now - _last_failure >= 60:
            _last_failure = now
            LOGGER.warning(
                "Redis metrics batch unavailable (commands=%s, logs=%s)",
                total + overflow,
                sum(logs.values()),
                extra={"metric_sink_failure": True},
            )
    else:
        if overflow:
            LOGGER.warning("Command metrics buffer full (dropped=%s)", overflow)


async def flush_metrics_loop():
    next_report = time.monotonic() + 60
    while True:
        await asyncio.sleep(1)
        due = time.monotonic() >= next_report
        await flush_metrics(include_performance=due)
        if due:
            next_report = time.monotonic() + 60


async def daily_performance():
    return await redis_client.hgetall(f"{_PERF}:{_today_key()}")


async def total_commands() -> int:
    value = await redis_client.get(f"{_COMMAND}:total")
    return int(value) if value else 0


async def top_commands(limit: int = 10) -> list[tuple[str, int]]:
    data = await redis_client.hgetall(f"{_COMMAND}:count")
    items = sorted(((key, int(value)) for key, value in data.items()), key=lambda item: -item[1])
    return items[:limit]


async def commands_in_days(n: int) -> int:
    pipe = redis_client.pipeline(transaction=False)
    for day in _day_keys(n):
        pipe.hvals(f"{_COMMAND}:day:{day}")
    return sum(sum(int(value) for value in values) for values in await pipe.execute())


async def log_counts() -> dict[str, int]:
    values = await redis_client.mget([f"{_PREFIX}:log:{level}" for level in _LEVELS])
    return {level: int(value) if value else 0 for level, value in zip(_LEVELS, values, strict=True)}


async def log_counts_days(n: int) -> dict[str, int]:
    out = dict.fromkeys(_LEVELS, 0)
    pipe = redis_client.pipeline(transaction=False)
    for day in _day_keys(n):
        pipe.hmget(f"{_PREFIX}:log:day:{day}", _LEVELS)
    for values in await pipe.execute():
        for level, value in zip(_LEVELS, values, strict=True):
            out[level] += int(value) if value else 0
    return out


class MetricsLogHandler(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelname not in _LEVELS or getattr(record, "metric_sink_failure", False):
            return
        with _log_lock:
            _log_counts[_today_key(), record.levelname] += 1
