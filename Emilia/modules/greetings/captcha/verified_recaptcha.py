from Emilia.custom_filter import command
from Emilia.database.welcome import isReCaptcha, setReCaptcha
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import is_user_admin
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.toggle import parse_toggle


@command("recaptcha", chat_scope="supergroup", allow_connected=True)
@anonadmin_checker
async def reCaptcha(client, message):
    chat_id = effective_chat_id(message)

    if not await is_user_admin(message, chat_id=chat_id, fresh=True):
        return

    words = message.text.split()
    if len(words) == 1:
        key = (
            "verified_recaptcha.recaptcha_enabled_i_m_asking_the"
            if await isReCaptcha(chat_id)
            else "verified_recaptcha.recaptcha_disabled_i_m_not_asking_the"
        )
    else:
        enabled = parse_toggle(words[1].lower()) if len(words) == 2 else None
        if enabled is None:
            return await message.reply(tr("verified_recaptcha.this_isn_t_a_boolean_excpected_one"))
        await setReCaptcha(chat_id=chat_id, reCaptcha=enabled)
        key = (
            "verified_recaptcha.from_now_on_i_ll_ask_the"
            if enabled
            else "verified_recaptcha.i_won_t_ask_the_captcha_to"
        )
    await message.reply(tr(key))
