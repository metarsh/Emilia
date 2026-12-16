from pyrogram.enums import ChatJoinRequestQueryResult, ChatMemberStatus, ChatType
from pyrogram.errors import (
    HideRequesterMissing,
    QueryIdInvalid,
    RPCError,
    UserAlreadyParticipant,
    UserNotParticipant,
)
from pyrogram.types import InlineKeyboardMarkup

from Emilia.database.federations import get_chat_fed, get_fban_user
from Emilia.database.welcome import (
    AppendVerifiedUsers,
    DeleteUsercaptchaData,
)
from Emilia.services.captcha import is_current, mark_approving, member_restriction_claim, remove
from Emilia.utils.client_context import bot_id
from Emilia.utils.restrictions import kick_member, restrict_member
from Emilia.utils.tasks import spawn


async def remove_captcha_button(client, chat_id, message_id, token):
    """Keep the welcome's existing links after verification ends."""
    if not message_id:
        return
    try:
        message = await client.get_messages(chat_id, message_id)
        if not message or not getattr(message.reply_markup, "inline_keyboard", None):
            return
        rows = []
        for row in message.reply_markup.inline_keyboard:
            kept = [
                button
                for button in row
                if not (
                    button.callback_data == f"captcha_{token}"
                    or (
                        button.url
                        and "?start=captcha_" in button.url
                        and button.url.endswith(f"_{token}")
                    )
                )
            ]
            if kept:
                rows.append(kept)
        if rows == message.reply_markup.inline_keyboard:
            return
        await client.edit_message_reply_markup(
            chat_id, message_id, reply_markup=InlineKeyboardMarkup(rows) if rows else None
        )
    except RPCError:
        pass


def owns_restriction(client, member):
    return (
        member is not None
        and member.status == ChatMemberStatus.RESTRICTED
        and member.is_member is True
        and getattr(member.restricted_by, "id", None) == bot_id(client)
    )


async def passedAction(
    client, chat_id: int, user_id: int, message_id: int, *, source="member", challenge=None
):
    fed_id = await get_chat_fed(chat_id)
    if fed_id and (await get_fban_user(fed_id, user_id))[0]:
        raise ValueError("A federation-banned user cannot complete verification")
    if source == "join_request":
        from Emilia.database.autoapprove import get_autoapprove_mode
        from Emilia.modules.autoapprove import check_cas

        mode = await get_autoapprove_mode(chat_id)
        expected = "rules" if challenge and challenge.get("mode") == "rules" else "captcha"
        if challenge and challenge.get("request_mode"):
            expected = challenge["request_mode"]
        if (
            mode not in {"captcha", "rules"}
            or (challenge and "mode" in challenge and mode != expected)
            or await check_cas(user_id) is not False
        ):
            raise ValueError("This join request requires administrator review")
        if challenge and not await mark_approving(challenge):
            raise ValueError("This CAPTCHA is no longer active")
        try:
            if challenge and challenge.get("guardian_id"):
                try:
                    await client.answer_chat_join_request_query(
                        challenge["guardian_id"], ChatJoinRequestQueryResult.APPROVE
                    )
                except QueryIdInvalid:
                    await client.approve_chat_join_request(chat_id, user_id)
            else:
                await client.approve_chat_join_request(chat_id, user_id)
        except (HideRequesterMissing, UserAlreadyParticipant) as error:
            if challenge:
                await remove(challenge)
            raise ValueError("Join request closed") from error
    else:
        try:
            member = await client.get_chat_member(chat_id, user_id)
        except UserNotParticipant:
            member = None
        if not owns_restriction(client, member):
            if challenge:
                await remove(challenge)
            raise ValueError("This restriction no longer belongs to verification")
        if challenge and not await is_current(challenge):
            raise ValueError("This CAPTCHA is no longer active")
        await restrict_member(chat_id, user_id, can_send_messages=True, client=client)
    await AppendVerifiedUsers(chat_id, user_id)
    await DeleteUsercaptchaData(chat_id, user_id)
    if challenge and message_id:
        spawn(
            remove_captcha_button(client, chat_id, message_id, challenge["token"]),
            name="captcha:cleanup",
        )


async def failedAction(
    client, message, user_id: int, chat_id: int, message_id: int, *, source="member", challenge=None
):
    if source == "join_request":
        if challenge and not await is_current(challenge):
            return
        if challenge and challenge.get("guardian_id"):
            try:
                await client.answer_chat_join_request_query(
                    challenge["guardian_id"], ChatJoinRequestQueryResult.DECLINE
                )
            except QueryIdInvalid:
                await client.decline_chat_join_request(chat_id, user_id)
        else:
            await client.decline_chat_join_request(chat_id, user_id)
        return
    async with member_restriction_claim(chat_id, user_id):
        member = await client.get_chat_member(chat_id, user_id)
        if not owns_restriction(client, member):
            return
        if challenge and not await is_current(challenge):
            return
        await kick_member(client, chat_id, user_id, chat_type=ChatType.SUPERGROUP)
    if challenge and message_id:
        spawn(
            remove_captcha_button(client, chat_id, message_id, challenge["token"]),
            name="captcha:cleanup",
        )
