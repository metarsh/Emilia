import asyncio
import logging

from pyrogram.errors import (
    ChatWriteForbidden,
    FloodWait,
    MessageIdInvalid,
    MessageNotModified,
    RPCError,
    UserIsBlocked,
    UserNotParticipant,
)

from Emilia.application import db
from Emilia.locales import tr
from Emilia.services.clones import get_clone_info_by_bot_id
from Emilia.services.outbound import OutboundBusy, delivery_slot
from Emilia.utils.client_context import bot_id
from Emilia.utils.rich_content import restore, snapshot

LOGGER = logging.getLogger(__name__)
_RECIPIENTS = {
    "users": ("user_id", (UserIsBlocked,)),
    "chats": ("chat_id", (ChatWriteForbidden, UserNotParticipant)),
}


async def _status(client, job, text):
    data = job.document["payload"]
    try:
        await client.edit_message_text(data["chat_id"], data["status_id"], text)
    except MessageNotModified:
        pass
    except MessageIdInvalid:
        sent = await client.send_message(data["chat_id"], text)
        await job.save(payload={**data, "status_id": sent.id})


async def run_broadcast(client, job):
    state, key = job.document, bot_id(client)
    data = state["payload"]
    info = await get_clone_info_by_bot_id(key)
    if not info or info.get("owner_id") != data["owner_id"]:
        return False
    source = await client.get_messages(data["chat_id"], data["source_id"])
    if not source or source.empty:
        return False
    article = None
    if source.rich_message:
        try:
            article = restore(snapshot(source.rich_message))
        except ValueError:
            return False
    for target in data["targets"]:
        progress = dict(state.get(target, {}))
        if progress.get("finished"):
            continue
        if progress.get("inflight") is not None:
            progress.update(last=progress["inflight"], inflight=None)
            progress["unknown"] = progress.get("unknown", 0) + 1
            await job.save(**{target: progress})
        field, gone = _RECIPIENTS[target]
        collection = db[target]
        selection = {"bot_ids": key}
        if "last" in progress:
            selection[field] = {"$gt": progress["last"]}
        docs = [
            doc
            async for doc in collection.find(selection, {field: 1, "_id": 0})
            .sort(field, 1)
            .limit(20)
        ]
        for doc in docs:
            peer = doc[field]
            outcome = "sent"
            try:
                async with delivery_slot(key, peer, "broadcast", max_wait=1):
                    await job.save(**{target: {**progress, "inflight": peer}})
                    if article is not None:
                        await client.send_rich_message(peer, rich_message=article)
                    else:
                        await source.copy(peer)
            except (OutboundBusy, FloodWait):
                await job.save(**{target: progress})
                raise
            except gone:
                outcome = "failed"
                await collection.update_one({field: peer}, {"$pull": {"bot_ids": key}})
            except RPCError:
                outcome = "failed"
            except OSError:
                outcome = "unknown"
            progress.update(last=peer, inflight=None)
            progress[outcome] = progress.get(outcome, 0) + 1
            await job.save(**{target: progress})
            count = sum(progress.get(name, 0) for name in ("sent", "failed", "unknown"))
            if count and count % 200 == 0:
                try:
                    await _status(client, job, tr("clone.broadcasting_done", success=count))
                except (RPCError, OSError):
                    LOGGER.warning("Could not update broadcast progress")
            await asyncio.sleep(0.05)
        if len(docs) == 20:
            return None
        progress["finished"] = True
        await job.save(**{target: progress})
    return True


async def finish_broadcast(client, job, completed):
    data = job.document["payload"]
    info = await get_clone_info_by_bot_id(bot_id(client))
    if not info or info.get("owner_id") != data["owner_id"]:
        return
    totals = {
        f"{target}_{status}": job.document.get(target, {}).get(status, 0)
        for target in ("users", "chats")
        for status in ("sent", "failed", "unknown")
    }
    targets = data["targets"]
    if not completed:
        text = tr("clone.broadcast_failed")
    elif len(targets) == 2:
        text = tr("clone.broadcast_complete_users_success_failed_chats_success_failed", **totals)
    else:
        text = tr(
            f"clone.{('user' if targets[0] == 'users' else 'chat')}_broadcast_complete_{targets[0]}_success_failed",
            **totals,
        )
    unknown = totals["users_unknown"] + totals["chats_unknown"]
    if unknown:
        text += tr("clone.broadcast_unknown", count=unknown)
    await _status(client, job, text)
