from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from pymongo.errors import PyMongoError
from pyrogram.errors import (
    ChannelInvalid,
    ChannelPrivate,
    ChatAdminRequired,
    ChatIdInvalid,
    ChatNotModified,
    RPCError,
    UserNotParticipant,
)
from pyrogram.types import (
    ChatPermissions,
)

from Emilia.application import LOGGER
from Emilia.config import Config
from Emilia.database.nightmode import (
    get_nightchats,
    nightdb,
)
from Emilia.locales import tr
from Emilia.services.chat_lifecycle import allows_delivery, chat_lock, read_state
from Emilia.services.chat_permissions import chat_permissions_claim, group_lock_active
from Emilia.services.outbound import automatic_send
from Emilia.utils.chat_status import member_has_permission
from Emilia.utils.client_context import bot_id
from Emilia.utils.errors import report_error
from Emilia.utils.write_guard import MUTED_CHAT_ERRORS

_UNAVAILABLE = (
    ChannelInvalid,
    ChannelPrivate,
    ChatAdminRequired,
    ChatIdInvalid,
    UserNotParticipant,
)

CLOSE_CHAT = ChatPermissions(
    can_send_messages=False,
    can_send_audios=False,
    can_send_documents=False,
    can_send_photos=False,
    can_send_videos=False,
    can_send_video_notes=False,
    can_send_voice_notes=False,
    can_send_other_messages=False,
    can_send_polls=False,
    can_change_info=False,
    can_add_web_page_previews=False,
    can_pin_messages=False,
    can_invite_users=False,
    can_react_to_messages=False,
    can_edit_tag=False,
    can_manage_topics=False,
)


def _nightmode_client(main, chat):
    owner = chat.get("bot_id", bot_id(main))
    if owner == bot_id(main):
        return main
    from Emilia.services.clone_runtime import clone_manager

    entry = clone_manager.clones.get(owner, {})
    return entry.get("client") if entry.get("state") == "running" else None


async def _can_manage_permissions(client, chat_id):
    try:
        member = await client.get_chat_member(chat_id, "me")
    except _UNAVAILABLE:
        return False
    return member_has_permission(member, "can_restrict_members")


async def nightmode_membership_changed(client, chat_id, present, can_restrict):
    if not present:
        return
    chat = await nightdb.find_one({"chat_id": chat_id})
    if not chat or chat.get("bot_id", Config.BOT_ID) != bot_id(client):
        return
    if not can_restrict:
        result = await nightdb.update_one(
            {"chat_id": chat_id, "paused": {"$ne": True}},
            {"$set": {"paused": True}},
        )
        if result.modified_count and present:
            key = (
                "nightmode.paused_locked"
                if chat.get("original_permissions")
                else "nightmode.paused"
            )
            await _notify(client, chat_id, key)
    elif chat.get("original_permissions"):
        state = await read_state(client, chat_id)
        if chat.get("paused") or (state and state["departure"] != chat.get("departure", 0)):
            # Restore an interrupted lock without opting it back into future runs.
            await _restore_night_permissions(client, {**chat, "paused": True})


async def _notify(client, chat_id, key):
    try:
        await automatic_send(
            client, chat_id, "nightmode", client.send_message, chat_id, text=tr(key)
        )
    except (*MUTED_CHAT_ERRORS, ChannelPrivate, UserNotParticipant):
        return
    except (RPCError, OSError) as error:
        await report_error("nightmode.notification", error, chat_id=chat_id)


async def _scheduled_configuration_is_current(client, chat):
    """Recheck both the schedule and departure generation under the chat lock."""
    chat_id = chat["chat_id"]
    current = await nightdb.find_one({"chat_id": chat_id}, {"_id": 0})
    if current != chat:
        return False
    state = await read_state(client, chat_id)
    return state is None or allows_delivery(state, chat.get("departure", 0))


async def start_nightmode(main):
    for chat in await get_nightchats(active_only=True):
        if chat.get("paused") or chat.get("original_permissions"):
            continue
        client = _nightmode_client(main, chat)
        if client is None:
            continue
        chat_id = chat["chat_id"]
        try:
            async with chat_lock(client, chat_id), chat_permissions_claim(chat_id):
                await _close_night_group(client, chat)
        except (PyMongoError, OSError) as error:
            await report_error("nightmode.permission_claim", error, chat_id=chat_id)


