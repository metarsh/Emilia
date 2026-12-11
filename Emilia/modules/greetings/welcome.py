from Emilia.custom_filter import command
from Emilia.database.welcome import (
    DEFAUT_WELCOME,
    GetCaptchaSettings,
    GetCleanService,
    GetWelcome,
    GetWelcomemessageOnOff,
    SetWelcomeMessageOnOff,
    isGetCaptcha,
)
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import check_user
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.message_actor import actor_user
from Emilia.utils.toggle import parse_toggle
from Emilia.utils.welcome_format import DefaultWelcomeFillings
from Emilia.utils.welcome_sender import send_greeting_preview


@command("welcome", allow_connected=True, chat_scope="group")
@anonadmin_checker
async def Welcome(client, message):
    chat_id = effective_chat_id(message)

    if not await check_user(message, privileges="can_change_info"):
        return

    words = message.text.split()
    if len(words) == 1:
        return await welcomeformat(message, chat_id, noformat=False)
    if not words:
        return
    if words[1] == "noformat":
        return await welcomeformat(message, chat_id, noformat=True)
    enabled = parse_toggle(words[1])
    if enabled is None:
        await message.reply(tr("errors.invalid_toggle"))
        return
    await SetWelcomeMessageOnOff(chat_id, welcome_message=enabled)
    await message.reply(
        tr(
            "welcome.i_ll_be_welcoming_all_new_members"
            if enabled
            else "welcome.i_ll_stay_quiet_when_new_members"
        )
    )


async def welcomeformat(message, chat_id, noformat=True):
    welcome = "true" if await GetWelcomemessageOnOff(chat_id) else "false"
    clean = "true" if await GetCleanService(chat_id) else "false"
    if await isGetCaptcha(chat_id):
        captcha_mode, captcha_text, captcha_kick_time = await GetCaptchaSettings(chat_id)

        if captcha_mode is None:
            captcha_mode = "button"

        if captcha_text is None:
            captcha_text = tr("welcome.click_here_prove_re_human")

        if captcha_kick_time is None:
            captcha_kick_time = "disabled"

        captcha = tr(
            "welcome.current_captcha_mode_captcha_button_will_say_captcha",
            captcha_mode=captcha_mode,
            captcha_text=captcha_text,
            captcha_kick_time=captcha_kick_time,
        )
    else:
        captcha = tr("welcome.captchas_disabled")

    WELCOME_MESSAGE = tr(
        "welcome.am_currently_welcoming_users_am_currently_deleting_services",
        welcomemessage=welcome,
        cleanservice=clean,
        captcha=captcha,
    )

    WelcomeSentMessage = await message.reply(WELCOME_MESSAGE)

    greeting = await GetWelcome(chat_id)
    if greeting and greeting[1]:
        member = None if noformat else actor_user(message)
        await send_greeting_preview(message._client, message, member, greeting)
    else:
        if noformat:
            await WelcomeSentMessage.reply(DEFAUT_WELCOME)
        else:
            welcome_message = await DefaultWelcomeFillings(
                message, DEFAUT_WELCOME, actor_user(message)
            )
            await WelcomeSentMessage.reply(welcome_message)
