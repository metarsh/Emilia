from pyrogram import Client, filters
from pyrogram.types import CallbackQuery

from Emilia.custom_filter import callbackquery, command
from Emilia.database.filters import stop_all_db
from Emilia.utils.confirmation import apply_chat_reset, confirm_chat_reset
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.menu_guard import CallbackAccess


@command("stopall", allow_connected=True)
@anonadmin_checker(owner_only=True)
async def stopall(client, message):
    return await confirm_chat_reset(
        client,
        message,
        action="clear_filters",
        prefix="filters",
        prompt="stopall.are_you_sure_you_want_to_stop",
        label="stopall.delete_all_filters",
        denied="stopall.you_re_not_the_creator_of_this",
    )


@callbackquery(filters=filters.regex("^filters[yn]_"), access=CallbackAccess(public=True))
async def stopall_callback(client: Client, callback_query: CallbackQuery):
    await apply_chat_reset(
        client,
        callback_query,
        action="clear_filters",
        affirmative="filtersy",
        reset=stop_all_db,
        success="stopall.i_ve_deleted_all_chat_filters",
    )
