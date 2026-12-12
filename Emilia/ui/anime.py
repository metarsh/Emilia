"""Anime's private menu and its group handoff."""

from pyrogram.enums import ButtonStyle

from Emilia.locales import tr

from .keyboard import callback, keyboard, link
from .message import Screen, card_text

ANIME_SECTIONS = (
    ("search", "anime-anilist"),
    ("discover", "anime-additional"),
    ("account", "anime-oauth"),
    ("group", "anime-group"),
)


def anime_menu() -> Screen:
    buttons = [
        callback(tr(f"ui.anime.{action}"), f"anime-menu:{action}") for action, _ in ANIME_SECTIONS
    ]
    return Screen(
        card_text(tr("ui.anime.title"), tr("ui.anime.intro")),
        keyboard(
            tuple(buttons[:2]), tuple(buttons[2:]), (callback(tr("buttons.back"), "help:start"),)
        ),
    )


def anime_handoff(username: str) -> Screen:
    return Screen(
        card_text(tr("ui.anime.title"), tr("ui.anime.intro")),
        keyboard(
            (
                link(
                    tr("ui.help.open"),
                    f"https://t.me/{username}?start=anihelp",
                    style=ButtonStyle.PRIMARY,
                ),
            ),
        ),
    )
