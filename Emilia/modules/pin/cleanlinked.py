import html

from Emilia.custom_filter import command
from Emilia.database.pin import (
    cleanlinked_db,
    get_cleanlinked,
)
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat, effective_chat_id
from Emilia.utils.chat_status import check_admins
from Emilia.utils.decorators import anonadmin_checker

CLEAN_LINKED_TRUE = ["on", "yes"]
CLEAN_LINKED_FALSE = ["off", "no"]


@command("cleanlinked", allow_connected=True, chat_scope="group")
@anonadmin_checker
async def cleanlinked(client, message):
    chat_id = effective_chat_id(message)
    chat_title = effective_chat(message).title

    if not await check_admins(message, privileges="can_delete_messages"):
        return

    words = message.text.split()
    if len(words) >= 2:
        args = words[1]
        if args in CLEAN_LINKED_TRUE:
            if await cleanlinked_db(chat_id, True):
                await message.reply(tr("cleanlinked.i_ve_disabled_antichannelpin_do_pininfo_to"))

            await message.reply(
                tr(
                    "cleanlinked.enabled_linked_channel_post_deletion_messages_sent_from",
                    chat_title=html.escape(chat_title),
                )
            )
        elif args in CLEAN_LINKED_FALSE:
            await cleanlinked_db(chat_id, False)
            await message.reply(
                tr(
                    "cleanlinked.disabled_linked_channel_post_deletion",
                    chat_title=html.escape(chat_title),
                )
            )

        else:
            await message.reply(tr("errors.invalid_toggle"))

    else:
        IS_CLEAN_LINK = await get_cleanlinked(chat_id)
        if IS_CLEAN_LINK:
            await message.reply(
                tr(
                    "cleanlinked.linked_channel_post_deletion_is_currently_enabled",
                    chat_title=html.escape(chat_title),
                )
            )

        else:
            await message.reply(
                tr(
                    "cleanlinked.linked_channel_post_deletion_is_currently_disabled",
                    chat_title=html.escape(chat_title),
                )
            )
