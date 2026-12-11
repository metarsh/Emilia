from pyrogram import Client, filters
from pyrogram.types import CallbackQuery

from Emilia.custom_filter import callbackquery, command
from Emilia.database.blocklists import get_blocklist, unblocklistall_db
from Emilia.utils.confirmation import apply_chat_reset, confirm_chat_reset
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.menu_guard import CallbackAccess


@command(["unblocklistall", "unblacklistall"], allow_connected=True, chat_scope="group")
@anonadmin_checker(owner_only=True)
async def removeblocklistall(client, message):
    return await confirm_chat_reset(
        client,
        message,
        action="clear_blocklists",
        prefix="blocklists",
        prompt="unblocklistall.are_you_sure_you_would_like_to",
        label="unblocklistall.delete_blocklist",
        denied="unblocklistall.you_re_not_owner_of_this_chat",
        find_items=get_blocklist,
        empty="unblocklistall.no_blocklist_filters_active",
    )


@callbackquery(filters=filters.regex("^blocklists[yn]_"), access=CallbackAccess(public=True))
async def removeblocklistall_callback(client: Client, callback_query: CallbackQuery):
    await apply_chat_reset(
        client,
        callback_query,
        action="clear_blocklists",
        affirmative="blocklistsy",
        reset=unblocklistall_db,
        success="unblocklistall.deleted_chat_blocklist",
    )
