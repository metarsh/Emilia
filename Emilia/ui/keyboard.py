import unicodedata

from pyrogram.enums import ButtonStyle
from pyrogram.types import DisabledButton, InlineKeyboardButton, InlineKeyboardMarkup

from .message import public_web_url


def disabled(label: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(label, disabled=DisabledButton())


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


def compact_label(value: str, width: int = 26) -> str:
    text = " ".join(value.split())
    used = 0
    cut = 0
    for i, char in enumerate(text):
        if unicodedata.category(char) not in {"Mn", "Me", "Cf"}:
            used += 2 if unicodedata.east_asian_width(char) in "WF" or char in "MW@%" else 1
        if used < width:
            cut = i + 1
        if used > width:
            return text[:cut].rstrip(" \u200d") + "…"
    return text
