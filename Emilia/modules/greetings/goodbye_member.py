from pyrogram import Client, filters
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import RPCError
from pyrogram.types import ChatMemberUpdated, InlineKeyboardMarkup, Message

from Emilia.database.welcome import (
    DEFAUT_GOODBYE,
    GetCleanService,
    GetGoobye,
    GetGoodbyemessageOnOff,
)
from Emilia.services.outbound import automatic_send
from Emilia.utils.button_gen import button_markdown_parser
from Emilia.utils.client_context import bot_id
from Emilia.utils.decorators import leavemute
from Emilia.utils.welcome_format import DefaultWelcomeFillings
from Emilia.utils.welcome_sender import SendWelcomeMessage


@Client.on_message(filters.service & filters.group, group=59)
async def cleannnnn(_, message: Message):
    if await GetCleanService(message.chat.id):
        try:
            await message.delete()
        except (RPCError, OSError):
            pass


@Client.on_chat_member_updated(filters.group, group=790)
@leavemute
async def goodbye_member(client: Client, message: ChatMemberUpdated):
    old, new = message.old_chat_member, message.new_chat_member
    if not old or (new and new.status not in {ChatMemberStatus.LEFT, ChatMemberStatus.BANNED}):
        return
    if old.user.id == bot_id(client) or old.status in {
        ChatMemberStatus.LEFT,
        ChatMemberStatus.BANNED,
    }:
        return

    chat_id = message.chat.id
    user = old.user
    if not await GetGoodbyemessageOnOff(chat_id):
        return
    # If user set goodbye
    greeting = await GetGoobye(chat_id)
    if greeting and greeting[1]:
        Content, Text, DataType = greeting
        Text, buttons = button_markdown_parser(Text)

        # If Goodbye message has button greater than 0
        reply_markup = None
        if len(buttons) > 0:
            reply_markup = InlineKeyboardMarkup(buttons)

        await automatic_send(
            client,
            chat_id,
            "goodbye",
            SendWelcomeMessage,
            client,
            message,
            user,
            Content,
            Text,
            DataType,
            reply_markup=reply_markup,
        )
    else:
        # If Goodbye has No any messages set
        Text = await DefaultWelcomeFillings(message, DEFAUT_GOODBYE, user)
        reply_markup = None
        await automatic_send(
            client,
            chat_id,
            "goodbye",
            client.send_message,
            chat_id,
            text=Text,
            reply_markup=reply_markup,
        )
