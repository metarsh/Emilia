from pyrogram import Client, filters
from pyrogram.types import CallbackQuery

from Emilia.custom_filter import callbackquery, command
from Emilia.database.warnings import reset_all_warns_db
from Emilia.utils.confirmation import apply_chat_reset, confirm_chat_reset
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.menu_guard import CallbackAccess


@command("resetallwarns", allow_connected=True, chat_scope="group")
@anonadmin_checker(owner_only=True)
async def reset_all_warns(client, message):
    return await confirm_chat_reset(
        client,
        message,
        action="clear_warnings",
        prefix="resetwarns",
        prompt="resetallwarns.are_you_sure_you_want_to_reset",
        label="resetallwarns.reset_all_warnings",
        denied="resetallwarns.you_re_not_the_owner_of_this",
    )


@callbackquery(filters=filters.regex("^resetwarns[yn]_"), access=CallbackAccess(public=True))
async def resetwarns_callback(client: Client, callback_query: CallbackQuery):
    await apply_chat_reset(
        client,
        callback_query,
        action="clear_warnings",
        affirmative="resetwarnsy",
        reset=reset_all_warns_db,
        success="resetallwarns.reset_all_chat_warnings",
    )
