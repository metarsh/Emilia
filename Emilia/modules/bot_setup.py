"""Owner-controlled Telegram settings"""

from pyrogram.enums import ChatType, ParseMode
from pyrogram.errors import MessageNotModified, RPCError
from pyrogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
)
from pyrogram.types import (
    InlineKeyboardButton as Button,
)
from pyrogram.types import (
    InlineKeyboardMarkup as Keyboard,
)

from Emilia.application import db, redis_client
from Emilia.config import Config
from Emilia.custom_filter import callbackquery, command
from Emilia.database.common import atomic_upsert
from Emilia.services.managed_bots import bot_info, configure_bot, create_private_topic
from Emilia.ui.bot_setup import FEATURES, controls, review
from Emilia.ui.keyboard import callback, keyboard
from Emilia.utils.menu_guard import CallbackAccess

_TOPICS = {"groups": "Group settings", "anime": "Anime", "music": "Playlists", "bots": "My bots"}


async def _owner(client, user_id):
    if not getattr(client, "is_clone", False):
        return user_id == Config.OWNER_ID
    return bool(
        await db.clone.find_one(
            {"_id": client.me.id, "owner_id": user_id, "status": "running"}, {"_id": 1}
        )
    )


async def sync_commands(client):
    common = [
        BotCommand("help", "Browse commands privately", is_ephemeral=True),
        BotCommand("rules", "Read this group’s rules"),
        BotCommand("captcha", "Resume verification", is_ephemeral=True),
        BotCommand("report", "Report a message to admins", is_ephemeral=True),
        BotCommand("warns", "Review your warnings", is_ephemeral=True),
        BotCommand("anime", "Find an anime"),
    ]
    if not getattr(client, "is_clone", False):
        common.append(BotCommand("play", "Play music in voice chat"))
    admin = [
        BotCommand("settings", "Manage this group privately", is_ephemeral=True),
        BotCommand("locks", "Review content locks", is_ephemeral=True),
        BotCommand("inbox", "Open reports and appeals", is_ephemeral=True),
        BotCommand("ban", "Ban a member"),
    ]
    updates = []
    for scope, defaults in (
        (BotCommandScopeAllGroupChats(), common),
        (BotCommandScopeAllChatAdministrators(), common + admin),
    ):
        existing = await client.get_bot_commands(scope=scope)
        names = {c.command for c in defaults}
        merged = defaults + [c for c in existing if c.command not in names]
        if len(merged) > 100:
            return False
        updates.append((scope, merged))
    for scope, commands in updates:
        await client.set_bot_commands(commands, scope=scope)
    return True


async def _setup(client, action=""):
    info = await bot_info(client.bot_token)
    if info.get("id") != client.me.id:
        return "I couldn’t reach Telegram. Try again.", keyboard(
            (callback("Retry", "botsetup:home"),)
        )
    clone = getattr(client, "is_clone", False)
    notice = ""
    key, _, choice = action.partition(":")
    if action == "menus":
        return review("menus")
    if action == "sync":
        try:
            notice = (
                "Command menus updated."
                if await sync_commands(client)
                else "Too many commands. Shorten the menu first."
            )
        except RPCError:
            notice = "Menu sync interrupted. Try again."
    elif action == "callbacks":
        if await configure_bot(client.bot_token, callback_query_mode="default"):
            info["callback_query_mode"] = "default"
            notice = "Message buttons restored."
        else:
            notice = "Telegram couldn’t restore buttons."
    elif key in FEATURES and not (clone and key == "manager"):
        label, field, *_ = FEATURES[key]
        enabled = bool(info.get(field))
        if not choice:
            return review(key, enabled)
        elif (choice == "1") != enabled:
            desired = choice == "1"
            settings = {field: desired}
            if key == "inline" and desired:
                settings["inline_query_placeholder"] = "Search with Emilia"
            if key == "topics":
                settings.update(has_topic_sidebar=False, allows_users_to_create_topics=False)
            if await configure_bot(client.bot_token, **settings):
                info[field] = desired
                notice = f"{label} turned {'on' if desired else 'off'}."
            else:
                notice = "Telegram declined the change."
    return controls(info, client.me.username, clone, notice)


