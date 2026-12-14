import asyncio
import logging
from datetime import UTC, datetime, timedelta

from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import (
    ChannelPrivate,
    ChannelsTooMuch,
    ChatAdminRequired,
    FloodWait,
    InviteHashExpired,
    InviteHashInvalid,
    InviteRequestSent,
    InvitesTooMuch,
    PeerIdInvalid,
    RightForbidden,
    RPCError,
    UserAlreadyParticipant,
    UserBannedInChannel,
    UserChannelsTooMuch,
    UserIdInvalid,
    UsernameInvalid,
    UsernameNotOccupied,
    UserNotParticipant,
)
from pyrogram.types import (
    ChatJoinResultRequestSent,
    ChatJoinResultSuccess,
)

from Emilia.application import pgram, redis_client
from Emilia.config import Config
from Emilia.locales import tr
from Emilia.modules.music.core.call import music_runtime
from Emilia.utils.chat_status import member_has_permission, member_is_present
from Emilia.utils.errors import report_error
from Emilia.utils.tasks import spawn

LOGGER = logging.getLogger("Emilia.modules.music.play")

# Membership lasts until someone kicks the assistant, which arrives as a chat
# update we listen for...the TTL is just a backstop for kicks we never saw.
_ASSISTANT_TTL = 3600
_ASSISTANT_FLOOD_KEY = f"{Config.CACHE_NAMESPACE}:music:{Config.BOT_ID}:assistant_link_flood"
_joins = {}


class AssistantUnavailable(Exception):
    """A join failed during playback recovery with an actionable message."""


def _assistant_key(chat_id) -> str:
    return f"{Config.CACHE_NAMESPACE}:music:{Config.BOT_ID}:assistant_in:{chat_id}"


async def forget_assistant_membership(chat_id) -> None:
    await redis_client.delete(_assistant_key(chat_id), f"{_assistant_key(chat_id)}:pending")


async def _assistant_me():
    assistant = music_runtime.assistant()
    me = getattr(assistant, "me", None)
    if not me:
        me = await assistant.get_me()
        assistant.me = me
    return me


async def _ensure_assistant_in_chat(chat_id: int) -> tuple[bool, str | None]:
    return await asyncio.shield(prepare_assistant(chat_id))


def prepare_assistant(chat_id):
    """Overlap a committed track's download with one join per group."""
    task = _joins.get(chat_id)
    if task is None:
        task = _joins[chat_id] = spawn(_join_and_cache(chat_id), name=f"assistant_join:{chat_id}")
    return task


async def _join_and_cache(chat_id):
    try:
        if not music_runtime.ready:
            return False, tr("music.the_assistant_client_is_offline_please_report")
        if await redis_client.get(_assistant_key(chat_id)):
            return True, None
        ok, err = await _join_assistant(chat_id)
        if ok:
            await redis_client.delete(f"{_assistant_key(chat_id)}:pending")
            await redis_client.setex(_assistant_key(chat_id), _ASSISTANT_TTL, "1")
        return ok, err
    finally:
        _joins.pop(chat_id, None)


async def _membership(chat_id, me):
    try:
        return await pgram.get_chat_member(chat_id, me.id)
    except (UserNotParticipant, UserIdInvalid, PeerIdInvalid, ChatAdminRequired):
        return None


async def _join(chat_id, target):
    result = await music_runtime.assistant().join_chat(target)
    if isinstance(result, ChatJoinResultRequestSent):
        raise InviteRequestSent()
    return isinstance(result, ChatJoinResultSuccess) and result.chat.id == chat_id


async def _revoke(chat_id, link):
    try:
        await pgram.revoke_chat_invite_link(chat_id, link)
    except (InviteHashExpired, InviteHashInvalid):
        return True  # Already unusable.
    except FloodWait as error:
        await redis_client.setex(_ASSISTANT_FLOOD_KEY, max(1, error.value), "1")
        LOGGER.warning("Assistant invite cleanup rate limited for %ss", error.value)
        return False
    except (RPCError, OSError) as error:
        LOGGER.warning("Assistant invite cleanup failed for %s (%s)", chat_id, type(error).__name__)
    return True


async def _join_assistant(chat_id: int) -> tuple[bool, str | None]:
    me = await _assistant_me()
    mention = f"@{me.username}" if me.username else me.first_name or str(me.id)
    banned = tr("music.music_assistant_banned_from_group_unban_try_again", username=mention)
    manual = tr("music.couldn_t_add_music_assistant_group_please_add", assistant_mention=mention)
    approval = tr("music.admin_must_approve_assistant_s_join_request_then")
    pending_key = f"{_assistant_key(chat_id)}:pending"

    membership_flood_key = f"{_ASSISTANT_FLOOD_KEY}:membership"
    if await redis_client.ttl(membership_flood_key) >= 0:
        return False, manual
    phase = "membership"
    try:
        member = await _membership(chat_id, me)
        if member and member.status == ChatMemberStatus.BANNED:
            return False, banned
        if member_is_present(member):
            return True, None
        if await redis_client.get(pending_key):
            return False, approval
        if await redis_client.ttl(_ASSISTANT_FLOOD_KEY) >= 0:
            return False, manual

        phase = "get_chat"
        chat = await pgram.get_chat(chat_id)
        if chat and chat.username:
            phase = "public_join"
            try:
                if await _join(chat_id, chat.username):
                    return True, None
                return False, manual
            except (UsernameInvalid, UsernameNotOccupied, PeerIdInvalid, ChannelPrivate):
                LOGGER.info("Public assistant join unavailable for %s", chat_id)

        phase = "invite_permission"
        bot = await pgram.get_chat_member(chat_id, pgram.me.id)
        if not member_has_permission(bot, "can_invite_users"):
            return False, manual
        for attempt in range(2):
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
            try:
                if await _join(chat_id, link):
                    return True, None
                return False, manual
            except InviteRequestSent:
                link = None  # Keep the request valid until approval or expiry.
                raise
            except (InviteHashExpired, InviteHashInvalid):
                LOGGER.info("Unusable assistant invite in %s (attempt %s)", chat_id, attempt + 1)
            finally:
                if link:
                    may_retry = await _revoke(chat_id, link)
            phase = "membership"
            member = await _membership(chat_id, me)
            if member_is_present(member):
                return True, None
            if member and member.status == ChatMemberStatus.BANNED:
                return False, banned
            if not may_retry:
                break
        return False, manual
    except UserAlreadyParticipant:
        if phase not in {"public_join", "import_invite"}:
            return False, manual
        return True, None
    except InviteRequestSent:
        await redis_client.setex(pending_key, 900, "1")
        return False, approval
    except (
        ChatAdminRequired,
        ChannelPrivate,
        PeerIdInvalid,
        RightForbidden,
        UserNotParticipant,
        InvitesTooMuch,
    ):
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
