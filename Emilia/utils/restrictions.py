from datetime import UTC, datetime, timedelta

from pyrogram.enums import ChatType
from pyrogram.types import ChatPermissions


def member_permissions(can_send_messages: bool):
    return ChatPermissions(
        can_send_messages=can_send_messages,
        can_send_audios=can_send_messages,
        can_send_documents=can_send_messages,
        can_send_photos=can_send_messages,
        can_send_videos=can_send_messages,
        can_send_video_notes=can_send_messages,
        can_send_voice_notes=can_send_messages,
        can_send_other_messages=can_send_messages,
        can_send_polls=can_send_messages,
        can_add_web_page_previews=can_send_messages,
        can_react_to_messages=can_send_messages,
        can_edit_tag=can_send_messages,
        can_change_info=can_send_messages,
        can_invite_users=can_send_messages,
        can_pin_messages=can_send_messages,
        can_manage_topics=can_send_messages,
    )


async def restrict_member(
    chat_id: int,
    user_id: int,
    *,
    can_send_messages: bool = False,
    until_date: int | datetime | None = None,
    client,
    permissions: ChatPermissions | None = None,
):
    if permissions is None:
        permissions = member_permissions(can_send_messages)
    if isinstance(until_date, int):
        until_date = datetime.fromtimestamp(until_date, UTC)
    if can_send_messages:
        return await client.restrict_chat_member(
            chat_id, user_id, permissions, until_date=until_date
        )

    from Emilia.services.captcha import invalidate, member_restriction_claim

    async with member_restriction_claim(chat_id, user_id):
        result = await client.restrict_chat_member(
            chat_id, user_id, permissions, until_date=until_date
        )
        await invalidate(client, chat_id, user_id)
        return result


async def kick_member(client, chat_id: int, user_id: int, *, chat_type: ChatType):
    if chat_type == ChatType.GROUP:
        await client.ban_chat_member(chat_id, user_id)
        return
    # Keep a failed or interrupted unban from becoming a permanent sanction.
    await client.ban_chat_member(
        chat_id, user_id, until_date=datetime.now(UTC) + timedelta(minutes=2)
    )
    await client.unban_chat_member(chat_id, user_id)
