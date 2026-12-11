from Emilia.custom_filter import command
from Emilia.database.welcome import GetCleanWelcome, SetCleanWelcome
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import check_admins
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("cleanwelcome", allow_connected=True, chat_scope="group")
@anonadmin_checker
async def CleanWelcome(client, message):
    chat_id = effective_chat_id(message)

    if not await check_admins(message, privileges=None):
        return

    words = message.text.split(" ")
    if len(words) == 1:
        status = (
            "clean_welcome.am_currently_deleting_old_welcome_messages_when_new"
            if await GetCleanWelcome(chat_id)
            else "clean_welcome.am_not_currently_deleting_old_welcome_messages_when"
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
        return

    await SetCleanWelcome(chat_id, enabled)
    await message.reply(
        tr(
            "clean_welcome.i_ll_be_deleting_all_old_welcome"
            if enabled
            else "clean_welcome.i_ll_leave_old_welcome_goodbye_messages"
        )
    )
