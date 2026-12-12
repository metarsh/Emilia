import asyncio

from Emilia.application import db
from Emilia.database.antiflood import DB as ANTIFLOOD_DB
from Emilia.database.antiflood import flood_settings_cache, flood_status_cache
from Emilia.database.common import atomic_upsert
from Emilia.database.welcome import welcome
from Emilia.services.mutations import mutation_claim
from Emilia.ui.onboarding import SetupOption, SetupValues


async def get_setup(chat_id: int) -> tuple[SetupValues, bool]:
    greeting, flood = await asyncio.gather(
        welcome.find_one(
            {"chat_id": chat_id},
            {"welcome": 1, "captcha._captcha": 1, "quick_setup_done": 1},
        ),
        ANTIFLOOD_DB.find_one({"chat_id": chat_id}, {"status": 1}),
    )
    greeting = greeting or {}
    captcha = (greeting.get("captcha") or {}).get("_captcha")
    values = SetupValues(
        bool(greeting.get("welcome", True)),
        bool(flood and flood.get("status") != "off"),
        captcha is True,
    )
    configured = (
        "welcome" in greeting
        or captcha is not None
        or flood is not None
        or bool(greeting.get("quick_setup_done"))
    )
    return values, configured


async def set_antiflood(chat_id: int, enabled: bool):
    current = await ANTIFLOOD_DB.find_one({"chat_id": chat_id}) or {}
    if enabled:
        effective_limit = int(current.get("limit", 10))
        await atomic_upsert(
            ANTIFLOOD_DB,
            {"chat_id": chat_id},
            {
                "$set": {
                    "chat_id": chat_id,
                    "status": "on",
                    "limit": effective_limit,
                    "action": current.get("action", "mute"),
                    "clear": current.get("clear", "yes"),
                    "timed_status": current.get("timed_status", "off"),
                    "timed_limit": int(current.get("timed_limit", 10)),
                    "timed_duration": int(current.get("timed_duration", 10)),
                    "time": current.get("time"),
                }
            },
        )
        await flood_status_cache.set(f"flood_on:{chat_id}", True, ttl=60)
    else:
        await atomic_upsert(ANTIFLOOD_DB, {"chat_id": chat_id}, {"$set": {"status": "off"}})
        await flood_status_cache.set(f"flood_on:{chat_id}", False, ttl=60)
    await flood_settings_cache.delete(f"antiflood_settings:{chat_id}")


async def apply_setup(
    chat_id: int, baseline: SetupValues, desired: SetupValues
) -> tuple[bool, SetupValues]:
    async with mutation_claim(db.workflow_claims, f"group-setup:{chat_id}", wait=1, timeout=15):
        current, configured = await get_setup(chat_id)
        if current == desired and configured:
            return True, current
        if current != baseline:
            return False, current

        changes = desired.changes_since(current)
        if SetupOption.ANTIFLOOD in changes:
            await set_antiflood(chat_id, changes[SetupOption.ANTIFLOOD])

        flags = {"quick_setup_done": True}
        if SetupOption.WELCOME in changes:
            flags["welcome"] = changes[SetupOption.WELCOME]
        if SetupOption.CAPTCHA in changes:
            flags["captcha._captcha"] = changes[SetupOption.CAPTCHA]
        await atomic_upsert(welcome, {"chat_id": chat_id}, {"$set": flags})
        saved, _ = await get_setup(chat_id)
        return saved == desired, saved


async def apply_antiflood(chat_id: int, enabled: bool) -> bool:
    async with mutation_claim(db.workflow_claims, f"group-setup:{chat_id}", wait=1, timeout=15):
        current, _ = await get_setup(chat_id)
        if current.antiflood != enabled:
            await set_antiflood(chat_id, enabled)
        saved, _ = await get_setup(chat_id)
        return saved.antiflood
