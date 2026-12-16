import asyncio

from aiohttp import web

from Emilia.application import db
from Emilia.config import Config
from Emilia.database import antiflood, playlists, warnings
from Emilia.services.mini_app import app_client, render_page, validate_init_data
from Emilia.utils.chat_status import member_has_permission
from Emilia.utils.client_context import bot_id


def response(data):
    return web.json_response(data, headers={"Cache-Control": "no-store"})


async def moderation(client, chat, admin, data):
    from Emilia.modules.greetings.group_onboarding import _missing_rights

    action = data.get("edit")
    if action is not None:
        if action not in ("warnings", "flood") or any(
            type(data.get(k)) is not int or not 1 <= data[k] <= 50 for k in ("previous", "value")
        ):
            raise web.HTTPBadRequest()
        flood = action == "flood"
        if not member_has_permission(admin, "can_restrict_members" if flood else "can_change_info"):
            raise web.HTTPForbidden()
        if flood and await _missing_rights(
            client, chat, ("can_delete_messages", "can_restrict_members")
        ):
            raise web.HTTPForbidden()
        collection, field, default = (
            (antiflood.DB, "limit", 10) if flood else (warnings.warn_settings, "warn_limit", 3)
        )
        # Match the displayed value atomically, including an unset default.
        selector = {"chat_id": chat, field: data["previous"]}
        if data["previous"] == default:
            selector = {"chat_id": chat, "$or": [{field: default}, {field: {"$exists": False}}]}
        if flood:
            # Never create an active flood rule by adjusting the threshold.
            selector["status"] = "on"
            selector["timed_status"] = {"$ne": "on"}
        else:
            await warnings.warn_settings.update_one(
                {"chat_id": chat}, {"$setOnInsert": {"warn_limit": default}}, upsert=True
            )
        result = await collection.update_one(selector, {"$set": {field: data["value"]}})
        if not result.matched_count:
            raise web.HTTPConflict()
        if flood:
            await antiflood.flood_settings_cache.delete(f"antiflood_settings:{chat}")
    scope = {"bot_id": bot_id(client), "chat_id": chat}
    rule, limit, open_count, closed, pending, active = await asyncio.gather(
        antiflood.DB.find_one({"chat_id": chat}),
        warnings.warn_limit(chat),
        db.moderation_inbox.count_documents({**scope, "open": True}),
        db.moderation_inbox.count_documents({**scope, "open": False}),
        db.captcha_challenges.count_documents({**scope, "expires_at": None}),
        warnings.user_warnings.count_documents({"chat_id": chat}),
    )
    rule = rule or {}
    return response(
        {
            "flood": int(rule.get("limit", 10)),
            "warnings": limit,
            "timed": rule.get("timed_status") == "on",
            "enabled": rule.get("status") == "on",
            "canWarn": member_has_permission(admin, "can_change_info"),
            "canFlood": member_has_permission(admin, "can_restrict_members"),
            "stats": {
                "Open cases": open_count,
                "Closed cases": closed,
                "Pending checks": pending,
                "Warning records": active,
            },
        }
    )


async def library(request):
    try:
        client = app_client(int(request.match_info["bot"]))
        data = await request.json()
        if not isinstance(data, dict) or bot_id(client) != Config.BOT_ID:
            raise ValueError
        uid = validate_init_data(data.get("init"), client.bot_token)["id"]
    except ValueError:
        raise web.HTTPUnauthorized() from None
    pid = data.get("playlist")
    if pid is None:
        owned = await playlists.get_user_playlists(uid, include_editable=False)
        return response(
            {
                "lists": [
                    {"id": p["playlist_id"], "title": p["title"], "count": p.get("song_count", 0)}
                    for p in owned
                    if not p.get("banned")
                ]
            }
        )
    if type(pid) is not str or not 1 <= len(pid) <= 64:
        raise web.HTTPBadRequest()
    item = await playlists.get_playlist(pid)
    if not item or item.get("owner_id") != uid or item.get("banned"):
        raise web.HTTPForbidden()
    if "order" in data:
        order = data["order"]
        if (
            not isinstance(order, list)
            or not all(type(x) is int for x in order)
            or sorted(order) != list(range(len(order)))
        ):
            raise web.HTTPBadRequest()
        try:
            saved = await playlists.reorder_owned(pid, uid, data.get("revision"), order)
        except ValueError:
            saved = False
        if not saved:
            raise web.HTTPConflict()
    songs = await playlists.get_songs(pid)
    return response(
        {
            "title": item["title"],
            "revision": playlists.order_revision(songs),
            "tracks": [s.get("title") or "Untitled" for s in songs],
        }
    )


async def library_page(request):
    return render_page("library.html")


def register_routes(app):
    path = r"/settings/library/{bot:\d+}"
    app.router.add_get(path, library_page)
    app.router.add_post(path, library)
