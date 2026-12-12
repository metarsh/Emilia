"""Group picker, settings, and blocklist cards."""

from html import escape
from textwrap import shorten

from pyrogram.enums import ButtonStyle

from Emilia.locales import tr

from .keyboard import callback, keyboard
from .message import Screen, card_text
from .onboarding import SetupOption, SetupValues

GROUPS_PER_PAGE = 8
BLOCKLIST_PER_PAGE = 8


def _pager(page: int, total: int, prefix: str):
    buttons = []
    if page:
        buttons.append(callback("←", f"{prefix}:{page - 1}"))
    if page + 1 < total:
        buttons.append(callback("→", f"{prefix}:{page + 1}"))
    return [tuple(buttons)] if buttons else []


def group_picker(groups: list[tuple[int, str]], page: int, total: int) -> Screen:
    rows = [
        (callback(shorten(title, width=32, placeholder="…") or str(chat_id), f"gs:{chat_id}:open"),)
        for chat_id, title in groups
    ]
    intro = escape(tr("ui.settings.add_group" if groups else "ui.settings.intro"))
    if total > 1:
        intro += "\n" + escape(tr("ui.settings.blocklist_more", page=page + 1, total=total))
    return Screen(
        card_text(tr("ui.settings.choose"), intro),
        keyboard(
            *rows, *_pager(page, total, "gs:groups"), (callback(tr("buttons.back"), "help:start"),)
        ),
    )


def _entry_word(count: int) -> str:
    return tr("ui.blocklist.entry" if count == 1 else "ui.blocklist.entries")


def _count_text(count: int) -> str:
    return tr("ui.settings.count", count=count, entry=_entry_word(count))


def group_settings(group: str, chat_id: int, values: SetupValues, count: int) -> Screen:
    welcome, antiflood, captcha = (
        tr("ui.state.on" if value else "ui.state.off")
        for value in (values.welcome, values.antiflood, values.captcha)
    )
    title = f"◫ {tr('ui.group_settings')}"
    welcome_label = tr("ui.setup.option.welcome")
    flood_label = tr("ui.setup.option.antiflood")
    captcha_label = tr("ui.setup.option.captcha")
    blocklist_label = tr("ui.settings.blocklist")
    status = "\n".join(
        (
            tr("ui.group", group=group),
            f"{welcome_label} · {welcome}  |  {captcha_label} · {captcha}",
            f"{flood_label} · {antiflood}  |  {blocklist_label} · {_count_text(count)}",
        )
    )

    def toggle(option: SetupOption, label: str, state: str, enabled: bool):
        return callback(f"{label}: {state}", f"gs:{chat_id}:toggle:{option}:{int(not enabled)}")

    return Screen(
        card_text(title, escape(status)),
        keyboard(
            (
                toggle(SetupOption.WELCOME, welcome_label, welcome, values.welcome),
                toggle(SetupOption.CAPTCHA, captcha_label, captcha, values.captcha),
            ),
            (
                toggle(SetupOption.ANTIFLOOD, flood_label, antiflood, values.antiflood),
                callback(blocklist_label, f"gs:{chat_id}:review"),
            ),
            (callback(tr("buttons.back"), "gs:groups:0"),),
        ),
    )


def blocklist_view(
    group: str, chat_id: int, entries: list[dict], page: int, *, owner: bool
) -> Screen:
    count = len(entries)
    total = max(1, (count + BLOCKLIST_PER_PAGE - 1) // BLOCKLIST_PER_PAGE)
    page = max(0, min(page, total - 1))
    title = f"≡ {tr('ui.settings.blocklist')}"
    summary = f"{tr('ui.group', group=group)}\n{_count_text(count) if count else tr('ui.settings.no_entries')}"
    if total > 1:
        summary += "\n" + tr("ui.settings.blocklist_more", page=page + 1, total=total)
    items = []
    for item in entries[page * BLOCKLIST_PER_PAGE : (page + 1) * BLOCKLIST_PER_PAGE]:
        term = " ".join(item["blocklist_text"].split())
        if len(term) > 160:
            term = term[:159] + "…"
        items.append(f"• <code>{escape(term)}</code>")
    rows = _pager(page, total, f"gs:{chat_id}:list")
    if count and owner:
        rows.append((callback(tr("ui.settings.clear"), f"gs:{chat_id}:clear:{page}"),))
    rows.append((callback(tr("buttons.back"), f"gs:{chat_id}:open"),))
    return Screen(card_text(title, escape(summary), "\n".join(items)), keyboard(*rows))


def blocklist_review(group: str, count: int, *, confirm: str, cancel: str) -> Screen:
    if count < 1:
        raise ValueError("An empty blocklist needs no confirmation")
    entry = _entry_word(count)
    return Screen(
        card_text(
            tr("ui.blocklist.title"),
            escape(tr("ui.group", group=group)),
            escape(tr("ui.blocklist.impact", count=count, entry=entry)),
        ),
        keyboard(
            (
                callback(
                    tr("ui.blocklist.confirm", count=count, entry=entry),
                    confirm,
                    style=ButtonStyle.DANGER,
                ),
            ),
            (callback(tr("buttons.cancel"), cancel),),
        ),
    )
