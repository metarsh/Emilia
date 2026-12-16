from Emilia.custom_filter import command
from Emilia.database.locks import get_locks
from Emilia.locales import tr
from Emilia.modules.locks import lock_map
from Emilia.ui.personal import personal_reply
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import is_user_admin
from Emilia.utils.decorators import anonadmin_checker


@command("locks", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def locks(client, message):
    chat_id = effective_chat_id(message)

    if not await is_user_admin(message):
        return

    stored = await get_locks(chat_id)
    active = [lock for lock in lock_map.LocksMap if lock.value in stored]

    if not active:
        return await personal_reply(message, tr("locks.no_items_locked_in_this_chat"))

    if lock_map.LocksMap.all in active:
        return await personal_reply(message, tr("locks.jokes_on_you_everything_s_locked"))

    text = tr("locks.these_currently_locked_items")
    for lock in active:
        text += f"• `{lock.name}`\n"

    await personal_reply(message, text)
