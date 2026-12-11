# log channels to monitor your group activities

from Emilia.application import db
from Emilia.database.common import atomic_upsert
from Emilia.utils.cache import SimpleCache

log_channels = db.logchannels
_log_channel_cache = SimpleCache(default_ttl=300, namespace="logchannels")


async def _load_log_channel(chat_id):
    doc = await log_channels.find_one({"chat_id": chat_id}, {"_id": 0, "channel_id": 1})
    channel = (doc or {}).get("channel_id")
    return "none" if channel is None else channel


async def get_log_channel_id(chat_id):
    value = await _log_channel_cache.get_or_load(
        f"logch:{chat_id}", lambda: _load_log_channel(chat_id)
    )
    return None if value == "none" else value


async def set_log_db(chat_id, channel_id, channel_title):
    await atomic_upsert(
        log_channels,
        {"chat_id": chat_id},
        {
            "$set": {
                "channel_id": channel_id,
                "channel_title": channel_title,
                "categories": {
                    "settings": True,
                    "admin": True,
                    "user": True,
                    "automated": True,
                    "reports": True,
                    "other": True,
                },
            }
        },
    )
    await _invalidate_log_channel_cache(chat_id)


async def unset_log_db(chat_id):
    await log_channels.delete_one({"chat_id": chat_id})
    await _invalidate_log_channel_cache(chat_id)


async def _invalidate_log_channel_cache(chat_id):
    await _log_channel_cache.delete(f"logch:{chat_id}")


async def get_set_channel(chat_id):
    doc = await log_channels.find_one({"chat_id": chat_id}, {"_id": 0, "channel_title": 1})
    return doc.get("channel_title") if doc else None
