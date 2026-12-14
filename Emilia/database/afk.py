# away from keyboard (/afk commands)

import time

from Emilia.application import db
from Emilia.database.common import atomic_upsert
from Emilia.utils.cache import SimpleCache

_afk_cache = SimpleCache(45, "afk_status")

afk_collection = db.afk


async def set_afk(user_id: int, first_name="User", reason=None):
    await atomic_upsert(
        afk_collection,
        {"user_id": user_id},
        {"$set": {"first_name": first_name, "reason": reason, "time": time.time()}},
    )
    await _afk_cache.invalidate_after_write(user_id)


async def unset_afk(user_id):
    await afk_collection.delete_one({"user_id": user_id})
    await _afk_cache.invalidate_after_write(user_id)


async def is_afk(user_id):
    return bool(await afk_collection.find_one({"user_id": user_id}, {"_id": 1}))


async def get_afk_user(user_id):
    return await _afk_cache.get_or_load(
        user_id,
        lambda: afk_collection.find_one(
            {"user_id": user_id}, {"_id": 0, "user_id": 1, "first_name": 1, "time": 1, "reason": 1}
        ),
    )
