from datetime import datetime

from pyrogram import Client, filters
from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import (
    CallbackQuery,
    ChatAdministratorRights,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestChat,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from Emilia.application import db
from Emilia.config import Config
from Emilia.custom_filter import callbackquery, command, listen
from Emilia.database.common import atomic_upsert
from Emilia.locales import tr
from Emilia.locales.help import HELP_PAGES
from Emilia.services.anime_maintenance import apply_cleanup, cleanup_candidates
from Emilia.ui.anime import ANIME_SECTIONS, anime_handoff, anime_menu
from Emilia.ui.help import guide_detail
from Emilia.utils.allowlist import is_telegram_invite_url
from Emilia.utils.anime import AUTH_USERS
from Emilia.utils.cb_token import stash, unstash
from Emilia.utils.chat_context import GROUP_CHAT_TYPES
from Emilia.utils.chat_status import has_chat_permission
from Emilia.utils.client_context import bot_name, bot_username
from Emilia.utils.command_help import reply_usage
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.forward_origin import fwd_chat
from Emilia.utils.get_user import normalize_peer
from Emilia.utils.menu_guard import CallbackAccess
from Emilia.utils.operator import evaluate_command, operator_only, terminal_command

USERS = db["USERS"]
CHATS = db.chats
SFW_GROUPS = db["SFW_GROUPS"]
MAL_HD_GRPS = db["MAL_HEADLINES_GROUPS"]
SP_GRPS = db["SUBSPLEASE_GROUPS"]
CC = db["CONNECTED_CHANNELS"]


@command("anidbcleanup", chat_scope="private", access="developer")
@operator_only
async def db_cleanup(client: Client, message: Message):
    args = (message.text or "").split()[1:]
    binding = {"client": client, "user_id": message.from_user.id, "chat_id": message.chat.id}
    if len(args) == 2 and args[0] == "confirm":
        token = args[1]
        record = await unstash(token, **binding)
        if (
            not isinstance(record, dict)
            or record.get("action") != "anime_cleanup"
            or await unstash(token, consume=True, **binding) is None
        ):
            return await message.reply_text(tr("anime.bot.cleanup_expired"))
        removed, archive = await apply_cleanup(client, record["candidates"])
        return await message.reply_text(
            tr("anime.bot.cleanup_result", removed=removed, archive=archive)
        )

    after = args[1] if len(args) == 2 and args[0] == "next" else ""
    if args and not after:
        return await reply_usage(message)
    candidates, following = await cleanup_candidates(client, after=after)
    text = tr("anime.bot.cleanup_empty")
    if candidates:
        token = await stash(
            {"action": "anime_cleanup", "candidates": candidates}, ttl=900, **binding
        )
        text = tr("anime.bot.cleanup_preview", chats=", ".join(candidates), token=token)
    if following:
        text += tr("anime.bot.cleanup_next", cursor=following)
    return await message.reply_text(text, parse_mode=ParseMode.DISABLED)


@command("anihelp", disable=True)
@anonadmin_checker(named=True, allow_channel=True)
async def anime_help(client: Client, message: Message):
    screen = (
        anime_menu()
        if message.chat.type == ChatType.PRIVATE
        else anime_handoff(bot_username(client))
    )
    await screen.reply(message)


_CONNECTION_ACTIONS = {
    87101: "aniconnect",
    87102: "aniconnect",
    87103: "anidisconnect",
    87104: "anidisconnect",
}


async def _connection_picker(message, action):
    first_id = 87101 if action == "aniconnect" else 87103
    buttons = [
        [
            KeyboardButton(
                tr("anime.choose_channel" if channel else "anime.choose_group"),
                request_chat=KeyboardButtonRequestChat(
                    button_id=first_id + int(channel),
                    chat_is_channel=channel,
                    chat_is_created=True,
                    bot_is_member=True if action == "anidisconnect" else None,
                    bot_administrator_rights=(
                        ChatAdministratorRights(can_manage_chat=True)
                        if action == "aniconnect"
                        else None
                    ),
                ),
            )
        ]
        for channel in (False, True)
    ]
    return await message.reply_text(
        tr(
            "anime.choose_chat_to_connect"
            if action == "aniconnect"
            else "anime.choose_chat_to_disconnect"
        ),
        reply_markup=ReplyKeyboardMarkup(buttons, resize_keyboard=True, one_time_keyboard=True),
    )


async def _set_channel_connection(client, message, peer, action, *, from_picker=False):
    chat = await client.get_chat(peer)
    if chat.type not in (ChatType.CHANNEL, *GROUP_CHAT_TYPES):
        return await message.reply_text(tr("errors.group_only"))
    target = chat.id
    if not await has_chat_permission(client, target, message.from_user.id, owner=True):
        return await message.reply_text(tr("anime.channel_owner_required"))
    if action == "aniconnect":
        await atomic_upsert(CC, {"_id": str(target)}, {"$set": {"usr": message.from_user.id}})
        text = tr("anime.bot.successfully_connected_the_channel")
    else:
        result = await CC.delete_one({"_id": str(target)})
        text = tr(
            "anime.bot.successfully_disconnected_the_channel"
            if result.deleted_count
            else "anime.bot.channel_not_connected"
        )
    options = {"reply_markup": ReplyKeyboardRemove()} if from_picker else {}
    await message.reply_text(text, **options)


@command(["aniconnect", "anidisconnect"], disable=True)
async def connect_channel(client: Client, message: Message):
    if not message.from_user or message.sender_chat:
        return await message.reply_text(
            tr("anime.bot.go_to_bot_pm_to_connect_channel"),
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            tr("anime.bot.bot_pm"), url=f"https://t.me/{bot_username(client)}"
                        )
                    ]
                ]
            ),
        )
    command = message.command[0]
    if message.chat.type == ChatType.PRIVATE:
        arguments = (message.text or message.caption or "").split(maxsplit=1)
        if len(arguments) != 2:
            forwarded = fwd_chat(message.reply_to_message) if message.reply_to_message else None
            if forwarded is None:
                return await _connection_picker(message, command)
            peer = forwarded.id
        else:
            peer = normalize_peer(arguments[1].strip())
            if is_telegram_invite_url(str(peer)):
                return await _connection_picker(message, command)
    else:
        peer = message.chat.id
    await _set_channel_connection(client, message, peer, command)


