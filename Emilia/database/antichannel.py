from Emilia.application import db
from Emilia.database.common import atomic_upsert

antichanneldb = db.antichannel


async def antichannelmode_on(chat_id: int):
    return await atomic_upsert(antichanneldb, {"chat_id": chat_id}, {"$set": {"chat_id": chat_id}})


async def antichannelmode_off(chat_id: int):
    return await antichanneldb.delete_one({"chat_id": chat_id})


async def isModOn(chat_id: int) -> bool:
    return bool(await antichanneldb.find_one({"chat_id": chat_id}, {"_id": 1}))
