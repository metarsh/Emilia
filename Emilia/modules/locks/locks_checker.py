import re

from pyrogram import Client, enums, filters

from Emilia.database.approval import is_approved
from Emilia.database.locks import get_allowlist as _get_allowlist_cached
from Emilia.database.locks import get_locks as _get_locks_cached
from Emilia.database.locks import lockwarns_db as _get_lockwarns
from Emilia.locales import tr
from Emilia.modules.locks.lock_map import LocksMap as Lock
from Emilia.modules.warnings.warn import warn
from Emilia.utils.allowlist import (
    extract_message_urls,
    is_telegram_invite_url,
    normalize_allowlist_url,
    sender_is_allowlisted,
)
from Emilia.utils.chat_status import (
    can_restrict_member,
    check_bot,
    get_chat_member_cached,
    member_has_permission,
    member_is_present,
)
from Emilia.utils.client_context import bot_id
from Emilia.utils.content_scan import scan_content
from Emilia.utils.custom_emoji import extract_emojipack_tokens
from Emilia.utils.forward_origin import fwd_chat, fwd_date, fwd_user
from Emilia.utils.linked_chat import is_linked_forward
from Emilia.utils.message_actor import actor_id, actor_user, is_anonymous_admin, sender_entity
from Emilia.utils.restrictions import kick_member

PHONE_REGEX = re.compile(r"[\+\(]?[1-9][0-9 .\-\(\)]{8,}[0-9]")
EMAIL_REGEX = re.compile(r"[a-z0-9\.\-+_]+@[a-z0-9\.\-+_]+\.[a-z]+", re.IGNORECASE)
# RTL heuristic: any char within known RTL unicode ranges (excluding variation selectors like U+FE0F)
RTL_CHAR_REGEX = re.compile(r"[\u0590-\u08FF\uFB1D-\uFDFD\uFE70-\uFEFC]")


_MESSAGE_FIELDS = {
    Lock.rich: "rich_message",
    Lock.checklist: "checklist",
    Lock.widget: "widget",
    Lock.livephoto: "live_photo",
    Lock.album: "media_group_id",
    Lock.audio: "audio",
    Lock.button: "reply_markup",
    Lock.contact: "contact",
    Lock.document: "document",
    Lock.emojigame: "dice",
    Lock.game: "game",
    Lock.gif: "animation",
    Lock.location: "location",
    Lock.photo: "photo",
    Lock.poll: "poll",
    Lock.sticker: "sticker",
    Lock.video: "video",
    Lock.videonote: "video_note",
    Lock.voice: "voice",
}
_CONTENT_LOCKS = tuple(
    lock
    for lock in Lock
    if Lock.album.value <= lock.value <= Lock.voice.value or lock in _MESSAGE_FIELDS
)
_ENTITY_LOCKS = {
    Lock.spoiler: {enums.MessageEntityType.SPOILER},
    Lock.format: {
        enums.MessageEntityType.BOLD,
        enums.MessageEntityType.ITALIC,
        enums.MessageEntityType.UNDERLINE,
        enums.MessageEntityType.STRIKETHROUGH,
        enums.MessageEntityType.BLOCKQUOTE,
    },
    Lock.code: {enums.MessageEntityType.CODE, enums.MessageEntityType.PRE},
}


