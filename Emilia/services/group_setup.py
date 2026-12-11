import asyncio

from Emilia.application import db
from Emilia.database.antichannel import antichannelmode_off, antichannelmode_on
from Emilia.database.antiflood import DB as ANTIFLOOD_DB
from Emilia.database.antiflood import flood_settings_cache, flood_status_cache
from Emilia.database.antispam import is_antispam_enabled, set_antispam_enabled
from Emilia.database.common import atomic_upsert
from Emilia.database.filters import get_filters_list
from Emilia.database.levels import level_settings_cache
from Emilia.database.locks import get_locks, lock_db, unlock_db
from Emilia.database.log_channels import get_set_channel
from Emilia.database.notes import NoteList
from Emilia.database.rules import get_rules
from Emilia.database.warnings import (
    WarnModeMap,
    get_warn_settings,
    set_warn_limit_db,
    set_warn_mode_db,
    warn_limit,
)
from Emilia.database.welcome import (
    SetCaptcha,
    SetWelcomeMessageOnOff,
    get_welcome_and_captcha,
)
from Emilia.locales import tr
from Emilia.services.mutations import mutation_claim


def _warn_mode_text(mode_value: int) -> str:
    mapping = {
        WarnModeMap.Ban.value: "Ban",
        WarnModeMap.Kick.value: "Kick",
        WarnModeMap.Mute.value: "Mute",
        WarnModeMap.Tban.value: tr("group_onboarding.temp_ban"),
        WarnModeMap.Tmute.value: tr("group_onboarding.temp_mute"),
    }
    return mapping.get(mode_value, "Mute")


async def welcome_settings(chat_id: int) -> dict:
    (welcome_on, captcha_on), rules = await asyncio.gather(
        get_welcome_and_captcha(chat_id), get_rules(chat_id)
    )
    return {"welcome_on": welcome_on, "captcha_on": captcha_on, "rules_set": bool(rules)}


async def _flood_settings(chat_id: int) -> dict:
    doc = await ANTIFLOOD_DB.find_one({"chat_id": chat_id}, {"status": 1, "limit": 1})
    return {
        "flood_on": bool(doc and doc.get("status") != "off"),
        "flood_limit": int((doc or {}).get("limit", 10)),
    }


async def protection_settings(chat_id: int) -> dict:
    flood, (limit, (mode, _)), locks, antispam, antichannel = await asyncio.gather(
        _flood_settings(chat_id),
        get_warn_settings(chat_id),
        get_locks(chat_id),
        is_antispam_enabled(chat_id),
        db.antichannel.find_one({"chat_id": chat_id}, {"_id": 1}),
    )
    return {
        **flood,
        "warn_limit": limit,
        "warn_mode": _warn_mode_text(mode),
        "locks": list(locks),
        "antispam_on": antispam,
        "antichannel_on": bool(antichannel),
    }


async def _community_settings(chat_id: int) -> dict:
    chatbot, levels = await asyncio.gather(
        db.chatbotto.find_one({"chat_id": chat_id}, {"_id": 1}),
        db.onofflevel.find_one({"chat_id": chat_id}, {"disabled": 1}),
    )
    return {
        "chatbot_on": bool(chatbot),
        "rankings_on": bool(levels and not levels.get("disabled", False)),
    }


async def extras_settings(chat_id: int) -> dict:
    community, notes, filters = await asyncio.gather(
        _community_settings(chat_id), NoteList(chat_id), get_filters_list(chat_id)
    )
    return {**community, "notes_count": len(notes), "filters_count": len(filters)}


async def summary_settings(chat_id: int) -> dict:
    welcome, flood, limit, locks, log_channel, community = await asyncio.gather(
        welcome_settings(chat_id),
        _flood_settings(chat_id),
        warn_limit(chat_id),
        get_locks(chat_id),
        get_set_channel(chat_id),
        _community_settings(chat_id),
    )
    return {
        **welcome,
        **flood,
        **community,
        "warn_limit": limit,
        "locks": list(locks),
        "log_channel": log_channel,
    }


