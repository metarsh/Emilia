from pyrogram.types import EphemeralMessageParameters

from Emilia.custom_filter import command
from Emilia.database.welcome import (
    DEFAUT_WELCOME,
    GetCaptchaSettings,
    GetCleanService,
    SetWelcomeMessageOnOff,
    isGetCaptcha,
    set_welcome_audience,
    welcome_delivery,
)
from Emilia.locales import tr
from Emilia.ui.personal import personal_reply
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import bot_has_permission, check_user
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
    audience = words[1].lower()
    if audience in {"public", "private", "both"}:
        if audience != "public" and not await bot_has_permission(
            message,
            chat_id=chat_id,
            privileges="can_send_welcome_messages",
            silent=True,
            fresh=True,
        ):
            return await message.reply(tr("welcome.need_private_right"))
        await set_welcome_audience(chat_id, audience)
        return await message.reply(tr("welcome.delivery", audience=audience))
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


async def _preview_variant(reply_target, message, greeting, noformat, *, private=False):
    options = {}
    if private and message.chat.id < 0:
        actor = actor_user(message)
        if not actor or actor.is_bot:
            return await reply_target.reply(
                "Use your personal account to preview the private welcome."
            )
        options["ephemeral_message_parameters"] = EphemeralMessageParameters(
            receiver_user_id=actor.id
        )
    if greeting and greeting[1]:
        member = None if noformat else actor_user(message)
        await send_greeting_preview(message._client, message, member, greeting, **options)
        return
    welcome_message = (
        DEFAUT_WELCOME
        if noformat
        else await DefaultWelcomeFillings(message, DEFAUT_WELCOME, actor_user(message))
    )
    if options:
        return await personal_reply(message, welcome_message, start=None)
    await reply_target.reply(welcome_message)


async def welcomeformat(message, chat_id, noformat=True):
    enabled, audience, public, private = await welcome_delivery(chat_id)
    welcome = audience if enabled else "off"
    clean = "true" if await GetCleanService(chat_id) else "false"
    if await isGetCaptcha(chat_id):
        captcha_mode, captcha_text, _ = await GetCaptchaSettings(chat_id)
        captcha = tr(
            "welcome.current_captcha_mode_captcha_button_will_say_captcha",
            captcha_mode=captcha_mode,
            captcha_text=captcha_text,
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

    if audience in {"public", "both"}:
        await _preview_variant(WelcomeSentMessage, message, public, noformat)
    if audience == "private" or (audience == "both" and private != public):
        await _preview_variant(WelcomeSentMessage, message, private, noformat, private=True)
