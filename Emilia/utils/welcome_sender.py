from pyrogram.types import InlineKeyboardMarkup

from Emilia.utils.button_gen import button_markdown_parser
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.message_content import replace_content, text_value
from Emilia.utils.note_permissions import preview_text_replace
from Emilia.utils.rich_content import personalize
from Emilia.utils.saved_message import rules_markup, send_saved_message
from Emilia.utils.welcome_format import Welcomefillings


async def send_greeting_preview(
    client, message, member, greeting, *, ephemeral_message_parameters=None
):
    content, text, data_type = greeting
    text, buttons = button_markdown_parser(text)
    markup = InlineKeyboardMarkup(buttons) if buttons else None
    return await SendWelcomeMessage(
        client,
        message,
        member,
        content,
        text,
        data_type,
        markup,
        ephemeral_message_parameters=ephemeral_message_parameters,
    )


async def SendWelcomeMessage(
    client,
    message,
    NewUserJson,
    content,
    text,
    data_type,
    reply_markup,
    *,
    ephemeral_message_parameters=None,
):
    if isinstance(content, dict):
        count = (
            await client.get_chat_members_count(effective_chat_id(message))
            if "{count}" in text_value(text)
            else None
        )
        content = personalize(content, message, NewUserJson, count=count)
    else:
        text = await Welcomefillings(message, text, NewUserJson)
    preview, text = preview_text_replace(text)
    if "{rules}" in text_value(text):
        text = replace_content(text, "{rules}", "")
        rows = reply_markup.inline_keyboard if reply_markup else []
        reply_markup = InlineKeyboardMarkup(
            rows + rules_markup(client, effective_chat_id(message)).inline_keyboard
        )
    return await send_saved_message(
        client,
        message.chat.id,
        content,
        text,
        data_type,
        reply_markup=reply_markup,
        preview_disabled=preview,
        ephemeral_message_parameters=ephemeral_message_parameters,
    )
