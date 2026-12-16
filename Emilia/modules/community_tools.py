"""Group contributions stay separate from Telegram administrator authority."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from html import escape

from pyrogram import Client, filters
from pyrogram.enums import (
    ButtonStyle,
    ChatType,
    MessageEntityType,
    ParseMode,
    PollType,
    SuggestedPostState,
)
from pyrogram.errors import RPCError

from Emilia.custom_filter import callbackquery, command
from Emilia.database.connection import get_settings_groups
from Emilia.services.group_setup import get_setup
from Emilia.ui.keyboard import callback, keyboard
from Emilia.ui.onboarding import quick_setup
from Emilia.ui.personal import personal_reply
from Emilia.utils.admins import cache_collection
from Emilia.utils.cb_token import stash, unstash
from Emilia.utils.chat_status import (
    get_chat_member_cached,
    member_has_permission,
    member_is_admin,
    member_is_present,
)
from Emilia.utils.client_context import bot_id
from Emilia.utils.decorators import _invalidate_admin_caches
from Emilia.utils.errors import telegram_error_text
from Emilia.utils.get_user import resolve_peer_target, target_arguments
from Emilia.utils.menu_guard import CallbackAccess
from Emilia.utils.time import time_converter


@Client.on_message(filters.group & filters.service, group=687)
async def ownership(client, message):
    change = message.chat_owner_changed or message.chat_owner_left
    if not change:
        return
    from Emilia.modules.admin import _adminlist_cache

    chat = message.chat.id
    identity = bot_id(client)
    ids = {
        u.id for u in (message.from_user, change.new_owner, getattr(change, "old_owner", None)) if u
    }
    async for record in cache_collection.find(
        {"chat_id": chat, "bot_id": identity, "is_admin": True}, {"user_id": 1}
    ):
        ids.add(record["user_id"])
    for user in ids:
        await _invalidate_admin_caches(chat, user, client=client)
    await _adminlist_cache.delete(f"list:{identity}:{chat}")


async def _resolve_tag_target(client, message):
    parsed = target_arguments(message)
    token = (message.text or "").split()[1] if len((message.text or "").split()) > 1 else ""
    entities = message.entities or ()
    has_mention_entity = any(
        e.type
        in (MessageEntityType.TEXT_MENTION, MessageEntityType.MENTION, MessageEntityType.TEXT_LINK)
        for e in entities
    )
    explicit_peer = (
        message.reply_to_message is not None
        or has_mention_entity
        or isinstance(parsed.target, int)
        or token.startswith("@")
        or "t.me/" in token.lower()
    )
    if not explicit_peer:
        return None, None
    user = await resolve_peer_target(client, parsed.target)
    if user is None or getattr(user, "type", None) is not None:
        return None, None
    return user, parsed.remainder


@command(["tag", "untag", "tags"], chat_scope="group")
async def member_tag(client, message):
    user, tag = await _resolve_tag_target(client, message)
    action = message.command[0].lower()
    if action == "tags":
        user = user or message.from_user
        if not user:
            return
        member = await get_chat_member_cached(client, message.chat.id, user.id, fresh=True)
        label = getattr(member, "tag", None)
        return await personal_reply(
            message, f"Member tag: {label or 'None'}", parse_mode=ParseMode.DISABLED
        )
    if not message.from_user or message.sender_chat:
        return await message.reply_text("Send this from your personal account.")
    for uid in (message.from_user.id, bot_id(client)):
        member = await get_chat_member_cached(client, message.chat.id, uid, fresh=True)
        if not member_has_permission(member, "can_manage_tags"):
            return await personal_reply(message, "We both need permission to manage tags.")
    if not user or (
        action == "tag"
        and (not tag or len(tag) > 16 or not all(c.isalnum() or c in " -_" for c in tag))
    ):
        return await personal_reply(
            message,
            "Reply with /tag Artist or /untag. Use up to 16 letters, numbers, spaces or dashes.",
        )
    try:
        await client.set_chat_member_tag(message.chat.id, user.id, tag if action == "tag" else "")
    except RPCError as exc:
        return await personal_reply(
            message, telegram_error_text(exc) or "Telegram couldn’t update this tag."
        )
    await _invalidate_admin_caches(message.chat.id, user.id, client=client)
    await personal_reply(message, "Tag updated.")


def poll_options(command, raw):
    parts = [part.strip() for part in raw.split("|")]
    labels = {
        "voteplay": "What should we play next?",
        "anipoll": "What should we watch?",
        "watchparty": "When should we watch?",
    }
    question = labels[command] if command in labels else parts.pop(0)
    quiz = command == "quiz"
    answers = [i for i, x in enumerate(parts) if x.startswith("*")] if quiz else []
    options = [x.removeprefix("*").strip() if quiz else x for x in parts]
    if not (
        1 <= len(question) <= 300
        and 2 <= len(options) <= 10
        and all(1 <= len(x) <= 100 for x in options)
        and len(set(options)) == len(options)
    ):
        raise ValueError
    if quiz and (not answers or len(answers) == len(options)):
        raise ValueError
    if quiz:
        return {
            "question": question,
            "options": options,
            "type": PollType.QUIZ,
            "shuffle_options": True,
            "correct_option_ids": answers,
            "allows_multiple_answers": len(answers) > 1,
        }
    return {
        "question": question,
        "options": options,
        "is_anonymous": command != "suggest",
        "allows_revoting": True,
        "allows_multiple_answers": command == "watchparty",
        "allow_adding_options": command == "suggest",
    }


@command(
    ["poll", "quiz", "voteplay", "anipoll", "watchparty", "suggest", "votemute"], chat_scope="group"
)
async def community_poll(client, message):
    if (
        not message.from_user
        or message.sender_chat
        or not member_is_admin(
            await get_chat_member_cached(client, message.chat.id, message.from_user.id, fresh=True)
        )
    ):
        return await personal_reply(message, "Ask a group admin to start the vote.")
    if message.command[0].lower() == "votemute":
        target = message.reply_to_message
        user = target.from_user if target and not target.sender_chat else None
        if not user or user.is_bot or user.id == message.from_user.id:
            return await personal_reply(message, "Reply to a member’s message with /votemute.")
        member = await get_chat_member_cached(client, message.chat.id, user.id, fresh=True)
        if not member_is_present(member) or member_is_admin(member):
            return await personal_reply(message, "Choose a regular group member.")
        return await client.send_poll(
            message.chat.id,
            question=f"Should admins mute {(user.first_name or 'this member')[:64]}? (Advisory vote)",
            options=["Yes", "No"],
            is_anonymous=True,
            open_period=300,
            hide_results_until_closes=True,
            protect_content=True,
            message_thread_id=message.message_thread_id,
        )
    try:
        options = poll_options(message.command[0].lower(), message.text.partition(" ")[2])
    except ValueError:
        return await personal_reply(
            message,
            "Try /poll Movie night? | Friday | Saturday\nFor /quiz, mark correct answers with *.",
        )
    await client.send_poll(message.chat.id, message_thread_id=message.message_thread_id, **options)


@command("community", chat_scope="group")
async def community_groups(client, message):
    if not message.from_user or message.sender_chat:
        return
    uid = message.from_user.id
    here = message.chat.id
    if not member_is_admin(await get_chat_member_cached(client, here, uid, fresh=True)):
        return await personal_reply(message, "Only group admins can open this list.")
    group = await client.get_chat(here)
    if not group.community_id:
        return await personal_reply(message, "This group isn’t linked to a Telegram community.")
    groups = [here] + [g for g in await get_settings_groups(bot_id(client), uid) if g != here]
    args = message.command[1:]
    if len(args) == 2 and args[0] == "copy" and args[1] in map(str, groups[1:]):
        source = int(args[1])
        if await _sibling(client, source, uid, group.community_id) is None:
            return await personal_reply(
                message, "Choose a group you still manage in this community."
            )
        current, _ = await get_setup(here)
        draft, _ = await get_setup(source)
        screen = quick_setup(group.title or str(here), here, current, draft)
        try:
            await client.send_message(uid, screen.text, **screen.options())
        except RPCError:
            return await personal_reply(message, "Start a private chat with me, then try again.")
        return await personal_reply(
            message, "Review the three switches in our private chat before applying."
        )
    if args and (
        len(args) != 1 or not args[0].isascii() or not args[0].isdigit() or len(args[0]) > 6
    ):
        return await personal_reply(message, "Try /community or /community copy GROUP_ID.")
    page = int(args[0]) if args else 1
    start = (page - 1) * 8
    if not 0 <= start < len(groups):
        return await personal_reply(message, "Open /community to refresh the list.")
    lines = ["<b>Community groups you manage</b>", ""]
    seats = count = 0
    for chat in groups[start : start + 8]:
        sibling = group if chat == here else await _sibling(client, chat, uid, group.community_id)
        if not sibling:
            continue
        count += 1
        seats += sibling.members_count or 0
        lines.append(f"{escape(sibling.title or str(chat))}  <code>{chat}</code>")
    lines += [
        "",
        f"On this page: {count} groups, {seats} reported memberships",
        "Preview settings here with <code>/community copy GROUP_ID</code>.",
    ]
    if page > 1:
        lines.append(f"← /community {page - 1}")
    if start + 8 < len(groups):
        lines.append(f"→ /community {page + 1}")
    await personal_reply(message, "\n".join(lines), parse_mode=ParseMode.HTML)


async def _sibling(client, chat, uid, community):
    try:
        if member_is_admin(await get_chat_member_cached(client, chat, uid, fresh=True)):
            sibling = await client.get_chat(chat)
            if sibling.community_id == community and sibling.type in (
                ChatType.GROUP,
                ChatType.SUPERGROUP,
                ChatType.FORUM,
            ):
                return sibling
    except (RPCError, ValueError):
        return None
    return None


@command(["approvepost", "declinepost"], chat_scope="channel_dm")
async def suggested_post_decision(client, message):
    if not message.from_user or message.sender_chat or message.from_user.is_bot:
        return
    target = message.reply_to_message
    if (
        not target
        or not target.suggested_post_info
        or not target.chat
        or target.chat.id != message.chat.id
        or target.direct_messages_topic_id != message.direct_messages_topic_id
    ):
        return await message.reply_text("Reply to a suggested post in this conversation.")
    approving = message.command[0].lower() == "approvepost"
    privilege = "can_post_messages" if approving else "can_manage_direct_messages"
    channel = message.chat.parent_chat
    if not channel:
        channel = (await client.get_chat(message.chat.id)).parent_chat
    if not channel or channel.type != ChatType.CHANNEL:
        return await message.reply_text("I couldn’t identify the linked channel.")
    for uid in (message.from_user.id, bot_id(client)):
        member = await get_chat_member_cached(client, channel.id, uid, fresh=True)
        if (
            uid == message.from_user.id
            and approving
            and target.suggested_post_info.price
            and not member_has_permission(member, owner=True)
        ):
            return await message.reply_text("Only the channel owner can approve paid posts.")
        if not member_has_permission(member, privilege):
            right = "post messages" if approving else "manage direct messages"
            return await message.reply_text(f"We both need permission to {right} in the channel.")
    args = message.text.split(maxsplit=1)
    arg = args[1].strip() if len(args) > 1 else ""
    try:
        if approving:
            if target.suggested_post_info.send_date and arg:
                return await message.reply_text("This post already has a publication time.")
            send_date = await time_converter(message, arg) if arg else None
            if arg and send_date is None:
                return
            if send_date and send_date > datetime.now(UTC) + timedelta(days=30):
                return await message.reply_text("Choose a delay of 30 days or less.")
            if target.suggested_post_info.price:
                return await _review_paid(client, message, channel, target, send_date)
            await client.approve_suggested_post(message.chat.id, target.id, send_date=send_date)
        else:
            if len(arg) > 128:
                return await message.reply_text("Use up to 128 characters for the reason.")
            await client.decline_suggested_post(message.chat.id, target.id, comment=arg or None)
    except RPCError as exc:
        return await message.reply_text(
            telegram_error_text(exc)
            or "I couldn’t confirm the decision. Check the post in Telegram."
        )
    await message.reply_text(
        "Suggested post approved." if approving else "Suggested post declined."
    )


def _paid_terms(post):
    info = post.suggested_post_info
    if not info or info.state != SuggestedPostState.PENDING:
        return None
    stars = getattr(info.price, "star_count", None)
    nanos = getattr(info.price, "toncoin_nano_count", None)
    if stars:
        price = f"{stars} Stars"
    elif nanos:
        price = f"{Decimal(nanos) / 10**9:f} TON"
    else:
        return None
    return {
        "price": price,
        "topic": post.direct_messages_topic_id,
        "schedule": int(info.send_date.timestamp()) if info.send_date else None,
        "edited": int(post.edit_date.timestamp()) if post.edit_date else None,
    }


async def _review_paid(client, message, channel, target, send_date):
    terms = _paid_terms(target)
    if not terms:
        return await message.reply_text("Check the latest offer before approving.")
    uid = message.from_user.id
    delay = int(send_date.timestamp()) if send_date else None
    when = delay or terms["schedule"]
    label = (
        datetime.fromtimestamp(when, UTC).strftime("%d %b %Y, %H:%M UTC") if when else "On approval"
    )
    token = await stash(
        {
            "kind": "paid-post",
            "channel": channel.id,
            "chat": message.chat.id,
            "post": target.id,
            "terms": terms,
            "date": delay,
        },
        client=client,
        user_id=uid,
        ttl=300,
    )
    try:
        await client.send_message(
            uid,
            f"<b>{escape(channel.title or str(channel.id))} / Post #{target.id}</b>\n\n"
            f"{terms['price']}\n{label}\nConfirm within 5 minutes.",
            parse_mode=ParseMode.HTML,
            protect_content=True,
            reply_markup=keyboard(
                (
                    callback("Cancel", f"paidpost:no:{token}"),
                    callback("Approve", f"paidpost:yes:{token}", style=ButtonStyle.DANGER),
                )
            ),
        )
    except RPCError:
        return await message.reply_text("Start a private chat with me, then try again.")
    await message.reply_text("Check our private chat to confirm the offer.")


@callbackquery(
    pattern=r"^paidpost:(yes|no):[A-Za-z0-9_-]{16}$",
    access=CallbackAccess(user_id=lambda c, q: q.message.chat.id),
)
async def confirm_post(client, query):
    uid = query.from_user.id
    if query.message.chat.type != ChatType.PRIVATE or query.message.chat.id != uid:
        return await query.answer()
    _, action, token = query.data.split(":")
    data = await unstash(token, client=client, user_id=uid, consume=True)
    if not isinstance(data, dict) or data.get("kind") != "paid-post":
        return await query.answer("This review has closed.", show_alert=True)
    await query.answer()
    if action == "no":
        return await query.message.edit_text("Approval cancelled. The offer is unchanged.")
    try:
        result = await _approve_paid(client, uid, data)
    except (RPCError, ValueError):
        result = "I couldn’t confirm approval. Check the post in Telegram."
    await query.message.edit_text(result)


async def _approve_paid(client, uid, data):
    chat = await client.get_chat(data["chat"])
    if (
        chat.type != ChatType.DIRECT
        or not chat.parent_chat
        or chat.parent_chat.id != data["channel"]
    ):
        return "This channel conversation changed."
    owner = await get_chat_member_cached(client, data["channel"], uid, fresh=True)
    bot = await get_chat_member_cached(client, data["channel"], bot_id(client), fresh=True)
    if not member_has_permission(owner, owner=True) or not member_has_permission(
        bot, "can_post_messages"
    ):
        return "Check channel ownership and my posting rights."
    post = await client.get_messages(chat.id, data["post"], replies=0)
    if (
        not post
        or not post.chat
        or post.chat.id != chat.id
        or post.id != data["post"]
        or _paid_terms(post) != data["terms"]
    ):
        return "The offer changed or closed. Review it again."
    date = datetime.fromtimestamp(data["date"], UTC) if data["date"] else None
    when = data["date"] or data["terms"]["schedule"]
    if when and when <= datetime.now(UTC).timestamp():
        return "The publication time has passed. Choose another time."
    await client.approve_suggested_post(chat.id, post.id, send_date=date)
    return "Suggested post approved."
