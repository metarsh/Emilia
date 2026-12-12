from html import escape

from pyrogram.enums import ButtonStyle

from Emilia.locales import tr

from .keyboard import callback, keyboard
from .message import Screen


def blocklist_review(group: str, count: int, *, confirm: str, cancel: str) -> Screen:
    if count < 1:
        raise ValueError("An empty blocklist needs no confirmation")
    entry = tr("ui.blocklist.entry") if count == 1 else tr("ui.blocklist.entries")
    return Screen(
        "\n".join(
            (
                f"<b>{escape(tr('ui.blocklist.title'))}</b>",
                escape(tr("ui.group", group=group)),
                escape(tr("ui.blocklist.impact", count=count, entry=entry)),
            )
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


def moderation(group: str, chat_id: int, enabled: bool) -> Screen:
    state = tr("ui.state.on" if enabled else "ui.state.off")
    label = tr("ui.settings.disable" if enabled else "ui.settings.enable")
    return Screen(
        "\n".join(
            (
                f"<b>{escape(tr('ui.settings.moderation'))}</b>",
                escape(tr("ui.group", group=group)),
                f"{escape(tr('ui.settings.antiflood'))} · {escape(state)}",
            )
        ),
        keyboard(
            (
                callback(
                    label,
                    f"gs:{chat_id}:flood:{int(not enabled)}",
                    style=ButtonStyle.PRIMARY,
                ),
            ),
            (callback(tr("ui.settings.review"), f"gs:{chat_id}:review"),),
            (callback(tr("buttons.back"), "help:start"),),
        ),
    )
