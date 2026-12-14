import asyncio
import logging

from pyrogram.errors import ChannelPrivate, FloodWait

from Emilia.config import Config
from Emilia.custom_filter import command, listen
from Emilia.locales import tr
from Emilia.services.outbound import OutboundBusy, delivery_slot
from Emilia.utils.chat_status import is_user_admin
from Emilia.utils.client_context import bot_id
from Emilia.utils.command_policy import check_chat_scope, enforce_rate_limit
from Emilia.utils.request_scope import mark_listener_command

LOGGER = logging.getLogger(__name__)


async def _mentionall(client, message):
    try:
        await _send_mentions(client, message)
    except ChannelPrivate:
        LOGGER.info("Stopped mentions because chat %s is unavailable", message.chat.id)


async def _send_mentions(client, message):
    if not await is_user_admin(
        message, user_id=message.from_user.id if message.from_user else None, silent=False
    ):
        return

    text = " "
    reply = message.reply_to_message

    if reply:
        text = reply.text or reply.caption or " "

    elif getattr(message, "matches", None) and message.matches[0].group(1):
        text = message.text.split(None, 1)[1]

    async def send_batch(names):
        for attempt in range(2):
            try:
                async with delivery_slot(bot_id(client), message.chat.id, "mentions", max_wait=10):
                    await client.send_message(
                        message.chat.id,
                        tr("mentionall.mentionall_message_mentions", message=names, mentions=text),
                    )
                    return
            except (OutboundBusy, FloodWait) as error:
                if attempt or error.value > 60:
                    raise FloodWait(error.value) from error
                await asyncio.sleep(error.value + 1)

    usrnum = 0
    usrtxt = ""
    async for member in client.get_chat_members(message.chat.id):
        usr = member.user
        if getattr(usr, "is_deleted", False):
            continue

        usrnum += 1
        first_name = (usr.first_name or "Unknown").replace("[", "").replace("]", "")
        usrtxt += tr("mentionall.tg_user_id", user_name=first_name, user_id=usr.id)
        if usrnum == 5:
            await send_batch(usrtxt)
            await asyncio.sleep(5)
            usrnum = 0
            usrtxt = ""

    if usrtxt:
        await send_batch(usrtxt)


@command("all", chat_scope="group", rate_limit=Config.RATE_LIMIT_SUPER_HEAVY)
async def mentionall(client, message):
    await _mentionall(client, message)


@listen()
async def mentionall_watcher(client, message):
    if not message.text or not message.text.startswith("@all"):
        return
    mark_listener_command("all")
    if not await check_chat_scope(message, "group"):
        return
    if not await enforce_rate_limit(
        client,
        message,
        f"{mentionall.__module__}.{mentionall.__qualname__}",
        Config.RATE_LIMIT_SUPER_HEAVY,
    ):
        return
    await _mentionall(client, message)
