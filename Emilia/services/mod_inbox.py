"""Private moderation queue, isolated per bot and group."""

from datetime import UTC, datetime

from pymongo.errors import DuplicateKeyError
from pyrogram.enums import ChatMembersFilter, ChatMemberStatus
from pyrogram.errors import BadRequest, FloodWait, Forbidden
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from Emilia.application import LOGGER, db, redis_client
from Emilia.services.outbound import automatic_send
from Emilia.utils.chat_status import get_chat_member_cached, member_is_admin
from Emilia.utils.client_context import bot_id, bot_username
from Emilia.utils.tasks import spawn


async def authorized(client, chat_id, user_id, *, appeal=False):
    member = await get_chat_member_cached(client, chat_id, user_id, fresh=True)
    if appeal:
        return getattr(member, "status", None) in {
            ChatMemberStatus.BANNED,
            ChatMemberStatus.RESTRICTED,
        }
    return member_is_admin(member)


def scope(client, chat_id):
    return {"bot_id": bot_id(client), "chat_id": chat_id, "open": True}


async def submit(client, chat_id, author_id, *, message_id=None, reason="", target_id=None):
    key = {
        **scope(client, chat_id),
        "item": f"report:{message_id}" if message_id else f"appeal:{author_id}",
    }
    try:
        result = await db.moderation_inbox.update_one(
            key,
            {
                "$setOnInsert": {
                    "author_id": author_id,
                    "message_id": message_id,
                    "target_id": target_id,
                    "reason": reason,
                    "created_at": datetime.now(UTC),
                }
            },
            upsert=True,
        )
    except DuplicateKeyError:
        return False
    if result.upserted_id is None:
        return False
    spawn(_notify(client, chat_id), name=f"inbox:{bot_id(client)}:{chat_id}")
    return True


async def _notify(client, chat_id):
    # One nudge per group every five minutes. The queue survives missed alerts.
    if not await redis_client.set(f"inbox:notice:{bot_id(client)}:{chat_id}", "1", nx=True, ex=300):
        return
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Review privately",
                    url=f"https://t.me/{bot_username(client)}?start=inbox_{chat_id}",
                )
            ]
        ]
    )
    try:
        async for member in client.get_chat_members(
            chat_id, filter=ChatMembersFilter.ADMINISTRATORS
        ):
            if member.user and not member.user.is_bot:
                try:
                    await automatic_send(
                        client,
                        member.user.id,
                        "inbox",
                        client.send_message,
                        member.user.id,
                        "Your moderation inbox has a new item.",
                        reply_markup=keyboard,
                    )
                except (BadRequest, Forbidden):
                    LOGGER.debug("Admin DMs unavailable for inbox notice")
    except (BadRequest, Forbidden, FloodWait):
        LOGGER.info("Inbox notice deferred until admins open /inbox")


async def next_case(client, chat_id):
    return await db.moderation_inbox.find_one(scope(client, chat_id), sort=[("_id", 1)])


async def resolve(client, chat_id, admin_id, case_id):
    return await db.moderation_inbox.find_one_and_update(
        {**scope(client, chat_id), "_id": case_id},
        {"$set": {"open": False, "closed_by": admin_id, "closed_at": datetime.now(UTC)}},
    )
