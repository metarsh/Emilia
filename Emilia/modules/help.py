from pyrogram import filters
from pyrogram.enums import ChatType, ParseMode
from pyrogram.errors import MessageNotModified, RPCError
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    LinkPreviewOptions,
)

from Emilia.custom_filter import callbackquery, command
from Emilia.locales import tr
from Emilia.locales.help import HELP_PAGES, HelpPage
from Emilia.utils.client_context import bot_username
from Emilia.utils.help_rendering import show_help_page
from Emilia.utils.menu_guard import CallbackAccess

HELP_HOME = HelpPage("help", tr("buttons.help"), tr("help.home_body"))
PAGE_SIZE = 12
SECTIONS = {
    "groups": (
        "help.group_tools",
        "help.group_tools_body",
        ("admin", "greetings", "rules", "notes", "filters", "reports", "locks", "logging"),
    ),
    "extras": (
        "help.fun_and_tools",
        "help.fun_and_tools_body",
        ("fun", "chatbot", "stickers", "images", "info", "levels", "birthday", "upload"),
    ),
}


def _find_page(name: str):
    return HELP_PAGES.get(name) or next(
        (page for page in HELP_PAGES.values() if page.title.casefold() == name.casefold()), None
    )


def _visible_pages():
    return sorted((page for page in HELP_PAGES.values() if not page.hidden), key=lambda p: p.title)


def _home_keyboard(client):
    rows = [
        [
            InlineKeyboardButton(tr("help.group_tools"), callback_data="help:section:groups"),
            InlineKeyboardButton(tr("help.fun_and_tools"), callback_data="help:section:extras"),
        ]
    ]
    guides = ["anime"] if getattr(client, "is_clone", False) else ["music", "anime"]
    quick_links = [
        InlineKeyboardButton(HELP_PAGES[slug].title, callback_data=f"help:page:{slug}:home")
        for slug in guides
        if slug in HELP_PAGES
    ]
    if quick_links:
        rows.append(quick_links)
    rows.append([InlineKeyboardButton(tr("help.all_guides"), callback_data="help:list:0")])
    rows.append([InlineKeyboardButton(tr("help.home"), callback_data="help:start")])
    return InlineKeyboardMarkup(rows)


def _guide_rows(pages, origin):
    buttons = [
        InlineKeyboardButton(page.title, callback_data=f"help:page:{page.id}:{origin}")
        for page in pages
    ]
    return [buttons[index : index + 2] for index in range(0, len(buttons), 2)]


def _section_screen(section):
    title, description, slugs = SECTIONS[section]
    rows = _guide_rows(
        (HELP_PAGES[slug] for slug in slugs if slug in HELP_PAGES), f"section-{section}"
    )
    rows.append([InlineKeyboardButton(tr("buttons.back"), callback_data="help:home")])
    return HelpPage("help", tr(title), tr(description)), InlineKeyboardMarkup(rows)


