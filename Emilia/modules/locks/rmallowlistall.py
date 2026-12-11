from pyrogram import Client, filters
from pyrogram.types import CallbackQuery

from Emilia.custom_filter import callbackquery, command
from Emilia.database.locks import rmallowall_db
from Emilia.utils.confirmation import apply_chat_reset, confirm_chat_reset
from Emilia.utils.menu_guard import CallbackAccess


@command("rmallowlistall", allow_connected=True, chat_scope="group")
async def rmallowlistall(client, message):
    return await confirm_chat_reset(
        client,
        message,
        action="clear_allowlist",
        prefix="allowlist",
        prompt="rmallowlistall.are_you_sure_you_would_like_to",
        label="rmallowlistall.delete_allowlist",
        denied="rmallowlistall.you_are_not_allowed_to_do_that",
        owner=False,
    )


@callbackquery(filters=filters.regex("^allowlist[yn]_"), access=CallbackAccess(public=True))
async def rmallowlistall_callback(client: Client, callback_query: CallbackQuery):
    await apply_chat_reset(
        client,
        callback_query,
        action="clear_allowlist",
        affirmative="allowlisty",
        reset=rmallowall_db,
        success="rmallowlistall.delete_chat_allowlist",
        owner=False,
    )
