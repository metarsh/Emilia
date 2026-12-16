"""Resume a pending challenge from the member's own private Home screen."""

from pyrogram.enums import ChatType
from pyrogram.errors import RPCError

from Emilia.custom_filter import callbackquery
from Emilia.locales import tr
from Emilia.modules.greetings.captcha.captcharules_button import ruleCaptchaButton
from Emilia.modules.greetings.captcha.text_captcha import dispatch_text_math_captcha
from Emilia.services import captcha
from Emilia.ui.onboarding import pending_verifications
from Emilia.utils.menu_guard import CallbackAccess

PAGE_SIZE = 6


async def _show(client, message, page=0):
    rows = await captcha.pending_page(client, message.chat.id, page * PAGE_SIZE, PAGE_SIZE + 1)
    if page and not rows:
        return await _show(client, message)
    screen = pending_verifications(rows[:PAGE_SIZE], page, len(rows) > PAGE_SIZE)
    return await screen.edit(message)


@callbackquery(
    r"verify:(?:list:[0-9]{1,5}|resume:[A-Za-z0-9_-]{16})$", access=CallbackAccess(public=True)
)
async def pending_callback(client, query):
    msg = query.message
    if msg.chat.type != ChatType.PRIVATE or msg.chat.id != query.from_user.id:
        return await query.answer(tr("text_captcha.this_wasn_t_for_you"), show_alert=True)
    _, action, value = query.data.split(":")
    if action == "list":
        await query.answer()
        return await _show(client, msg, int(value))
    challenge = await captcha.recover(client, query.from_user.id, value)
    if not challenge:
        await query.answer(tr("captcha.no_longer_pending"))
        return await _show(client, msg)
    if await captcha.busy(challenge):
        return await query.answer(tr("captcha.processing"))

    stage = challenge["stage"]
    chat_id = challenge["chat_id"]
    # A join request can use a temporary peer. Here the user opened the DM.
    challenge["private_chat_id"] = msg.chat.id
    try:
        if stage == "rules" or (stage == "button" and challenge["rules"]):
            sent = await ruleCaptchaButton(
                client, query, chat_id, challenge["welcome_id"], challenge=challenge
            )
        elif stage in {"text", "math"}:
            sent = await dispatch_text_math_captcha(
                client, msg.chat.id, chat_id, stage, challenge=challenge
            )
        elif stage == "button":
            sent = await captcha.complete(client, challenge)
        else:
            return await query.answer(tr("captcha.no_longer_pending"))
    except (ValueError, RPCError):
        return await query.answer(tr("captcha.review_required"), show_alert=True)
    if not sent:
        return await query.answer(tr("captcha.processing"))
    if stage == "button" and not challenge["rules"]:
        key = (
            "autoapprove.captcha_passed_you_have_been_approved_to"
            if challenge["source"] == "join_request"
            else "button_captcha.thank_for_your_time"
        )
        await query.answer(tr(key))
        return await _show(client, msg)
    await query.answer()