@listen(filters=filters.private & filters.chat_shared, name="anime_chat_selection")
async def connect_shared_channel(client: Client, message: Message):
    if not message.from_user or message.sender_chat or message.forward_origin:
        return
    action = _CONNECTION_ACTIONS.get(message.chat_shared.button_id)
    if action is None:
        return
    await _set_channel_connection(
        client, message, message.chat_shared.chat.id, action, from_picker=True
    )


@callbackquery(
    r"anime-menu:(?:home|search|discover|account|group)$", access=CallbackAccess(public=True)
)
async def anime_menu_callback(client: Client, query: CallbackQuery):
    if query.message.chat.type != ChatType.PRIVATE:
        return await query.answer()
    action = query.data.split(":", 1)[1]
    if action == "home":
        screen = anime_menu()
    else:
        page = HELP_PAGES[dict(ANIME_SECTIONS)[action]]
        screen = guide_detail(page, bot_name=bot_name(client), back="anime-menu:home")
    await query.answer()
    await screen.edit(query.message)


@command("anistats", access="developer")
async def anime_stats(client: Client, message: Message):
    st = datetime.now()
    x = await message.reply_text(tr("anime.bot.collecting_stats"))
    et = datetime.now()
    pt = (et - st).microseconds / 1000
    nosus = await USERS.estimated_document_count()
    nosauus = await AUTH_USERS.estimated_document_count()
    nosgrps = await CHATS.estimated_document_count()
    nossgrps = await SFW_GROUPS.estimated_document_count()
    nosmhdgrps = await MAL_HD_GRPS.estimated_document_count()
    s = await SP_GRPS.estimated_document_count()
    await x.edit_text(
        tr(
            "anime.stats_summary",
            users=nosus,
            authorized_users=nosauus,
            groups=nosgrps,
            airing_groups=s,
            headline_groups=nosmhdgrps,
            sfw_groups=nossgrps,
            ping=pt,
        )
    )


@command("feedback", chat_scope="private")
async def feedback(client: Client, message: Message):
    owner = (await client.get_users(Config.OWNER_ID)).username
    await client.send_message(
        message.chat.id,
        tr("anime.bot.for_issues_or_queries_please_contact") + tr("anime.bot.join", owner=owner),
    )


@command("anieval", access="developer")
@operator_only
async def anime_eval(client: Client, message: Message):
    return await evaluate_command(client, message)


@command("term", access="developer")
@operator_only
async def terminal(client: Client, message: Message):
    return await terminal_command(client, message)
