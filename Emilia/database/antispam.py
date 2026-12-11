from Emilia.application import db
from Emilia.database.common import atomic_upsert

_opt_outs = db.vanitas


async def is_antispam_enabled(chat_id: int) -> bool:
    return await _opt_outs.find_one({"chat_id": chat_id}, {"_id": 1}) is None


async def set_antispam_enabled(chat_id: int, enabled: bool) -> None:
    selector = {"chat_id": chat_id}
    if enabled:
        await _opt_outs.delete_one(selector)
    else:
        await atomic_upsert(_opt_outs, selector, {"$setOnInsert": selector})
