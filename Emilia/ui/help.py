import re
from html import escape

from pyrogram.enums import ParseMode

from Emilia.config import Config
from Emilia.locales import tr
from Emilia.locales.help import HELP_PAGES, HelpPage
from Emilia.utils.help_rendering import _lines_outside_code, _sections

from .keyboard import callback, keyboard, link
from .message import Screen, card_text

COLUMNS = 3
PAGE_SIZE = 7 * COLUMNS
GUIDES = tuple(
    sorted(
        (guide for guide in HELP_PAGES.values() if not guide.hidden),
        key=lambda guide: guide.title.casefold(),
    )
)
COMMAND = re.compile(r"^\s*[-*] `(/[a-z0-9_]+)\b[^`]*`.+", re.IGNORECASE)
LIST_ITEM = re.compile(r"^\s*(?:[-*+] |\d+\. )")


def find_guide(name: str) -> HelpPage | None:
    slug = name.casefold().strip()
    return HELP_PAGES.get(slug) or next(
        (guide for guide in HELP_PAGES.values() if guide.title.casefold() == slug), None
    )


def guide_path(path: tuple[str, ...]) -> HelpPage | None:
    parent = None
    for slug in path:
        if parent is not None and slug not in parent.children:
            return None
        parent = HELP_PAGES.get(slug)
        if parent is None:
            return None
    return parent


def _default_route(page: HelpPage) -> tuple[int, tuple[str, ...]]:
    parents = ()
    while page.hidden:
        parent = next((guide for guide in HELP_PAGES.values() if page.id in guide.children), None)
        if parent is None or parent.id in parents:
            break
        parents = (parent.id, *parents)
        page = parent
    origin = next(
        (index // PAGE_SIZE for index, guide in enumerate(GUIDES) if guide.id == page.id), 0
    )
    return origin, parents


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
    line = escape(tr("ui.help.page", page=page + 1, total=total))
    if missing:
        line += f"\n{escape(tr('ui.help.unknown'))}"
    return Screen(
        card_text(tr("ui.help.title"), line), keyboard(*rows, tuple(nav), columns=COLUMNS)
    )


def _content(page: HelpPage, bot_name: str) -> str:
    text = re.sub(r"\A# [^\n]+\n*", "", page.content)
    return text.replace("{bot_name}", bot_name).replace(
        "{support_contact}", f"@{Config.SUPPORT_CHAT}" if Config.SUPPORT_CHAT else "the bot admin"
    )


def _command_lines(text: str):
    for line, outside in _lines_outside_code(text):
        if outside and (match := COMMAND.match(line)):
            yield match[1], line.strip()


def _child_lists(page: HelpPage, bot_name: str, seen: set[str]):
    for slug in page.children:
        child = HELP_PAGES[slug]
        rows = []
        for command, line in _command_lines(_content(child, bot_name)):
            if command not in seen:
                seen.add(command)
                rows.append(line)
        if rows:
            yield f"**{child.title}**\n\n" + "\n".join(rows)
        yield from _child_lists(child, bot_name, seen)


def _reference(text: str) -> str:
    sections = []
    for title, body in _sections(text):
        if not body:
            continue
        lines = []
        previous_item = previous_outside = False
        for line, outside in _lines_outside_code(body):
            item = outside and bool(LIST_ITEM.match(line))
            if item and previous_outside and not previous_item and lines[-1].strip():
                if not lines[-1].startswith((" ", "\t")) and not lines[-1].endswith("\\"):
                    lines.append("")
            lines.append(line)
            previous_item, previous_outside = item, outside
        escaped = escape("\n".join(lines), quote=False)
        kind = title.casefold().split()
        if kind and kind[0] in {"example", "examples", "syntax"} and len(body) >= 300:
            escaped = f"<blockquote expandable>{escaped}</blockquote>"
        if title:
            sections.append(f"**{escape(title)}**\n\n{escaped}")
        else:
            sections.append(escaped)
    return "\n\n".join(sections)


def guide_detail(
    page: HelpPage,
    *,
    bot_name: str,
    origin: int | None = None,
    trail: tuple[str, ...] = (),
    back: str | None = None,
) -> Screen:
    if origin is None:
        origin, trail = _default_route(page)
    text = _content(page, bot_name)
    commands = dict(_command_lines(text))
    related = tuple(
        escape(section, quote=False) for section in _child_lists(page, bot_name, set(commands))
    )
    reference = _reference(text)
    if related and len("\n\n".join((reference, *related)).encode("utf-16-le")) // 2 > 3900:
        # Keep the full command reference on large parent pages; the child guides carry their examples.
        intro = escape(text.partition("\n\n")[0], quote=False)
        reference = f"{intro}\n\n**{tr('ui.help.commands')}**\n\n" + escape(
            "\n".join(commands.values()), quote=False
        )
    buttons = [
        callback(HELP_PAGES[slug].title, f"help:guide:{origin}:{'.'.join((*trail, page.id, slug))}")
        for slug in page.children
    ]
    rows = [tuple(buttons[index : index + 2]) for index in range(0, len(buttons), 2)]
    if back is None:
        back = f"help:guide:{origin}:{'.'.join(trail)}" if trail else f"help:index:{origin}"
    rows.append((callback(tr("buttons.back"), back),))
    return Screen(
        card_text(page.title, reference, *related), keyboard(*rows), parse_mode=ParseMode.DEFAULT
    )


def help_handoff(username: str, page: HelpPage | None) -> Screen:
    intro = tr("ui.help.handoff_guide", guide=page.title) if page else tr("ui.help.handoff")
    return Screen(
        card_text(tr("ui.help.title"), escape(intro)),
        keyboard(
            (
                link(
                    tr("ui.help.open"),
                    f"https://t.me/{username}?start=help_{page.id if page else ''}",
                ),
            )
        ),
    )
