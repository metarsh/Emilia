import re
from html import escape

from pyrogram.enums import ParseMode

from Emilia.config import Config
from Emilia.locales import tr
from Emilia.locales.help import HELP_PAGES, HelpPage

from .keyboard import callback, copy_text, keyboard, link
from .message import Screen

COLUMNS = 3
PAGE_SIZE = 6 * COLUMNS
GUIDES = tuple(
    sorted(
        (guide for guide in HELP_PAGES.values() if not guide.hidden),
        key=lambda guide: guide.title.casefold(),
    )
)
COMMAND = re.compile(r"^\s*[-*] `(/[a-z0-9_]+)\b", re.IGNORECASE | re.MULTILINE)


def find_guide(name: str) -> HelpPage | None:
    slug = name.casefold().strip()
    return HELP_PAGES.get(slug) or next(
        (guide for guide in HELP_PAGES.values() if guide.title.casefold() == slug), None
    )


def directory(page: int = 0, *, missing: bool = False) -> Screen:
    total = max(1, (len(GUIDES) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total - 1))
    buttons = [
        callback(guide.title, f"help:guide:{page}:{guide.id}")
        for guide in GUIDES[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
    ]
    rows = [tuple(buttons[index : index + COLUMNS]) for index in range(0, len(buttons), COLUMNS)]
    nav = []
    if page:
        nav.append(callback("←", f"help:index:{page - 1}"))
    nav.append(callback(tr("buttons.back"), "help:start"))
    if page + 1 < total:
        nav.append(callback("→", f"help:index:{page + 1}"))
    title = escape(tr("ui.help.title"))
    line = escape(tr("ui.help.page", page=page + 1, total=total))
    text = f"<b>{title}</b>\n{line}"
    if missing:
        text += f"\n{escape(tr('ui.help.unknown'))}"
    return Screen(text, keyboard(*rows, tuple(nav), columns=COLUMNS))


def guide_detail(page: HelpPage, *, bot_name: str, origin: int | None = None) -> Screen:
    if origin is None:
        origin = next(
            (index // PAGE_SIZE for index, guide in enumerate(GUIDES) if guide.id == page.id), 0
        )
    text = re.sub(r"\A# [^\n]+\n*", "", page.content)
    text = text.replace("{bot_name}", bot_name).replace(
        "{support_contact}", f"@{Config.SUPPORT_CHAT}" if Config.SUPPORT_CHAT else "the bot admin"
    )
    intro, _, rest = escape(text, quote=False).partition("\n\n")
    body = f"<b>{escape(page.title)}</b>\n{intro}"
    if rest:
        body += f"\n<blockquote expandable>{rest}</blockquote>"
    rows = []
    if match := COMMAND.search(text):
        command = match[1]
        rows.append((copy_text(tr("ui.help.copy", command=command), command),))
    for slug in page.children:
        child = HELP_PAGES[slug]
        rows.append((callback(child.title, f"help:guide:{origin}:{slug}"),))
    rows.append((callback(tr("buttons.back"), f"help:index:{origin}"),))
    return Screen(body, keyboard(*rows), parse_mode=ParseMode.DEFAULT)


def help_handoff(username: str, page: HelpPage | None) -> Screen:
    title = escape(tr("ui.help.title"))
    intro = tr("ui.help.handoff_guide", guide=page.title) if page else tr("ui.help.handoff")
    return Screen(
        f"<b>{title}</b>\n{escape(intro)}",
        keyboard(
            (
                link(
                    tr("ui.help.open"),
                    f"https://t.me/{username}?start=help_{page.id if page else ''}",
                ),
            )
        ),
    )
