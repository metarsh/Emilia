from Emilia.custom_filter import command
from Emilia.database.welcome import GetCleanService, SetCleanService
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import check_admins
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("cleanservice", allow_connected=True, chat_scope="group")
@anonadmin_checker
async def CleanService(client, message):
    chat_id = effective_chat_id(message)

    if not (await check_admins(message, privileges="can_delete_messages")):
        return

    words = message.text.split(" ")
    if len(words) == 1:
        status = (
            "clean_service.am_currently_deleting_service_messages_when_new_members"
            if await GetCleanService(chat_id)
            else "clean_service.am_not_currently_deleting_service_messages_when_members"
        )
        await message.reply(
            tr(
                "captcha.change_setting_try_command_again_followed_one_yes",
                cleanserviceis=tr(status),
            )
        )
        return

    enabled = parse_toggle(words[1])
    if enabled is None:
        await message.reply(tr("errors.invalid_toggle"))
        return

    await SetCleanService(chat_id, enabled)
    await message.reply(
        tr(
            "clean_service.i_ll_be_deleting_all_service_messages"
            if enabled
            else "clean_service.i_ll_leave_service_messages"
        )
    )
