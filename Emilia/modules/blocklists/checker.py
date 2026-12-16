import asyncio
import html
import re
from datetime import UTC, datetime, timedelta

from pyrogram.enums import ChatType, ParseMode
from pyrogram.errors import MessageDeleteForbidden

from Emilia.database.blocklists import (
    BlocklistModeMap as Mode,
)
from Emilia.database.blocklists import (
    get_blocklist_reason,
    getblocklistMessageDelete,
    getblocklistmode,
)
from Emilia.locales import tr
from Emilia.modules.warnings.warn import warn
from Emilia.utils.chat_context import SUPERGROUP_CHAT_TYPES
from Emilia.utils.chat_status import member_has_permission
from Emilia.utils.decorators import log_to_channel
from Emilia.utils.message_actor import actor_user
from Emilia.utils.restrictions import kick_member, restrict_member
from Emilia.utils.time import convert_time

_ACTION_TAG_RE = re.compile(r"\{([^{}]+)\}")


def _parse_time_token_to_seconds(time_token: str) -> int | None:
    """Parse a compact duration like 6h/3d/4m/5w into seconds."""

    if not time_token:
        return None

    m = re.fullmatch(r"([0-9]{1,8})([wdhmWDHM])", time_token.strip())
    if not m:
        return None

    amount = int(m.group(1))
    unit = m.group(2).lower()
    if amount <= 0:
        return None

    seconds = convert_time(amount, unit)
    # 31622400 seconds is 366 days.
    if seconds >= 31622400:
        return None
    return int(seconds)


def _extract_override_from_reason(
    reason: str | None,
) -> tuple[int | None, int | None, str | None]:
    """Extract per-blocklist action override from reason text.

    Supports tags: {warn}, {mute}, {ban}, {kick}, {tban 6h}, {tmute 6h}.
    """

    if not reason:
        return None, None, reason

    override_mode = None
    override_time = None

    for raw in _ACTION_TAG_RE.findall(reason):
        parts = raw.strip().split()
        if not parts:
            continue
        action = parts[0].lower()
        time_token = parts[1] if len(parts) >= 2 else None

        if action == "warn":
            override_mode, override_time = Mode.warn, None
        elif action == "ban":
            override_mode, override_time = Mode.ban, None
        elif action == "mute":
            override_mode, override_time = Mode.mute, None
        elif action == "kick":
            override_mode, override_time = Mode.kick, None
        elif action == "tban":
            secs = _parse_time_token_to_seconds(time_token or "")
            if secs is not None:
                override_mode, override_time = Mode.tban, secs
        elif action == "tmute":
            secs = _parse_time_token_to_seconds(time_token or "")
            if secs is not None:
                override_mode, override_time = Mode.tmute, secs

    # Strip recognized tags from the visible reason
    def _strip_tag(m: re.Match) -> str:
        inner = m.group(1).strip().lower()
        head = inner.split()[0] if inner else ""
        return "" if head in {"warn", "ban", "mute", "kick", "tban", "tmute"} else m.group(0)

    cleaned = _ACTION_TAG_RE.sub(_strip_tag, reason)
    cleaned = " ".join(cleaned.split()).strip() or None
    return override_mode, override_time, cleaned


@log_to_channel
async def blocklist_action(client, message, blocklist_word, bot_member):
    chat = message.chat
    user = actor_user(message)
    delete = member_has_permission(
        bot_member, "can_delete_messages"
    ) and await getblocklistMessageDelete(chat.id)
    if user is None:
        if delete:
            await message.delete()
        return

    reason, (mode, duration, default_reason) = await asyncio.gather(
        get_blocklist_reason(chat.id, blocklist_word), getblocklistmode(chat.id)
    )
    override_mode, override_time, cleaned_reason = _extract_override_from_reason(reason)
    if override_mode is not None:
        mode, duration = override_mode, override_time

    audit = None
    if mode != Mode.nothing and member_has_permission(bot_member, "can_restrict_members"):
        reason = (
            cleaned_reason
            or default_reason
            or tr("checker.automated_blocklist_action_due_match", blocklist_word=blocklist_word)
        )
        if mode == Mode.warn:
            await warn(client, message, reason, warn_user=message)
        else:
            audit, key = await _apply_sanction(client, chat, user.id, mode, duration)
            if key:
                await message.reply_text(
                    tr(
                        key,
                        user_mention=user.mention(style=ParseMode.HTML),
                        reason=html.escape(reason),
                    ),
                    parse_mode=ParseMode.HTML,
                )
    if delete:
        try:
            await message.delete()
        except MessageDeleteForbidden:
            pass
    if audit:
        return audit, user.id, user.first_name


async def _apply_sanction(client, chat, user_id, mode, duration):
    if mode == Mode.kick or (mode in {Mode.ban, Mode.tban} and chat.type == ChatType.GROUP):
        await kick_member(client, chat.id, user_id, chat_type=chat.type)
        return "BLOCKLIST_KICK", "checker.user_has_kicked_reason"
    if mode == Mode.ban:
        await client.ban_chat_member(chat.id, user_id)
        return "BLOCKLIST_BAN", "checker.user_banned_reason"
    if mode == Mode.mute and chat.type in SUPERGROUP_CHAT_TYPES:
        await restrict_member(chat.id, user_id, client=client)
        return "BLOCKLIST_MUTE", "checker.user_muted_now_reason"
    if mode in {Mode.tban, Mode.tmute} and chat.type in SUPERGROUP_CHAT_TYPES:
        if not isinstance(duration, int) or not 60 <= duration < 366 * 86400:
            raise ValueError("Invalid stored blocklist sanction duration")
        until = datetime.now(UTC) + timedelta(seconds=duration)
        if mode == Mode.tban:
            await client.ban_chat_member(chat.id, user_id, until_date=until)
            return "BLOCKLIST_TEMPBAN", "checker.user_temporarily_banned_reason"
        await restrict_member(chat.id, user_id, until_date=until, client=client)
        return "BLOCKLIST_TEMPMUTE", "checker.user_temporarily_muted_reason"
    return None, None