@Client.on_edited_message(filters.group | filters.channel, group=4)
@Client.on_message(
    filters.all & (filters.group | filters.channel) | filters.new_chat_members, group=4
)
async def locks_checker(client, message):
    chat_id = message.chat.id
    enabled = set(await _get_locks_cached(chat_id))
    if not enabled:
        return

    data = scan_content(message)
    text = "\n".join(data.texts)
    for lock in _CONTENT_LOCKS:
        if lock.value not in enabled:
            continue
        field = _MESSAGE_FIELDS.get(lock)
        if field is not None:
            matches = getattr(message, field, None) or field in data.kinds
        elif lock is Lock.bot:
            if await _handle_joined_bots(client, message):
                return
            continue
        elif lock is Lock.comment:
            if await _delete_unjoined_comment(client, message):
                return
            continue
        elif lock is Lock.command:
            matches = any(
                entity.type == enums.MessageEntityType.BOT_COMMAND and entity.offset == 0
                for entity in message.entities or ()
            )
        elif lock is Lock.email:
            matches = EMAIL_REGEX.search(text)
        elif lock is Lock.forward:
            matches = fwd_date(message) and await _not_allowlisted(chat_id, sender_entity(message))
        elif lock is Lock.forwardchannel:
            chat = fwd_chat(message)
            matches = (
                chat
                and chat.type == enums.ChatType.CHANNEL
                and await _not_allowlisted(chat_id, chat)
            )
        elif lock in (Lock.forwardbot, Lock.forwarduser):
            user = fwd_user(message)
            matches = user and bool(user.is_bot) == (lock is Lock.forwardbot)
        elif lock is Lock.inline:
            matches = message.via_bot and await _not_allowlisted(chat_id, message.via_bot)
        elif lock is Lock.invitelink:
            matches = any(is_telegram_invite_url(url) for url in extract_message_urls(message))
        elif lock is Lock.phone:
            matches = PHONE_REGEX.search(text)
        elif lock is Lock.rtl:
            matches = text and not text.isdigit() and RTL_CHAR_REGEX.search(text)
        elif lock is Lock.text:
            matches = text
        elif lock is Lock.url:
            matches = await _has_disallowed_url(chat_id, message)
        else:
            continue
        if matches:
            return await lock_action(client, message, action=lock.value)

    if Lock.emojicustom.value in enabled:
        packs = await extract_emojipack_tokens(client, message)
        if packs and set(packs).difference(await _get_allowlist_cached(chat_id)):
            return await lock_action(client, message, action=Lock.emojicustom.value)

    entity_locks = [lock for lock in _ENTITY_LOCKS if lock.value in enabled]
    if entity_locks:
        for lock in entity_locks:
            if any(kind.name.lower() in data.kinds for kind in _ENTITY_LOCKS[lock]):
                return await lock_action(client, message, action=lock.value)


async def _not_allowlisted(chat_id, sender):
    return not sender_is_allowlisted(sender, await _get_allowlist_cached(chat_id))


async def _has_disallowed_url(chat_id, message):
    urls = extract_message_urls(message)
    if not urls:
        return False
    allowlist = await _get_allowlist_cached(chat_id)
    if not allowlist:
        return True
    allowed = {normalize_allowlist_url(item) for item in allowlist if isinstance(item, str)}
    return any(normalize_allowlist_url(url) not in allowed for url in urls)


async def _handle_joined_bots(client, message):
    chat_id = message.chat.id
    new_bots = [
        member
        for member in (message.new_chat_members or [])
        if member and member.is_bot and member.id != bot_id(client)
    ]
    if not new_bots:
        return False
    if await _lock_exempt(message) or not await check_bot(
        message, privileges=["can_delete_messages", "can_restrict_members"]
    ):
        return True
    if actor_user(message) is not None and await _get_lockwarns(chat_id):
        await warn(client, message, tr("locks_checker.bot_locked_chat"), warn_user=message)
    for new_bot in new_bots:
        if await can_restrict_member(message, new_bot.id):
            await kick_member(client, chat_id, new_bot.id, chat_type=message.chat.type)
    await message.delete()
    return True


async def _delete_unjoined_comment(client, message):
    user = actor_user(message)
    if user is None or not await is_linked_forward(client, message.reply_to_message):
        return False
    member = await get_chat_member_cached(client, message.chat.id, user.id, fresh=True)
    if member_is_present(member) or not await check_bot(
        message, privileges="can_delete_messages", silent=True
    ):
        return False
    await message.delete()
    return True


async def lock_action(client, message, action: int):
    lock_name = Lock(action).name
    if await _lock_exempt(message):
        return
    bot_member = await get_chat_member_cached(
        client, message.chat.id, bot_id(client), fresh=True, strict=True
    )
    if not member_has_permission(bot_member, "can_delete_messages"):
        return
    if (
        actor_user(message) is not None
        and member_has_permission(bot_member, "can_restrict_members")
        and await _get_lockwarns(message.chat.id)
    ):
        reason = tr("locks_checker.locked_chat", lock_name=lock_name)
        await warn(client, message, reason, warn_user=message)
    await message.delete()


async def _lock_exempt(message):
    if is_anonymous_admin(message) or await is_approved(message.chat.id, actor_id(message)):
        return True
    user = actor_user(message)
    return user is not None and not await can_restrict_member(message, user.id)
