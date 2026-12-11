from pyrogram.enums import ParseMode

from Emilia.custom_filter import callbackquery
from Emilia.database.warnings import remove_warn
from Emilia.locales import tr
from Emilia.utils.confirmation import authorize_chat_confirmation
from Emilia.utils.get_user import mention_html
from Emilia.utils.menu_guard import CallbackAccess


@callbackquery(pattern=r"^warnrm_[A-Za-z0-9_-]{16}$", group=1, access=CallbackAccess(public=True))
async def warn_remove_callback(client, query):
    data = await authorize_chat_confirmation(
        client, query, "remove_warn", privilege="can_restrict_members"
    )
    if data is None:
        return
    if not await remove_warn(data["chat_id"], data["user_id"], data["warning_id"]):
        return await query.answer(tr("remove_warn_callback.already_removed"), show_alert=True)
    await query.answer()
    user_id = data["user_id"]
    await query.message.edit_text(
        tr(
            "remove_warn_callback.admin_has_removed_s_warning",
            admin_mention=query.from_user.mention(style=ParseMode.HTML),
            user_mention=mention_html(
                user_id, data.get("user_name") or str(user_id), client=client
            ),
        ),
        parse_mode=ParseMode.HTML,
    )
