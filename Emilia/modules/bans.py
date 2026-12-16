import html
import time
from datetime import datetime

from pyrogram import filters as pyrofilters
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode
from pyrogram.errors import MessageDeleteForbidden, RPCError
from pyrogram.types import (
    Chat,
    ReplyParameters,
)
from redis.exceptions import RedisError

from Emilia.application import LOGGER
from Emilia.application import db as xdb
from Emilia.custom_filter import command, listen
from Emilia.database.common import atomic_upsert
from Emilia.locales import tr
from Emilia.utils.admins import get_time
from Emilia.utils.chat_context import (
    GROUP_CHAT_TYPES,
    SUPERGROUP_CHAT_TYPES,
    effective_chat,
    effective_chat_id,
)
from Emilia.utils.chat_status import (
    bot_has_permission,
    can_restrict_member,
    check_user,
    get_chat_member_cached,
    member_is_present,
)
from Emilia.utils.decorators import anonadmin_checker, log_to_channel
from Emilia.utils.get_user import mention_html, resolve_target
from Emilia.utils.linked_chat import get_linked_channel
from Emilia.utils.message_actor import actor_id as sender_id
from Emilia.utils.message_actor import actor_name
from Emilia.utils.restrictions import kick_member
from Emilia.utils.time import time_converter


def _is_group(message):
    return effective_chat(message).type in GROUP_CHAT_TYPES


@log_to_channel
async def execute_operation(client, event, user_id, name, mode, reason, until):
    chat = effective_chat(event)
    deleting = mode in {"dban", "dkick"}
    rights = ["can_restrict_members", "can_delete_messages"] if deleting else "can_restrict_members"
    if not await bot_has_permission(event, privileges=rights):
        return

    action = mode.removeprefix("d").removeprefix("s")
    if action == "ban" and chat.type == ChatType.GROUP:
        action = "kick"
    if action == "kick":
        await kick_member(client, chat.id, user_id, chat_type=chat.type)
        audit, key, reason_key = "KICK", "bans.yep_has_kicked", "yep_has_kicked"
    elif action == "tban":
        await client.ban_chat_member(chat.id, user_id, until_date=until)
        audit, key, reason_key = (
            "TEMP_BAN",
            "bans.yep_has_temporarily_banned",
            "yep_has_temporarily",
        )
    elif action == "unban":
        await client.unban_chat_member(chat.id, user_id)
        audit, key, reason_key = "UNBAN", "bans.yep_can_join_group_again_they_were_unbanned", None
    else:
        await client.ban_chat_member(chat.id, user_id)
        audit, key, reason_key = "BAN", "bans.yep_has_banned", "yep_has_banned"

    if mode in {"sban", "skick"}:
        return audit, user_id, name

    values = {
        "actor_html": mention_html(sender_id(event), actor_name(event), client=client),
        "target_html": mention_html(user_id, name, client=client),
    }
    if reason_key:
        values[reason_key] = (
            tr("bans.execute_operation_reason", reason=html.escape(reason)) if reason else ""
        )
    if action == "tban":
        values["duration_text"] = get_time(max(0, int(until.timestamp() - time.time())))
    reply_to = None if deleting else (event.reply_to_message_id or event.id)
    text = tr(key, **values)
    if action == "tban":
        text += f'\nUntil <tg-time unix="{int(until.timestamp())}">{until:%d %b %H:%M %Z}</tg-time>'
    if deleting:
        try:
            await client.delete_messages(event.chat.id, event.reply_to_message_id)
        except MessageDeleteForbidden:
            text += "\n" + tr("bans.i_cannot_delete_one_of_the_messages")
    await client.send_message(
        event.chat.id,
        text,
        parse_mode=ParseMode.HTML,
        reply_parameters=ReplyParameters(message_id=reply_to) if reply_to else None,
        message_thread_id=event.message_thread_id,
    )
    return audit, user_id, name


