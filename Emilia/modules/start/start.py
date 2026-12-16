import re
from contextlib import suppress

from pyrogram import filters
from pyrogram.enums import ButtonStyle, ChatType
from pyrogram.errors import MessageDeleteForbidden, RPCError
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    LinkPreviewOptions,
)

from Emilia.application import LOGGER, db
from Emilia.config import Config
from Emilia.custom_filter import callbackquery, command
from Emilia.locales import tr
from Emilia.modules.anime.anilist import auth_link_cmd, logout_cmd
from Emilia.modules.anime.bot import anime_help
from Emilia.modules.connection.connect import connectRedirect
from Emilia.modules.greetings.captcha.button_captcha import (
    buttonCaptchaRedirect,
)
from Emilia.modules.greetings.captcha.text_captcha import textCaptchaRedirect
from Emilia.modules.greetings.group_onboarding import (
    onboarding_redirect,
    settings_redirect,
    starter_redirect,
)
from Emilia.modules.music.playlist.deeplink import (
    playlist_menu_redirect,
    playlist_redirect,
)
from Emilia.modules.notes.private_notes import note_redirect
from Emilia.modules.requests import request_redirect
from Emilia.modules.rules.rules import rulesRedirect
from Emilia.services.captcha import has_pending
from Emilia.ui.message import public_web_url
from Emilia.ui.onboarding import group_home, home
from Emilia.utils.anime import AUTH_USERS, get_btns
from Emilia.utils.anime_data import anime_error, get_additional_info, get_anime, get_recommendations
from Emilia.utils.chat_context import GROUP_CHAT_TYPES
from Emilia.utils.client_context import bot_name, bot_username
from Emilia.utils.decorators import leavemute
from Emilia.utils.menu_guard import CallbackAccess, remember_menu

HANABI_URL = "https://tryhanabi.com"


def _hanabi_button():
    return InlineKeyboardButton(
        tr("start.build_my_idea"), url=HANABI_URL, style=ButtonStyle.SUCCESS
    )


async def build_start_message(client, user_id):
    current_bot_id = int(client.bot_token.split(":", 1)[0])
    picture = await db.startpic.find_one({"bot_id": current_bot_id}, {"url": 1, "file_id": 1}) or {}
    username = bot_username(client)
    custom_url = picture.get("url")
    screen = home(
        bot_name(client),
        username,
        portrait_url=custom_url if public_web_url(custom_url) else Config.START_PIC,
        has_playlists=not getattr(client, "is_clone", False),
        pending=await has_pending(client, user_id),
    )
    return screen, picture.get("file_id")


async def show_home(client, message, *, edit=False):
    screen, photo = await build_start_message(client, message.chat.id)
    if photo:
        try:
            if edit:
                return await client.edit_message_media(
                    message.chat.id,
                    message.id,
                    InputMediaPhoto(photo, caption=screen.text, parse_mode=screen.parse_mode),
                    show_caption_above_media=True,
                    reply_markup=screen.reply_markup,
                )
            return await message.answer_photo(
                photo,
                caption=screen.text,
                parse_mode=screen.parse_mode,
                reply_markup=screen.reply_markup,
                show_caption_above_media=True,
            )
        except (RPCError, OSError):
            LOGGER.debug(
                "Could not show the saved Home photo; trying the linked portrait", exc_info=True
            )

    if edit:
        return await screen.edit(message)
    return await message.answer(screen.text, **screen.options())


def about_keyboard():
    links = []
    if Config.SUPPORT_CHAT:
        links.append(
            InlineKeyboardButton(
                tr("group_onboarding.support"), url=f"https://t.me/{Config.SUPPORT_CHAT}"
            )
        )
    if Config.UPDATE_CHANNEL:
        links.append(
            InlineKeyboardButton(
                tr("group_onboarding.news"), url=f"https://t.me/{Config.UPDATE_CHANNEL}"
            )
        )
    buttons = [links] if links else []
    tools = [InlineKeyboardButton(tr("start.how_to_clone"), callback_data="clone_help")]
    if Config.SOURCE_URL:
        tools.append(InlineKeyboardButton(tr("start.source_code"), url=Config.SOURCE_URL))
    return InlineKeyboardMarkup(
        [
            *buttons,
            tools,
            [_hanabi_button()],
            [InlineKeyboardButton(tr("buttons.back"), callback_data="help:start")],
        ]
    )


