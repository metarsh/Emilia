from Emilia.custom_filter import command
from Emilia.database.welcome import SetCaptcha, isGetCaptcha
from Emilia.locales import tr
from Emilia.ui.keyboard import keyboard, link
from Emilia.ui.personal import personal_reply
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import bot_has_permission, user_has_permission
from Emilia.utils.client_context import bot_username
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("captcha", chat_scope="supergroup", allow_connected=True)
@anonadmin_checker
async def Captcha(client, message):
    chat_id = effective_chat_id(message)

    reading = len(message.command) == 1
    if not await user_has_permission(
        message, chat_id=chat_id, privileges="can_restrict_members", fresh=True, silent=reading
    ):
        if reading:
            return await personal_reply(
                message,
                "Resume your pending checks in our private chat.",
                start="verify",
                reply_markup=keyboard(
                    (link("Verify", f"https://t.me/{bot_username(client)}?start=verify"),)
                ),
            )
        return

    if reading:
        key = (
            "captcha.users_will_asked_complete_captcha_before_being_allowed"
            if await isGetCaptcha(chat_id)
            else "captcha.users_will_not_muted_when_joining_chat"
        )
        return await personal_reply(
            message,
            tr("captcha.change_setting_try_command_again_followed_one_yes", cleanserviceis=tr(key)),
        )
    enabled = parse_toggle(message.command[1].lower())
    if enabled is None:
        return await personal_reply(message, tr("captcha.invalid_option"))
    if enabled and not await bot_has_permission(
        message, chat_id=chat_id, privileges="can_restrict_members", fresh=True
    ):
        return
    await SetCaptcha(chat_id, enabled)
    await personal_reply(
        message,
        tr(
            "captcha.captchas_have_been_enabled_i_will_now"
            if enabled
            else "captcha.captchas_have_been_disabled_users_can_join"
        ),
    )
