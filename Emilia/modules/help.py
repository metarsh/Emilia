from pyrogram.enums import ChatType

from Emilia.custom_filter import callbackquery, command
from Emilia.locales import tr
from Emilia.locales.help import HelpPage
from Emilia.ui.help import directory, find_guide, guide_detail, guide_path, help_handoff
from Emilia.ui.message import Screen
from Emilia.utils.client_context import bot_name, bot_username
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
    if message.chat.type == ChatType.PRIVATE:
        await _screen(client, name).reply(message)
    else:
        await help_handoff(bot_username(client), find_guide(name)).reply(message)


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
    if query.message.chat.type != ChatType.PRIVATE:
        return await query.answer()
    _, action, *parts = query.data.split(":")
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
