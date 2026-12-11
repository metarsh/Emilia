import asyncio
import logging
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from time import time

from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import RPCError, UserNotParticipant

from Emilia.application import db
from Emilia.config import Config
from Emilia.database.backup import (
    archive_database,
    complete_thread,
    documents,
    dump_database,
    inspect_backup,
)
from Emilia.services.chat_lifecycle import chat_lock, read_state
from Emilia.utils.client_context import bot_id

LOGGER = logging.getLogger(__name__)

_COLLECTIONS = {
    "SFW_GROUPS": "id",
    "AIRING_GROUPS": "_id",
    "HEADLINES_GROUPS": "_id",
    "MAL_HEADLINES_GROUPS": "_id",
    "SUBSPLEASE_GROUPS": "_id",
}
_MIN_DEPARTURE_AGE = 7 * 86400
_BATCH = 20


async def _confirmed_departure(client, chat_id):
    try:
        async with asyncio.timeout(3):
            member = await client.get_chat_member(chat_id, "me")
    except UserNotParticipant:
        return True
    except (RPCError, TimeoutError, OSError):
        LOGGER.info("AniList cleanup could not verify membership for chat %s", chat_id)
        return False
    return member is not None and member.status in {ChatMemberStatus.LEFT, ChatMemberStatus.BANNED}


async def cleanup_candidates(client, *, after=""):
    """Page durable departures. Unresolved peers stay outside deletion plans."""
    prefix = f"{bot_id(client)}:"
    cursor = (
        db.chat_lifecycle.find(
            {
                "_id": {"$regex": f"^{prefix}", "$gt": after or prefix},
                "present": False,
                "departure": {"$gt": 0},
                "checked_at": {"$lte": time() - _MIN_DEPARTURE_AGE},
            },
            {"departure": 1},
        )
        .sort("_id", 1)
        .limit(_BATCH + 1)
    )
    rows = [row async for row in cursor]
    candidates = {}
    for row in rows[:_BATCH]:
        chat_id = int(row["_id"].removeprefix(prefix))
        if await _confirmed_departure(client, chat_id):
            candidates[str(chat_id)] = row["departure"]
    return candidates, rows[_BATCH - 1]["_id"] if len(rows) > _BATCH else None


async def _backup(candidates):
    directory = Path(Config.BACKUP_DIRECTORY)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    filename = f"anime-cleanup-{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}.zip"
    selectors = {
        collection: {field: {"$in": candidates}} for collection, field in _COLLECTIONS.items()
    }
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        snapshot = Path(tmp) / "dump"
        manifest = await dump_database(db, snapshot, filters=selectors)
        staged = Path(tmp) / filename
        archive = directory / filename
        await complete_thread(archive_database, snapshot, staged)
        await complete_thread(inspect_backup, staged)
        await complete_thread(staged.replace, archive)
    return archive, manifest


def _backup_documents(archive, manifest):
    with zipfile.ZipFile(archive) as backup:
        for item in manifest["collections"]:
            with backup.open(item["file"]) as stream:
                for document in documents(stream):
                    yield item["name"], document


async def apply_cleanup(client, candidates):
    by_id = {int(chat_id): departure for chat_id, departure in candidates.items()}
    archive, manifest = await _backup(list(by_id))
    backed_up = await asyncio.to_thread(lambda: list(_backup_documents(archive, manifest)))
    documents_by_chat = {}
    for collection, document in backed_up:
        chat_id = document[_COLLECTIONS[collection]]
        documents_by_chat.setdefault(chat_id, []).append((collection, document))

    removed = 0
    for chat_id, entries in documents_by_chat.items():
        async with chat_lock(client, chat_id):
            state = await read_state(client, chat_id)
            if (
                not state
                or state["present"]
                or state["departure"] != by_id[chat_id]
                or not await _confirmed_departure(client, chat_id)
            ):
                continue
            for collection, original in entries:
                result = await db[collection].delete_one(
                    {"_id": original["_id"], "$expr": {"$eq": ["$$ROOT", {"$literal": original}]}}
                )
                removed += result.deleted_count
    return removed, archive.name
