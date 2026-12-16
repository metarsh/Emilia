from pyrogram.enums import ChatType

from Emilia.custom_filter import callbackquery, command
from Emilia.locales import tr
from Emilia.locales.help import HelpPage
from Emilia.ui.help import directory, find_guide, guide_detail, guide_path
from Emilia.ui.message import Screen
from Emilia.ui.personal import delete_panel, is_panel, personal_actor, personal_reply
from Emilia.utils.client_context import bot_name
from Emilia.utils.menu_guard import CallbackAccess


def _screen(client, name: str) -> Screen:
    guide = find_guide(name)
    if guide:
        return guide_detail(guide, bot_name=bot_name(client))
    return directory(missing=bool(name))


@command("help", disable=True)
async def help_command(client, message):
    arguments = message.text.split(maxsplit=1)
    name = arguments[1].strip() if len(arguments) > 1 else ""
    screen = _screen(client, name)
    guide = find_guide(name)
    await personal_reply(
        message, screen.text, start=f"help_{guide.id}" if guide else "help_", **screen.options()
    )


@command("start", group=9, chat_scope="any")
async def help_redirect(client, message):
    arguments = message.text.split(maxsplit=1)
    if (
        message.chat.type == ChatType.PRIVATE
        and len(arguments) > 1
        and arguments[1].startswith("help_")
    ):
        await _screen(client, arguments[1].removeprefix("help_")).reply(message)


@callbackquery(
    r"help:(?:start|home|about|playlists|index:[0-9]{1,3}|guide:[0-9]{1,3}:[a-z0-9.-]{1,48})$",
    access=CallbackAccess(public=True),
)
async def help_button(client, query):
    if not personal_actor(query):
        return await query.answer()
    _, action, *parts = query.data.split(":")
    if is_panel(query.message) and action == "start":
        await query.answer()
        return await delete_panel(query.message)
    if action == "start":
        from Emilia.modules.start.start import show_home

        await query.answer()
        return await show_home(client, query.message, edit=True)
    elif action == "about":
        from Emilia.modules.start.start import about_keyboard

        page = HelpPage("about", tr("help.about"), tr("help.about_body"))
        detail = guide_detail(page, bot_name=bot_name(client))
        screen = Screen(detail.text, about_keyboard(), parse_mode=detail.parse_mode)
    elif action == "playlists":
        if getattr(client, "is_clone", False):
            return await query.answer()
        from Emilia.modules.music.playlist.deeplink import playlist_root_screen
        from Emilia.utils.menu_guard import remember_menu

        screen = await playlist_root_screen(query.from_user.id)
        await query.answer()
        result = await screen.edit(query.message)
        await remember_menu(result, query.from_user.id, client=client)
        return
    elif action == "home":
        screen = directory()
    elif action == "index":
        screen = directory(int(parts[0]))
    else:
        path = tuple(parts[1].split("."))
        guide = guide_path(path)
        screen = (
            guide_detail(guide, bot_name=bot_name(client), origin=int(parts[0]), trail=path[:-1])
            if guide
            else directory(int(parts[0]), missing=True)
        )
    await query.answer()
    await screen.edit(query.message)
