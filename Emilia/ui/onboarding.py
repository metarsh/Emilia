"""Home and Quick Setup"""

import re
from dataclasses import dataclass, replace
from enum import StrEnum
from html import escape

from pyrogram.enums import ButtonStyle
from pyrogram.types import LinkPreviewOptions

from Emilia.locales import tr

from .keyboard import callback, keyboard, link
from .message import Screen, expandable, linked_text, public_web_url


def home(
    name: str,
    username: str,
    *,
    portrait_url: str | None,
    settings_url: str,
    has_playlists: bool = True,
) -> Screen:
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username):
        raise ValueError("Expected a Telegram username without an @ prefix")
    bot_url = f"https://t.me/{username}"
    title = escape(name)
    preview = LinkPreviewOptions(is_disabled=True)
    if portrait_url and public_web_url(portrait_url):
        title = linked_text(name, portrait_url)
        preview = LinkPreviewOptions(
            url=portrait_url, prefer_large_media=True, show_above_text=False
        )

    media_buttons = [link(tr("ui.home.anime"), f"{bot_url}?start=anihelp")]
    if has_playlists:
        media_buttons.insert(0, link(tr("start.playlists"), f"{bot_url}?start=playlists"))
    intro_key = "ui.home.intro" if has_playlists else "ui.home.intro_clone"
    return Screen(
        f"<b>{title}</b>\n{escape(tr(intro_key))}",
        keyboard(
            (link(tr("start.add_to_group"), f"{bot_url}?startgroup", style=ButtonStyle.PRIMARY),),
            (
                callback(tr("ui.home.explore"), "help:home"),
                link(tr("ui.group_settings"), settings_url),
            ),
            tuple(media_buttons),
        ),
        preview,
    )


class SetupOption(StrEnum):
    WELCOME = "welcome"
    ANTIFLOOD = "antiflood"
    CAPTCHA = "captcha"


@dataclass(frozen=True, slots=True)
class SetupValues:
    welcome: bool
    antiflood: bool
    captcha: bool

    @classmethod
    def for_new_group(cls) -> "SetupValues":
        return cls(welcome=True, antiflood=True, captcha=False)

    def choose(self, option: SetupOption, enabled: bool) -> "SetupValues":
        return replace(self, **{option.value: enabled})

    @property
    def mask(self) -> int:
        return int(self.welcome) | (int(self.antiflood) << 1) | (int(self.captcha) << 2)

    @classmethod
    def from_mask(cls, mask: int) -> "SetupValues":
        if not 0 <= mask <= 7:
            raise ValueError("Invalid Quick Setup state")
        return cls(bool(mask & 1), bool(mask & 2), bool(mask & 4))

    def changes_since(self, original: "SetupValues") -> "dict[SetupOption, bool]":
        changes = {}
        for option in SetupOption:
            value = getattr(self, option)
            if value != getattr(original, option):
                changes[option] = value
        return changes


def _option_label(option: SetupOption) -> str:
    return tr(f"ui.setup.option.{option}")


def _state(enabled: bool) -> str:
    return tr("ui.state.on" if enabled else "ui.state.off")


def _setup_lines(group: str, values: SetupValues) -> str:
    welcome = f"{escape(_option_label(SetupOption.WELCOME))} · {escape(_state(values.welcome))}"
    antiflood = (
        f"{escape(_option_label(SetupOption.ANTIFLOOD))} · {escape(_state(values.antiflood))}"
    )
    captcha = f"{escape(_option_label(SetupOption.CAPTCHA))} · {escape(_state(values.captcha))}"
    return f"{escape(tr('ui.group', group=group))}\n{welcome}  |  {antiflood}\n{captcha}"


def setup_data(chat_id: int, baseline: SetupValues, draft: SetupValues, action: str) -> str:
    return f"qs:{chat_id}:{baseline.mask}:{draft.mask}:{action}"


def quick_setup(group: str, chat_id: int, baseline: SetupValues, draft: SetupValues) -> Screen:
    details = expandable(
        tr("ui.setup.explain.welcome"),
        tr("ui.setup.explain.antiflood"),
        tr("ui.setup.explain.captcha"),
        tr("ui.setup.explain.scope"),
    )
    text = f"<b>{escape(tr('ui.setup.title'))}</b>\n{_setup_lines(group, draft)}\n{details}"
    choices = [
        tuple(
            callback(
                f"{_option_label(option)} {_state(value)}",
                setup_data(chat_id, baseline, draft.choose(option, value), "show"),
            )
            for value in (True, False)
        )
        for option in SetupOption
    ]
    return Screen(
        text,
        keyboard(
            (
                callback(
                    tr("ui.setup.apply"),
                    setup_data(chat_id, baseline, draft, "apply"),
                    style=ButtonStyle.PRIMARY,
                ),
            ),
            *choices,
            (callback(tr("ui.setup.skip"), "help:start"),),
        ),
    )


def setup_permissions(group: str, rights: tuple[str, ...], *, retry: str, back: str) -> Screen:
    text = "\n".join(
        (
            f"<b>{escape(tr('ui.setup.permissions'))}</b>",
            escape(tr("ui.group", group=group)),
            escape(tr("ui.setup.grant", rights=", ".join(rights))),
            escape(tr("ui.setup.permissions_path")),
        )
    )
    return Screen(
        text,
        keyboard(
            (callback(tr("ui.check_again"), retry, style=ButtonStyle.PRIMARY),),
            (callback(tr("buttons.back"), back),),
        ),
    )


def setup_saved(group: str, confirmed: SetupValues, *, settings: str) -> Screen:
    return Screen(
        f"<b>{escape(tr('ui.setup.saved'))}</b>\n{_setup_lines(group, confirmed)}",
        keyboard((callback(tr("ui.group_settings"), settings),)),
    )


def group_home(name: str, username: str, chat_id: int) -> Screen:
    bot_url = f"https://t.me/{username}?start="
    return Screen(
        f"<b>{escape(tr('ui.group_home.title', name=name))}</b>\n{escape(tr('ui.group_home.intro'))}",
        keyboard(
            (link(tr("ui.setup.title"), f"{bot_url}onboard_{chat_id}", style=ButtonStyle.PRIMARY),),
            (
                link(tr("ui.group_settings"), f"{bot_url}settings_{chat_id}"),
                link(tr("ui.home.explore"), f"{bot_url}help_"),
            ),
        ),
    )
