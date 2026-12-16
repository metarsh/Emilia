"""Home and Quick Setup"""

import re
from dataclasses import dataclass, replace
from enum import StrEnum
from html import escape

from pyrogram.enums import ButtonStyle
from pyrogram.types import LinkPreviewOptions

from Emilia.locales import tr

from .keyboard import callback, keyboard, link
from .message import Screen, card_text, expandable, public_web_url

DEFAULT_PORTRAIT_URL = (
    "https://pic-bstarstatic.akamaized.net/ugc/"
    "9e98b6c8872450f3e8b19e0d0aca02deff02981f.jpg@1200w_630h_1e_1c_1f.webp"
)


def home(
    name: str,
    username: str,
    *,
    portrait_url: str | None,
    has_playlists: bool = True,
    pending: bool = False,
) -> Screen:
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username):
        raise ValueError("Expected a Telegram username without an @ prefix")
    bot_url = f"https://t.me/{username}"
    portrait = portrait_url if public_web_url(portrait_url) else DEFAULT_PORTRAIT_URL
    preview = LinkPreviewOptions(url=portrait, prefer_large_media=True, show_above_text=False)

    media_buttons = [callback(tr("ui.home.anime"), "anime-menu:home")]
    if has_playlists:
        media_buttons.insert(0, callback(tr("start.playlists"), "help:playlists"))
    extra = [(callback(tr("captcha.pending"), "verify:list:0"),)] if pending else []
    intro_key = "ui.home.intro" if has_playlists else "ui.home.intro_clone"
    return Screen(
        card_text(name, escape(tr(intro_key)), title_url=portrait),
        keyboard(
            (link(tr("start.add_to_group"), f"{bot_url}?startgroup", style=ButtonStyle.PRIMARY),),
            (
                callback(tr("ui.home.commands"), "help:home"),
                callback(tr("ui.home.settings"), "gs:groups"),
            ),
            tuple(media_buttons),
            *extra,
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
    text = card_text(tr("ui.setup.title"), _setup_lines(group, draft), details)
    choices = []
    for option in SetupOption:
        enabled = getattr(draft, option.value)
        choices.append(
            callback(
                f"{_option_label(option)}: {_state(enabled)}",
                setup_data(chat_id, baseline, draft.choose(option, not enabled), "show"),
            )
        )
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
            (choices[0], choices[1]),
            (choices[2],),
            (callback(tr("ui.setup.skip"), "help:start"),),
        ),
    )


def setup_permissions(group: str, rights: tuple[str, ...], *, retry: str, back: str) -> Screen:
    text = card_text(
        tr("ui.setup.permissions"),
        "\n".join(
            (
                escape(tr("ui.group", group=group)),
                escape(tr("ui.setup.grant", rights=", ".join(rights))),
                escape(tr("ui.setup.permissions_path")),
            )
        ),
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
        card_text(tr("ui.setup.saved"), _setup_lines(group, confirmed)),
        keyboard((callback(tr("ui.group_settings"), settings),)),
    )


def group_home(name: str, username: str, chat_id: int) -> Screen:
    bot_url = f"https://t.me/{username}?start="
    return Screen(
        card_text(tr("ui.group_home.title", name=name), escape(tr("ui.group_home.intro"))),
        keyboard(
            (link(tr("ui.setup.title"), f"{bot_url}onboard_{chat_id}", style=ButtonStyle.PRIMARY),),
            (
                link(tr("ui.group_settings"), f"{bot_url}settings_{chat_id}"),
                link(tr("ui.home.explore"), f"{bot_url}help_"),
            ),
        ),
    )


def pending_verifications(items, page, has_next):
    rows = []
    for item in items:
        label = " ".join((item.get("chat_title") or "").split()) or str(item["chat_id"])
        rows.append((callback(label[:48], f"verify:resume:{item['token']}"),))
    nav = []
    if page:
        nav.append(callback("←", f"verify:list:{page - 1}"))
    if has_next:
        nav.append(callback("→", f"verify:list:{page + 1}"))
    if nav:
        rows.append(tuple(nav))
    rows.append((callback(tr("buttons.back"), "help:start"),))
    body = tr("captcha.choose_group" if items else "captcha.none_pending")
    return Screen(card_text(tr("captcha.pending"), escape(body)), keyboard(*rows))
