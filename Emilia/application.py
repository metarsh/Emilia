"""Compose the process-owned clients, storage pools, scheduler and structured log sinks."""

import logging
import os
import queue
import sys
from logging.handlers import RotatingFileHandler

import redis.asyncio as redis
from pymongo import AsyncMongoClient
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from Emilia.config import Config
from Emilia.services.plugins import plugin_config
from Emilia.services.scheduler import ManagedScheduler
from Emilia.services.telegram_client import EmiliaClient
from Emilia.utils.ads import install_ad_hooks
from Emilia.utils.json_codec import encode_json
from Emilia.utils.performance import MongoTimings
from Emilia.utils.trace import TRACE_ID
from Emilia.utils.write_guard import install_write_guard

LOGGER = logging.getLogger("Emilia")


class JSONFormatter(logging.Formatter):
    def format(self, record):
        log_record = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "name": record.name,
            "message": record.getMessage(),
        }
        emilia_extra = getattr(record, "emilia", None)
        if isinstance(emilia_extra, dict):
            log_record.update(emilia_extra)
        if "trace" not in log_record:
            tid = TRACE_ID.get()
            if tid is not None:
                log_record["trace"] = tid
        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)
        from Emilia.utils.logging import redact

        return redact(encode_json(log_record, default=str))


_log_listener = None


def _keep_client_log(record):
    # Each clone registers hundreds of identical handlers. Keep the per-client summary.
    return not (
        record.levelno == logging.INFO
        and isinstance(record.msg, str)
        and record.msg.startswith(("[%s] [LOAD] ", "[%s] [UNLOAD] "))
    )


def _setup_emilia_logging():
    global _log_listener

    from pathlib import Path

    from Emilia.utils.logging import DrainingQueueListener, RedactingQueueHandler

    log_queue = queue.Queue(maxsize=10000)
    stdout_h = logging.StreamHandler(sys.stdout)
    stdout_h.setFormatter(JSONFormatter())
    log_path = Path(Config.LOG_FILE)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_h = RotatingFileHandler(log_path, maxBytes=20_000_000, backupCount=3)
    os.chmod(log_path, 0o600)
    file_h.setFormatter(JSONFormatter())

    _log_listener = DrainingQueueListener(log_queue, stdout_h, file_h, respect_handler_level=True)
    _log_listener.start()

    qh = RedactingQueueHandler(log_queue)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers = [qh]
    logging.getLogger("pyrogram.client").addFilter(_keep_client_log)

    logger = logging.getLogger("Emilia")
    logger.setLevel(logging.INFO)
    logger.propagate = True
    logger.handlers = []
    return logger


async def shutdown_logging():
    global _log_listener
    listener, _log_listener = _log_listener, None
    if listener is None:
        return
    from Emilia.utils.logging import stop_listener

    await stop_listener(listener)


class Runtime:
    """Own the shared service clients for one Emilia process."""

    def __init__(self):
        Config.validate()
        for directory in (
            Config.SESSION_DIRECTORY,
            Config.STATE_DIR,
            Config.TEMP_DOWNLOAD_DIRECTORY,
        ):
            os.makedirs(directory, mode=0o700, exist_ok=True)
        self.scheduler = ManagedScheduler(timezone=Config.TIMEZONE)
        self.mongo = AsyncMongoClient(
            Config.MONGO_DB_URL,
            event_listeners=[MongoTimings()],
            maxPoolSize=Config.MONGO_MAX_POOL_SIZE,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            socketTimeoutMS=20000,
            retryWrites=True,
            tz_aware=True,
        )
        self.db = self.mongo[Config.MONGO_DATABASE]
        self.redis_client = redis.Redis.from_pool(
            redis.BlockingConnectionPool.from_url(
                Config.REDIS_URL,
                password=Config.REDIS_PASSWORD,
                decode_responses=True,
                health_check_interval=30,
                socket_connect_timeout=5,
                socket_timeout=10,
                max_connections=Config.REDIS_MAX_CONNECTIONS,
                timeout=1,
                retry=Retry(NoBackoff(), 0),
            )
        )
        self.pgram = EmiliaClient(
            name="emilia_main",
            api_id=Config.API_ID,
            api_hash=Config.API_HASH,
            bot_token=Config.TOKEN,
            workers=32,
            plugins=plugin_config(),
            workdir=Config.SESSION_DIRECTORY,
            sleep_threshold=10,
        )
        self.pgram.is_clone = False
        self.pgram.owner_id = Config.OWNER_ID
        install_ad_hooks()
        install_write_guard()


_runtime: Runtime | None = None
_RUNTIME_FIELDS = {"mongo", "db", "redis_client", "pgram", "scheduler"}


def get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = Runtime()
    return _runtime


def __getattr__(name):
    # Keep application imports stable for feature modules during the transition.
    if name in _RUNTIME_FIELDS:
        return getattr(get_runtime(), name)
    raise AttributeError(name)


def start_logging():
    if _log_listener is not None:
        return
    from Emilia.utils.metrics import MetricsLogHandler

    _setup_emilia_logging()
    _log_listener.handlers += (MetricsLogHandler(),)
    LOGGER.info("Starting %s", Config.BOT_NAME)
