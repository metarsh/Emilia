from Emilia.custom_filter import command
from Emilia.database.warnings import reset_user_warns
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import check_user
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.get_user import get_user_id


@command(["rmwarns", "resetwarn", "resetwarns"], chat_scope="group", allow_connected=True)
@anonadmin_checker
async def reset_warn(client, message):
    chat_id = effective_chat_id(message)

    if not await check_user(message, privileges="can_restrict_members"):
        return

    user_info = await get_user_id(message)
    if user_info is None:
        return
    user_id = user_info.id
    if not await reset_user_warns(chat_id, user_id):
        return await message.reply(
            tr(
                "reset_warns.user_has_no_warnings_delete_what_trying_acheive",
                user_mention=user_info.mention,
            )
        )

    await message.reply(
        tr(
            "reset_warns.user_has_had_all_their_previous_warns_removed",
            user_mention=user_info.mention,
        )
    )
