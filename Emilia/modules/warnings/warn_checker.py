import asyncio
import html
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from pyrogram.enums import ChatType, ParseMode

from Emilia.database.warnings import (
    WarnModeMap,
    format_warn_reasons,
    get_warn_history,
    get_warn_settings,
    remove_warn_batch,
    warning_claim,
    warning_registration,
)
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat
from Emilia.utils.restrictions import kick_member, restrict_member


class WarningOutcome(NamedTuple):
    event: str
    count: int
    limit: int


async def warn_checker(client, message, user, warning_id, silent=False):
    chat = effective_chat(message)
    (count, present), (limit, _) = await asyncio.gather(
        warning_registration(chat.id, user.id, warning_id), get_warn_settings(chat.id)
    )
    if not present:
        return WarningOutcome("WARN_RECORDED", count, limit)
    if count < limit:
        return WarningOutcome("WARN", count, limit)

    async with warning_claim(chat.id, user.id):
        limit, (stored_mode, duration) = await get_warn_settings(chat.id)
        history = await get_warn_history(chat.id, user.id)
        count = len(history)
        if not any(warn.get("warn_id") == warning_id for warn in history):
            # A concurrent escalation already included this warning.
            return WarningOutcome("WARN_RECORDED", count, limit)
        if count < limit:
            return WarningOutcome("WARN", count, limit)

        mode = WarnModeMap(stored_mode)
        if chat.type == ChatType.GROUP:
            if mode in {WarnModeMap.Mute, WarnModeMap.Tban, WarnModeMap.Tmute}:
                await message.reply_text(tr("errors.supergroup_only"))
                return WarningOutcome("WARN_RECORDED", count, limit)
            mode = WarnModeMap.Kick
        event, text_key, until = await _punish(client, chat, user.id, mode, duration)
        await remove_warn_batch(chat.id, user.id, [warn["_id"] for warn in history])

    if not silent:
        details = "".join(format_warn_reasons(history)).encode("utf-16-le")
        if len(details) > 7000:
            details = details[:7000].decode("utf-16-le", errors="ignore") + "…"
        else:
            details = details.decode("utf-16-le")
        until_line = (
            f'Until <tg-time unix="{int(until.timestamp())}">{until:%d %b %H:%M %Z}</tg-time>\n'
            if until
            else ""
        )
        await message.reply_text(
            tr(
                text_key,
                countuser_warn=count,
                warnlimit=limit,
                user_mention=user.mention(style=ParseMode.HTML),
            )
            + until_line
            + html.escape(details),
            parse_mode=ParseMode.HTML,
        )
    return WarningOutcome(event, count, limit)


async def _punish(client, chat, user_id, mode, duration):
    if mode == WarnModeMap.Ban:
        await client.ban_chat_member(chat.id, user_id)
        return "WARN_BAN", "warn_checker.s_warnings_banned", None
    if mode == WarnModeMap.Kick:
        await kick_member(client, chat.id, user_id, chat_type=chat.type)
        return "WARN_KICK", "warn_checker.s_warnings_kicked", None
    if mode == WarnModeMap.Mute:
        await restrict_member(chat.id, user_id, client=client)
        return "WARN_MUTE", "warn_checker.s_warnings_muted", None

    if not isinstance(duration, int) or not 60 <= duration < 366 * 86400:
        raise ValueError("Invalid stored warning duration")
    until = datetime.now(UTC) + timedelta(seconds=duration)
    if mode == WarnModeMap.Tban:
        await client.ban_chat_member(chat.id, user_id, until_date=until)
        return "WARN_TEMP_BAN", "warn_checker.s_warnings_temporarily_banned", until
    await restrict_member(chat.id, user_id, until_date=until, client=client)
    return "WARN_TEMP_MUTE", "warn_checker.s_warnings_temporarily_muted", until
