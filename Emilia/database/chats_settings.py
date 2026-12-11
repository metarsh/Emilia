# settings related to anonymous admins, playlists, respective to group chats

from Emilia.application import db
from Emilia.database.common import atomic_upsert
from Emilia.utils.cache import anonymous_admin_cache, autoplay_cache, playmenu_cache

chats = db.chats


async def _set_flag(chat_id, field, value, cache):
    await atomic_upsert(chats, {"chat_id": chat_id}, {"$set": {field: value}})
    await cache.delete(f"{field}:{chat_id}")


async def _get_flag(chat_id, field):
    doc = await chats.find_one({"chat_id": chat_id}, {"_id": 0, field: 1})
    return doc.get(field, False) if doc else False


async def _cached_flag(chat_id, field, cache, load):
    return await cache.get_or_load(f"{field}:{chat_id}", lambda: load(chat_id))


async def anonadmin_db(chat_id, arg):
    await _set_flag(chat_id, "anon_admin", arg, anonymous_admin_cache)


async def get_anon_setting(chat_id) -> bool:
    return await _get_flag(chat_id, "anon_admin")


async def get_anon_setting_cached(chat_id) -> bool:
    return await _cached_flag(chat_id, "anon_admin", anonymous_admin_cache, get_anon_setting)


async def playmenu_db(chat_id: int, arg: bool):
    await _set_flag(chat_id, "playmenu", arg, playmenu_cache)


async def get_playmenu_setting(chat_id: int) -> bool:
    return await _get_flag(chat_id, "playmenu")


async def get_playmenu_setting_cached(chat_id: int) -> bool:
    return await _cached_flag(chat_id, "playmenu", playmenu_cache, get_playmenu_setting)


async def autoplay_db(chat_id: int, arg: bool):
    await _set_flag(chat_id, "autoplay", arg, autoplay_cache)


async def get_autoplay_setting(chat_id: int) -> bool:
    return await _get_flag(chat_id, "autoplay")


async def get_autoplay_setting_cached(chat_id: int) -> bool:
    return await _cached_flag(chat_id, "autoplay", autoplay_cache, get_autoplay_setting)
