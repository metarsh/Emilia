import asyncio
from datetime import UTC, datetime, timedelta

from apscheduler.events import EVENT_SCHEDULER_SHUTDOWN
from apscheduler.schedulers.asyncio import AsyncIOScheduler


class ManagedScheduler(AsyncIOScheduler):
    async def aclose(self):
        if not self.running:
            return
        self.pause()
        # The pinned AsyncIOExecutor cancels these futures and clears its set;
        # capture them first so asynchronous job cleanup can finish.
        pending = tuple(
            future
            for executor in self._executors.values()
            for future in getattr(executor, "_pending_futures", ())
        )
        stopped = asyncio.get_running_loop().create_future()

        def on_shutdown(event):
            if not stopped.done():
                stopped.set_result(None)

        self.add_listener(on_shutdown, EVENT_SCHEDULER_SHUTDOWN)
        try:
            self.shutdown(wait=False)
            await stopped
            await asyncio.gather(*pending, return_exceptions=True)
        finally:
            self.remove_listener(on_shutdown)


def register_jobs(scheduler, main_bot):
    from Emilia.modules.backup import send as send_backup
    from Emilia.services.birthday import check_birthdays
    from Emilia.services.nightmode import close_nightmode, start_nightmode
    from Emilia.utils.anime import remove_down_path_files, remove_useless_elements

    scheduler.add_job(
        start_nightmode, "cron", id="nightmode.close", hour=23, minute=59, args=[main_bot]
    )
    scheduler.add_job(
        close_nightmode, "cron", id="nightmode.open", hour=6, minute=1, args=[main_bot]
    )
    scheduler.add_job(
        send_backup,
        "cron",
        id="database.backup",
        hour=3,
        minute=0,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        send_backup,
        "interval",
        id="database.backup.catchup",
        minutes=30,
        next_run_time=datetime.now(UTC) + timedelta(minutes=3),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=900,
    )
    scheduler.add_job(check_birthdays, "cron", id="birthday.deliver", hour=0, minute=0)
    scheduler.add_job(remove_useless_elements, "interval", id="anime.cleanup_cache", minutes=3)
    scheduler.add_job(remove_down_path_files, "interval", id="anime.cleanup_downloads", minutes=5)
