from pyrogram.errors import ChatNotModified
from pyrogram.types import ChatPermissions

from Emilia.database.locks import get_group_lock_state, save_group_lock_snapshot, update_locks
from Emilia.database.nightmode import nightdb
from Emilia.modules.locks.lock_map import LocksMap
from Emilia.services.mutations import mutation_claim
from Emilia.utils.errors import UserFacingError

ALL_MESSAGES = LocksMap.all.value

SEND_PERMISSIONS = (
    "can_send_messages",
    "can_send_audios",
    "can_send_documents",
    "can_send_photos",
    "can_send_videos",
    "can_send_video_notes",
    "can_send_voice_notes",
    "can_send_polls",
    "can_send_other_messages",
    "can_add_web_page_previews",
    "can_react_to_messages",
)


def chat_permissions_claim(chat_id):
    from Emilia.application import db

    return mutation_claim(db.workflow_claims, f"chat-permissions:{chat_id}")


async def group_lock_active(client, chat_id):
    state = await get_group_lock_state(chat_id)
    if ALL_MESSAGES in state.get("locked", []):
        return True
    if "send_permissions_before_lock" not in state:
        return False
    # An interrupted attempt may have saved the snapshot before Telegram changed.
    chat = await client.get_chat(chat_id)
    if chat is None or chat.permissions is None:
        return False
    return not any(getattr(chat.permissions, key) for key in SEND_PERMISSIONS)


async def update_group_locks(client, chat_id, items, *, enabled):
    if ALL_MESSAGES not in items:
        await update_locks(chat_id, items, enabled=enabled)
        return True

    async with chat_permissions_claim(chat_id):
        if await nightdb.find_one(
            {"chat_id": chat_id, "original_permissions": {"$exists": True}}, {"_id": 1}
        ):
            raise UserFacingError("lock.night_mode_active")

        state = await get_group_lock_state(chat_id)
        snapshot = state.get("send_permissions_before_lock")
        has_lock = ALL_MESSAGES in state.get("locked", []) or snapshot is not None
        if enabled or has_lock:
            chat = await client.get_chat(chat_id)
            if chat is None or chat.permissions is None:
                raise UserFacingError("errors.chat_unavailable")
            permissions = {
                key: value
                for key, value in vars(chat.permissions).items()
                if key.startswith("can_") and key != "can_send_media_messages"
            }
            send = {key: bool(permissions.get(key)) for key in SEND_PERMISSIONS}
            if enabled:
                if not has_lock or any(send.values()):
                    await save_group_lock_snapshot(chat_id, send)
                if any(send.values()):
                    await _set_send_permissions(
                        client, chat_id, permissions, dict.fromkeys(SEND_PERMISSIONS, False)
                    )
            elif not any(send.values()):
                # Imported or older locks have no record of the original send settings.
                await _set_send_permissions(
                    client,
                    chat_id,
                    permissions,
                    snapshot if snapshot is not None else _legacy_open(),
                )

        await update_locks(chat_id, items, enabled=enabled, clear_snapshot=not enabled)
        return enabled or has_lock


async def _set_send_permissions(client, chat_id, permissions, send):
    try:
        await client.set_chat_permissions(chat_id, ChatPermissions(**(permissions | send)))
    except ChatNotModified:
        return


def _legacy_open():
    return {
        key: key not in {"can_send_polls", "can_react_to_messages", "can_add_web_page_previews"}
        for key in SEND_PERMISSIONS
    }
