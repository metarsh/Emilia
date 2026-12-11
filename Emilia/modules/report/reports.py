from Emilia.custom_filter import command
from Emilia.database.report import get_report, reports_db
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import user_has_permission
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("reports", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def reports(client, message):
    chat_id = effective_chat_id(message)

    if not await user_has_permission(message, chat_id=chat_id, privileges="can_change_info"):
        return

    words = message.text.split()
    if len(words) < 2:
        status = (
            "reports.reports_currently_enabled_chat_users_can_use_report"
            if await get_report(chat_id)
            else "reports.reports_currently_disabled_chat"
        )
        await message.reply(
            tr(
                "reports.change_setting_try_command_again_one_following_args",
                current_setting=tr(status),
            )
        )
        return

    enabled = parse_toggle(words[1])
    if enabled is None:
        await message.reply(tr("errors.invalid_toggle"))
        return

    await reports_db(chat_id, enabled)
    await message.reply(
        tr(
            "reports.users_will_now_be_able_to_report"
            if enabled
            else "reports.users_will_no_longer_be_able_to"
        )
    )