@command("botsetup", chat_scope="private")
async def bot_setup(client, message):
    """Review Telegram features and sync group menus as this bot’s owner."""
    if not await _owner(client, message.from_user.id):
        return await message.reply_text("Only the bot owner can change Telegram settings.")
    if (message.text or "").split()[1:] == ["callbacks"]:
        text, markup = await _setup(client, "callbacks")
    else:
        text, markup = await _setup(client)
    await message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)


@callbackquery(
    pattern=rf"^botsetup:(?:home|menus|sync|callbacks|(?:{'|'.join(FEATURES)})(?::[01])?)$",
    access=CallbackAccess(user_id=lambda c, q: q.message.chat.id),
)
async def setup_action(client, query):
    if query.message.chat.type != ChatType.PRIVATE or not await _owner(client, query.from_user.id):
        return await query.answer("Only the bot owner can do that.", show_alert=True)
    await query.answer()
    text, markup = await _setup(client, query.data.split(":", 1)[1])
    try:
        await query.message.edit_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)
    except MessageNotModified:
        return


def _topics(client):
    return ("groups", "anime") if getattr(client, "is_clone", False) else tuple(_TOPICS)


async def _topic_menu(client, user_id):
    doc = await db.private_topics.find_one({"_id": f"{client.me.id}:{user_id}"}) or {}
    buttons = []
    for key in _topics(client):
        if doc.get(key):
            buttons.append(
                Button(_TOPICS[key], url=f"https://t.me/{client.me.username}/{doc[key]}")
            )
        else:
            buttons.append(Button(f"+ {_TOPICS[key]}", callback_data=f"mytopics:{key}"))
    return Keyboard([buttons[i : i + 2] for i in range(0, len(buttons), 2)])


@command("mytopics", chat_scope="private")
async def my_topics(client, message):
    """Create or open a private topic for each part of Emilia."""
    info = await bot_info(client.bot_token)
    if not info:
        return await message.reply_text("I couldn’t check private topics. Try again shortly.")
    if not info.get("has_topics_enabled"):
        return await message.reply_text(
            "Private topics are off. The bot owner can enable them in /botsetup."
        )
    args = message.text.lower().split()[1:]
    if args:
        if len(args) != 2 or args[0] != "reset" or args[1] not in _topics(client):
            return await message.reply_text(
                "Use /mytopics reset followed by " + ", ".join(_topics(client)) + "."
            )
        identity = f"{client.me.id}:{message.from_user.id}"
        await db.private_topics.update_one({"_id": identity}, {"$unset": {args[1]: ""}})
    await message.reply_text(
        "**My topics**\n\nTap + to create a topic or its name to open it.",
        reply_markup=await _topic_menu(client, message.from_user.id),
    )


@callbackquery(
    pattern=r"^mytopics:(groups|anime|music|bots)$",
    access=CallbackAccess(user_id=lambda c, q: q.message.chat.id),
)
async def create_topic(client, query):
    user_id = query.from_user.id
    key = query.data.split(":")[1]
    if query.message.chat.type != ChatType.PRIVATE or key not in _topics(client):
        return await query.answer("Open /mytopics in private.", show_alert=True)
    if not (await bot_info(client.bot_token)).get("has_topics_enabled"):
        return await query.answer("Private topics are off.", show_alert=True)
    await query.answer()
    identity = f"{client.me.id}:{user_id}"
    if not await redis_client.set(f"create-topic:{identity}:{key}", "1", nx=True, ex=30):
        return
    if not await db.private_topics.find_one({"_id": identity, key: {"$exists": True}}):
        thread = await create_private_topic(client.bot_token, user_id, _TOPICS[key])
        if not thread:
            return await query.message.edit_text(
                "I couldn’t confirm the new topic. Check the sidebar before retrying /mytopics in 30 seconds."
            )
        await atomic_upsert(db.private_topics, {"_id": identity}, {"$set": {key: thread}})
    try:
        await query.message.edit_reply_markup(reply_markup=await _topic_menu(client, user_id))
    except MessageNotModified:
        return