async def _ban_target(client, event, mode):
    deleting = mode in {"dban", "dkick"}
    if deleting and not event.reply_to_message_id:
        await event.reply_text(tr("bans.you_have_to_reply_to_a_message"))
        return None
    user, reason = await resolve_target(event, allow_chats=True, reply_only=deleting)
    if not user:
        await event.reply_text(tr("errors.user_not_found"))
        return None
    if isinstance(user, Chat):
        if user.id == effective_chat_id(event):
            await event.reply_text(tr("bans.cannot_perform_this_command_on_anonymous_admins"))
            return None
        if user.type != ChatType.CHANNEL:
            await event.reply_text(tr("errors.user_not_found"))
            return None
        if effective_chat(event).type not in SUPERGROUP_CHAT_TYPES:
            await event.reply_text(tr("errors.supergroup_only"))
            return None
        if await get_linked_channel(client, effective_chat_id(event), fresh=True) == user.id:
            await event.reply_text(tr("bans.cannot_perform_this_command_on_linked_channels"))
            return None
        name = user.title
    else:
        name = user.first_name
    if not isinstance(user, Chat) and not await can_restrict_member(event, user.id):
        await event.reply_text(tr("permissions.cannot_target_admin"))
        return None
    if not isinstance(user, Chat) and mode in {"kick", "dkick", "skick", "unban"}:
        member = await get_chat_member_cached(
            client, effective_chat_id(event), user.id, fresh=True, strict=True, reuse=True
        )
        if mode == "unban":
            if member is None or member.status != ChatMemberStatus.BANNED:
                await event.reply_text(tr("bans.not_banned"))
                return None
        elif not member_is_present(member):
            await event.reply_text(tr("bans.not_in_group"))
            return None
    until: datetime | None = None
    if mode == "tban":
        duration = (reason or "").split(None, 1)
        if not duration:
            await event.reply_text(tr("bans.you_haven_t_specified_a_time_to"))
            return None
        until = await time_converter(event, duration[0])
        if until is None:
            return None
        reason = duration[1] if len(duration) == 2 else None
    return user.id, name or "User", reason or "", until


async def _ban_command(client, event, mode):
    if not _is_group(event):
        return await event.reply_text(tr("errors.group_only"))
    if mode == "unban" and effective_chat(event).type not in SUPERGROUP_CHAT_TYPES:
        return await event.reply_text(tr("errors.supergroup_only"))
    if not await check_user(event, user_id=sender_id(event), privileges="can_restrict_members"):
        return
    target = await _ban_target(client, event, mode)
    if target is None:
        return
    user_id, name, reason, until = target
    return await execute_operation(client, event, user_id, name, mode, reason, until)


@command("dban", chat_scope="group")
@anonadmin_checker
async def dban(client, event):
    return await _ban_command(client, event, "dban")


@command("ban", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def ban(client, event):
    return await _ban_command(client, event, "ban")


@command("sban", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def sban(client, event):
    return await _ban_command(client, event, "sban")


@command("dkick", chat_scope="group")
@anonadmin_checker
async def dkick(client, event):
    return await _ban_command(client, event, "dkick")


@command("kick", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def kick(client, event):
    return await _ban_command(client, event, "kick")


@command("unban", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def unban(client, event):
    return await _ban_command(client, event, "unban")


@command("skick", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def skick(client, event):
    return await _ban_command(client, event, "skick")


@command("tban", chat_scope="supergroup", allow_connected=True)
@anonadmin_checker
async def tban(client, event):
    return await _ban_command(client, event, "tban")


@command("dnd", chat_scope="group", allow_connected=True)
@anonadmin_checker
@log_to_channel
async def dnd(client, e):
    user_id = sender_id(e)
    if not await check_user(e, user_id=user_id, privileges="can_change_info"):
        return
    q = e.command[1].lower() if len(e.command) > 1 else None
    x = await xdb.dnd.find_one({"chat_id": effective_chat_id(e)})
    x = x["mode"] if x else False
    if not q:
        if not x:
            await e.reply_text(tr("bans.dnd_mode_is_currently_off_group_is"))
        else:
            await e.reply_text(tr("bans.dnd_mode_is_currently_on_bot_name"))
    elif q in ["on", "yes", "true"]:
        await atomic_upsert(xdb.dnd, {"chat_id": effective_chat_id(e)}, {"$set": {"mode": True}})
        await e.reply_text(tr("bans.dnd_mode_has_been_turned_on"))
        return "DND_ACTIVE", None, None
    elif q in ["off", "no", "false"]:
        await atomic_upsert(xdb.dnd, {"chat_id": effective_chat_id(e)}, {"$set": {"mode": False}})
        await e.reply_text(tr("bans.dnd_mode_has_been_disabled"))
        return "DND_INACTIVE", None, None
    else:
        await e.reply_text(tr("bans.expected_true_false_got", expected_true_false=q))


@listen(filters=pyrofilters.new_chat_members)
async def dndtr(client, message):
    x = await xdb.dnd.find_one({"chat_id": message.chat.id})
    x = x["mode"] if x else None
    if not x:
        return
    for user in message.new_chat_members:
        if not user or user.username or user.is_bot:
            continue
        try:
            if not await can_restrict_member(message, user.id):
                continue
            await kick_member(client, message.chat.id, user.id, chat_type=message.chat.type)
        except (RPCError, RedisError, OSError):
            LOGGER.warning(
                "DND failed to kick user %s in %s", user.id, message.chat.id, exc_info=True
            )
