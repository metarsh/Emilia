from Emilia.custom_filter import command
from Emilia.database.connection import allow_collection, get_allow_connection
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat, effective_chat_id
from Emilia.utils.chat_status import is_user_admin
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("allowconnection", chat_scope="group_or_channel", allow_connected=True)
@anonadmin_checker
async def allow_connection(client, message):

    chat_id = effective_chat_id(message)
    chat_title = effective_chat(message).title

    if not await is_user_admin(message, chat_id=chat_id):
        return

    if len(message.command) < 2:
        await message.reply(
            tr(
                "allow_connection.users_allowed_connect_chat_pm"
                if await get_allow_connection(chat_id)
                else "allow_connection.users_not_allowed_connect_chat_pm"
            )
        )
        return

    argument = message.command[1].lower()
    enabled = parse_toggle(argument, boolean_words=True)
    if enabled is None:
        await message.reply(tr("allow_connection.got_need_off_yes_no_true_false", get_arg=argument))
        return

    await allow_collection(chat_id, chat_title, allow_collection=enabled)
    await message.reply(
        tr(
            "allow_connection.allowed_all_users_in_connection"
            if enabled
            else "allow_connection.disallowed_all_users_in_connection"
        )
    )