async def _close_night_group(client, chat):
    chat_id = chat["chat_id"]
    if not await _scheduled_configuration_is_current(client, chat):
        return
    try:
        if await group_lock_active(client, chat_id):
            return
        if not await _can_manage_permissions(client, chat_id):
            raise ChatAdminRequired()
        current = await client.get_chat(chat_id)
        if current is None:
            raise ChannelInvalid()
        if current.permissions is None:
            raise ValueError("Cannot save the group's current permissions")
    except _UNAVAILABLE as error:
        await nightdb.update_one(
            {"chat_id": chat_id, "original_permissions": {"$exists": False}},
            {"$set": {"paused": True}},
        )
        LOGGER.warning("Night Mode paused for %s: %s", chat_id, error)
        return
    except (RPCError, OSError, ValueError) as error:
        await report_error("nightmode.check", error, chat_id=chat_id)
        return

    permissions = {
        key: value
        for key, value in vars(current.permissions).items()
        if key.startswith("can_") and key != "can_send_media_messages"
    }
    try:
        saved = await nightdb.update_one(
            {
                "chat_id": chat_id,
                "paused": {"$ne": True},
                "original_permissions": {"$exists": False},
            },
            {
                "$set": {
                    "original_permissions": permissions,
                    "restore_after": _next_opening(),
                }
            },
        )
        if not saved.modified_count:
            return
        await client.set_chat_permissions(chat_id, CLOSE_CHAT)
        await _notify(client, chat_id, "nightmode.nightmode_12_am_has_been_started_closing")
    except _UNAVAILABLE as error:
        await nightdb.update_one({"chat_id": chat_id}, {"$set": {"paused": True}})
        await report_error("nightmode.close_blocked", error, chat_id=chat_id)
    except (RPCError, PyMongoError, OSError) as error:
        await report_error("nightmode.close", error, chat_id=chat_id)


def _next_opening():
    now = datetime.now(ZoneInfo(Config.TIMEZONE))
    opens = datetime.combine(now.date(), time(hour=6, minute=1), tzinfo=now.tzinfo)
    if opens <= now:
        opens += timedelta(days=1)
    return opens.astimezone(UTC)


async def _restore_night_permissions(client, chat):
    chat_id = int(chat["chat_id"])
    async with chat_permissions_claim(chat_id):
        latest = await nightdb.find_one({"chat_id": chat_id})
        if not latest or not latest.get("original_permissions"):
            return False
        if (
            latest.get("bot_id", Config.BOT_ID) != bot_id(client)
            or latest.get("restore_after") != chat.get("restore_after")
            or latest["original_permissions"] != chat["original_permissions"]
        ):
            return False
        return await _apply_night_restore(client, latest)


async def _apply_night_restore(client, chat):
    permissions = chat.get("original_permissions")
    if not permissions:
        return False
    chat_id = int(chat["chat_id"])
    current = await client.get_chat(chat_id)
    if not current or current.permissions is None:
        raise ChannelInvalid()
    already_open = any(
        value is True
        for key, value in vars(current.permissions).items()
        if key.startswith("can_send_") and key != "can_send_media_messages"
    )
    if not already_open:
        changed_while_closed = {
            key: True
            for key, value in vars(current.permissions).items()
            if key.startswith("can_") and value is True and key != "can_send_media_messages"
        }
        try:
            await client.set_chat_permissions(
                chat_id, ChatPermissions(**(permissions | changed_while_closed))
            )
        except ChatNotModified:
            pass
    await nightdb.update_one(
        {"chat_id": chat_id},
        {"$unset": {"original_permissions": "", "restore_blocked": "", "restore_after": ""}},
    )
    return not already_open


async def close_nightmode(main, *, due_by=None):
    chats = (
        await get_nightchats(active_only=True)
        if due_by is None
        else await get_nightchats(active_only=True, due_by=due_by)
    )
    for chat in chats:
        if chat.get("paused") or not chat.get("original_permissions"):
            continue
        client = _nightmode_client(main, chat)
        if client is None:
            continue
        chat_id = chat["chat_id"]
        async with chat_lock(client, chat_id):
            if not await _scheduled_configuration_is_current(client, chat):
                continue
            try:
                if not await _restore_night_permissions(client, chat):
                    continue
                await _notify(client, chat_id, "nightmode.nightmode_6_am_has_been_closed_opening")
            except _UNAVAILABLE as error:
                # Keep the snapshot for the rights-restored update or an admin enabling it again.
                await nightdb.update_one({"chat_id": chat_id}, {"$set": {"paused": True}})
                await report_error("nightmode.restore_blocked", error, chat_id=chat_id)
            except (RPCError, PyMongoError, OSError, TimeoutError) as error:
                await report_error("nightmode.restore", error, chat_id=chat_id)


async def recover_due_restores():
    from Emilia.application import pgram

    await close_nightmode(pgram, due_by=datetime.now(UTC))
