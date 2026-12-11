import asyncio
import importlib
import inspect
import logging
import os
import sys
import time
from pathlib import Path

from pymongo.errors import PyMongoError
from redis.exceptions import RedisError

from Emilia.config import Config
from Emilia.services.plugins import plugin_config

_error_channel_handler = None

HEARTBEAT_FILE = Path("/tmp/emilia_heartbeat")


def import_modules() -> None:
    from Emilia.application import LOGGER
    from Emilia.locales.help import HELP_PAGES

    modules = plugin_config()["include"]
    for name in modules:
        importlib.import_module("Emilia.modules." + name)
    LOGGER.info("Loaded %d handler modules and %d help pages", len(modules), len(HELP_PAGES))


async def heartbeat() -> None:
    from Emilia.application import LOGGER, db, pgram, redis_client
    from Emilia.modules.music.core.call import music_runtime
    from Emilia.services.clone_runtime import clone_manager
    from Emilia.utils.metrics import take_request_percentiles

    while True:
        started = time.monotonic()
        healthy = False
        try:
            await asyncio.wait_for(
                asyncio.gather(db.command("ping"), redis_client.ping()), timeout=10
            )
            healthy = bool(pgram.is_connected)
            LOGGER.info(
                "heartbeat",
                extra={
                    "emilia": {
                        "event": "heartbeat",
                        "healthy": healthy,
                        "clones": len(clone_manager.clones),
                        "music_ready": music_runtime.ready,
                        "error_channel": (
                            _error_channel_handler.status() if _error_channel_handler else None
                        ),
                        "latency_ms": round((time.monotonic() - started) * 1000),
                        "requests": take_request_percentiles(),
                    }
                },
            )
        except (PyMongoError, RedisError, TimeoutError):
            LOGGER.exception("Service health check failed")
        if healthy:
            HEARTBEAT_FILE.touch()
        else:
            HEARTBEAT_FILE.unlink(missing_ok=True)
        await asyncio.sleep(60)


async def _shutdown(runtime) -> None:
    from Emilia.application import LOGGER, shutdown_logging
    from Emilia.services.client_lifecycle import stop_client
    from Emilia.utils import tasks
    from Emilia.utils.cache import SimpleCache

    async def run_step(name, action):
        try:
            result = action()
            if inspect.isawaitable(result):
                await result
        except Exception:
            LOGGER.exception("Shutdown failed: %s", name)

    await run_step("scheduler", runtime.scheduler.aclose)
    await run_step("background tasks", tasks.shutdown_background_tasks)
    from Emilia.utils.metrics import flush_metrics

    await run_step("command metrics", lambda: asyncio.wait_for(flush_metrics(), 3))
    for name in ("Emilia.modules.clone", "Emilia.modules.chatbot"):
        module = sys.modules.get(name)
        if module:
            action = getattr(module, "shutdown_all_clones", None) or getattr(
                module, "shutdown_chatbot", None
            )
            if action:
                await run_step(name, action)
    module = sys.modules.get("Emilia.modules.music.core.call")
    if module:
        await run_step("music", module.music_runtime.stop)
    youtube = sys.modules.get("Emilia.modules.music.core.youtube")
    if youtube:
        await run_step("youtube executors", youtube.shutdown_youtube)
    if _error_channel_handler is not None:
        await run_step("error channel", _error_channel_handler.aclose)
    await run_step("main bot", lambda: stop_client(runtime.pgram))
    users = sys.modules.get("Emilia.database.users")
    if users:
        await run_step("write buffer", users.WRITE_BUFFER.stop)
    for cache in tuple(SimpleCache._instances):
        await run_step("cache", cache.stop)
    from Emilia.utils import executors
    from Emilia.utils.http import close_http_clients

    await run_step("http", close_http_clients)
    await run_step("executors", executors.shutdown_executors)
    await run_step("redis", runtime.redis_client.aclose)
    await run_step("mongo", runtime.mongo.close)
    await run_step("heartbeat", lambda: HEARTBEAT_FILE.unlink(missing_ok=True))
    LOGGER.info("Services stopped")
    await run_step("logging", shutdown_logging)


async def main() -> None:
    global _error_channel_handler
    from pyrogram import idle

    HEARTBEAT_FILE.unlink(missing_ok=True)
    from Emilia.application import LOGGER, get_runtime, start_logging

    runtime = get_runtime()
    db, pgram, redis_client, scheduler = (
        runtime.db,
        runtime.pgram,
        runtime.redis_client,
        runtime.scheduler,
    )
    try:
        start_logging()
        await asyncio.wait_for(asyncio.gather(db.command("ping"), redis_client.ping()), timeout=15)
        from Emilia.database.indexes import ensure_indexes

        await ensure_indexes(db)
        from Emilia.custom_filter import flush_pending_handlers
        from Emilia.database.users import WRITE_BUFFER
        from Emilia.modules.clone import clone_health_loop, clone_start_up
        from Emilia.services.scheduler import register_jobs
        from Emilia.utils.cache import start_cache_cleanup
        from Emilia.utils.tasks import spawn

        import_modules()
        await WRITE_BUFFER.start()
        from Emilia.utils.errors import ErrorChannelHandler
        from Emilia.utils.metrics import flush_metrics_loop

        _error_channel_handler = ErrorChannelHandler()
        logging.getLogger().addHandler(_error_channel_handler)
        spawn(flush_metrics_loop(), name="command_metrics")
        flush_pending_handlers()
        await asyncio.wait_for(pgram.start(), timeout=Config.CLONE_START_TIMEOUT)
        Config.BOT_USERNAME = pgram.me.username or Config.BOT_USERNAME
        from Emilia.modules.music.core.call import music_runtime
        from Emilia.modules.music.core.youtube import start_cleanup_task
        from Emilia.modules.music.playlist.core import start_trending_refresh_task

        spawn(music_runtime.supervise(), name="music_runtime")
        spawn(start_cleanup_task(), name="music_cleanup")
        spawn(start_trending_refresh_task(), name="playlist_trending")
        register_jobs(scheduler, pgram)
        scheduler.start()
        spawn(start_cache_cleanup(), name="cache_cleanup")
        spawn(clone_start_up(), name="clone_startup")
        spawn(clone_health_loop(), name="clone_health")
        from Emilia.services.clone_payments import payment_recovery_loop
        from Emilia.services.clones import renew_leases

        spawn(renew_leases(), name="clone_leases")
        spawn(payment_recovery_loop(pgram), name="clone_payments")
        from Emilia.services.database_recovery import database_recovery_loop
        from Emilia.services.telegram_jobs import telegram_jobs_loop

        spawn(database_recovery_loop(), name="database_recovery")
        spawn(telegram_jobs_loop(pgram), name="telegram_jobs")
        spawn(heartbeat(), name="heartbeat")
        from Emilia.modules.backup import send

        spawn(send(), name="startup_backup")
        LOGGER.info("%s is online", Config.BOT_NAME)
        await idle()
    finally:
        from Emilia.utils.tasks import finish_cleanup

        await finish_cleanup(_shutdown(runtime))


def run() -> None:
    os.umask(0o077)
    try:
        import uvloop
    except ImportError:
        asyncio.run(main())
    else:
        uvloop.run(main())


if __name__ == "__main__":
    run()
