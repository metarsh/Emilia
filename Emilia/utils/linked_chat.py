from pyrogram.enums import ChatType

from Emilia.utils.cache import linked_chat_cache
from Emilia.utils.chat_context import SUPERGROUP_CHAT_TYPES
from Emilia.utils.client_context import bot_id


async def get_linked_channel(client, chat_id: int, *, fresh=False):
    cache_key = f"{bot_id(client)}:{chat_id}"
    if not fresh:
        cached = await linked_chat_cache.get(cache_key)
        if cached is not None:
            return cached["id"]
    chat = await client.get_chat(chat_id)
    linked_id = (
        chat.linked_chat.id
        if chat.type in SUPERGROUP_CHAT_TYPES
        and chat.linked_chat
        and chat.linked_chat.type == ChatType.CHANNEL
        else None
    )
    await linked_chat_cache.set(cache_key, {"id": linked_id})
    return linked_id


def is_channel_auto_forward(message) -> bool:
    return bool(
        message
        and message.automatic_forward
        and message.sender_chat
        and message.chat.type in SUPERGROUP_CHAT_TYPES
        and message.sender_chat.type == ChatType.CHANNEL
    )


async def is_linked_forward(client, message) -> bool:
    return is_channel_auto_forward(message) and message.sender_chat.id == await get_linked_channel(
        client, message.chat.id, fresh=True
    )
