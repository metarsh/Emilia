from functools import partial

from pyrogram import Client, filters

from Emilia.config import Config
from Emilia.custom_filter import command, unified_wrapper
from Emilia.database.report import get_report
from Emilia.locales import tr
from Emilia.services import mod_inbox
from Emilia.ui.personal import personal_reply
from Emilia.utils.chat_status import is_user_admin
from Emilia.utils.command_policy import enforce_rate_limit


async def report_(client, message):
    chat_id = message.chat.id

    if not message.from_user or message.sender_chat or not (await get_report(chat_id)):
        return
    if not await enforce_rate_limit(
        client, message, f"{__name__}.report", Config.RATE_LIMIT_GENERAL
    ):
        return

    if await is_user_admin(message, silent=True):
        return await personal_reply(message, tr("report.you_re_an_admin_here_why_d"), start=None)

    if not message.reply_to_message:
        return await personal_reply(message, tr("report.which_user_you_want_to_report"), start=None)

    if await is_user_admin(message.reply_to_message, silent=True):
        return await personal_reply(message, tr("report.you_can_t_report_admin"), start=None)

    reported_user = message.reply_to_message.from_user
    if reported_user is None or message.reply_to_message.sender_chat:
        return await personal_reply(message, tr("errors.user_not_found"), start=None)

    await mod_inbox.submit(
        client,
        chat_id,
        message.from_user.id,
        message_id=message.reply_to_message.id,
        target_id=reported_user.id,
    )
    await personal_reply(message, "Reported privately to the group admins.", start=None)


@command("report", chat_scope="group", rate_limit=None)
async def report(client, message):
    await report_(client, message)


@Client.on_message(filters.group & filters.regex(pattern=r"(?i)@admin(s)?"))
@partial(unified_wrapper, command_name="report")
async def regex_report(client, message):
    await report_(client, message)
