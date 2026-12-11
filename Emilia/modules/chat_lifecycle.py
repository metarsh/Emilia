from pyrogram import Client, filters
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import ChatRestricted

from Emilia.services.chat_lifecycle import chat_lock, record_membership
from Emilia.services.nightmode import nightmode_membership_changed
from Emilia.utils.chat_status import member_has_permission, member_is_present
from Emilia.utils.client_context import bot_id
from Emilia.utils.write_guard import forget_left_chat, leave_muted_chat


@Client.on_chat_member_updated(filters.group, group=688)
async def on_bot_membership(client, update):
    member = update.new_chat_member
    affected = member or update.old_chat_member
    if not affected or affected.user.id != bot_id(client):
        return
    chat_id = update.chat.id
    present = member_is_present(member)
    can_restrict = member_has_permission(member, "can_restrict_members")
    date = getattr(update, "date", None)

    async with chat_lock(client, chat_id):
        observation = {"observed_at": date.timestamp()} if date is not None else {}
        accepted = await record_membership(
            client, chat_id, present=present, can_restrict=can_restrict, **observation
        )
        if accepted is False:
            return
        await nightmode_membership_changed(client, chat_id, present, can_restrict)
        if member and member.status in {ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR}:
            forget_left_chat(client, chat_id)
        elif (
            present
            and member.status == ChatMemberStatus.RESTRICTED
            and member.permissions
            and member.permissions.can_send_messages is not True
        ):
            await leave_muted_chat(client, chat_id, ChatRestricted())
