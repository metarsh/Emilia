# warnings a user has recieved in a group chat

from enum import Enum

from Emilia.application import db
from Emilia.database.common import atomic_upsert, next_sequence
from Emilia.locales import tr
from Emilia.services.mutations import mutation_claim

warn_settings = db.warn_settings
user_warnings = db.user_warnings


class WarnModeMap(Enum):
    Ban = 1
    Kick = 2
    Mute = 3
    Tban = 4
    Tmute = 5


async def warn_db(chat_id, admin_id, user_id, reason):
    warn_id = await next_sequence(db.counters, f"warn:{chat_id}:{user_id}")
    await user_warnings.insert_one(
        {
            "chat_id": chat_id,
            "user_id": user_id,
            "admin_id": admin_id,
            "reason": reason,
            "warn_id": warn_id,
        }
    )
    return warn_id


async def warn_limit(chat_id):
    warn_data = await warn_settings.find_one({"chat_id": chat_id}, {"_id": 0, "warn_limit": 1})
    return (warn_data or {}).get("warn_limit", 3)


async def warning_registration(chat_id, user_id, warning_id):
    cursor = await user_warnings.aggregate(
        [
            {"$match": {"chat_id": chat_id, "user_id": user_id}},
            {
                "$group": {
                    "_id": None,
                    "count": {"$sum": 1},
                    "present": {"$max": {"$eq": ["$warn_id", warning_id]}},
                }
            },
        ]
    )
    async for state in cursor:
        return state["count"], state["present"]
    return 0, False


async def remove_warn(chat_id, user_id, warn_id):
    async with warning_claim(chat_id, user_id):
        result = await user_warnings.delete_one(
            {"chat_id": chat_id, "user_id": user_id, "warn_id": warn_id}
        )
    return bool(result.deleted_count)


def warning_claim(chat_id, user_id):
    return mutation_claim(db.workflow_claims, f"warn:{chat_id}:{user_id}")


async def set_warn_mode_db(chat_id, warn_mode, time=None):
    await atomic_upsert(
        warn_settings,
        {"chat_id": chat_id},
        {"$set": {"warn_mode": {"warn_mode": warn_mode, "warn_time": time}}},
    )


def _warn_mode(doc):
    mode = (doc or {}).get("warn_mode") or {}
    return mode.get("warn_mode", 1), mode.get("warn_time")


async def get_warn_settings(chat_id):
    doc = (
        await warn_settings.find_one(
            {"chat_id": chat_id}, {"_id": 0, "warn_limit": 1, "warn_mode": 1}
        )
        or {}
    )
    return doc.get("warn_limit", 3), _warn_mode(doc)


async def get_all_warn_reason(chat_id, user_id) -> list:
    return format_warn_reasons(await get_warn_history(chat_id, user_id))


async def get_warn_history(chat_id, user_id):
    warns = user_warnings.find(
        {"chat_id": chat_id, "user_id": user_id}, {"warn_id": 1, "reason": 1}
    ).sort("warn_id", 1)
    return [warn async for warn in warns]


def format_warn_reasons(warns):
    fallback = tr("warnings.reason_wasn_t_given")
    return [f"{warn.get('warn_id')}. {warn.get('reason') or fallback}\n" for warn in warns]


async def remove_warn_batch(chat_id, user_id, document_ids):
    await user_warnings.delete_many(
        {"chat_id": chat_id, "user_id": user_id, "_id": {"$in": document_ids}}
    )


async def reset_user_warns(chat_id, user_id):
    async with warning_claim(chat_id, user_id):
        result = await user_warnings.delete_many({"chat_id": chat_id, "user_id": user_id})
    return result.deleted_count


async def reset_all_warns_db(chat_id):
    await user_warnings.delete_many({"chat_id": chat_id})


async def set_warn_limit_db(chat_id, warn_limit):
    await atomic_upsert(warn_settings, {"chat_id": chat_id}, {"$set": {"warn_limit": warn_limit}})
