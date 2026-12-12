from pyrogram.enums import ButtonStyle
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .message import public_web_url


def callback(
    label: str, data: str, *, style: ButtonStyle = ButtonStyle.DEFAULT
) -> InlineKeyboardButton:
    if not 1 <= len(data.encode("utf-8")) <= 64:
        raise ValueError("Callback data must be 1–64 UTF-8 bytes")
    if style is ButtonStyle.LINK:
        raise ValueError("Link style is unavailable on an inline keyboard")
    return InlineKeyboardButton(label, callback_data=data, style=style)


def link(label: str, url: str, *, style: ButtonStyle = ButtonStyle.DEFAULT) -> InlineKeyboardButton:
    if not public_web_url(url):
        raise ValueError("Expected a public HTTP or HTTPS URL")
    return InlineKeyboardButton(label, url=url, style=style)


def keyboard(*rows: tuple[InlineKeyboardButton, ...], columns: int = 2) -> InlineKeyboardMarkup:
    if any(not 1 <= len(row) <= columns for row in rows):
        raise ValueError("Button row exceeds the width of this menu")
    return InlineKeyboardMarkup([list(row) for row in rows])
