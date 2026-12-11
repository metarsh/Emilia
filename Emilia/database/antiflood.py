from Emilia.application import db
from Emilia.database.common import atomic_upsert
from Emilia.utils.cache import SimpleCache

DB = db.antiflood_chats
flood_status_cache = SimpleCache(default_ttl=60, namespace="antiflood_status")
flood_settings_cache = SimpleCache(default_ttl=300, namespace="antiflood_settings")


async def flood_limits(chat_id: int):
    """Return the cached limits, punishment, deletion setting and timer mode."""
    cache_key = f"antiflood_settings:{chat_id}"

    # Try Cache (L1 + L2)
    cached_data = await flood_settings_cache.get(cache_key)
    if cached_data:
        return cached_data

    # Fetch from Mongo (L3)
    limit = await DB.find_one({"chat_id": chat_id})
    if not limit:
        # Default values. timed_on is False by default if not set.
        result = (10, 10, 10, "ban", "yes", None, False)
    else:
        chat_limit = int(limit.get("limit", 10))
        timed_limit = int(limit.get("timed_limit", 10))
        timed_duration = int(limit.get("timed_duration", 10))
        action = limit.get("action", "ban")
        clear_flood = limit.get("clear", "yes")
        timed_on = limit.get("timed_status", "off") == "on"

        duration = limit.get("time") if action in {"tban", "tmute"} else None
        result = (chat_limit, timed_limit, timed_duration, action, clear_flood, duration, timed_on)

    # Set Cache
    await flood_settings_cache.set(cache_key, result, ttl=300)
    return result


async def check_flood_on_cached(chat_id: int) -> bool:
    k = f"flood_on:{chat_id}"
    v = await flood_status_cache.get(k)
    if v is not None:
        return v
    on = await check_flood_on(chat_id)
    await flood_status_cache.set(k, on, ttl=60)
    return on


async def check_flood_on(chat_id: int):
    settings = await DB.find_one({"chat_id": chat_id}, {"status": 1})
    return bool(settings and "status" in settings and settings["status"] != "off")


async def update_flood_settings(chat_id: int, **settings):
    await atomic_upsert(DB, {"chat_id": chat_id}, {"$set": settings})
    await flood_settings_cache.delete(f"antiflood_settings:{chat_id}")
    if "status" in settings:
        await flood_status_cache.set(f"flood_on:{chat_id}", settings["status"] == "on", ttl=60)