async def _set_antiflood(chat_id: int, enabled: bool, limit: int | None = None):
    current = await ANTIFLOOD_DB.find_one({"chat_id": chat_id}) or {}
    if enabled:
        effective_limit = int(current.get("limit", 10) if limit is None else limit)
        await atomic_upsert(
            ANTIFLOOD_DB,
            {"chat_id": chat_id},
            {
                "$set": {
                    "chat_id": chat_id,
                    "status": "on",
                    "limit": effective_limit,
                    "action": current.get("action", "mute"),
                    "clear": current.get("clear", "yes"),
                    "timed_status": current.get("timed_status", "off"),
                    "timed_limit": int(current.get("timed_limit", 10)),
                    "timed_duration": int(current.get("timed_duration", 10)),
                    "time": current.get("time"),
                }
            },
        )
        await flood_status_cache.set(f"flood_on:{chat_id}", True, ttl=60)
    else:
        await atomic_upsert(ANTIFLOOD_DB, {"chat_id": chat_id}, {"$set": {"status": "off"}})
        await flood_status_cache.set(f"flood_on:{chat_id}", False, ttl=60)
    await flood_settings_cache.delete(f"antiflood_settings:{chat_id}")


async def _set_antichannel(chat_id: int, enabled: bool):
    if enabled:
        await antichannelmode_on(chat_id)
    else:
        await antichannelmode_off(chat_id)


async def _set_chatbot(chat_id: int, enabled: bool):
    if enabled:
        await atomic_upsert(db.chatbotto, {"chat_id": chat_id}, {"$set": {"chat_id": chat_id}})
    else:
        await db.chatbotto.delete_one({"chat_id": chat_id})


async def _set_rankings(chat_id: int, enabled: bool):
    if enabled:
        await atomic_upsert(
            db.onofflevel,
            {"chat_id": chat_id},
            {"$set": {"chat_id": chat_id}, "$unset": {"disabled": ""}},
        )
    else:
        await atomic_upsert(
            db.onofflevel, {"chat_id": chat_id}, {"$set": {"chat_id": chat_id, "disabled": True}}
        )
    await level_settings_cache.delete(f"lvl:{chat_id}")


async def _set_lock_bundle(chat_id: int, bundle: str):
    if bundle == "basic":
        targets = {"invitelink", "forward"}
    else:
        targets = {"invitelink", "forward", "url", "inline"}

    managed = {"invitelink", "forward", "url", "inline"}
    for lock_name in targets:
        await lock_db(chat_id, lock_name)
    for lock_name in managed - targets:
        await unlock_db(chat_id, lock_name)


_PRESETS = {
    "strict": (10, 3, "group_onboarding.applied_strict_community"),
    "chill": (15, 4, "group_onboarding.applied_chill_group"),
    "media": (12, 4, "group_onboarding.applied_media_anime_group"),
    "fun": (18, 5, "group_onboarding.applied_fun_group"),
}


def _preset_steps(preset):
    flood_limit, warn_count, _ = _PRESETS[preset]
    steps = [
        (SetWelcomeMessageOnOff, (True,), {}),
        (set_warn_mode_db, (WarnModeMap.Mute.value,), {}),
        (SetCaptcha, (preset == "strict",), {}),
        (_set_antiflood, (True,), {"limit": flood_limit}),
        (set_warn_limit_db, (warn_count,), {}),
    ]
    if preset in {"strict", "media"}:
        steps.append((_set_lock_bundle, ("basic",), {}))
    if preset != "chill":
        steps.append((set_antispam_enabled, (True,), {}))
    return [
        *steps,
        (_set_antichannel, (preset == "media",), {}),
        (_set_chatbot, (preset == "fun",), {}),
        (_set_rankings, (preset == "fun",), {}),
    ]


async def _apply_preset(chat_id: int, preset: str):
    if preset not in _PRESETS:
        preset = "fun"
    selector = {"_id": chat_id}
    journal = db.group_preset_runs
    async with mutation_claim(db.workflow_claims, f"preset:{chat_id}", wait=2, timeout=30):
        progress = await journal.find_one(selector, {"preset": 1, "completed": 1})
        if not progress or progress.get("preset") != preset:
            await atomic_upsert(journal, selector, {"$set": {"preset": preset, "completed": 0}})
            completed = 0
        else:
            completed = progress.get("completed", 0)
        for step, (setter, args, kwargs) in enumerate(
            _preset_steps(preset)[completed:], completed + 1
        ):
            await setter(chat_id, *args, **kwargs)
            await journal.update_one(selector, {"$set": {"completed": step}})
        await journal.delete_one(selector)
    return tr(_PRESETS[preset][2])
