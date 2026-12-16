from pyrogram.enums import ChatType
from pyrogram.errors import BadRequest, Forbidden
from pyrogram.types import EphemeralMessageParameters, User

from Emilia.utils.chat_context import GROUP_CHAT_TYPES
from Emilia.utils.client_context import bot_username
from Emilia.utils.message_actor import actor_user


def is_panel(message):
    return getattr(message, "ephemeral_message_id", None) is not None


def attach_recipient(message, recipient):
    """Restore the recipient that Telegram omits from ephemeral send results."""
    if (
        message is not None
        and is_panel(message)
        and getattr(message, "receiver_user", None) is None
    ):
        message.receiver_user = User(id=recipient)
    return message


def personal_actor(query):
    message = query.message
    if not message or not query.from_user:
        return False
    if message.chat.type == ChatType.PRIVATE:
        return message.chat.id == query.from_user.id
    return is_panel(message) and getattr(message.receiver_user, "id", None) == query.from_user.id


def panel_id(message):
    return (
        f"e{message.receiver_user.id}:{message.ephemeral_message_id}"
        if is_panel(message)
        else message.id
    )


def panel_recipient(message, fallback_user=None):
    if is_panel(message) and getattr(message, "receiver_user", None):
        return message.receiver_user.id
    if fallback_user is not None:
        return getattr(fallback_user, "id", fallback_user)
    user = getattr(message, "from_user", None)
    if user and not getattr(user, "is_bot", False):
        return user.id
    chat = getattr(message, "chat", None)
    if chat and chat.type == ChatType.PRIVATE:
        return chat.id
    return None


async def personal_reply(message, text, *, start="help_", **options):
    if message.chat.type == ChatType.PRIVATE:
        return await message.reply_text(text, **options)
    if message.chat.type not in GROUP_CHAT_TYPES:
        return None
    client = message._client
    thread_id = getattr(message, "message_thread_id", None)
    if thread_id and "message_thread_id" not in options:
        options["message_thread_id"] = thread_id

    actor = actor_user(message)
    if is_panel(message) and getattr(message.from_user, "is_bot", False):
        recipient = getattr(message.receiver_user, "id", None)
    else:
        recipient = actor.id if actor and not getattr(actor, "is_bot", False) else None
    if recipient is not None:
        try:
            sent = await client.send_message(
                message.chat.id,
                text,
                ephemeral_message_parameters=EphemeralMessageParameters(receiver_user_id=recipient),
                **options,
            )
        except (BadRequest, Forbidden):
            if is_panel(message):
                return None
        else:
            return attach_recipient(sent, recipient)
    if start and not is_panel(message):
        from Emilia.ui.keyboard import keyboard, link

        markup = keyboard(
            (link("Open Emilia", f"https://t.me/{bot_username(client)}?start={start}"),)
        )
        return await message.reply_text("Open Emilia in private.", reply_markup=markup)
    return None


_PANEL_REPLY_METHODS = {
    "send_message": "reply_text",
    "send_photo": "reply_photo",
    "send_document": "reply_document",
}


async def send_for_panel(
    message,
    payload,
    *,
    method="send_message",
    fallback_user=None,
    client=None,
    **options,
):
    if not is_panel(message):
        reply_method = getattr(message, _PANEL_REPLY_METHODS[method])
        return await reply_method(payload, **options)

    target_client = client or message._client
    kwargs = dict(options)
    thread_id = getattr(message, "message_thread_id", None)
    if thread_id and "message_thread_id" not in kwargs:
        kwargs["message_thread_id"] = thread_id
    recipient = panel_recipient(message, fallback_user)
    if (
        not isinstance(recipient, int)
        or recipient <= 0
        or message.chat.type not in GROUP_CHAT_TYPES
    ):
        return None
    kwargs["ephemeral_message_parameters"] = EphemeralMessageParameters(receiver_user_id=recipient)
    sent = await getattr(target_client, method)(message.chat.id, payload, **kwargs)
    return attach_recipient(sent, recipient)


async def delete_panel(message):
    if not is_panel(message):
        return await message.delete()
    return await message._client.delete_ephemeral_message(
        chat_id=message.chat.id,
        receiver_user_id=message.receiver_user.id,
        ephemeral_message_id=message.ephemeral_message_id,
    )
