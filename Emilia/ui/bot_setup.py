"""Owner controls for the current bot, separate from any group's settings."""

from html import escape

from pyrogram.enums import ButtonStyle

from Emilia.ui.keyboard import callback, keyboard
from Emilia.ui.message import card_text

FEATURES = {
    "groups": (
        "Invites",
        "can_join_groups",
        "People won’t be able to add me to new groups.",
        "People can add me to their groups.",
    ),
    "read": (
        "Read all",
        "can_read_all_group_messages",
        "Turn on group privacy. Filters may miss messages where I’m not an admin.",
        "Turn off group privacy. I’ll receive regular group messages too.",
    ),
    "guardian": (
        "Guardian",
        "supports_join_request_queries",
        "Groups won’t be able to assign new join checks to me.",
        "Admins can choose me to check join requests before members enter.",
    ),
    "manager": (
        "Clones",
        "can_manage_bots",
        "Stop new managed bot signups.",
        "People can create their own Emilia with /clone.",
    ),
    "inline": (
        "Inline",
        "supports_inline_queries",
        "Stop searches from the message box in other chats.",
        "People can type my username and a search in any chat.",
    ),
    "topics": (
        "DM topics",
        "has_topics_enabled",
        "Return to one conversation in private chats.",
        "This changes everyone’s DMs. Use /mytopics to start separate conversations.",
    ),
}


def controls(info, username, clone, notice=""):
    buttons = []
    for key, (label, field, *_) in FEATURES.items():
        if clone and key == "manager":
            continue
        state = "On" if info.get(field) else "Off"
        buttons.append(callback(f"{label}: {state}", f"botsetup:{key}"))
    rows = [tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2)]
    if info.get("callback_query_mode") in ("auto", "inline"):
        rows.append((callback("Restore buttons", "botsetup:callbacks"),))
    rows.append((callback("Command menus", "botsetup:menus"),))
    rows.append((callback("Back", "help:start"),))
    return card_text(
        "⚙ Bot setup", f"@{escape(username)}\n" + escape(notice or "Tap a setting to review it.")
    ), keyboard(*rows)


def review(key, enabled=False):
    back = callback("Back", "botsetup:home")
    if key == "menus":
        return card_text(
            "Command menus", "Refresh group and admin shortcuts.\nKeep your other commands."
        ), keyboard((back, callback("Sync menus", "botsetup:sync", style=ButtonStyle.PRIMARY)))
    label, _, off, on = FEATURES[key]
    verb = "Turn off" if enabled else "Turn on"
    style = ButtonStyle.DANGER if (key == "read" and not enabled) else ButtonStyle.PRIMARY
    return card_text(f"{label}: {'On' if enabled else 'Off'}", off if enabled else on), keyboard(
        (back, callback(verb, f"botsetup:{key}:{int(not enabled)}", style=style))
    )
