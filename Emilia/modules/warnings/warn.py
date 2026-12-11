import html

from pyrogram.enums import ButtonStyle

from Emilia.database.warnings import warn_db
from Emilia.locales import tr
from Emilia.modules.warnings.warn_checker import warn_checker
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import can_restrict_member
from Emilia.utils.client_context import bot_id, bot_name
from Emilia.utils.confirmation import send_confirmation
from Emilia.utils.get_user import mention_html
from Emilia.utils.message_actor import actor_id, actor_name, actor_user


async def warn(client, message, reason, silent=False, warn_user=None, *, target=None):
    chat_id = effective_chat_id(message)

    admin_id = bot_id(client) if warn_user is not None else actor_id(message)
    if admin_id is None:
        return False, None, None

    user_info = actor_user(warn_user) if warn_user is not None else target
    if user_info is None:
        return False, None, None

    user_id = user_info.id
    if user_id == bot_id(client):
        if warn_user is None:
            await message.reply(tr("warn.bold_of_you_to_think_i_m"))
        return False, None, None
    if not await can_restrict_member(message, user_id):
        if warn_user is None:
            await message.reply(tr("warn.wish_i_could_warn_an_admin_but"))
        return False, None, None

    warning_id = await warn_db(chat_id, admin_id, user_id, reason)
    event, count, limit = await warn_checker(client, message, user_info, warning_id, silent)
    if event != "WARN" or silent:
        return True, event, user_info

    actor_html = (
        tr("warn.admin", admin_id=admin_id)
        if admin_id < 0
        else mention_html(
            admin_id,
            bot_name(client) if warn_user is not None else actor_name(message),
            client=client,
        )
    )
    target_html = mention_html(user_id, user_info.first_name, client=client)

    warn_text = tr(
        "warn.yep_has_warned_count",
        target_html=target_html,
        actor_html=actor_html,
        countuser_warn=count,
        warnlimit=limit,
    )
    if reason:
        warn_text += tr("bans.execute_operation_reason", reason=html.escape(reason))

    await send_confirmation(
        message,
        warn_text,
        "remove_warn",
        {
            "chat_id": chat_id,
            "user_id": user_id,
            "warning_id": warning_id,
            "user_name": user_info.first_name,
        },
        [("warnrm", tr("warn.remove_warn_admin_only"), ButtonStyle.DANGER)],
        client=client,
    )
    return True, event, user_info
