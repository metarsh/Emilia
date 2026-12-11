from Emilia.custom_filter import command
from Emilia.database.welcome import (
    DEFAUT_GOODBYE,
    GetCleanService,
    GetGoobye,
    GetGoodbyemessageOnOff,
    SetGoodbyeMessageOnOff,
)
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import user_has_permission
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle
from Emilia.utils.welcome_sender import send_greeting_preview


@command("goodbye", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def Welcome(client, message):
    chat_id = effective_chat_id(message)

    if not await user_has_permission(message, chat_id=chat_id, privileges="can_change_info"):
        return

    words = message.text.split(" ")
    if len(words) > 1:
        enabled = parse_toggle(words[1])
        if enabled is None:
            await message.reply(tr("errors.invalid_toggle"))
            return
        await SetGoodbyeMessageOnOff(chat_id, goodbye_message=enabled)
        await message.reply(
            tr(
                "goodbye.i_ll_be_saying_goodbye_to_any"
                if enabled
                else "goodbye.i_ll_stay_quiet_when_people_leave"
            )
        )
        return

    goodbye = "true" if await GetGoodbyemessageOnOff(chat_id) else "false"
    clean = "true" if await GetCleanService(chat_id) else "false"
    sent = await message.reply(
        tr(
            "goodbye.am_currently_saying_goodbye_users_am_currently_deleting",
            goodbyemessage=goodbye,
            cleanservice=clean,
        )
    )
    greeting = await GetGoobye(chat_id)
    if greeting and greeting[1]:
        await send_greeting_preview(client, message, None, greeting)
    else:
        await sent.reply(DEFAUT_GOODBYE)
