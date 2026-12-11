from pymongo import ReturnDocument

from Emilia.application import db
from Emilia.database.common import atomic_find_one_and_update, atomic_upsert

pin = db.pin


async def cleanlinked_db(chat_id: int, cleanlinked: bool) -> bool:
    """Set deletion policy and return whether it displaced an active unpin policy."""
    selector = {"chat_id": chat_id}
    if not cleanlinked:
        await atomic_upsert(pin, selector, {"$set": {"cleanlinked": False}})
        return False
    previous = await atomic_find_one_and_update(
        pin,
        selector,
        {"$set": {"cleanlinked": True, "antichannelpin": False}},
        return_document=ReturnDocument.BEFORE,
        projection={"antichannelpin": 1},
    )
    return bool((previous or {}).get("antichannelpin"))


async def get_cleanlinked(chat_id: int) -> bool:
    doc = await pin.find_one({"chat_id": chat_id}, {"_id": 0, "cleanlinked": 1})
    return bool(doc.get("cleanlinked")) if doc else False


async def antichannelpin_db(chat_id: int, antichannelpin: bool) -> bool:
    """Reject enabling when the chat atomically observes that deletion is active."""
    selector = {"chat_id": chat_id}
    if not antichannelpin:
        await atomic_upsert(pin, selector, {"$set": {"antichannelpin": False}})
        return True
    previous = await atomic_find_one_and_update(
        pin,
        selector,
        [{"$set": {"antichannelpin": {"$cond": ["$cleanlinked", "$antichannelpin", True]}}}],
        return_document=ReturnDocument.BEFORE,
        projection={"cleanlinked": 1},
    )
    return not bool((previous or {}).get("cleanlinked"))


async def get_antichannelpin(chat_id: int) -> bool:
    doc = await pin.find_one({"chat_id": chat_id}, {"_id": 0, "antichannelpin": 1})
    return bool(doc.get("antichannelpin")) if doc else False
