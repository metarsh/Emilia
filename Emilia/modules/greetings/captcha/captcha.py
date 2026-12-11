from Emilia.custom_filter import command
from Emilia.database.welcome import SetCaptcha, isGetCaptcha
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import bot_has_permission, user_has_permission
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("captcha", chat_scope="supergroup", allow_connected=True)
@anonadmin_checker
async def Captcha(client, message):
    chat_id = effective_chat_id(message)

    if not await user_has_permission(
        message, chat_id=chat_id, privileges="can_restrict_members", fresh=True, silent=False
    ):
        return

    if len(message.command) == 1:
        key = (
            "captcha.users_will_asked_complete_captcha_before_being_allowed"
            if await isGetCaptcha(chat_id)
            else "captcha.users_will_not_muted_when_joining_chat"
        )
        return await message.reply(
            tr("captcha.change_setting_try_command_again_followed_one_yes", cleanserviceis=tr(key))
        )
    enabled = parse_toggle(message.command[1].lower())
    if enabled is None:
        return await message.reply(tr("captcha.invalid_option"))
    if enabled and not await bot_has_permission(
        message, chat_id=chat_id, privileges="can_restrict_members", fresh=True
    ):
        return
    await SetCaptcha(chat_id, enabled)
    await message.reply(
        tr(
            "captcha.captchas_have_been_enabled_i_will_now"
            if enabled
            else "captcha.captchas_have_been_disabled_users_can_join"
        )
    )
