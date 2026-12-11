import re

from pyrogram import Client, filters

from Emilia.database.filters import get_filter, get_filters_list
from Emilia.utils.filter_sender import SendFilterMessage


@Client.on_message(filters.all & ~filters.user(777000), group=8)
async def FilterCheckker(client, message):
    trigger_texts = _filter_trigger_texts(message)
    if not trigger_texts:
        return
    if not message.from_user:
        return
    chat_id = message.chat.id

    words = (message.text or "").split(maxsplit=2)
    for filter_name in await get_filters_list(chat_id):
        if words[:2] == ["filter", filter_name]:
            return

        pattern = r"( |^|[^\w])" + re.escape(filter_name) + r"( |$|[^\w])"
        if any(re.search(pattern, text, flags=re.IGNORECASE) for text in trigger_texts):
            saved = await get_filter(chat_id, filter_name)
            if saved is None:
                continue
            _, content, text, data_type, reply_to_sender = saved
            await SendFilterMessage(
                client,
                message,
                content=content,
                text=text,
                data_type=data_type,
                reply_to_sender=reply_to_sender,
            )


def _filter_trigger_texts(message):
    texts = []
    if message.text:
        texts.append(message.text)
    if message.caption:
        texts.append(message.caption)
    if message.dice:
        dice_emoji = getattr(message.dice, "emoji", None)
        dice_value = getattr(message.dice, "value", None)
        if dice_emoji:
            texts.extend([dice_emoji, f"dice:{dice_emoji}"])
        if dice_value is not None:
            texts.append(f"dice:{dice_value}")
        if dice_emoji and dice_value is not None:
            texts.append(f"{dice_emoji}:{dice_value}")
    return texts
