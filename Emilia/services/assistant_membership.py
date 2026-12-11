import asyncio
import logging
from datetime import UTC, datetime, timedelta

from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import (
    ChannelPrivate,
    ChannelsTooMuch,
    ChatAdminRequired,
    FloodWait,
    InviteRequestSent,
    PeerIdInvalid,
    RPCError,
    UserAlreadyParticipant,
    UserBannedInChannel,
    UserChannelsTooMuch,
    UserIdInvalid,
    UserNotParticipant,
)
from pyrogram.types import (
    ChatJoinResultRequestSent,
)

from Emilia.application import pgram, redis_client
from Emilia.config import Config
from Emilia.locales import tr
from Emilia.modules.music.core.call import music_runtime
from Emilia.utils.errors import report_error

LOGGER = logging.getLogger("Emilia.modules.music.play")

# Membership lasts until someone kicks the assistant, which arrives as a chat
# update we listen for...the TTL is just a backstop for kicks we never saw.
_ASSISTANT_TTL = 3600
_ASSISTANT_FLOOD_KEY = f"{Config.CACHE_NAMESPACE}:music:{Config.BOT_ID}:assistant_link_flood"
_assistant_join_lock = asyncio.Lock()

_ASSISTANT_BANNED = tr("music.music_assistant_banned_from_group_unban_try_again")
_ACTIVE_STATUSES = {
    ChatMemberStatus.OWNER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.MEMBER,
    ChatMemberStatus.RESTRICTED,
}


def _assistant_key(chat_id) -> str:
    return f"{Config.CACHE_NAMESPACE}:music:{Config.BOT_ID}:assistant_in:{chat_id}"


async def forget_assistant_membership(chat_id) -> None:
    await redis_client.delete(_assistant_key(chat_id))


async def _assistant_me():
    assistant = music_runtime.assistant()
    me = getattr(assistant, "me", None)
    if not me:
        me = await assistant.get_me()
        assistant.me = me
    return me


async def _ensure_assistant_in_chat(chat_id: int) -> tuple[bool, str | None]:
    if not music_runtime.ready:
        return False, tr("music.the_assistant_client_is_offline_please_report")
    if await redis_client.get(_assistant_key(chat_id)):
        return True, None

    async with _assistant_join_lock:
        if await redis_client.get(_assistant_key(chat_id)):
            return True, None
        ok, err = await _join_assistant(chat_id)
        if ok:
            await redis_client.setex(_assistant_key(chat_id), _ASSISTANT_TTL, "1")
        return ok, err


async def _join_assistant(chat_id: int) -> tuple[bool, str | None]:
    me = await _assistant_me()
    name = me.username or me.first_name or "assistant"
    mention = f"@{name}" if me.username else name
    banned = _ASSISTANT_BANNED.format(username=name)
    manual = tr("music.couldn_t_add_music_assistant_group_please_add", assistant_mention=mention)
    approval = tr("music.admin_must_approve_assistant_s_join_request_then")
    pending_key = f"{_assistant_key(chat_id)}:pending"

    membership_flood_key = f"{_ASSISTANT_FLOOD_KEY}:membership"
    remaining = await redis_client.ttl(membership_flood_key)
    if remaining >= 0:
        return False, manual

    link = None
    phase = "membership"
    try:
        try:
            member = await pgram.get_chat_member(chat_id, me.username or me.id)
        except (UserNotParticipant, UserIdInvalid, PeerIdInvalid):
            member = None
        if member:
            if member.status == ChatMemberStatus.BANNED:
                return False, banned
            if member.status in _ACTIVE_STATUSES and (
                member.status != ChatMemberStatus.RESTRICTED or member.is_member
            ):
                return True, None

        if await redis_client.get(pending_key):
            return False, approval
        remaining = await redis_client.ttl(_ASSISTANT_FLOOD_KEY)
        if remaining >= 0:
            return False, manual

        phase = "get_chat"
        chat = await pgram.get_chat(chat_id)
        if chat is None:
            return False, manual
        if chat.username:
            phase = "public_join"
            result = await music_runtime.assistant().join_chat(chat.username)
            if isinstance(result, ChatJoinResultRequestSent):
                raise InviteRequestSent()
            return True, None

        phase = "create_invite"
        link = (
            await pgram.create_chat_invite_link(
                chat_id,
                name=tr("music.music_assistant"),
                member_limit=1,
                expire_date=datetime.now(UTC) + timedelta(minutes=15),
            )
        ).invite_link
        phase = "import_invite"
        result = await music_runtime.assistant().join_chat(link)
        if isinstance(result, ChatJoinResultRequestSent):
            raise InviteRequestSent()
        return True, None
    except UserAlreadyParticipant:
        return True, None
    except InviteRequestSent:
        link = None  # Leave the invite valid for the pending request.
        await redis_client.setex(pending_key, 900, "1")
        return False, approval
    except (ChatAdminRequired, ChannelPrivate, PeerIdInvalid):
        return False, manual
    except UserBannedInChannel:
        return False, banned
    except FloodWait as error:
        wait = max(1, error.value)
        key = membership_flood_key if phase == "membership" else _ASSISTANT_FLOOD_KEY
        await redis_client.setex(key, wait, "1")
        LOGGER.warning(
            "Assistant join rate limited at %s for %s seconds (chat %s)", phase, wait, chat_id
        )
        return False, manual
    except (ChannelsTooMuch, UserChannelsTooMuch):
        return False, tr(
            "music.music_assistant_has_joined_too_many_chats_please", assistant_mention=mention
        )
    except (RPCError, OSError) as error:
        await report_error("music.assistant_join", error, chat_id=chat_id, phase=phase)
        return False, manual
    finally:
        if link:
            try:
                await pgram.revoke_chat_invite_link(chat_id, link)
            except (RPCError, OSError) as error:
                LOGGER.warning(
                    "Could not revoke short-lived assistant invite for %s: %s", chat_id, error
                )
