# nightmode to lock your group chats during nights (12am to 6am)

from Emilia.application import db
from Emilia.database.common import atomic_upsert

nightdb = db.nightmode


async def nightmode_on(chat_id: int, bot_id: int, *, departure=0):
    return await atomic_upsert(
        nightdb,
        {"chat_id": chat_id},
        {
            "$set": {"chat_id": chat_id, "bot_id": bot_id, "departure": departure},
            "$unset": {"paused": ""},
        },
    )


async def nightmode_off(chat_id: int):
    return await nightdb.delete_one({"chat_id": chat_id})


async def get_nightchats(*, active_only=False, due_by=None) -> list:
    selector = {"chat_id": {"$lt": 0}}
    if active_only:
        selector["paused"] = {"$ne": True}
    if due_by is not None:
        selector["restore_after"] = {"$lte": due_by}
    cursor = nightdb.find(selector, {"_id": 0})
    chats_list = []
    async for doc in cursor:
        chats_list.append(doc)
    return chats_list
