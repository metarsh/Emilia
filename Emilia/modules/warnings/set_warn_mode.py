import html

from pyrogram.enums import ChatType

from Emilia.custom_filter import command
from Emilia.database.warnings import WarnModeMap, set_warn_mode_db
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat, effective_chat_id
from Emilia.utils.chat_status import is_bot_admin, user_has_permission
from Emilia.utils.command_help import reply_usage
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.time import convert_time, get_time, time_string_helper

_WARN_MODES = {
    "ban": (WarnModeMap.Ban, "set_warn_mode.updated_warning_mode_to_banned"),
    "kick": (WarnModeMap.Kick, "set_warn_mode.updated_warning_mode_to_kicked"),
    "mute": (WarnModeMap.Mute, "set_warn_mode.updated_warning_mode_to_muted"),
    "tban": (WarnModeMap.Tban, "set_warn_mode.updated_warning_mode_to_temporarily_banned_for"),
    "tmute": (WarnModeMap.Tmute, "set_warn_mode.updated_warning_mode_to_temporarily_muted_for"),
}


@command(["setwarnmode", "warnmode"], chat_scope="group", allow_connected=True)
@anonadmin_checker
async def set_warn_mode(client, message):
    chat_id = effective_chat_id(message)
    chat_title = effective_chat(message).title

    if not await user_has_permission(message, privileges="can_restrict_members", silent=False):
        return

    if not await is_bot_admin(message, silent=True):
        return await message.reply(
            tr(
                "set_warn_mode.am_not_admin_which_want_set_different_warn",
                chat_title=html.escape(chat_title),
            )
        )

    words = message.text.split()
    if len(words) < 2:
        await reply_usage(message, set_warn_mode)
        return

    argument = words[1]
    if (
        argument in {"mute", "tban", "tmute"}
        and effective_chat(message).type != ChatType.SUPERGROUP
    ):
        return await message.reply_text(tr("errors.supergroup_only"))

    if argument not in _WARN_MODES:
        await message.reply(
            tr("set_warn_mode.don_t_recognize_argument_please_use_one_ban", arguments=argument)
        )
        return

    mode, reply = _WARN_MODES[argument]
    duration, values = None, {}
    if mode in {WarnModeMap.Tban, WarnModeMap.Tmute}:
        time_args = await get_time(message, argument_index=2)
        if time_args is None:
            return
        duration = convert_time(int(time_args[:-1]), time_args[-1])
        limit, unit = time_string_helper(time_args)
        values = {"time_limit": limit, "time_format": unit}

    await set_warn_mode_db(chat_id, mode.value, time=duration)
    await message.reply(tr(reply, **values))
