from pyrogram.errors import MessageDeleteForbidden

from Emilia.custom_filter import command
from Emilia.locales import tr
from Emilia.modules.warnings.warn import warn
from Emilia.utils.chat_status import bot_has_permission, user_has_permission
from Emilia.utils.decorators import anonadmin_checker, log_to_channel
from Emilia.utils.get_user import resolve_target


@command(["warn", "swarn"], chat_scope="group", allow_connected=True)
async def addwarn(client, message):
    return await _addwarn(client, message)


@command("dwarn", chat_scope="group", require_reply=True)
async def dwarn(client, message):
    return await _addwarn(client, message)


@anonadmin_checker
@log_to_channel
async def _addwarn(client, message):
    chat_id = message.chat.id
    message_id = None
    silent = False

    if not await user_has_permission(message, privileges="can_restrict_members"):
        return

    if not await bot_has_permission(message, privileges="can_restrict_members"):
        return

    mode = message.command[0]
    if mode == "dwarn" and not await bot_has_permission(message, privileges="can_delete_messages"):
        return

    user, reason = await resolve_target(message, reply_only=mode == "dwarn")
    if user is None:
        return await message.reply_text(tr("errors.user_not_found"))

    if mode == "dwarn":
        if message.reply_to_message:
            message_id = message.reply_to_message.id

    elif mode == "swarn":
        message_id = message.id
        silent = True

    warn_r, log_msg, info = await warn(client, message, reason, silent, target=user)

    if warn_r and message_id is not None:
        try:
            await client.delete_messages(chat_id=chat_id, message_ids=message_id)
        except MessageDeleteForbidden:
            await message.reply_text(tr("admin.message_delete_forbidden"))
    if info is not None:
        return log_msg, info.id, info.first_name
