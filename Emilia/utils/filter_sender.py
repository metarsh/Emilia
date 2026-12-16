import asyncio
import logging
from functools import partial

from pyrogram.errors import FloodWait
from pyrogram.types import InlineKeyboardMarkup, Message

from Emilia.services.outbound import OutboundBusy, delivery_slot
from Emilia.utils import performance
from Emilia.utils.button_gen import button_markdown_parser
from Emilia.utils.client_context import bot_id
from Emilia.utils.message_content import replace_content, text_value
from Emilia.utils.note_format import NoteFillings
from Emilia.utils.note_permissions import preview_text_replace
from Emilia.utils.rich_content import personalize
from Emilia.utils.saved_message import rules_markup, send_saved_message
from Emilia.utils.tasks import spawn

LOGGER = logging.getLogger(__name__)
_queues = {}


async def _deliver(key, chat_id, send):
    for attempt in range(2):
        try:
            async with delivery_slot(key, chat_id, "filter"):
                await send()
                return
        except OutboundBusy:
            performance.count("outbound:filter:skipped")
            return
        except FloodWait as error:
            delay = max(1, int(error.value))
            LOGGER.warning(
                "Filter cooldown in %s for %ss (attempt %s)", chat_id, delay, attempt + 1
            )
            if attempt or delay > 60:
                performance.count("outbound:filter:skipped")
                return
            await asyncio.sleep(delay + 0.1)


async def _drain(key, queue):
    try:
        while not queue.empty():
            expires, send = queue.get_nowait()
            if asyncio.get_running_loop().time() < expires:
                await _deliver(*key, send)
            else:
                performance.count("outbound:filter:expired")
    finally:
        _queues.pop(key, None)


async def SendFilterMessage(
    client,
    message: Message,
    content: str,
    text: str,
    data_type: int,
    reply_to_sender: bool = False,
):
    reply_id = (
        message.reply_to_message.id if reply_to_sender and message.reply_to_message else message.id
    )
    text, buttons = button_markdown_parser(text)
    text = NoteFillings(message, text)
    preview, text = preview_text_replace(text)
    markup = InlineKeyboardMarkup(buttons) if buttons else None
    if not buttons and "{rules}" in text_value(text):
        text = replace_content(text, "{rules}", "")
        markup = rules_markup(client, message.chat.id)
    send = partial(
        send_saved_message,
        client,
        message.chat.id,
        personalize(content, message),
        text,
        data_type,
        reply_markup=markup,
        reply_message_id=reply_id,
        preview_disabled=preview,
    )
    key = (bot_id(client), message.chat.id)
    queue = _queues.get(key)
    if queue is None:
        queue = _queues[key] = asyncio.Queue(maxsize=4)
        spawn(_drain(key, queue), name=f"filters:{key[0]}:{key[1]}")
    if queue.full():
        performance.count("outbound:filter:full")
        LOGGER.debug("Filter queue full in %s", message.chat.id)
        return
    # Don't replay a burst of old matches after a long Telegram cooldown.
    queue.put_nowait((asyncio.get_running_loop().time() + 15, send))