@command("build")
async def build_command(client, message):
    await message.reply_text(
        tr("start.hanabi_intro"),
        reply_markup=InlineKeyboardMarkup([[_hanabi_button()]]),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


@command("start")
@leavemute
async def starttt(client, message):
    if len(message.text.split()) == 1:
        if message.chat.type == ChatType.PRIVATE:
            from Emilia.database.users import add_user

            current_bot_id = int(client.bot_token.split(":")[0])

            if getattr(client, "is_clone", False):
                await add_user(
                    message.from_user.id,
                    message.from_user.username,
                    bot_id=current_bot_id,
                )

            await show_home(client, message)
        else:
            from Emilia.database.users import add_chat

            if getattr(client, "is_clone", False):
                current_bot_id = int(client.bot_token.split(":", 1)[0])
                await add_chat(message.chat.id, message.chat.title, bot_id=current_bot_id)

            if message.chat.type in GROUP_CHAT_TYPES:
                await group_home(bot_name(client), bot_username(client), message.chat.id).reply(
                    message
                )
        return

    if len(message.text.split()) > 1:
        if not message.from_user or message.sender_chat:
            return
        user = message.from_user.id
        chat = message.chat.id
        deep_cmd_list = (message.text.split()[1]).split("_")

        if deep_cmd_list == ["verify"] and message.chat.type == ChatType.PRIVATE:
            from Emilia.modules.greetings.captcha.recovery import PAGE_SIZE
            from Emilia.services.captcha import pending_page
            from Emilia.ui.onboarding import pending_verifications

            rows = await pending_page(client, user, 0, PAGE_SIZE + 1)
            return await pending_verifications(rows[:PAGE_SIZE], 0, len(rows) > PAGE_SIZE).reply(
                message
            )

        if deep_cmd_list[0] in {"appeal", "inbox"}:
            from Emilia.modules.report.inbox import open_appeal, open_inbox

            if message.chat.type != ChatType.PRIVATE:
                return
            if len(deep_cmd_list) != 2 or not re.fullmatch(r"-[1-9][0-9]{0,15}", deep_cmd_list[1]):
                return await message.reply_text("This group link is incomplete.")
            handler = open_appeal if deep_cmd_list[0] == "appeal" else open_inbox
            return await handler(client, message, int(deep_cmd_list[1]))

        # Captcha
        if start_query_is(message, name="captcha"):
            await buttonCaptchaRedirect(client, message)
            await textCaptchaRedirect(client, message)

        # Private Notes
        elif start_query_is(message, name="note"):
            await note_redirect(client, message)

        # Connection
        elif start_query_is(message, name="connect"):
            await connectRedirect(client, message)

        elif deep_cmd_list[0] in {"onboard", "settings"}:
            if message.chat.type != ChatType.PRIVATE:
                return
            _, _, chat_ref = message.text.split(maxsplit=1)[1].partition("_")
            chat_id = int(chat_ref) if re.fullmatch(r"-[0-9]{1,16}", chat_ref) else None
            if chat_ref and chat_id is None:
                return await message.reply_text(tr("ui.settings.invalid_group"))
            if deep_cmd_list[0] == "onboard":
                await onboarding_redirect(client, message, chat_id)
            else:
                await settings_redirect(client, message, chat_id)

        elif start_query_is(message, name="starter"):
            await starter_redirect(client, message, int(deep_cmd_list[1]))

        # Rules
        elif start_query_is(message, name="rules"):
            await rulesRedirect(message, client)

        # Shared playlist
        elif start_query_is(message, name="pl"):
            await playlist_redirect(client, message)

        # Content Request
        elif start_query_is(message, name="req"):
            await request_redirect(client, message)

        # Playlists menu deep-link (from Now Playing card "Playlists" button)
        elif start_query_is(message, name="playlists"):
            await playlist_menu_redirect(client, message)

        elif start_query_is(message, name="anihelp"):
            await anime_help(client, message)

        elif start_query_is(message, name="auth"):
            await auth_link_cmd(client, message)

        elif start_query_is(message, name="logout"):
            await logout_cmd(client, message)

        elif deep_cmd_list[0] == "des":
            try:
                req = deep_cmd_list[3]
            except IndexError:
                req = "desc"
            pic, result = await get_additional_info(deep_cmd_list[2], deep_cmd_list[1], req)
            await client.send_photo(chat, pic)
            try:
                await client.send_message(chat, result.replace("~!", "").replace("!~", ""))
            except (TypeError, AttributeError):
                await client.send_message(chat, tr("anime.no_description_available"))

        elif deep_cmd_list[0] == "anime":
            auth = False
            if await AUTH_USERS.find_one({"id": user}):
                auth = True
            result = await get_anime(
                {"id": int(deep_cmd_list[1])}, user=user, auth=auth, client=client
            )
            if error := anime_error(result):
                return await client.send_message(chat, error)
            pic, msg = result[0], result[1]
            buttons = await get_btns("ANIME", result=result, user=user, auth=auth, client=client)
            sent = await client.send_photo(chat, pic, caption=msg, reply_markup=buttons)
            await remember_menu(sent, user, client=client)

        elif deep_cmd_list[0] == "anirec":
            result = await get_recommendations(deep_cmd_list[1], client=client)
            await client.send_message(
                user, result, link_preview_options=LinkPreviewOptions(is_disabled=True)
            )


def start_query_is(message, name: str) -> bool:
    return message.text.split(maxsplit=1)[1].partition("_")[0] == name


@callbackquery(
    filters=filters.regex("^(clone_help|bot_clone)$"), access=CallbackAccess(public=True)
)
async def callback_query_handler(client, callback_query):
    await callback_query.answer()
    if callback_query.data == "clone_help":
        text = clone_help
        rows = [[InlineKeyboardButton(tr("start.clone_commands"), callback_data="bot_clone")]]
        back = "help:about"
    else:
        text = help_text
        rows = []
        back = "clone_help"
    rows.append([InlineKeyboardButton(tr("buttons.back"), callback_data=back)])
    options = {
        "reply_markup": InlineKeyboardMarkup(rows),
        "link_preview_options": LinkPreviewOptions(is_disabled=True),
    }
    message = callback_query.message
    if message.text or getattr(message, "rich_message", None):
        await message.edit_text(text, **options)
    else:
        await message.reply_text(text, **options)
        with suppress(MessageDeleteForbidden):
            await message.delete()


clone_help = tr("clones.setup_guide") + "\n\n" + tr("clones.business_bot_offer", url=HANABI_URL)

help_text = tr("clones.hosting_notice")
