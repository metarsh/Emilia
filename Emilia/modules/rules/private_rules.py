import html

from Emilia.custom_filter import command
from Emilia.database.rules import get_private_note, set_private_rule
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat, effective_chat_id
from Emilia.utils.chat_status import user_has_permission
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("privaterules", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def private_rules(client, message):
    chat_id = effective_chat_id(message)
    chat_title = effective_chat(message).title

    if not await user_has_permission(message, privileges="can_change_info"):
        return

    words = message.text.split(" ")
    enabled = await get_private_note(chat_id) if len(words) == 1 else parse_toggle(words[1])
    if enabled is None and len(words) > 1:
        await message.reply(tr("private_rules.i_only_understand_the_following_yes_no"))
        return

    if len(words) > 1:
        await set_private_rule(chat_id, enabled)
    if enabled:
        await message.reply(tr("private_rules.use_of_rules_will_send_the_rules"))
    else:
        await message.reply(
            tr(
                "private_rules.all_rules_commands_will_send_the_rules",
                chat_title=html.escape(chat_title),
            )
        )
