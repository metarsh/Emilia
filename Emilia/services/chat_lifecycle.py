import asyncio
from time import time
from weakref import WeakValueDictionary

from pymongo import ReturnDocument
from pyrogram.errors import ChannelPrivate, UserNotParticipant

from Emilia.database.common import atomic_find_one_and_update, atomic_upsert
from Emilia.utils.client_context import bot_id

_locks: WeakValueDictionary[tuple[int, int], asyncio.Lock] = WeakValueDictionary()


def chat_lock(client, chat_id):
    key = (bot_id(client), chat_id)
    return _locks.setdefault(key, asyncio.Lock())


def _state_key(client, chat_id):
    return f"{bot_id(client)}:{chat_id}"


def _collection():
    from Emilia.application import db

    return db.chat_lifecycle


async def read_state(client, chat_id):
    return await _collection().find_one({"_id": _state_key(client, chat_id)})


async def record_membership(client, chat_id, *, present, can_restrict=False, observed_at=None):
    # Advance the generation only once per departure, even if both the
    # write guard and the membership update report it.
    generation = {"$ifNull": ["$departure", 0]}
    changes = {
        "present": present,
        "checked_at": time(),
        "can_restrict": can_restrict,
        "departure": generation
        if present
        else {
            "$cond": [
                {"$eq": ["$present", False]},
                generation,
                {"$add": [generation, 1]},
            ]
        },
    }
    selector = {"_id": _state_key(client, chat_id)}
    if observed_at is not None:
        changes["last_event_at"] = observed_at
        current = {"$gte": [observed_at, {"$ifNull": ["$last_event_at", 0]}]}
        state = await atomic_find_one_and_update(
            _collection(),
            selector,
            [
                {
                    "$set": {
                        field: {"$cond": [current, value, f"${field}"]}
                        for field, value in changes.items()
                    }
                }
            ],
            return_document=ReturnDocument.AFTER,
        )
        return state["last_event_at"] == observed_at
    await atomic_upsert(
        _collection(),
        selector,
        [{"$set": changes}],
    )
    return True


async def reconcile_membership(client, chat_id):
    from Emilia.utils.chat_status import member_has_permission, member_is_present

    try:
        member = await client.get_chat_member(chat_id, "me")
    except (ChannelPrivate, UserNotParticipant):
        await record_membership(client, chat_id, present=False)
    else:
        if member is not None:
            await record_membership(
                client,
                chat_id,
                present=member_is_present(member),
                can_restrict=member_has_permission(member, "can_restrict_members"),
            )
    return await read_state(client, chat_id)


async def delivery_state(client, chat_id):
    state = await read_state(client, chat_id)
    if state is None or time() - state.get("checked_at", 0) >= 6 * 60 * 60:
        return await reconcile_membership(client, chat_id)
    return state


def allows_delivery(state, generation):
    return bool(state and state["present"] and generation == state["departure"])


async def record_destination_failure(client, chat_id, error):
    if isinstance(error, (ChannelPrivate, UserNotParticipant)):
        await record_membership(client, chat_id, present=False)
        return True
    return False