def _index_screen(page_number=0):
    pages = _visible_pages()
    total = max(1, (len(pages) + PAGE_SIZE - 1) // PAGE_SIZE)
    number = max(0, min(page_number, total - 1))
    rows = _guide_rows(pages[number * PAGE_SIZE : (number + 1) * PAGE_SIZE], str(number))
    navigation = []
    if number > 0:
        navigation.append(
            InlineKeyboardButton(tr("buttons.previous"), callback_data=f"help:list:{number - 1}")
        )
    navigation.append(InlineKeyboardButton(tr("buttons.back"), callback_data="help:home"))
    if number + 1 < total:
        navigation.append(
            InlineKeyboardButton(tr("buttons.next"), callback_data=f"help:list:{number + 1}")
        )
    page = HelpPage(
        "help", tr("help.all_guides"), tr("help.guide_page", page=number + 1, total=total)
    )
    return page, InlineKeyboardMarkup([*rows, navigation])


def _page_content(client, page, history: tuple[str, ...] = ()):
    # The last element is the origin. Any preceding elements are parent guides.
    origin = history[-1] if history else ""
    section_origin = origin.startswith("section-") and origin.removeprefix("section-") in SECTIONS
    if not (origin.isdigit() or origin == "home" or section_origin):
        root = history[-1] if history else page.id
        number = next(
            (
                index // PAGE_SIZE
                for index, guide in enumerate(_visible_pages())
                if guide.id == root
            ),
            0,
        )
        history = (*history, str(number))
    return_path = ":".join(history)
    buttons = [
        InlineKeyboardButton(
            HELP_PAGES[child].title, callback_data=f"help:page:{child}:{page.id}:{return_path}"
        )
        for child in page.children
    ]
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    if len(history) > 1:
        back = f"help:page:{return_path}"
    elif return_path.startswith("section-"):
        back = f"help:section:{return_path.removeprefix('section-')}"
    elif return_path == "home":
        back = "help:home"
    else:
        back = f"help:list:{return_path}"
    rows.append([InlineKeyboardButton(tr("buttons.back"), callback_data=back)])
    return InlineKeyboardMarkup(rows)


async def _show_start(message, text: str, keyboard, photo=None):
    if photo:
        try:
            await message.edit_media(
                InputMediaPhoto(photo, caption=text, parse_mode=ParseMode.HTML),
                reply_markup=keyboard,
            )
            return
        except MessageNotModified:
            return
        except (RPCError, OSError):
            pass
    options = {
        "reply_markup": keyboard,
        "link_preview_options": LinkPreviewOptions(is_disabled=False),
        "parse_mode": ParseMode.HTML,
    }
    if message.text or getattr(message, "rich_message", None):
        await message.edit_text(text, **options)
    else:
        await message.reply_text(text, **options)


async def module_page(
    client, module: str, message, edit: bool = False, history: tuple[str, ...] = ()
):
    page = _find_page(module)
    if page:
        await show_help_page(client, message, page, _page_content(client, page, history), edit=edit)
    else:
        await show_help_page(client, message, HELP_HOME, _home_keyboard(client), edit=edit)


@command("help", disable=True)
async def help_command(client, message):
    arguments = message.text.split(maxsplit=1)
    page = _find_page(arguments[1].strip().lower()) if len(arguments) > 1 else None
    if message.chat.type == ChatType.PRIVATE:
        await module_page(client, page.id if page else "", message)
        return
    slug = page.id if page else ""
    redirect = HelpPage(
        "help",
        "Help",
        tr("help.module_redirect", module_name=page.title) if page else tr("help.private_redirect"),
    )
    await show_help_page(
        client,
        message,
        redirect,
        InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        tr("help.open_module") if page else tr("help.open_private"),
                        url=f"https://t.me/{bot_username(client)}?start=help_{slug}",
                    )
                ]
            ]
        ),
    )


@command("start", group=9)
async def help_redirect(client, message):
    arguments = message.text.split(maxsplit=1)
    if len(arguments) > 1 and arguments[1].startswith("help_"):
        await module_page(client, arguments[1].removeprefix("help_"), message)


@callbackquery(filters=filters.regex("^help:"), access=CallbackAccess(public=True))
async def help_button(client, query):
    parts = query.data.split(":")
    action = parts[1]
    try:
        if action == "start":
            from Emilia.modules.start.start import build_start_message

            text, keyboard, photo = await build_start_message(client)
            await _show_start(query.message, text, keyboard, photo)
        elif action == "home":
            await module_page(client, "", query.message, edit=True)
        elif action == "about":
            from Emilia.modules.start.start import about_keyboard

            page = HelpPage("help", tr("help.about"), tr("help.about_body"))
            await show_help_page(client, query.message, page, about_keyboard(), edit=True)
        elif action == "section" and len(parts) == 3 and parts[2] in SECTIONS:
            page, keyboard = _section_screen(parts[2])
            await show_help_page(client, query.message, page, keyboard, edit=True)
        elif action == "list" and len(parts) == 3 and parts[2].isascii() and parts[2].isdigit():
            page, keyboard = _index_screen(int(parts[2]))
            await show_help_page(client, query.message, page, keyboard, edit=True)
        elif action == "page" and len(parts) >= 3:
            await module_page(
                client,
                parts[2],
                query.message,
                edit=True,
                history=tuple(parts[3:]),
            )
    except MessageNotModified:
        pass
    await query.answer()
