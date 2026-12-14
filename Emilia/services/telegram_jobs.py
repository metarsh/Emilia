import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import PyMongoError
from pyrogram.errors import FloodWait

from Emilia.application import db
from Emilia.database.common import atomic_find_one_and_update
from Emilia.services.outbound import OutboundBusy
from Emilia.utils.client_context import bot_id

LOGGER = logging.getLogger(__name__)
_LEASE = 120
_SLICE = 45
_MAX_AGE = timedelta(days=1)
_jobs = db.telegram_jobs


def _now():
    return datetime.now(UTC)


async def enqueue(client, kind, message, **payload):
    identity = f"{bot_id(client)}:{kind}:{message.chat.id}:{message.id}"
    now = _now()
    job = await atomic_find_one_and_update(
        _jobs,
        {"_id": identity},
        {
            "$setOnInsert": {
                "bot_id": bot_id(client),
                "kind": kind,
                "payload": payload,
                "ready_at": now,
                "deadline": now + _MAX_AGE,
                "expires_at": now + _MAX_AGE + timedelta(days=7),
                "status": "pending",
                "failures": 0,
            }
        },
        return_document=ReturnDocument.AFTER,
        projection={"payload": 1},
    )
    return job["payload"]


class JobLease:
    def __init__(self, document):
        self.document = document

    async def save(self, **fields):
        selector = {"_id": self.document["_id"], "owner": self.document["owner"]}
        result = await _jobs.update_one(selector, {"$set": fields})
        if not result.matched_count:
            raise RuntimeError("Telegram job lease was lost")
        self.document.update(fields)


async def _run_slice(client, runners):
    now = _now()
    doc = await _jobs.find_one_and_update(
        {"bot_id": bot_id(client), "status": "pending", "ready_at": {"$lte": now}},
        {"$set": {"owner": uuid4().hex, "ready_at": now + timedelta(seconds=_LEASE)}},
        sort=[("ready_at", 1), ("_id", 1)],
        return_document=ReturnDocument.AFTER,
    )
    if not doc:
        return
    lease = JobLease(doc)
    run, finish = runners[doc["kind"]]
    try:
        completed = False
        if doc["deadline"] > now:
            async with asyncio.timeout(_SLICE):
                completed = await run(client, lease)
    except (OutboundBusy, FloodWait) as error:
        ready = _now() + timedelta(seconds=max(1, error.value))
        await lease.save(ready_at=min(ready, doc["deadline"]))
        return
    except TimeoutError:
        await lease.save(ready_at=_now() + timedelta(seconds=5))
        return
    except Exception:
        LOGGER.exception("Telegram job failed: %s", doc["_id"])
        failures = doc["failures"] + 1
        if failures < 3:
            await lease.save(failures=failures, ready_at=_now() + timedelta(seconds=30))
            return
        completed = False
    if completed is None:
        await lease.save(failures=0, ready_at=_now())
        return
    await lease.save(
        status="done" if completed else "failed",
        expires_at=_now() + timedelta(days=7),
    )
    try:
        async with asyncio.timeout(15):
            await finish(client, lease, completed)
    except Exception:
        LOGGER.exception("Could not deliver Telegram job result: %s", doc["_id"])


async def telegram_jobs_loop(main):
    from Emilia.services.clone_broadcast import finish_broadcast, run_broadcast
    from Emilia.services.clone_runtime import clone_manager
    from Emilia.services.federation_jobs import finish_propagation, run_propagation

    runners = {
        "clone_broadcast": (run_broadcast, finish_broadcast),
        "federation_ban": (run_propagation, finish_propagation),
    }
    active = {}
    previous_bot = 0
    try:
        while True:
            clients = {bot_id(main): main} if main.is_connected else {}
            clients.update(
                {
                    key: info["client"]
                    for key, info in clone_manager.clones.items()
                    if info["state"] == "running" and info["client"].is_connected
                }
            )
            for key, task in tuple(active.items()):
                if task.done():
                    try:
                        task.result()
                    except Exception:
                        LOGGER.exception("Telegram job worker failed (bot=%s)", key)
                    del active[key]
            capacity = 8 - len(active)
            available = list(clients.keys() - active.keys())
            if capacity and available:
                try:
                    ready = await _jobs.distinct(
                        "bot_id",
                        {
                            "bot_id": {"$in": available},
                            "status": "pending",
                            "ready_at": {"$lte": _now()},
                        },
                    )
                except PyMongoError:
                    LOGGER.exception("Could not read pending Telegram jobs")
                    await asyncio.sleep(10)
                    continue
                for key in sorted(ready, key=lambda bot: (bot <= previous_bot, bot))[:capacity]:
                    active[key] = asyncio.create_task(_run_slice(clients[key], runners))
                    previous_bot = key
            await asyncio.sleep(2)
    finally:
        for task in active.values():
            task.cancel()
        await asyncio.gather(*active.values(), return_exceptions=True)
