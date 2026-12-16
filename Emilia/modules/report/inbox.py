import html

from bson import ObjectId
from pyrogram.enums import ChatType, ParseMode
from pyrogram.errors import RPCError
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions

from Emilia.custom_filter import callbackquery, command
from Emilia.services import mod_inbox
from Emilia.ui.personal import personal_reply
from Emilia.utils.client_context import bot_username
from Emilia.utils.menu_guard import CallbackAccess

_PRIVATE = {
    "parse_mode": ParseMode.HTML,
    "link_preview_options": LinkPreviewOptions(is_disabled=True),
}


def _link(client, kind, chat_id):
    return f"https://t.me/{bot_username(client)}?start={kind}_{chat_id}"


async def _chat_title(client, chat_id):
    try:
        return (await client.get_chat(chat_id)).title or str(chat_id)
    except RPCError:
        return str(chat_id)


@command("appeallink", chat_scope="group")
async def appeal_link(client, message):
    if not message.from_user or message.sender_chat:
        return
    if not await mod_inbox.authorized(client, message.chat.id, message.from_user.id):
        return await personal_reply(
            message, "Only group admins can get the appeal link.", start=None
        )
    await personal_reply(
        message,
        "Share this link in your rules so banned members can appeal.\n\n"
        + _link(client, "appeal", message.chat.id),
        start=None,
        **_PRIVATE,
    )


async def open_appeal(client, message, chat_id):
    if not await mod_inbox.authorized(client, chat_id, message.from_user.id, appeal=True):
        return await message.reply_text("I couldn’t verify a ban or restriction for you here.")
    title = await _chat_title(client, chat_id)
    await message.reply_text(
        f"<b>Appeal to {html.escape(title)}</b>\n\nTell the group admins what happened in up to 800 characters. They’ll see your Telegram ID.\n\n<code>/appeal {chat_id} your reason</code>",
        **_PRIVATE,
    )


@command("appeal", chat_scope="private")
async def appeal(client, message):
    parts = message.text.split(None, 2)
    if (
        len(parts) != 3
        or not parts[1].startswith("-")
        or not parts[1][1:].isascii()
        or not parts[1][1:].isdigit()
        or len(parts[1]) > 17
        or len(parts[2]) > 800
    ):
        return await message.reply_text(
            "Use your group’s appeal link, then send /appeal followed by the group ID and up to 800 characters."
        )
    chat_id = int(parts[1])
    if chat_id >= 0 or not await mod_inbox.authorized(
        client, chat_id, message.from_user.id, appeal=True
    ):
        return await message.reply_text("I couldn’t verify a ban or restriction for you here.")
    created = await mod_inbox.submit(client, chat_id, message.from_user.id, reason=parts[2])
    await message.reply_text(
        "Your appeal is in the admins’ inbox." if created else "Your appeal is already pending."
    )


@command("inbox", chat_scope="group")
async def inbox(client, message):
    if not message.from_user or message.sender_chat:
        return
    if not await mod_inbox.authorized(client, message.chat.id, message.from_user.id):
        return await personal_reply(message, "Only group admins can open the inbox.", start=None)
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("Open inbox", url=_link(client, "inbox", message.chat.id))]]
    )
    await personal_reply(
        message,
        "Review reports and appeals in private.",
        start=f"inbox_{message.chat.id}",
        reply_markup=keyboard,
    )


async def open_inbox(client, message, chat_id, *, edit=False):
    send = message.edit_text if edit else message.reply_text
    if message.chat.type != ChatType.PRIVATE:
        return
    if not await mod_inbox.authorized(client, chat_id, message.chat.id):
        return await send("Only current group admins can open this inbox.")
    case = await mod_inbox.next_case(client, chat_id)
    title = html.escape(await _chat_title(client, chat_id))
    if not case:
        return await send(f"<b>{title}</b>\n\nNo open reports or appeals.", **_PRIVATE)
    rows = []
    if case["message_id"]:
        body = f"Reported user: <code>{case['target_id']}</code>\nMessage: <code>{case['message_id']}</code>"
        if str(chat_id).startswith("-100"):
            rows.append(
                [
                    InlineKeyboardButton(
                        "View message",
                        url=f"https://t.me/c/{str(chat_id)[4:]}/{case['message_id']}",
                    )
                ]
            )
    else:
        body = f"Appeal from <code>{case['author_id']}</code>\n\n{html.escape(case['reason'])}\n\nClosing the appeal leaves restrictions unchanged."
    rows.append(
        [InlineKeyboardButton("Mark reviewed", callback_data=f"case:{chat_id}:{case['_id']}")]
    )
    await send(f"<b>{title}</b>\n\n{body}", reply_markup=InlineKeyboardMarkup(rows), **_PRIVATE)


@callbackquery(r"^case:-[0-9]{1,16}:[a-f0-9]{24}$", access=CallbackAccess(public=True))
async def close_case(client, query):
    _, group, key = query.data.split(":")
    chat_id = int(group)
    if (
        query.message.chat.type != ChatType.PRIVATE
        or query.from_user.id != query.message.chat.id
        or not await mod_inbox.authorized(client, chat_id, query.from_user.id)
    ):
        return await query.answer("Only current group admins can review this.", show_alert=True)
    case = await mod_inbox.resolve(client, chat_id, query.from_user.id, ObjectId(key))
    await query.answer("Reviewed." if case else "Already reviewed.")
    await open_inbox(client, query.message, chat_id, edit=True)
