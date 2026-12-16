"""Authenticated group settings."""

import logging

from aiohttp import web
from pyrogram.enums import ChatType
from pyrogram.errors import RPCError

from Emilia.services.group_setup import apply_setup, get_setup
from Emilia.services.mini_app import app_client, render_page, validate_init_data
from Emilia.ui.onboarding import SetupValues
from Emilia.utils.chat_status import member_is_admin


async def settings(request):
    from Emilia.modules.greetings.group_onboarding import (
        _admin,
        _missing_admin_rights,
        _missing_rights,
        _needed_bot_rights,
    )

    try:
        client = app_client(int(request.match_info["bot"]))
        chat = int(request.match_info["chat"])
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError
        user = validate_init_data(data.get("init"), client.bot_token)
    except ValueError:
        raise web.HTTPUnauthorized() from None
    try:
        admin = await _admin(client, chat, user["id"])
        if not member_is_admin(admin):
            raise web.HTTPForbidden()
        group = await client.get_chat(chat)
    except (ValueError, RPCError):
        raise web.HTTPForbidden() from None
    if group.type not in (ChatType.GROUP, ChatType.SUPERGROUP, ChatType.FORUM):
        raise web.HTTPForbidden()
    if data.get("view") == "moderation":
        from Emilia.services.dashboards import moderation

        return await moderation(client, chat, admin, data)
    if "draft" in data:
        if any(type(data.get(k)) is not int or not 0 <= data[k] <= 7 for k in ("base", "draft")):
            raise web.HTTPBadRequest()
        base = SetupValues.from_mask(data["base"])
        draft = SetupValues.from_mask(data["draft"])
        changes = draft.changes_since(base)
        if _missing_admin_rights(admin, changes) or await _missing_rights(
            client, chat, _needed_bot_rights(changes)
        ):
            raise web.HTTPForbidden()
        ok, current = await apply_setup(chat, base, draft)
    else:
        current, _ = await get_setup(chat)
        ok = True
    logging.getLogger(__name__).info(
        "Dashboard %s", "read" if "draft" not in data else "saved" if ok else "stale"
    )
    return web.json_response(
        {"title": group.title, "mask": current.mask, "ok": ok},
        headers={"Cache-Control": "no-store"},
    )


async def page(request):
    return render_page("settings.html")


def register_routes(app):
    path = r"/settings/{bot:\d+}/{chat:-[1-9][0-9]{0,15}}"
    app.router.add_get(path, page)
    app.router.add_post(path, settings)
