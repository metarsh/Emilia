"""Telegram menu messages."""

from dataclasses import dataclass, field
from html import escape
from urllib.parse import urlsplit

from pyrogram.enums import MessageMediaType, ParseMode
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardMarkup, LinkPreviewOptions

from Emilia.ui.personal import is_panel


def public_web_url(value: str | None) -> bool:
    if not value or any(character.isspace() for character in value):
        return False
    try:
        url = urlsplit(value)
        return (
            url.scheme in {"http", "https"}
            and bool(url.hostname)
            and url.username is None
            and url.password is None
        )
    except ValueError:
        return False


def linked_text(label: str, url: str) -> str:
    if not public_web_url(url):
        raise ValueError("Expected a public HTTP or HTTPS URL")
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def card_text(title: str, *body: str, title_url: str | None = None) -> str:
    heading = linked_text(title, title_url) if title_url else escape(title)
    return "\n\n".join((f"<b>{heading}</b>", *(part for part in body if part)))


def expandable(*lines: str) -> str:
    return "<blockquote expandable>" + "\n".join(escape(line) for line in lines) + "</blockquote>"


@dataclass(frozen=True, slots=True)
class Screen:
    text: str
    reply_markup: InlineKeyboardMarkup
    link_preview_options: LinkPreviewOptions = field(
        default_factory=lambda: LinkPreviewOptions(is_disabled=True)
    )
    parse_mode: ParseMode = ParseMode.HTML

    def options(self) -> dict:
        return {
            "parse_mode": self.parse_mode,
            "reply_markup": self.reply_markup,
            "link_preview_options": self.link_preview_options,
        }

    async def reply(self, message):
        return await message.reply_text(self.text, **self.options())

    async def edit(self, message):
        try:
            if is_panel(message):
                return await message._client.edit_ephemeral_message_text(
                    message.chat.id,
                    message.receiver_user.id,
                    message.ephemeral_message_id,
                    self.text,
                    **self.options(),
                )
            if message.media and message.media != MessageMediaType.WEB_PAGE:
                sent = await self.reply(message)
                await message.edit_reply_markup(reply_markup=None)
                return sent
            return await message.edit_text(self.text, **self.options())
        except MessageNotModified:
            return message
