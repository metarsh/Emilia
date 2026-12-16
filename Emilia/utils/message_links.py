from html import escape

from pyrogram.enums import ChatType

from Emilia.utils.chat_context import SUPERGROUP_CHAT_TYPES


def message_reference(message, label: str, *, html=False) -> str:
    link = message.link if message.chat.type in (*SUPERGROUP_CHAT_TYPES, ChatType.CHANNEL) else None
    if html:
        return (
            f'<a href="{escape(link, quote=True)}">{escape(label)}</a>' if link else escape(label)
        )
    return f"[{label}]({link})" if link else label
