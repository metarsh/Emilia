import html

from pyrogram.enums import ChatType

from Emilia.custom_filter import command
from Emilia.database.blocklists import BlocklistModeMap, getblocklistmode, setblocklistmode
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat, effective_chat_id
from Emilia.utils.chat_status import bot_has_permission, check_user
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.time import convert_time, get_time, time_string_helper

_MODE_TEXT = {
    BlocklistModeMap.nothing: (
        "blocklistmode.ve_updated_blocklist_action_nothing_users_who_say",
        "blocklistmode.current_blocklist_preference_just_delete_messages_blocklisted_words",
    ),
    BlocklistModeMap.ban: (
        "blocklistmode.ve_updated_blocklist_action_ban_users_who_say",
        "blocklistmode.current_blocklist_preference_ban_users_messages_containing_blocklisted",
    ),
    BlocklistModeMap.mute: (
        "blocklistmode.ve_updated_blocklist_aaction_mute_users_who_say",
        "blocklistmode.current_blocklist_preference_mute_users_messages_containing_blocklisted",
    ),
    BlocklistModeMap.kick: (
        "blocklistmode.ve_updated_blocklist_action_kick_users_who_say",
        "blocklistmode.current_blocklist_preference_kick_users_messages_containing_blocklisted",
    ),
    BlocklistModeMap.warn: (
        "blocklistmode.ve_updated_blocklist_action_warn_users_who_say",
        "blocklistmode.current_blocklist_preference_warn_users_messages_containing_blocklisted",
    ),
    BlocklistModeMap.tban: (
        "blocklistmode.ve_updated_blocklist_action_tban_users_who_say",
        "blocklistmode.current_blocklist_preference_tban_users_messages_containing_blocklisted",
    ),
    BlocklistModeMap.tmute: (
        "blocklistmode.ve_updated_blocklist_action_tmute_users_who_say",
        "blocklistmode.temporary_mute_setting",
    ),
}


@command(["blocklistmode", "blacklistmode"], allow_connected=True, chat_scope="group")
@anonadmin_checker
async def blocklistmode(client, message):
    if not await check_user(message, privileges="can_restrict_members"):
        return
    chat = effective_chat(message)
    chat_id = effective_chat_id(message)
    if len(message.command) == 1:
        current, _, _ = await getblocklistmode(chat_id)
        _, label = _MODE_TEXT.get(current, _MODE_TEXT[BlocklistModeMap.nothing])
        return await message.reply(
            tr(
                "blocklistmode.if_want_change_setting_will_need_specify_action",
                current_setting=tr(label),
            )
        )

    argument = message.command[1]
    mode = BlocklistModeMap.__members__.get(argument)
    if mode is None:
        return await message.reply(
            tr("blocklistmode.son_t_recognize_argument_please_use_one_nothing", arguments=argument)
        )
    if mode in {BlocklistModeMap.mute, BlocklistModeMap.tban, BlocklistModeMap.tmute}:
        if chat.type == ChatType.GROUP:
            return await message.reply_text(tr("errors.supergroup_only"))
    if mode != BlocklistModeMap.nothing and not await bot_has_permission(
        message, privileges="can_restrict_members"
    ):
        return

    settings = {}
    values = {"chat_title": html.escape(chat.title or str(chat_id))}
    if mode in {BlocklistModeMap.tban, BlocklistModeMap.tmute}:
        time_args = await get_time(message, argument_index=2)
        if time_args is None:
            return
        settings["blocklist_time"] = convert_time(int(time_args[:-1]), time_args[-1])
        amount, unit = time_string_helper(time_args)
        values.update(time_limit=amount, time_format=unit, time_limit_2=amount, time_format_2=unit)
    await setblocklistmode(chat_id, mode.value, **settings)
    label, _ = _MODE_TEXT[mode]
    await message.reply(tr(label, **values))
