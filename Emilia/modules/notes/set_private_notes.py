from Emilia.config import Config
from Emilia.custom_filter import command
from Emilia.database.notes import is_pnote_on, set_private_note
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import is_user_admin
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("privatenotes", allow_connected=True)
@anonadmin_checker
async def PrivateNote(client, message):
    chat_id = effective_chat_id(message)

    if not await is_user_admin(message, chat_id=chat_id):
        return

    words = message.text.split(" ")
    if len(words) == 1:
        if await is_pnote_on(chat_id):
            await message.reply(tr("notes.private_delivery_enabled", bot_name=Config.BOT_NAME))
        else:
            await message.reply(tr("set_private_notes.your_notes_are_currently_being_sent_in"))
        return

    enabled = parse_toggle(words[1], boolean_words=True, short_answers=True)
    if enabled is None:
        arguments = message.text.split(maxsplit=2)[1:]
        await message.reply(
            tr(
                "set_private_notes.failed_to_get_boolean_value_from_input",
                input=arguments[0] if arguments else "",
            )
        )
        return

    reply = (
        "set_private_notes.will_now_send_message_chat_button_redirecting_pm"
        if enabled
        else "set_private_notes.will_now_send_notes_straight_group"
    )
    await set_private_note(chat_id, enabled)
    await message.reply(tr(reply, bot_name=Config.BOT_NAME))
