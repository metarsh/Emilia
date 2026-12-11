import html

from pyrogram.enums import ButtonStyle, ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from Emilia.locales import tr
from Emilia.utils.cb_token import stash, unstash
from Emilia.utils.chat_context import effective_chat, effective_chat_id
from Emilia.utils.chat_status import has_chat_permission
from Emilia.utils.menu_guard import CallbackAccess
from Emilia.utils.message_actor import actor_id


async def authorize_chat_confirmation(client, query, action, *, owner=False, privilege=None):
    data = await read_confirmation(client, query, action)
    if data is None:
        return None
    if not await CallbackAccess(chat_id=data["chat_id"], owner=owner, privilege=privilege).allows(
        client, query
    ):
        return None
    return (
        data if await read_confirmation(client, query, action, consume=True) is not None else None
    )


async def send_confirmation(message, text, action, data, choices, *, client, users=None):
    sent = await message.answer(text, parse_mode=ParseMode.HTML)
    token = await stash(
        {"action": action, "data": data, "users": users},
        ttl=900,
        client=client,
        chat_id=sent.chat.id,
        message_id=sent.id,
    )
    await sent.edit_reply_markup(
        InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(label, callback_data=f"{prefix}_{token}", style=style)
                    for prefix, label, style in choices
                ]
            ]
        )
    )
    return sent


async def read_confirmation(client, query, action, *, consume=False):
    if not await CallbackAccess(public=True).allows(client, query):
        return None
    token = (query.data or "").split("_", 1)[-1]
    context = {"client": client, "chat_id": query.message.chat.id, "message_id": query.message.id}
    record = await unstash(token, **context)
    if (
        not isinstance(record, dict)
        or record.get("action") != action
        or (record.get("users") is not None and query.from_user.id not in record["users"])
    ):
        await query.answer(tr("custom_filter.this_button_has_expired"), show_alert=True)
        return None
    if consume and await unstash(token, consume=True, **context) is None:
        await query.answer(tr("custom_filter.this_button_has_expired"), show_alert=True)
        return None
    return record["data"]


async def confirm_chat_reset(
    client,
    message,
    *,
    action,
    prefix,
    prompt,
    label,
    denied,
    find_items=None,
    empty=None,
    owner=True,
):
    chat_id = effective_chat_id(message)
    if not await has_chat_permission(client, chat_id, actor_id(message), owner=owner):
        return await message.reply(tr(denied))
    title = html.escape(effective_chat(message).title or str(chat_id))
    if find_items is not None and not await find_items(chat_id):
        return await message.reply(tr(empty, title=title))
    await send_confirmation(
        message,
        tr(prompt, title=title),
        action,
        {"chat_id": chat_id},
        [
            (f"{prefix}y", tr(label), ButtonStyle.DANGER),
            (f"{prefix}n", tr("buttons.cancel"), ButtonStyle.DEFAULT),
        ],
        client=client,
    )


async def apply_chat_reset(
    client, query, *, action, affirmative, reset, success, owner=True, privilege=None
):
    data = await authorize_chat_confirmation(
        client, query, action, owner=owner, privilege=privilege
    )
    if data is None:
        return
    if query.data.startswith(f"{affirmative}_"):
        await reset(data["chat_id"])
        text = tr(success)
    else:
        text = tr("clone.cancelled")
    await query.message.edit_text(text)
