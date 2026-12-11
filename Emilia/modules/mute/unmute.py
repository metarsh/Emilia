from pyrogram.enums import ChatMemberStatus

from Emilia.custom_filter import command
from Emilia.locales import tr
from Emilia.services.captcha import invalidate, member_restriction_claim
from Emilia.utils.auth import is_dev
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import check_admins, get_chat_member_cached, member_is_admin
from Emilia.utils.client_context import bot_id
from Emilia.utils.decorators import anonadmin_checker, log_to_channel
from Emilia.utils.get_user import get_user_id
from Emilia.utils.restrictions import restrict_member


@command("unmute", chat_scope="supergroup", allow_connected=True)
@anonadmin_checker
@log_to_channel
async def unmute(client, message):
    chat_id = effective_chat_id(message)

    if not await check_admins(message, privileges="can_restrict_members"):
        return

    user_info = await get_user_id(message)
    if user_info is None:
        return
    user_id = user_info.id

    if user_id == bot_id(client) or is_dev(user_id):
        return await message.reply_text(tr("permissions.cannot_target_admin"))
    async with member_restriction_claim(chat_id, user_id):
        member = await get_chat_member_cached(client, chat_id, user_id, fresh=True, strict=True)
        if member_is_admin(member):
            return await message.reply_text(tr("permissions.cannot_target_admin"))
        if member is None or member.status != ChatMemberStatus.RESTRICTED:
            return await message.reply_text(tr("unmute.not_muted"))
        await restrict_member(chat_id, user_id, can_send_messages=True, client=client)
        await invalidate(client, chat_id, user_id)

    await message.reply(tr("unmute.alright_they_can_speak_again"))
    return "UNMUTE", user_id, user_info.first_name
